"""Transient prose for the viewer and durable per-product stage events."""
from datetime import datetime
import sqlite3


def prose(raw):
    from pydantic_core import from_json
    try:
        data=from_json(raw.strip().removeprefix("```json").strip(),allow_partial=True)
    except ValueError:return ""
    lines=[]
    def visit(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if key not in ("keywords","focus_keyword","slug","meta_description","seo_title"):
                    visit(item)
        elif isinstance(value,list):
            for item in value:visit(item)
        elif isinstance(value,str) and value.strip():lines.append(value.strip())
    if isinstance(data,dict):visit(data)
    return "\n\n".join(lines)


def record(db,site,path,stage,detail):
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS ai_stages(
                site TEXT,path TEXT,at TEXT,stage TEXT,detail TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS ai_product ON ai_stages(site,path)")
            db.execute("INSERT INTO ai_stages VALUES (?,?,?,?,?)",
                       (site,str(path),datetime.now().isoformat(timespec="seconds"),stage,detail[:1500]))
    except sqlite3.Error:return False
    return True


def history(db,site,path):
    if not isinstance(db,sqlite3.Connection):return []
    try:
        return db.execute("""SELECT at,stage,detail FROM ai_stages
            WHERE site=? AND path=? ORDER BY rowid DESC LIMIT 300""",(site,str(path))).fetchall()
    except sqlite3.Error:return []
