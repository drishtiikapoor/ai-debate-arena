import json
import re
import sys
from datetime import datetime
from pathlib import Path

import boto3

MODEL = "global.amazon.nova-2-lite-v1:0"

ROUNDS = {
    "opening": "Give your opening statement. Lead with your two strongest reasons.",
    "rebuttal": "Respond to your opponent's arguments and defend your own.",
    "closing": "Close it out. Don't repeat your opening: name the strongest point your opponent never answered and why it decides the debate.",
}

JUDGE_PROMPT = """You're judging a debate. Ignore your own opinion on the topic and only judge how well each side argued.
Score each side from 1 to 10 on logic, evidence and rebuttal.
If a debater claims their opponent ignored a point that the opponent actually answered, lower that debater's rebuttal score.
Reply with only this JSON:
{"winner": "FOR or AGAINST",
 "scores": {"FOR": {"logic": 0, "evidence": 0, "rebuttal": 0}, "AGAINST": {"logic": 0, "evidence": 0, "rebuttal": 0}},
 "reasons": "2-3 sentences"}"""

client = boto3.Session(profile_name="debate", region_name="ap-southeast-2").client("bedrock-runtime")


def ask(system, prompt, max_tokens=400, temperature=0.7):
    resp = client.converse(
        modelId=MODEL,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
    )
    return resp["output"]["message"]["content"][0]["text"].strip()


def debater_prompt(side, topic):
    other = "AGAINST" if side == "FOR" else "FOR"
    return (
        f'You are debating the motion "{topic}". You argue {side}, your opponent argues {other}.\n'
        "Stick to your side no matter what, and respond to what your opponent actually said. "
        "Keep it under 120 words and talk like you're on stage, no bullet points or headings. "
        "Don't make up stats, studies or quotes. Only write your own lines."
    )


def transcript(turns):
    return "\n\n".join(f"{side} ({rnd}): {text}" for rnd, side, text in turns) or "Nobody has spoken yet."


def debate(topic):
    turns = []
    for rnd, task in ROUNDS.items():
        for side in ("FOR", "AGAINST"):
            # the model has no memory, so every turn gets the whole debate so far
            prompt = f"Debate so far:\n\n{transcript(turns)}\n\nYour turn ({rnd}). {task}"
            text = ask(debater_prompt(side, topic), prompt)
            turns.append((rnd, side, text))
            print(f"\n[{side}, {rnd}]\n{text}")
    return turns


def judge(topic, turns):
    prompt = f'Motion: "{topic}"\n\n{transcript(turns)}'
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
    sys.exit("judge didn't return valid JSON after 3 tries")


def save(topic, turns, verdict):
    folder = Path("transcripts")
    folder.mkdir(exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:50]
    path = folder / f"{datetime.now():%Y%m%d-%H%M}-{slug}.md"

    t = verdict["totals"]
    lines = [f"# {topic}", f"model: `{MODEL}`", ""]
    lines += [f"**{side}, {rnd}**\n\n{text}\n" for rnd, side, text in turns]
    lines += [f"**Winner: {verdict['winner']}** ({t['FOR']} vs {t['AGAINST']} out of 30)", "",
              verdict["reasons"], "", f"`{json.dumps(verdict['scores'])}`"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    topic = " ".join(sys.argv[1:]) or input("topic: ")
    turns = debate(topic)
    verdict = judge(topic, turns)
    t = verdict["totals"]
    print(f"\nWinner: {verdict['winner']} ({t['FOR']} vs {t['AGAINST']})")
    print(verdict["reasons"])
    print("saved to", save(topic, turns, verdict))
