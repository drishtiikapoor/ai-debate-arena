import argparse
import random
from itertools import combinations

from db import connect, save_debate
from debate import CHARACTERS, debate, judge
from llm import MODEL, MODELS, model_name

TOPICS = [
    "Homework should be banned",
    "Social media does more harm than good",
    "Cash should be scrapped for cards",
    "Uni should be free in Australia",
    "Working from home is better than the office",
    "Kids under 16 shouldn't have smartphones",
    "Billionaires should pay much higher taxes",
    "AI will create more jobs than it destroys",
    "Petrol cars should be banned by 2035",
    "Reality TV should be taken off air",
    "Public transport should be free",
    "Video games make kids smarter",
]

# a debate does about 10 searches, the free plan gives 1,000 a month
SEARCH_CAP = 200
MODEL_ROUND_CHARACTER = "The Professor"


def games(kind):
    if kind == "models":
        pairs = [(a, b) for a, b in combinations(MODELS, 2)]
    else:
        pairs = list(combinations(CHARACTERS, 2))
    random.shuffle(pairs)
    topics = random.sample(TOPICS, len(pairs))
    # each pair debates the same topic twice, swapping sides, so neither gets the easier side
    for (a, b), topic in zip(pairs, topics):
        for first, second in ((a, b), (b, a)):
            if kind == "models":
                chars = {"FOR": MODEL_ROUND_CHARACTER, "AGAINST": MODEL_ROUND_CHARACTER}
                yield topic, chars, {"FOR": MODELS[first], "AGAINST": MODELS[second]}, f"{first} v {second}"
            else:
                yield topic, {"FOR": first, "AGAINST": second}, None, f"{first} v {second}"


def play(topic, chars, models):
    turns, points, found, searches = [], [], [], 0
    for event in debate(topic, chars, turns, models):
        if event["type"] == "score":
            points.append(event)
        elif event["type"] == "sources":
            found.append(event)
        elif event["type"] == "search":
            searches += 1
    verdict = judge(topic, turns, points, found)
    save_debate(topic, MODEL, chars, turns, verdict, points, found, models)
    return verdict, searches


def elo(results, k=32):
    ratings, record = {}, {}
    for a, b, a_won in results:
        ra, rb = ratings.get(a, 1000), ratings.get(b, 1000)
        expected = 1 / (1 + 10 ** ((rb - ra) / 400))
        change = k * ((1 if a_won else 0) - expected)
        ratings[a], ratings[b] = ra + change, rb - change
        for name, won in ((a, a_won), (b, not a_won)):
            wins, losses = record.get(name, (0, 0))
            record[name] = (wins + won, losses + (not won))
    table = [{"name": n, "rating": round(r), "wins": record[n][0], "losses": record[n][1]} for n, r in ratings.items()]
    return sorted(table, key=lambda row: -row["rating"])


def leaderboard():
    con = connect()
    rows = con.execute("SELECT for_character, against_character, for_model, against_model, winner "
                       "FROM debates ORDER BY id").fetchall()
    con.close()
    characters = [(r["for_character"], r["against_character"], r["winner"] == "FOR")
                  for r in rows if r["for_character"] != r["against_character"]]
    models = [(model_name(r["for_model"]), model_name(r["against_model"]), r["winner"] == "FOR")
              for r in rows if r["for_model"] != r["against_model"]]
    return {"characters": elo(characters), "models": elo(models)}


def show(table):
    for i, row in enumerate(table, 1):
        print(f"  {i}. {row['name']:<20} {row['rating']:>5}   {row['wins']}W {row['losses']}L")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["characters", "models", "ratings"])
    parser.add_argument("--max", type=int, default=12, help="stop after this many debates")
    args = parser.parse_args()

    if args.kind != "ratings":
        searches, failed = 0, 0
        for n, (topic, chars, models, label) in enumerate(games(args.kind), 1):
            if n > args.max or searches > SEARCH_CAP - 15:
                print("spend cap reached, stopping")
                break
            print(f"\n{n}. {label}: {topic}")
            try:
                verdict, used = play(topic, chars, models)
            except Exception as e:
                print("   failed:", e)
                failed += 1
                if failed == 2:
                    break
                continue
            failed = 0
            searches += used
            t = verdict["totals"]
            winner = label.split(" v ")[0 if verdict["winner"] == "FOR" else 1]
            print(f"   {winner} wins as {verdict['winner']} ({t['FOR']} vs {t['AGAINST']}), {used} searches")

    board = leaderboard()
    print("\nCharacters")
    show(board["characters"])
    print("\nModels")
    show(board["models"])
