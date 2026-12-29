import json
import os
import re
from datetime import datetime, timedelta

from dotenv import load_dotenv
from tavily import TavilyClient

from llm import MODEL, ask, client

load_dotenv()

VERDICTS = ["supported", "stretched", "unsupported"]

SEARCH_TOOL = {"tools": [{"toolSpec": {
    "name": "web_search",
    "description": "Search the web for facts, numbers or recent news. Returns a few results with links.",
    "inputSchema": {"json": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
}}]}

RESEARCH_PROMPT = """You're preparing your next turn in a debate. Use the web_search tool to find one or two real facts
that back up YOUR side, or that answer your opponent's last point in your favour. Search at most twice, with short queries.
When you're done, reply with just the word done."""

CHECK_PROMPT = """You're the fact-checker for a live debate. You get one speech, the side it has to argue,
and the sources the speaker was given.
Be strict, like a newspaper fact-checker.
1. For every citation number in the speech, check whether that source's text really supports the claim it's attached to:
   "supported" only if the source clearly says the same thing, "stretched" if it says something related but not that,
   "unsupported" if it doesn't say it at all. When unsure, choose "stretched".
2. List specific facts the speech states as true without any citation: numbers, named places or people, studies, events.
   Opinions, reasoning, questions, jokes and everyday examples are not facts, leave them out.
3. Check the side: read the speech's main point. If it would make the audience believe the opposite of what this speaker
   must argue, for example praising something that helps the other side, set on_side to false.
Reply with only this JSON: {"citations": [{"n": 1, "verdict": "supported"}], "unsourced": ["..."], "on_side": true}"""


def web_search(query):
    search = TavilyClient(os.getenv("TAVILY_API_KEY")).search
    since = (datetime.now() - timedelta(days=730)).strftime("%Y-%m-%d")
    results = search(query, max_results=3, start_date=since)["results"]
    if len(results) < 2:
        # some topics have nothing recent, fall back to any date
        results = search(query, max_results=3)["results"]
    return [{"title": r["title"], "url": r["url"], "content": r["content"][:500]} for r in results]


# tool use: the model picks the searches, we run them
def research(topic, side, prompt, model=MODEL):
    if not os.getenv("TAVILY_API_KEY"):
        return []
    goal = "TRUE" if side == "FOR" else "FALSE"
    messages = [{"role": "user", "content": [{"text": f'Motion: "{topic}". You argue {side}: that it is {goal}.\n\n{prompt}'}]}]
    sources = []
    for _ in range(3):
        resp = client.converse(
            modelId=model,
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


def fact_check(topic, side, text, sources):
    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if 0 < int(n) <= len(sources)})
    result = {"sources": [{"n": n, "title": sources[n - 1]["title"], "url": sources[n - 1]["url"]} for n in cited],
              "unsourced": [], "on_side": True}
    goal = "TRUE" if side == "FOR" else "FALSE"
    prompt = (f'Motion: "{topic}". This speaker argues {side}: that the motion is {goal}.\n\nSpeech:\n{text}\n\nSources:\n'
              + ("\n".join(f"[{i}] {s['title']}: {s['content']}" for i, s in enumerate(sources, 1)) or "none"))
    for _ in range(2):
        reply = ask(CHECK_PROMPT, prompt, max_tokens=400, temperature=0)
        try:
            found = json.loads(reply[reply.find("{"):reply.rfind("}") + 1])
            # a source cited twice keeps its worst verdict
            worst = {}
            for c in found["citations"]:
                n, verdict = int(c["n"]), c["verdict"]
                if verdict in VERDICTS and VERDICTS.index(verdict) >= VERDICTS.index(worst.get(n, "supported")):
                    worst[n] = verdict
            for s in result["sources"]:
                s["check"] = worst.get(s["n"], "supported")
            result["unsourced"] = [str(u) for u in found.get("unsourced", [])][:4]
            result["on_side"] = bool(found.get("on_side", True))
            return result
        except (ValueError, KeyError, TypeError):
            pass
    return result
