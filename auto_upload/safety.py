"""Local checkpoints. No credentials, no source changes."""
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from zipfile import ZipFile,ZIP_DEFLATED
from datetime import datetime
from PIL import Image
from auto_upload.automation import read,records,sidecar
from auto_upload.catalogue_jobs import article_for
from auto_upload.content.product_assets import photo_path


def daily_target(home,index,site,when):
    from auto_upload.automation import digest
    folder=home/"backups"/"daily"/digest([str(index),site])[:24]
    folder.mkdir(parents=True,exist_ok=True)
    return folder/f"project-{when:%Y%m%d}.zip"


def prune_daily(target,keep=7):
    import re
    if not target.is_file() or keep<1:return
    with ZipFile(target) as z:
        if z.testzip():return
    folder=target.parent
    if folder.parent.name!="daily" or not re.fullmatch("[a-f0-9]{24}",folder.name):return
    owned=sorted(p for p in folder.iterdir() if re.fullmatch(r"project-[0-9]{8}\.zip",p.name)
                 and p.is_file() and not p.is_symlink())
    for old in owned[:-keep]:
        if old!=target:old.unlink()


def space(path,required=0):
    path=Path(path).absolute()
    while not path.exists():
        if path==path.parent:raise OSError("Không truy cập được ổ đĩa")
        path=path.parent
    available=shutil.disk_usage(path).free
    if available<required+128*1024**2:
        raise OSError(f"Thiếu chỗ trống tại {path}. Cần khoảng {required//1024**2+129} MB gồm dự phòng.")


def checkpoint(home,rows=(),photos=False):
    dbs=[home/name for name in ("desktop.sqlite","wordpress.sqlite") if (home/name).is_file()]
    registry=home/"projects"/"projects.json"
    sources=[(registry,"projects.json")] if registry.is_file() else []
    for row in rows:
        record=row["path"]
        source=record.with_name(record.stem+"_photo.png") if photos else sidecar(record)
        if source.is_file():
            sources.append((source,"records/"+record.parent.name+"/"+source.name))
    if not dbs and not sources:return
    dest=home/"backups"
    space(home,2*sum(p.stat().st_size for p in dbs)+sum(p.stat().st_size for p,_ in sources))
    dest.mkdir(exist_ok=True)
    target=dest/f"before-{datetime.now():%Y%m%d-%H%M%S-%f}.zip"
    with TemporaryDirectory(dir=dest) as tmp:
        archive=Path(tmp)/"backup.zip"
        with ZipFile(archive,"w",ZIP_DEFLATED,compresslevel=1) as z:
            for db in dbs:
                file=Path(tmp)/db.name
                with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True)) as src, closing(sqlite3.connect(file)) as out:
                    src.backup(out)
                    if out.execute("PRAGMA quick_check").fetchone()!=("ok",):
                        raise ValueError(f"Kiểm tra thất bại · {db.name}")
                z.write(file,file.name)
            for source,name in sources:z.write(source,name)
        with ZipFile(archive) as z:
            if z.testzip():raise ValueError("Gói sao lưu bị lỗi")
        archive.rename(target)
    return target


def verify(index):
    problems=[]
    count=0
    for path,product in records(index,None):
        count+=1
        try:
            with Image.open(photo_path(path,product)) as picture:picture.verify()
        except (OSError,ValueError,SyntaxError,Image.DecompressionBombError):
            problems.append(f"{path.parent.name}/{path.name} · Kiểm tra ảnh")
        if sidecar(path).exists():
            try:article_for(path,product)
            except (ValueError,OSError,TypeError,KeyError):
                problems.append(f"{path.parent.name}/{path.name} · Bài lỗi hoặc khác nguồn")
    expected=len(read(index))
    if expected!=count:problems.append(f"{expected-count} dòng chưa xuất JSON")
    return count,problems
