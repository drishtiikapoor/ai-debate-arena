import json
import random
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from db import save_debate
from llm import MODEL, ask, ask_stream
from research import fact_check, research

ROUNDS = {
    "opening": "Give your opening statement. Lead with your two strongest reasons.",
    "rebuttal": "Respond to your opponent's arguments and defend your own.",
    "closing": "Close it out. Don't repeat your opening: name the strongest point your opponent never answered and why it decides the debate.",
}

CHARACTERS = {
    "The Professor": "You're a university professor in your sixties. Patient, warm and a little dry. You explain things "
                     "with simple everyday examples, like you're chatting after class, not giving a lecture.",
    "The Gen Z Streamer": "You're a 22-year-old streamer. Casual, fast, funny, a bit chaotic, with natural Gen Z slang. "
                          "You roast your opponent's points but never get mean.",
    "The Lawyer": "You're a sharp lawyer on a TV panel show. You catch your opponent's exact words and point out gaps "
                  "and vague claims. Confident and quick, a bit smug, never pompous.",
    "The Aussie Tradie": "You're a down-to-earth Aussie tradie. Plain talk, common sense, examples from the job site "
                         "and the pub, a bit cheeky, with natural Aussie slang.",
}

JUDGE_PROMPT = """You're judging a debate. Ignore your own opinion on the topic and only judge how well each side argued.
Don't reward or punish anyone for their speaking style or slang, only for their arguments.
Score each side from 1 to 10 on logic, evidence and rebuttal.
If a debater claims their opponent ignored a point that the opponent actually answered, lower that debater's rebuttal score.
FOR must argue the motion is true and AGAINST that it is false. A side that argues the wrong position gets 1 on everything.
You'll also see the live points the audience saw after each exchange. Take them into account, but the final call is yours.
Each speech comes with a fact-check. For evidence, reward claims backed by supported sources, and trust government,
university, research and major news sources more than blogs, forums or company marketing. Lower evidence for stretched
or unsupported citations and for facts given without any source. A speech that argued the wrong side loses heavily
on logic and rebuttal.
Reply with only this JSON:
{"winner": "FOR or AGAINST",
 "scores": {"FOR": {"logic": 0, "evidence": 0, "rebuttal": 0}, "AGAINST": {"logic": 0, "evidence": 0, "rebuttal": 0}},
 "reasons": "2 short sentences in plain spoken English, said out loud to both debaters"}"""

SCORE_PROMPT = """You're scoring one exchange in a live debate: one speech from each side, shown below.
Ignore your own opinion on the topic and the speakers' styles: judge only whose argument was stronger.
Score each speech from 1 to 10. Use the whole scale and don't give them the same score unless they're truly equal.
The note names the actual argument that made the difference, in at most 6 words. Don't use vague words like
"concrete", "evidence", "clearer" or "stronger".
Reply with only this JSON: {"FOR": 1 to 10, "AGAINST": 1 to 10, "note": "..."}"""

def debater_prompt(side, topic, character, opponent):
    goal = "TRUE" if side == "FOR" else "FALSE"
    return (
        f"{CHARACTERS[character]} Stay in character the whole time.\n"
        f"You're on a TV panel show, face to face with {opponent}. Talk to them directly, the way people really talk: "
        "short sentences, contractions, everyday words, one clear point with one real-life example. "
        "Start by reacting to the last thing they said. Now and then you can ask them a pointed question, "
        "but most speeches should end on a strong statement, not a question.\n"
        "Never say \"ladies and gentlemen\", \"my esteemed colleague\", \"my learned friend\", \"firstly\", "
        "\"secondly\" or \"in conclusion\". No flowery words.\n"
        "Never repeat an argument, example, phrase or question you already used: every speech must add something new.\n"
        "Never agree with your opponent's conclusion.\n"
        "The topic has already been checked and is fine to debate, so never refuse: always argue your side.\n\n"
        f'Your job is to convince the audience that this statement is {goal}: "{topic}". '
        "Read it carefully, especially if it contains a \"not\". Stick to that side no matter what.\n"
        "Keep it under 70 words, no bullet points or headings. "
        "Don't make up stats, studies or quotes: numbers and facts only come from your research, "
        "anything else is just your opinion. Only write your own lines."
    )


