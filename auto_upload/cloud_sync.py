"""Two-way sync of saved articles for matching catalogue rows. Never calls WordPress."""
import json
import sqlite3
import tempfile
from pathlib import Path
import re
from datetime import datetime
from urllib.parse import urlsplit

from auto_upload.automation import (digest, pending_file, read, save, sidecar, validate,
                                    write_record)


def check_config(url, key, secret, name):
    if not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co", url):
        raise ValueError("Nhập Project URL dạng https://xxxxx.supabase.co")
    if not re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]+", key):
        raise ValueError("Chỉ sử dụng Publishable key (sb_publishable_…).")
    if not re.fullmatch("[a-f0-9]{64}", secret):
        raise ValueError("Cần mã đồng bộ 64 ký tự từ SQL Editor.")
    if not name.strip():
        raise ValueError("Nhập mã dự án giống nhau trên hai máy.")


class RPC:
    def __init__(self, client, url, key, secret, project):
        self.client, self.url, self.key = client, url, key
        self.secret, self.project = secret, project

    def __call__(self, op, data=None):
        response = self.client.post(self.url + "/rest/v1/rpc/catalogue_sync",
            headers={"apikey": self.key}, json={"p_key": self.secret,
            "p_project": self.project, "p_op": op, "p_data": data or []})
        if response.status_code in (401, 403):
            raise ValueError("Kiểm tra Publishable key và mã đồng bộ.")
        if response.status_code == 404:
            raise ValueError("Chưa thấy catalogue_sync. Kiểm tra URL và chạy setup.sql.")
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Phản hồi Supabase không hợp lệ.")
        if (op=="put" and any(result.values())) or (op in ("claim","release","upload") and result.get("ok")):
            from auto_upload.cloud_events import publish
            publish(self.url,self.project)
        return result


def batches(values):
    values = list(values)
    for i in range(0, len(values), 20):
        yield values[i:i+20]


def snapshot(rows, approved, web):
    articles, skipped = {}, []
    for sku, (path, name) in rows.items():
        try:
            if pending_file(path).exists():
                raise ValueError("Có bản chờ xử lý")
            if not sidecar(path).exists():
                articles[sku] = None
                continue
            article = read(sidecar(path))
            product = read(path)
            if (article["source"] != digest(product) or str(product.get("Mã sản phẩm")) != sku
                    or product.get("Tên sản phẩm") != name):
                raise ValueError("Nguồn đã thay đổi")
            content = article["content"]
            payload = dict(name=name, content=validate(json.dumps(content)),
                           approved=approved.get(str(path)) == digest(content),
                           standard=bool(article.get("editorial_standard") or article.get("editorial_blocks")),
                           model=str(article.get("model") or "")[:128], web=web.get(sku))
            if len(json.dumps(payload, ensure_ascii=False).encode()) > 450000:
                raise ValueError("Bài quá lớn")
            articles[sku] = payload
        except (ValueError, KeyError, TypeError, OSError):
            skipped.append(sku)
    return articles, skipped


def web_states(store):
    urls = {sku: url for sku, _, _, _, url in store.product_links()}
    result = {}
    for sku, (pid, status, due) in store.remote().items():
        if pid and status in ("draft", "future", "publish"):
            url = urls.get(sku) or ""
            url = url.split("#")[0]
            if "?" in url and not re.fullmatch(r"post_type=product&p=\d+", url.split("?", 1)[1]):
                url = ""
            result[sku] = [pid, status, due, url]
    return result


