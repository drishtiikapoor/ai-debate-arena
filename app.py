import json

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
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
        yield json.dumps({"type": "verdict", "characters": chars, **verdict}) + "\n"

    return StreamingResponse(events(), media_type="application/x-ndjson")