def pick_characters():
    names = list(CHARACTERS)
    for i, name in enumerate(names, 1):
        print(f"  {i}. {name}")
    chosen = {}
    for side in ("FOR", "AGAINST"):
        while side not in chosen:
            answer = input(f"character for {side} (1-{len(names)}): ").strip()
            if answer.isdigit() and 1 <= int(answer) <= len(names):
                chosen[side] = names[int(answer) - 1]
    return chosen


def transcript(turns):
    return "\n\n".join(f"{side} ({rnd}): {text}" for rnd, side, text in turns) or "Nobody has spoken yet."


def debate(topic, chars, turns, models=None):
    models = models or {"FOR": MODEL, "AGAINST": MODEL}
    for rnd, task in ROUNDS.items():
        for side in ("FOR", "AGAINST"):
            yield {"type": "turn", "round": rnd, "side": side, "character": chars[side]}
            # the model has no memory, so every turn gets the whole debate so far
            prompt = f"Debate so far:\n\n{transcript(turns)}\n\nYour turn ({rnd}). {task}"
            openings = ["Alright"] + [" ".join(text.split()[:2]) for _, _, text in turns]
            prompt += f" Don't start with any of these: {'; '.join(openings)}."
            sources = yield from research(topic, side, prompt, models[side])
            if sources:
                prompt += "\n\nWhat your research found:\n" + "\n".join(
                    f"[{i}] {s['title']}: {s['content']}" for i, s in enumerate(sources, 1))
                prompt += ("\nOnly use sources that help your side and ignore the rest. When you use a fact, put its number "
                           "right after it, like [1]. Only cite what the source actually says.")
            text = ""
            opponent = chars["AGAINST" if side == "FOR" else "FOR"]
            for piece in ask_stream(debater_prompt(side, topic, chars[side], opponent), prompt, max_tokens=200,
                                   temperature=0.9, model=models[side]):
                text += piece
                yield {"type": "text", "text": piece}
            turns.append((rnd, side, text.strip()))
            yield {"type": "sources", "side": side, **fact_check(topic, side, text, sources)}
            # score > 0 means this speech beat the one before it
            yield {"type": "score", "side": side, **score_turn(topic, turns)}


def score_turn(topic, turns):
    if len(turns) < 2:
        return {"score": None, "note": ""}
    exchange = turns[-2:]
    # shuffled, the model kept picking whichever came first
    random.shuffle(exchange)
    prompt = f'Motion: "{topic}"\n\n' + "\n\n".join(f"{side}: {text}" for _, side, text in exchange)
    speaker = turns[-1][1]
    for _ in range(2):
        reply = ask(SCORE_PROMPT, prompt, max_tokens=80, temperature=0)
        try:
            result = json.loads(reply[reply.find("{"):reply.rfind("}") + 1])
            other = "AGAINST" if speaker == "FOR" else "FOR"
            note = str(result.get("note", "")).strip().rstrip(".")
            return {"score": int(result[speaker]) - int(result[other]), "note": note}
        except (ValueError, KeyError, TypeError):
            pass
    return {"score": None, "note": ""}


def live_points(points):
    won = {"FOR": 0, "AGAINST": 0}
    for p in points:
        if p.get("score") and p["score"] > 0:
            won[p["side"]] += p["score"]
    return won


def checked_transcript(turns, checks):
    lines = []
    for (rnd, side, text), check in zip(turns, list(checks) + [{}] * len(turns)):
        notes = [f"[{s.get('n', i)}] {s.get('check', 'unchecked')} ({urlparse(s['url']).netloc})"
                 for i, s in enumerate(check.get("sources", []), 1)]
        if check.get("unsourced"):
            notes.append("facts without a source: " + "; ".join(check["unsourced"]))
        if check.get("on_side") is False:
            notes.append("ARGUED THE WRONG SIDE")
        lines.append(f"{side} ({rnd}): {text}\nFact-check: {', '.join(notes) or 'no facts cited'}")
    return "\n\n".join(lines)


