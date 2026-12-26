import json
import os
import random
import re
import sys
from datetime import datetime
from pathlib import Path

import boto3
from dotenv import load_dotenv
from tavily import TavilyClient

from db import save_debate

load_dotenv()

MODEL = "global.amazon.nova-2-lite-v1:0"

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

SEARCH_TOOL = {"tools": [{"toolSpec": {
    "name": "web_search",
    "description": "Search the web for facts, numbers or recent news. Returns a few results with links.",
    "inputSchema": {"json": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
}}]}

RESEARCH_PROMPT = """You're preparing your next turn in a debate. Use the web_search tool to find one or two real facts
that back up your side or answer your opponent's last point. Search at most twice, with short queries.
When you're done, reply with just the word done."""

client = boto3.Session(profile_name="debate", region_name="ap-southeast-2").client("bedrock-runtime")


def ask(system, prompt, max_tokens=400, temperature=0.7):
    resp = client.converse(
        modelId=MODEL,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
    )
    return resp["output"]["message"]["content"][0]["text"].strip()


def ask_stream(system, prompt, max_tokens=400, temperature=0.7):
    resp = client.converse_stream(
        modelId=MODEL,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
    )
    for event in resp["stream"]:
        if "contentBlockDelta" in event:
            yield event["contentBlockDelta"]["delta"].get("text", "")


def debater_prompt(side, topic, character, opponent):
    goal = "TRUE" if side == "FOR" else "FALSE"
    return (
        f"{CHARACTERS[character]} Stay in character the whole time.\n"
        f"You're on a TV panel show, face to face with {opponent}. Talk to them directly, the way people really talk: "
        "short sentences, contractions, everyday words, one clear point with one real-life example. "
        "Start by reacting to the last thing they said. It's fine to ask them a pointed question.\n"
        "Never say \"ladies and gentlemen\", \"my esteemed colleague\", \"my learned friend\", \"firstly\", "
        "\"secondly\" or \"in conclusion\". No flowery words. Never reuse a phrase or opening you already used.\n"
        "Never agree with your opponent's conclusion.\n\n"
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


def debate(topic, chars, turns):
    for rnd, task in ROUNDS.items():
        for side in ("FOR", "AGAINST"):
            yield {"type": "turn", "round": rnd, "side": side, "character": chars[side]}
            # the model has no memory, so every turn gets the whole debate so far
            prompt = f"Debate so far:\n\n{transcript(turns)}\n\nYour turn ({rnd}). {task}"
            openings = ["Alright"] + [" ".join(text.split()[:2]) for _, _, text in turns]
            prompt += f" Don't start with any of these: {'; '.join(openings)}."
            sources = yield from research(topic, side, prompt)
            if sources:
                prompt += "\n\nWhat your research found:\n" + "\n".join(
                    f"[{i}] {s['title']}: {s['content']}" for i, s in enumerate(sources, 1))
                prompt += "\nWhen you use one of these facts, put its number right after it, like [1]. Only cite what they actually say."
            text = ""
            opponent = chars["AGAINST" if side == "FOR" else "FOR"]
            for piece in ask_stream(debater_prompt(side, topic, chars[side], opponent), prompt, max_tokens=200, temperature=0.9):
                text += piece
                yield {"type": "text", "text": piece}
            turns.append((rnd, side, text.strip()))
            cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if 0 < int(n) <= len(sources)})
            yield {"type": "sources", "side": side,
                   "sources": [{"n": n, "title": sources[n - 1]["title"], "url": sources[n - 1]["url"]} for n in cited]}
            # score > 0 means this speech beat the one before it
            yield {"type": "score", "side": side, **score_turn(topic, turns)}


def web_search(query):
    results = TavilyClient(os.getenv("TAVILY_API_KEY")).search(query, max_results=3)["results"]
    return [{"title": r["title"], "url": r["url"], "content": r["content"][:500]} for r in results]


# the model decides what to search for; we run the search and hand the results back
def research(topic, side, prompt):
    if not os.getenv("TAVILY_API_KEY"):
        return []
    messages = [{"role": "user", "content": [{"text": f'Motion: "{topic}". You argue {side}.\n\n{prompt}'}]}]
    sources = []
    for _ in range(3):
        resp = client.converse(
            modelId=MODEL,
            system=[{"text": RESEARCH_PROMPT}],
            messages=messages,
            toolConfig=SEARCH_TOOL,
            inferenceConfig={"maxTokens": 300, "temperature": 0.3},
        )
        message = resp["output"]["message"]
        messages.append(message)
        if resp["stopReason"] != "tool_use":
            break
        answers = []
        for block in message["content"]:
            if "toolUse" not in block:
                continue
            query = block["toolUse"]["input"].get("query", "")
            yield {"type": "search", "side": side, "query": query}
            try:
                found = web_search(query)
            except Exception as e:
                found = []
                print("search failed:", e)
            sources += [f for f in found if f["url"] not in {s["url"] for s in sources}]
            answers.append({"toolResult": {"toolUseId": block["toolUse"]["toolUseId"],
                                           "content": [{"json": {"results": found}}]}})
        messages.append({"role": "user", "content": answers})
    return sources[:4]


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


def judge(topic, turns, points=()):
    prompt = f'Motion: "{topic}"\n\n{transcript(turns)}'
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


def save(topic, chars, turns, verdict, found=()):
    folder = Path("transcripts")
    folder.mkdir(exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:50]
    path = folder / f"{datetime.now():%Y%m%d-%H%M}-{slug}.md"

    t = verdict["totals"]
    lines = [f"# {topic}", f"model: `{MODEL}`", f"FOR: {chars['FOR']} vs AGAINST: {chars['AGAINST']}", ""]
    found = list(found) + [[]] * (len(turns) - len(found))
    for (rnd, side, text), links in zip(turns, found):
        lines.append(f"**{side} ({chars[side]}), {rnd}**\n\n{text}\n")
        lines += [f"{s['n']}. [{s['title']}]({s['url']})" for s in links] + ([""] if links else [])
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
            found.append(event["sources"])
        else:
            print(event["text"], end="", flush=True)
    print()
    verdict = judge(topic, turns, points)
    t = verdict["totals"]
    print(f"\nWinner: {verdict['winner']} ({chars[verdict['winner']]}) ({t['FOR']} vs {t['AGAINST']})")
    print(verdict["reasons"])
    print("saved to", save(topic, chars, turns, verdict, found))
    print("debate id", save_debate(topic, MODEL, chars, turns, verdict, points, found))
