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


def partial(db,site,path,source,text=None):
    if not isinstance(db,sqlite3.Connection) or not source:return ""
    try:
        if text is None:
            row=db.execute("SELECT body FROM ai_partial WHERE site=? AND path=? AND source=?",
                           (site,str(path),source)).fetchone()
            return row[0] if row else ""
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS ai_partial(
                site TEXT,path TEXT,source TEXT,body TEXT,PRIMARY KEY(site,path))""")
            if text:
                db.execute("INSERT OR REPLACE INTO ai_partial VALUES(?,?,?,?)",
                           (site,str(path),source,text[:120000]))
            else:
                db.execute("DELETE FROM ai_partial WHERE site=? AND path=?",(site,str(path)))
    except sqlite3.Error:return ""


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