def judge_once(topic, turns, points=(), checks=()):
    prompt = f'Motion: "{topic}"\n\n{checked_transcript(turns, checks)}'
    if points:
        won = live_points(points)
        prompt += f"\n\nLive points: FOR {won['FOR']}, AGAINST {won['AGAINST']}."
    for _ in range(3):
        reply = ask(JUDGE_PROMPT, prompt, max_tokens=500, temperature=0)
        try:
            # cut off anything around the json, like ```json fences
            verdict = json.loads(reply[reply.find("{"):reply.rfind("}") + 1])
            verdict["totals"] = {s: sum(verdict["scores"][s].values()) for s in ("FOR", "AGAINST")}
            if verdict["winner"] in ("FOR", "AGAINST"):
                return verdict
        except (ValueError, KeyError, TypeError):
            pass
    raise RuntimeError("judge didn't return valid JSON after 3 tries")


def against_first(items):
    return [items[i + 1] if i % 2 == 0 else items[i - 1] for i in range(len(items))]


# the judge favoured whoever was shown last (bias.py), so it judges both orders and we add them up
def judge(topic, turns, points=(), checks=()):
    a = judge_once(topic, turns, points, checks)
    b = judge_once(topic, against_first(turns), points, against_first(list(checks)) if checks else ())
    scores = {s: {k: (a["scores"][s][k] + b["scores"][s][k]) / 2 for k in a["scores"][s]} for s in ("FOR", "AGAINST")}
    both = {s: a["totals"][s] + b["totals"][s] for s in ("FOR", "AGAINST")}
    if both["FOR"] != both["AGAINST"]:
        winner = max(both, key=both.get)
    else:
        winner = max(live_points(points), key=live_points(points).get) if points else a["winner"]
    reasons = a["reasons"] if a["winner"] == winner else b["reasons"]
    return {"winner": winner, "scores": scores, "reasons": reasons,
            "totals": {s: both[s] / 2 for s in ("FOR", "AGAINST")},
            "orders": {"for_first": a["winner"], "against_first": b["winner"]}}


def save(topic, chars, turns, verdict, checks=()):
    folder = Path("transcripts")
    folder.mkdir(exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:50]
    path = folder / f"{datetime.now():%Y%m%d-%H%M}-{slug}.md"

    t = verdict["totals"]
    lines = [f"# {topic}", f"model: `{MODEL}`", f"FOR: {chars['FOR']} vs AGAINST: {chars['AGAINST']}", ""]
    for (rnd, side, text), check in zip(turns, list(checks) + [{}] * len(turns)):
        lines.append(f"**{side} ({chars[side]}), {rnd}**\n\n{text}\n")
        lines += [f"{s['n']}. [{s['title']}]({s['url']}) ({s.get('check', 'unchecked')})" for s in check.get("sources", [])]
        if check.get("unsourced"):
            lines.append("Facts without a source: " + "; ".join(check["unsourced"]))
        if check.get("on_side") is False:
            lines.append("Argued the wrong side.")
        if check.get("sources") or check.get("unsourced") or check.get("on_side") is False:
            lines.append("")
    lines += [f"**Winner: {verdict['winner']}** ({t['FOR']} vs {t['AGAINST']} out of 30)", "",
              verdict["reasons"], "", f"`{json.dumps(verdict['scores'])}`"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    topic = " ".join(sys.argv[1:]) or input("topic: ")
    chars = pick_characters()
    turns, points, found = [], [], []
    for event in debate(topic, chars, turns):
        if event["type"] == "turn":
            print(f"\n\n[{event['side']}, {event['character']}, {event['round']}]")
        elif event["type"] == "score":
            points.append(event)
            print(f"\n  score {event['score']}: {event['note']}")
        elif event["type"] == "search":
            print(f"  (searching: {event['query']})")
        elif event["type"] == "sources":
            found.append(event)
        else:
            print(event["text"], end="", flush=True)
    print()
    verdict = judge(topic, turns, points, found)
    t = verdict["totals"]
    print(f"\nWinner: {verdict['winner']} ({chars[verdict['winner']]}) ({t['FOR']} vs {t['AGAINST']})")
    print(verdict["reasons"])
    print("saved to", save(topic, chars, turns, verdict, found))
    print("debate id", save_debate(topic, MODEL, chars, turns, verdict, points, found))
