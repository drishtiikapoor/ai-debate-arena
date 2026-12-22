from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from debate import CHARACTERS, debate, judge, save

app = FastAPI()


@app.get("/")
def home():
    return FileResponse("static/index.html")


class DebateRequest(BaseModel):
    topic: str
    for_character: str
    against_character: str


@app.get("/characters")
def characters():
    return list(CHARACTERS)


@app.post("/debate")
def run_debate(req: DebateRequest):
    chars = {"FOR": req.for_character, "AGAINST": req.against_character}
    if not req.topic.strip():
        raise HTTPException(400, "topic is empty")
    if any(c not in CHARACTERS for c in chars.values()):
        raise HTTPException(400, f"pick characters from: {', '.join(CHARACTERS)}")

    turns = debate(req.topic, chars)
    verdict = judge(req.topic, turns)
    save(req.topic, chars, turns, verdict)
    return {
        "characters": chars,
        "turns": [{"round": rnd, "side": side, "text": text} for rnd, side, text in turns],
        "verdict": verdict,
    }