def exchange(rpc, articles, baseline, choices, version=None, skipped=()):
    """No local writes. A broken response can be retried, including after a committed PUT."""
    manifest = rpc("list")
    agreed, pulls, conflicts, puts = {}, {}, {}, []
    wanted = []
    for sku, local in articles.items():
        saved = baseline.get(sku, [0, ""])
        base, previous = saved[:2]
        if local and len(saved)>2 and local.get("name") != saved[2]:
            conflicts[sku] = "SKU đã đổi tên. Kiểm tra dữ liệu nguồn."
            continue
        rev = manifest.get(sku, 0)
        if rev != base or (rev and local is None):
            if rev:
                wanted.append(sku)
            else:
                conflicts[sku] = "Cloud đã mất bản ghi"
        elif local and digest(local) != previous:
            puts.append(dict(sku=sku, base=base, payload=local))
    for batch in batches(wanted):
        remote = rpc("get", batch)
        for sku in batch:
            rev, other = remote[sku]
            local = articles[sku]
            if local and other.get("name") != local["name"]:
                conflicts[sku] = "Cùng SKU nhưng khác tên. Kiểm tra mã dự án."
                continue
            if other == local:
                agreed[sku] = [rev, digest(local), local["name"]]
                continue
            previous = baseline.get(sku, [0, ""])[1]
            decision = choices.get(sku, ())
            if decision and decision[:2] == (rev, digest(local)):
                if decision[2] == "local" and local:
                    puts.append(dict(sku=sku, base=rev, payload=local))
                    continue
            elif local and digest(local) != previous:
                conflicts[sku] = (rev, local, other)
                continue
            pulls[sku] = (rev, other)
    sent = 0
    for batch in batches(puts):
        if version:
            for item in batch:
                item["version"]=version
        revisions = rpc("put", batch)
        for row in batch:
            sku = row["sku"]
            if revisions[sku]:
                agreed[sku] = [revisions[sku], digest(row["payload"]), row["payload"]["name"]]
                sent += 1
            else:
                conflicts[sku] = "Vừa có thay đổi, đồng bộ lại"
    return agreed, pulls, conflicts, sent, len(set(manifest) - articles.keys() - set(skipped))


def receive(store, path, sku, name, payload):
    product = read(path)
    if (str(product.get("Mã sản phẩm")) != sku or payload["name"] != name
            or product.get("Tên sản phẩm") != name):
        raise ValueError("Khác tên hoặc SKU")
    content = validate(json.dumps(payload["content"]))
    if content != payload["content"]:
        raise ValueError("Nội dung cần kiểm tra")
    web = payload.get("web")
    current = store.remote().get(sku)
    if web:
        pid, status, due, url = web
        if (type(pid) is not int or pid <= 0 or status not in ("draft","future","publish")
                or (current and current[0] != pid) or (url and
                (urlsplit(url).scheme != "https" or urlsplit(url).netloc != urlsplit(store.site).netloc))):
            raise ValueError("Kiểm tra liên kết WordPress")
        if status == "future" and datetime.fromisoformat(due).tzinfo is None:
            raise ValueError("Giờ đăng chưa có múi giờ")
    article = read(sidecar(path)) if sidecar(path).exists() else {}
    from auto_upload.product_review import journal
    if type(payload.get("approved")) is not bool or type(payload.get("standard")) is not bool:
        raise ValueError("Trạng thái không hợp lệ")
    changed = article.get("content") != content or bool(article.get("editorial_standard")) != payload["standard"]
    if changed:
        article = dict(content=content, model=str(payload["model"])[:128], editorial_standard=payload["standard"])
    if payload["approved"]:
        store.check_approval(path, article)
    targets = (sidecar(path), journal(path))
    previous = {f:f.read_bytes() if f.exists() else None for f in targets} if changed else {}
    try:
        with store.db:
            if changed:
                save(path, product, article)
                if article["content"] != payload["content"]:
                    raise ValueError("Nội dung không đạt quy chuẩn trên máy này")
            if payload["approved"]:
                store.check_approval(path, article)
                store.db.execute("INSERT OR REPLACE INTO approvals VALUES(?,?,?)",
                                 (store.site,str(path),digest(content)))
            else:
                store.db.execute("DELETE FROM approvals WHERE site=? AND path=?", (store.site,str(path)))
            if web:
                store.remember_in_transaction(dict(id=pid, sku=sku, status=status, date_gmt=due,
                                              name=content["title"], permalink=url))
    except Exception:
        for f, data in previous.items():
            if data is None:
                f.unlink(missing_ok=True)
            elif not f.exists() or f.read_bytes()!=data:
                with tempfile.NamedTemporaryFile(dir=f.parent,delete=False) as tmp:
                    tmp.write(data)
                Path(tmp.name).replace(f)
        raise


