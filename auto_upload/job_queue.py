"""Durable desktop writing queue and catalogue metadata cache."""
import json
from pathlib import Path

from auto_upload.content.seo_checks import MIN_WORDS, MAX_WORDS

AUTO_WRITE = "Viết tự động"


def outside_range(row):
    return row.get("valid") and not MIN_WORDS<=row.get("words",MIN_WORDS)<=MAX_WORDS


def auto_write_rows(items, group=""):
    """Keep catalogue order and protect approved articles."""
    return [dict(row, retry_article=bool(row["valid"]))
            for row in items
            if (not group or row["group"] == group) and not row.get("remote_writing")
            and not row.get("needs_identity") and row["sku"] and not row["duplicate"] and not row["ok"]
            and not row.get("remote") and not row.get("protected") and not row.get("has_candidate") and not row.get("incomplete") and not row.get("pending_draft")
            and (not row["valid"] or row["error"] or outside_range(row) or row.get("needs_repair"))]


class WritingQueue:
    def __init__(self, db):
        self.db = db
        self.db.execute("""CREATE TABLE IF NOT EXISTS writing_queue (
            id INTEGER PRIMARY KEY, site TEXT NOT NULL, job TEXT NOT NULL,
            sku TEXT NOT NULL, snapshot TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
            message TEXT NOT NULL DEFAULT '')""")
        self.db.execute("CREATE INDEX IF NOT EXISTS writing_queue_site ON writing_queue(site,state,id)")

    def enqueue(self, site, job, rows):
        queued = []
        with self.db:
            for row in rows:
                snapshot = {key: row[key] for key in ("sku", "source", "valid")}
                for key in ("repairs","use_fallback","edit_issue","edit_hash","pending_edit"):
                    if key in row:snapshot[key]=row[key]
                if row.get("distinct"):
                    snapshot["distinct"] = True
                if row.get("review_feedback"):
                    snapshot["review_feedback"] = row["review_feedback"]
                if row.get("retry_article"):
                    snapshot["retry_article"] = True
                snapshot["path"] = str(row["path"].resolve())
                from auto_upload.automation import sidecar
                article = sidecar(Path(snapshot["path"]))
                snapshot["before"] = article.stat().st_mtime_ns if article.is_file() else None
                previous = self.db.execute("""SELECT id FROM writing_queue
                    WHERE site=? AND job=? AND snapshot=?
                    AND (state IN ('pending','running') OR (job=? AND state='failed'))
                    ORDER BY id DESC LIMIT 1""",
                    (site, job, json.dumps(snapshot), AUTO_WRITE)).fetchone()
                if previous:
                    queued.append(dict(row, queue_id=previous[0], before=snapshot["before"]))
                    continue
                cursor = self.db.execute(
                    "INSERT INTO writing_queue(site,job,sku,snapshot) VALUES (?,?,?,?)",
                    (site, job, row["sku"], json.dumps(snapshot)))
                queued.append(dict(row, queue_id=cursor.lastrowid, before=snapshot["before"]))
        return queued

    def recoverable(self, site):
        records = self.db.execute("""SELECT id,job,snapshot,state FROM writing_queue
            WHERE site=? AND state IN ('pending','running','failed','repair_pending','repair_running') ORDER BY id""", (site,))
        for identifier, job, snapshot, state in records:
            row = json.loads(snapshot)
            row.update(queue_id=identifier, path=Path(row["path"]))
            yield job, row, state

    def selected_repairs(self, site, picked):
        """Resume only the newest matching task per visible, selected product."""
        wanted={r["path"].resolve():r for r in picked}
        found={}
        for job,task,state in self.recoverable(site):
            item=wanted.get(task["path"])
            if (item and state in ("repair_pending","repair_running") and task.get("repair_hash")
                    and task["sku"]==item["sku"] and task["source"]==item["source"]
                    and not item.get("duplicate") and not item.get("needs_identity")
                    and (not item.get("ok") or task.get("separate"))):
                found[task["path"]]=task
        return [found[p] for p in wanted if p in found]

    def defer(self,row,article,spent):
        from auto_upload.automation import digest
        identifier=row["queue_id"]
        with self.db:
            snapshot=json.loads(self.db.execute("SELECT snapshot FROM writing_queue WHERE id=?",
                                               (identifier,)).fetchone()[0])
            snapshot.update(spent=spent,repair_hash=digest(article),separate=bool(article.get("previous")))
            snapshot.update(used_tokens=row.get("used_tokens",0),used_cost=row.get("used_cost",0))
            self.db.execute("UPDATE writing_queue SET snapshot=?,state='repair_pending' WHERE id=?",
                            (json.dumps(snapshot),identifier))
        return {**row,**snapshot,"path":row["path"]}

    def reconcile(self, site, items):
        """Retain history but retire jobs superseded by a verified local article."""
        from auto_upload.automation import pending_preview, read, sidecar
        current = {r["path"].resolve(): r for r in items if r["valid"]}
        retired = []
        for job, row, state in self.recoverable(site):
            item = current.get(row["path"])
            if not item or item["source"] != row["source"] or item["sku"] != row["sku"]:
                continue
            try:
                changed = sidecar(row["path"]).stat().st_mtime_ns != row.get("before")
            except OSError:
                continue
            if row.get("repair_hash"):
                from auto_upload.automation import digest,read
                from auto_upload.automation import pending_preview
                active=pending_preview(row["path"],read(row["path"])) if row.get("separate") else read(sidecar(row["path"]))
                if (item["ok"] and not row.get("separate")) or digest(active)!=row["repair_hash"]:
                    retired.append((row["queue_id"],state))
                continue
            if state=="running":
                pending=pending_preview(row["path"],read(row["path"]))
                if pending and pending.get("writing_task")==row["queue_id"]:
                    if pending.get("repair_body"):
                        self.defer(row,pending,pending.get("write_seconds",0))
                    else:
                        self.transition(row["queue_id"],"needs_review","Đã khôi phục bản xem trước")
                    continue
            if state=="running" and changed and not item["ok"]:
                from auto_upload.automation import read
                article=read(sidecar(row["path"]))
                if article.get("repair_body") and article.get("writing_task")==row["queue_id"]:
                    self.defer(row,article,article["write_seconds"])
                    continue
            if changed or job == "Viết AI" or (job == AUTO_WRITE and item["ok"]):
                retired.append((row["queue_id"], state))
        if retired:
            with self.db:
                self.db.executemany("""UPDATE writing_queue SET state='superseded'
                    WHERE id=? AND state=?""", retired)

    def transition(self, identifier, state, message=""):
        with self.db:
            self.db.execute("UPDATE writing_queue SET state=?, message=? WHERE id=?",
                            (state, message, identifier))
