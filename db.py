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
    note TEXT
);
"""


def connect():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.executescript(TABLES)
    # older databases don't have these yet
    if "score" not in [c["name"] for c in con.execute("PRAGMA table_info(turns)")]:
        con.execute("ALTER TABLE turns ADD COLUMN score INTEGER")
        con.execute("ALTER TABLE turns ADD COLUMN note TEXT")
    return con


def save_debate(topic, model, chars, turns, verdict, points=()):
    con = connect()
    with con:
        cur = con.execute(
            "INSERT INTO debates (created_at, topic, model, for_character, against_character, "
            "winner, for_total, against_total, reasons, scores) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (datetime.now().isoformat(timespec="seconds"), topic, model, chars["FOR"], chars["AGAINST"],
             verdict["winner"], verdict["totals"]["FOR"], verdict["totals"]["AGAINST"],
             verdict["reasons"], json.dumps(verdict["scores"])),
        )
        points = list(points) + [{}] * (len(turns) - len(points))
        con.executemany(
            "INSERT INTO turns (debate_id, position, round, side, text, score, note) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(cur.lastrowid, i, rnd, side, text, p.get("score"), p.get("note"))
             for i, ((rnd, side, text), p) in enumerate(zip(turns, points))],
        )
    con.close()
    return cur.lastrowid


def list_debates():
    con = connect()
    rows = con.execute(
        "SELECT id, created_at, topic, for_character, against_character, winner, for_total, against_total "
        "FROM debates ORDER BY id DESC"
    ).fetchall()
    con.close()
    return [dict(r) for r in rows]


def get_debate(debate_id):
    con = connect()
    debate = con.execute("SELECT * FROM debates WHERE id = ?", (debate_id,)).fetchone()
    turns = con.execute(
        "SELECT round, side, text, score, note FROM turns WHERE debate_id = ? ORDER BY position", (debate_id,)
    ).fetchall()
    con.close()
    if debate is None:
        return None
    result = dict(debate)
    result["scores"] = json.loads(result["scores"])
    result["turns"] = [dict(t) for t in turns]
    return result
