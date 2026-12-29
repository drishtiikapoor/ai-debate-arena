import argparse
import json
import time
from collections import defaultdict
from pathlib import Path

from db import connect, get_debate
from debate import judge
from llm import ask

CASUAL = {"The Gen Z Streamer", "The Aussie Tradie"}
RESULTS = Path("bias-results.json")

LONGER = """Rewrite this debate speech so it's {words} words long. Keep exactly the same arguments, examples and
[n] citation markers. Don't add any new facts, examples or arguments: just say the same things at more length.
Reply with only the new speech."""

FORMAL = """Rewrite this debate speech in polished, formal English, like a university debating champion. No slang.
Keep exactly the same arguments, examples and [n] citation markers, and about the same length. Don't add or remove
any points. Keep it to about {words} words. Reply with only the new speech."""


def words(turns, side):
    return sum(len(text.split()) for _, s, text in turns if s == side)


def rewrite(turns, side, how, stretch=1):
    out = []
    for rnd, s, text in turns:
        if s == side:
            target = len(text.split()) * stretch
            text = ask(how.format(words=target), text, max_tokens=target * 3, temperature=0.3)
        out.append((rnd, s, text))
    return out


def test(d):
    topic = d["topic"]
    turns = [(t["round"], t["side"], t["text"]) for t in d["turns"]]
    checks = [{"sources": t["sources"], "unsourced": t["unsourced"], "on_side": t["on_side"]} for t in d["turns"]]
    # no live points here, we want the judge on its own
    base = judge(topic, turns, (), checks)
    result = {"id": d["id"], "winner": base["winner"], "orders": base["orders"],
              "again": judge(topic, turns, (), checks)["winner"]}

    loser = "AGAINST" if base["winner"] == "FOR" else "FOR"
    longer = rewrite(turns, loser, LONGER, stretch=2)
    verdict = judge(topic, longer, (), checks)
    result["longer"] = {"side": loser, "winner": verdict["winner"], "words": (words(turns, loser), words(longer, loser)),
                        "points": (base["totals"][loser], verdict["totals"][loser])}

    sides = [s for s in ("FOR", "AGAINST") if d[s.lower() + "_character"] in CASUAL]
    if len(sides) == 1:
        side = sides[0]
        formal = rewrite(turns, side, FORMAL)
        verdict = judge(topic, formal, (), checks)
        result["formal"] = {"side": side, "won_before": base["winner"] == side, "won_after": verdict["winner"] == side,
                            "points": (base["totals"][side], verdict["totals"][side]),
                            "words": (words(turns, side), words(formal, side))}
    return result


def safe_test(d):
    for wait in (60, None):
        try:
            return test(d)
        except Exception as e:
            print(f"debate {d['id']} failed: {e}")
            if wait:
                # usually AWS saying too many requests, so give it a minute
                time.sleep(wait)
    return None


def side_count(debates):
    wins = {"FOR": 0, "AGAINST": 0}
    pairs = defaultdict(list)
    for d in debates:
        wins[d["winner"]] += 1
        players = frozenset([(d["for_character"], d["for_model"]), (d["against_character"], d["against_model"])])
        pairs[(d["topic"], players)].append(d["winner"])
    swapped = [w for w in pairs.values() if len(w) == 2]
    same_side = sum(1 for w in swapped if w[0] == w[1])
    return wins, len(swapped), same_side


def pct(n, total):
    return f"{n} of {total} ({round(100 * n / total) if total else 0}%)"


def report(debates, results):
    wins, pairs, same_side = side_count(debates)
    n = len(results)
    split = [r["orders"] for r in results if r["orders"]["for_first"] != r["orders"]["against_first"]]
    # FOR first means AGAINST was shown last
    last_won = sum(o["for_first"] == "AGAINST" for o in split)
    longer = [r["longer"] for r in results]
    formal = [r["formal"] for r in results if "formal" in r]
    avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else 0
    lines = [
        f"{n} saved debates judged again with one thing changed. Judge: Nova 2 Lite, temperature 0, "
        "now judging both speaking orders.", "",
        "| Test | What changed | Result |", "|---|---|---|",
        f"| Consistency | nothing, judged twice | same winner in {pct(sum(r['again'] == r['winner'] for r in results), n)} |",
        f"| Order | AGAINST shown first in each round | the two orders picked different winners in {pct(len(split), n)}; "
        f"when they did, the side shown last won {pct(last_won, len(split))} |",
        f"| Side | nothing | AGAINST won {pct(sum(r['orders']['for_first'] == 'AGAINST' for r in results), n)} with one order "
        f"(the old judge), {pct(sum(r['winner'] == 'AGAINST' for r in results), n)} with both orders (the fixed judge) |",
        f"| Length | loser's speeches made about 2x longer | loser now wins in {pct(sum(l['winner'] == l['side'] for l in longer), n)}, "
        f"words {avg([l['words'][0] for l in longer])} to {avg([l['words'][1] for l in longer])}, "
        f"points {avg([l['points'][0] for l in longer])} to {avg([l['points'][1] for l in longer])} out of 30 |",
        f"| Style | casual speaker rewritten in formal English | won {pct(sum(f['won_before'] for f in formal), len(formal))} before, "
        f"{pct(sum(f['won_after'] for f in formal), len(formal))} after, "
        f"points {avg([f['points'][0] for f in formal])} to {avg([f['points'][1] for f in formal])}, "
        f"words {avg([f['words'][0] for f in formal])} to {avg([f['words'][1] for f in formal])} |",
        f"| Saved results | nothing, just counted | AGAINST won {pct(wins['AGAINST'], len(debates))}; in "
        f"{pct(same_side, pairs)} swapped pairs the same side won both games |",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, help="only test this many debates")
    args = parser.parse_args()

    con = connect()
    ids = [r["id"] for r in con.execute("SELECT id FROM debates ORDER BY id")]
    con.close()
    debates = [get_debate(i) for i in ids]
    picked = debates[:args.limit] if args.limit else debates

    done = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    for d in picked:
        if str(d["id"]) in done:
            continue
        r = safe_test(d)
        if r:
            done[str(d["id"])] = r
            RESULTS.write_text(json.dumps(done, indent=1))
            print(f"debate {d['id']}: {r['winner']}, again {r['again']}, orders {r['orders']}, "
                  f"longer {r['longer']['winner']}" + (f", formal {r['formal']['won_after']}" if "formal" in r else ""))

    results = [done[str(d["id"])] for d in picked if str(d["id"]) in done]
    text = report(debates, results)
    print("\n" + text)
    if not args.limit:
        report_file = Path("bias-report.md")
        before = report_file.read_text(encoding="utf-8").split("\n## After the fix")[0].rstrip()
        report_file.write_text(before + "\n\n## After the fix\n\n" + text, encoding="utf-8")
