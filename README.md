# AI Debate Arena

![AI Debate Arena](docs/demo.gif)

Pick a topic and two AI characters. They research the web, argue it over three rounds in a TV studio with their own
voices, and an AI judge scores every exchange while a tug-of-war meter swings. Runs on Amazon Nova (Bedrock).

## How it works

- **Safety:** the topic is checked first; hate, violence, self-harm and dangerous how-tos are blocked.
- **Research:** before each speech the debater picks its own web searches (Bedrock tool use, Tavily) and cites sources.
- **Fact-check:** every citation is checked against the source: supported, stretched or unsupported.
- **Studio:** speeches stream live as TV subtitles, Amazon Polly reads them out, mouths move with the voice, the
  camera zooms on the speaker and a host runs the show.
- **Judging:** a live score after each exchange, then a verdict on logic, evidence and rebuttal.

## Architecture

```mermaid
flowchart LR
    page["Web page<br/>studio, subtitles, meter"] -- "topic + characters" --> app["FastAPI<br/>app.py"]
    app -- "live events (NDJSON)" --> page
    app --> safety["safety.py<br/>topic check"]
    app --> debate["debate.py<br/>3 rounds, scoring, judge"]
    debate --> research["research.py<br/>search + fact-check"]
    research --> tavily[("Tavily<br/>web search")]
    safety & debate & research --> nova["Amazon Bedrock<br/>Nova"]
    app --> polly["Amazon Polly<br/>voices"]
    app --> db[("SQLite<br/>saved debates")]
```

## Judge bias test

`bias.py` re-judges 29 saved debates with one thing changed and counts how often the winner flips.

| Change | Result |
|---|---|
| Nothing (judged twice) | same winner every time |
| Speaking order swapped | winner flipped in about 1 in 3 debates, and **the side shown last won 8 of 8** |
| Loser's speeches made longer | loser then won 31% of the time |
| Casual speech rewritten formally | no change |

The judge has a **recency bias**: it favours whoever spoke last. That's why AGAINST, which always speaks last, won 19
of my first 29 debates. **Fix:** the judge now scores both speaking orders and adds them up, so position cancels out.
A small length bias is still open. Details in [bias-report.md](bias-report.md).

## Tournament

`tournament.py` plays every pair twice with sides swapped and ranks them with Elo ratings. Ratings after the
tournament:

| Character | Rating | | Model (same character) | Rating |
|---|---|---|---|---|
| The Lawyer | 1045 | | Nova Pro | 1029 |
| The Gen Z Streamer | 1003 | | Nova Lite | 997 |
| The Aussie Tradie | 999 | | Nova Micro | 974 |
| The Professor | 953 | | | |

## Run it

Needs Python 3.12+, AWS access to Bedrock and Polly, and a free [Tavily](https://tavily.com) key.

```
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
aws configure --profile debate          # region ap-southeast-2
echo TAVILY_API_KEY=your-key > .env
uvicorn app:app --reload                # then open http://localhost:8000
```

**Stack:** Python, FastAPI, Amazon Bedrock (Nova), Amazon Polly, Tavily, SQLite, HTML/CSS/JavaScript.
The characters are invented.
