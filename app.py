import hashlib
import json
from pathlib import Path

import boto3
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from db import get_debate, list_debates, save_debate
from debate import CHARACTERS, MODEL, debate, judge, save
from llm import model_name
from safety import check_topic
from tournament import leaderboard

VOICES = {
    "The Professor": "Amy",
    "The Gen Z Streamer": "Nate",
    "The Lawyer": "Brian",
    "The Aussie Tradie": "Aria",
    "The Judge": "Spencer",
    "The Host": "Olivia",
}
AUDIO = Path("audio")
polly = boto3.Session(profile_name="debate", region_name="ap-southeast-2").client("polly")

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def home():
    return FileResponse("static/index.html")


class DebateRequest(BaseModel):
    topic: str
    for_character: str
    against_character: str


class SpeakRequest(BaseModel):
    text: str
    character: str


@app.post("/speak")
def speak(req: SpeakRequest):
    voice = VOICES.get(req.character)
    text = req.text.strip()[:2900]
    if voice is None or not text:
        raise HTTPException(400, "need some text and a known character")
    file = AUDIO / (hashlib.sha1(f"{voice}:{text}".encode()).hexdigest() + ".mp3")
    if not file.exists():
        AUDIO.mkdir(exist_ok=True)
        resp = polly.synthesize_speech(Text=text, VoiceId=voice, Engine="generative", OutputFormat="mp3")
        file.write_bytes(resp["AudioStream"].read())
    return FileResponse(file, media_type="audio/mpeg")


@app.get("/characters")
def characters():
    return list(CHARACTERS)


@app.get("/debates")
def past_debates():
    return [dict(d, for_model=model_name(d["for_model"]), against_model=model_name(d["against_model"])) for d in list_debates()]


@app.get("/leaderboard")
def ratings():
    return leaderboard()


@app.get("/debates/{debate_id}")
def one_debate(debate_id: int):
    found = get_debate(debate_id)
    if found is None:
        raise HTTPException(404, "no debate with that id")
    return found


@app.post("/debate")
def run_debate(req: DebateRequest):
    chars = {"FOR": req.for_character, "AGAINST": req.against_character}
    if not req.topic.strip():
        raise HTTPException(400, "topic is empty")
    if len(req.topic) > 200:
        raise HTTPException(400, "keep the topic under 200 characters")
    if req.for_character == req.against_character:
        raise HTTPException(400, "pick two different characters")
    if any(c not in CHARACTERS for c in chars.values()):
        raise HTTPException(400, f"pick characters from: {', '.join(CHARACTERS)}")
    allowed, reason = check_topic(req.topic)
    if not allowed:
        raise HTTPException(400, reason or "That topic isn't allowed here, try another one.")

    def events():
        turns, points, found = [], [], []
        for event in debate(req.topic, chars, turns):
            if event["type"] == "score":
                points.append(event)
            elif event["type"] == "sources":
                found.append(event)
            yield json.dumps(event) + "\n"
        try:
            verdict = judge(req.topic, turns, points, found)
        except RuntimeError as e:
            yield json.dumps({"type": "error", "message": str(e)}) + "\n"
            return
        save(req.topic, chars, turns, verdict, found)
        debate_id = save_debate(req.topic, MODEL, chars, turns, verdict, points, found)
        yield json.dumps({"type": "verdict", "id": debate_id, "characters": chars, **verdict}) + "\n"

    return StreamingResponse(events(), media_type="application/x-ndjson")
