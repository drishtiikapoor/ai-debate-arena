import json
import sqlite3
from datetime import datetime

DB = "debates.db"

TABLES = """
CREATE TABLE IF NOT EXISTS debates (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    topic TEXT NOT NULL,
    model TEXT NOT NULL,
    for_character TEXT NOT NULL,
    against_character TEXT NOT NULL,
    for_model TEXT,
    against_model TEXT,
    winner TEXT NOT NULL,
    for_total INTEGER NOT NULL,
    against_total INTEGER NOT NULL,
    reasons TEXT,
    scores TEXT
);
CREATE TABLE IF NOT EXISTS turns (
    debate_id INTEGER NOT NULL REFERENCES debates(id),
    position INTEGER NOT NULL,
    round TEXT NOT NULL,
    side TEXT NOT NULL,
    text TEXT NOT NULL,
    score INTEGER,
    note TEXT,
    sources TEXT,
    unsourced TEXT,
    on_side INTEGER
);
"""


def connect():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.executescript(TABLES)
    # older databases don't have these yet
    columns = [c["name"] for c in con.execute("PRAGMA table_info(turns)")]
    for name, kind in [("score", "INTEGER"), ("note", "TEXT"), ("sources", "TEXT"), ("unsourced", "TEXT"), ("on_side", "INTEGER")]:
        if name not in columns:
            con.execute(f"ALTER TABLE turns ADD COLUMN {name} {kind}")
    columns = [c["name"] for c in con.execute("PRAGMA table_info(debates)")]
    for name in ("for_model", "against_model"):
        if name not in columns:
            con.execute(f"ALTER TABLE debates ADD COLUMN {name} TEXT")
            con.execute(f"UPDATE debates SET {name} = model")
    con.commit()
    return con


def save_debate(topic, model, chars, turns, verdict, points=(), checks=(), models=None):
    models = models or {"FOR": model, "AGAINST": model}
    con = connect()
    with con:
        cur = con.execute(
            "INSERT INTO debates (created_at, topic, model, for_character, against_character, for_model, against_model, "
            "winner, for_total, against_total, reasons, scores) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (datetime.now().isoformat(timespec="seconds"), topic, model, chars["FOR"], chars["AGAINST"],
             models["FOR"], models["AGAINST"],
             verdict["winner"], verdict["totals"]["FOR"], verdict["totals"]["AGAINST"],
             verdict["reasons"], json.dumps(verdict["scores"])),
        )
        points = list(points) + [{}] * (len(turns) - len(points))
        checks = list(checks) + [{}] * (len(turns) - len(checks))
        con.executemany(
            "INSERT INTO turns (debate_id, position, round, side, text, score, note, sources, unsourced, on_side) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(cur.lastrowid, i, rnd, side, text, p.get("score"), p.get("note"), json.dumps(c.get("sources", [])),
              json.dumps(c.get("unsourced", [])), int(c.get("on_side", True)))
             for i, ((rnd, side, text), p, c) in enumerate(zip(turns, points, checks))],
        )
    con.close()
    return cur.lastrowid


def list_debates():
    con = connect()
    rows = con.execute(
        "SELECT id, created_at, topic, for_character, against_character, for_model, against_model, "
        "winner, for_total, against_total FROM debates ORDER BY id DESC"
    ).fetchall()
    con.close()
    return [dict(r) for r in rows]


def get_debate(debate_id):
    con = connect()
    debate = con.execute("SELECT * FROM debates WHERE id = ?", (debate_id,)).fetchone()
    turns = con.execute(
        "SELECT round, side, text, score, note, sources, unsourced, on_side FROM turns WHERE debate_id = ? ORDER BY position",
        (debate_id,)
    ).fetchall()
    con.close()
    if debate is None:
        return None
    result = dict(debate)
    result["scores"] = json.loads(result["scores"])
    result["turns"] = [dict(t, sources=json.loads(t["sources"] or "[]"), unsourced=json.loads(t["unsourced"] or "[]"),
                            on_side=t["on_side"] != 0) for t in turns]
    return result
