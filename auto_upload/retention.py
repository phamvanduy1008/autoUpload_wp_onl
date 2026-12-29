"""Expire reproducible files only. Never delete an article, revision or unsaved draft."""
import hashlib
import os
import re
import stat
import time
from pathlib import Path

from auto_upload.automation import digest, read, sidecar


def _regular(path, root):
    info = path.lstat()
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and path.resolve(strict=True).is_relative_to(root))


def _articles(output):
    for folder, dirs, files in os.walk(output, followlinks=False):
        base = Path(folder)
        for name in dirs.copy():
            try:
                if getattr((base/name).lstat(),"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    dirs.remove(name)
            except OSError:
                dirs.remove(name)
        for name in files:
            if name.endswith("_ai.json"):
                yield base/(name[:-8]+".json")


def expired(home, output, days, now=None):
    if not 1 <= days <= 365:
        return
    cutoff = (time.time() if now is None else now) - days*86400
    home, output = Path(home).absolute(), Path(output).absolute()
    cache = home/"cache"
    known = set()
    if output.resolve()!=output or home.resolve()!=home or not output.is_dir():
        return
    assets = home/"cloud"/"cache"
    if assets.resolve()==assets:
        for path in assets.glob("*.asset"):
            try:
                if (_regular(path,assets) and re.fullmatch("[a-f0-9]{64}",path.stem)
                        and path.stat().st_mtime < cutoff and path.stat().st_size<=6*1024*1024
                        and hashlib.sha256(path.read_bytes()).hexdigest()==path.stem):
                    yield path, path.stat()
            except OSError:
                continue
    for source in _articles(output):
        article = sidecar(source)
        try:
            if not _regular(source,output) or not _regular(article,output):
                continue
            data = read(article)
            if data["source"] != digest(read(source)) or not data["content"]["content_html"].strip():
                continue
            known.add(digest([data["source"],data["content"]]))
            if data.get("key"):
                known.add(digest([data["key"],data["content"]]))
            path = source.with_name(source.stem+"_preview.html")
            if not path.exists() or not _regular(path,output):
                continue
            info = path.stat()
            if info.st_mtime >= cutoff:
                continue
            with path.open("rb") as f:
                head = f.read(512)
            if (head.startswith(b'<!doctype html><html lang="vi">')
                    and any(f"<title>{app} · Xem trước SEO</title>".encode() in head
                            for app in ("Catalogue Studio","89 Khâm Thiên"))):
                yield path, info
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RuntimeError):
            continue
    if not known or cache.resolve()!=cache:
        return
    for path in cache.glob("*.json"):
        try:
            if not re.fullmatch("[a-f0-9]{64}",path.stem) or not _regular(path,cache):
                continue
            info = path.stat()
            if info.st_mtime >= cutoff:
                continue
            data = read(path)
            if data["key"] == path.stem and any(
                    digest([identity,data["content"]]) in known
                    for identity in (data.get("source"),data["key"])):
                yield path, info
        except (OSError,ValueError,KeyError,TypeError,RuntimeError):
            continue


def sweep(home, output, days, *, remove=False, now=None):
    count = size = errors = 0
    for path, info in expired(home,output,days,now):
        try:
            current = path.lstat()
            if ((current.st_ino,current.st_mtime_ns,current.st_size) !=
                    (info.st_ino,info.st_mtime_ns,info.st_size)):
                continue
            if remove:
                path.unlink()
            count += 1
            size += info.st_size
        except OSError:
            errors += 1
    return count,size,errors