def finish(store, rows, articles, result, state_path, baseline):
    agreed, pulls, conflicts, sent, missing = result
    if pulls:
        from auto_upload.safety import checkpoint
        from auto_upload import HOME
        checkpoint(HOME,[dict(path=rows[k][0]) for k in pulls])
    if not agreed and not pulls:
        return 0, {}
    baseline.update(agreed)
    failed = {}
    web = web_states(store)
    approved = store.approved()
    received = 0
    for sku, (rev, payload) in pulls.items():
        path, name = rows[sku]
        try:
            fresh, skipped = snapshot({sku: rows[sku]}, approved, web)
            if skipped or fresh[sku] != articles[sku]:
                raise ValueError("Bài vừa thay đổi")
            receive(store, path, sku, name, payload)
            # Keep an existing WP mapping when the other machine has no web data.
            actual = snapshot({sku:rows[sku]},store.approved(),web_states(store))[0][sku]
            baseline[sku] = [rev, digest(actual), name]
            received += 1
        except (ValueError, KeyError, TypeError, OSError, IndexError, sqlite3.Error) as exc:
            failed[sku] = str(exc)[:120]
    write_record(state_path, baseline)
    return received, failed


def guarded_write(config, store, row, call, notify, quota_pool=None):
    """Claim before spending tokens. A failed upload leaves the local article intact."""
    from uuid import uuid4
    import httpx
    credentials, state, *version = config
    sku, path = row["sku"], row["path"]
    saved = read(state) if state.exists() else {}
    entry = saved.get(sku,[0,""])
    name = read(path)["Tên sản phẩm"]
    if len(entry)>2 and entry[2]!=name:
        raise ValueError("Tên sản phẩm đã thay đổi")
    claim = dict(sku=sku, owner=uuid4().hex, base=entry[0], repairing=bool(row.get("repair_hash")))
    with httpx.Client(timeout=8, follow_redirects=False) as client:
        rpc = RPC(client,*credentials)
        if version and version[0] and rpc("projects").get(rpc.project,{}).get("version") != version[0]:
            raise ValueError("Nguồn sản phẩm đã thay đổi trên cloud.")
        try:
            result = rpc("claim",claim)
        except httpx.RequestError as error:
            raise ValueError("Chưa giữ được SKU trên Cloud. Chưa gọi AI, thử lại khi có mạng.") from error
        if not result.get("ok"):
            raise ValueError("Có phiên bản mới, cần đồng bộ" if result.get("stale")
                             else "Máy khác đang viết SKU này")
        # Never hold a short cloud lease during a potentially day-long quota wait.
        waiting=quota_pool.on_quota if quota_pool else None
        def resume_after(delay):
            from auto_upload.content.batch_rate import SkipArticle
            try:
                rpc("release",claim)
                waiting(delay)
                if version and version[0] and rpc("projects").get(rpc.project,{}).get("version") != version[0]:
                    raise ValueError()
                if not rpc("claim",claim).get("ok"):
                    raise ValueError()
            except Exception:
                notify("Không giữ lại được SKU sau khi chờ. Hãy đồng bộ trước khi thử lại.")
                raise SkipArticle() from None
        if waiting:quota_pool.on_quota=resume_after
        try:
            message = call()
            try:
                articles, _ = snapshot({sku:(path,name)},store.approved(),web_states(store))
                article = articles.get(sku)
                if article and digest(article)!=entry[1]:
                    rev = rpc("put",[dict(sku=sku,base=entry[0],payload=article,owner=claim["owner"],version=version[0] if version else None)])[sku]
                    if not rev:
                        raise ValueError("Khác phiên bản")
                    saved[sku] = [rev,digest(article),name]
                    write_record(state,saved)
                    notify(f"Đã gửi ngay lên Cloud · {sku} · v{rev}")
            except Exception as exc:
                notify("Đã giữ bài trên máy · chờ đồng bộ · " + type(exc).__name__)
            return message
        finally:
            if waiting:quota_pool.on_quota=waiting
            try:
                rpc("release",claim)
            except Exception:
                notify("Chỗ viết tự giải phóng sau tối đa 4 phút")
