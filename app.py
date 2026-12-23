import json

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from db import get_debate, list_debates, save_debate
from debate import CHARACTERS, MODEL, debate, judge, save

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")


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


@app.get("/debates")
def past_debates():
    return list_debates()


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
    if any(c not in CHARACTERS for c in chars.values()):
        raise HTTPException(400, f"pick characters from: {', '.join(CHARACTERS)}")

    def events():
        turns = []
        for event in debate(req.topic, chars, turns):
            yield json.dumps(event) + "\n"
        try:
            verdict = judge(req.topic, turns)
        except RuntimeError as e:
            yield json.dumps({"type": "error", "message": str(e)}) + "\n"
            return
        save(req.topic, chars, turns, verdict)
        debate_id = save_debate(req.topic, MODEL, chars, turns, verdict)
        yield json.dumps({"type": "verdict", "id": debate_id, "characters": chars, **verdict}) + "\n"

    return StreamingResponse(events(), media_type="application/x-ndjson")
