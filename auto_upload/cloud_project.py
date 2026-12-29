"""Portable catalogue data. Article revisions remain in catalogue_sync."""
import hashlib
import json
import re
from pathlib import Path

from auto_upload.automation import digest, read, write_record
from auto_upload.content.product_assets import photo_path

MAX_IMAGE = 6 * 1024 * 1024
MAX_CATALOGUE = 12 * 1024 * 1024
HASH = re.compile("[0-9a-f]{64}")
FIELDS = {"Tiêu đề bảng", "Nhóm hàng", "STT", "Mã sản phẩm", "Danh mục hàng",
          "Tên sản phẩm", "Mô tả sản phẩm", "Quy cách đóng gói", "Giá bán lẻ đề xuất",
          "Nguồn gốc SP", "Thông tin từ mô tả", "Cần kiểm tra"}


def check(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 10000:
        raise ValueError("Cần từ 1 đến 10.000 sản phẩm đã nhập.")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not HASH.fullmatch(str(row.get("id"))) or row["id"] in seen:
            raise ValueError("Mã dòng không hợp lệ hoặc bị trùng.")
        seen.add(row["id"])
        product = row["product"]
        if set(product) - FIELDS or not str(product.get("Tên sản phẩm") or "").strip():
            raise ValueError("Kiểm tra tên và dữ liệu sản phẩm.")
        if row.get("image") is not None and not HASH.fullmatch(str(row["image"])):
            raise ValueError("Mã ảnh không hợp lệ.")
    if len(json.dumps(rows, ensure_ascii=False).encode()) > MAX_CATALOGUE:
        raise ValueError("Danh sách quá lớn. Chia dự án trước khi gửi.")
    return digest(rows)


def collect(index):
    root = index.resolve().parent
    rows, images = [], {}
    for pos, entry in enumerate(read(index)):
        record = root / entry["json_path"]
        if not record.resolve().is_relative_to(root) or record.suffix.lower() != ".json":
            raise ValueError("Tệp dữ liệu nằm ngoài dự án.")
        data = read(record)
        image = photo_path(record, data)
        key = None
        if image.is_file():
            if image.resolve()==(root/entry.get("path","")).resolve():
                raise ValueError(f"Ảnh dòng {pos+1} đang trỏ vào ảnh toàn dòng.")
            if not image.resolve().is_relative_to(root) or image.stat().st_size > MAX_IMAGE:
                raise ValueError(f"Ảnh dòng {pos+1} ngoài dự án hoặc vượt 6 MB.")
            key = hashlib.sha256(image.read_bytes()).hexdigest()
            images[key] = image
        elif entry.get("cloud_image") and HASH.fullmatch(entry["cloud_image"]) and not image.exists():
            key = entry["cloud_image"]
        elif data.get("Ảnh"):
            raise ValueError(f"Thiếu ảnh dòng {pos+1}. Chưa gửi dự án.")
        rows.append(dict(id=entry.get("cloud_id") or digest([entry.get("id",pos),entry["json_path"]]),
                         product={k:v for k,v in data.items() if k in FIELDS}, image=key,
                         title=entry.get("title",""), page=entry.get("page",1), stt=entry.get("stt")))
    check(rows)
    return rows, images

def verify_image(key, body):
    from io import BytesIO
    from PIL import Image
    if len(body) > MAX_IMAGE or hashlib.sha256(body).hexdigest() != key:
        raise ValueError("Ảnh sai mã kiểm tra hoặc quá lớn.")
    with Image.open(BytesIO(body)) as image:
        if image.format not in ("PNG","JPEG","WEBP") or image.width * image.height > 50000000:
            raise ValueError("Ảnh không hỗ trợ.")
        image.verify()
    return body


def asset(rpc, key, body=None):
    import time
    import httpx
    if not HASH.fullmatch(key):
        raise ValueError("Mã ảnh sai.")
    url = rpc.url + "/functions/v1/catalogue-assets/" + key
    headers = {"apikey":rpc.key, "x-catalogue-code":rpc.secret}
    if body is not None:
        verify_image(key, body)
    for attempt in range(3):
        try:
            with rpc.client.stream("GET" if body is None else "PUT", url, headers=headers, content=body) as res:
                if res.status_code == 409 and body is not None:
                    return
                res.raise_for_status()
                if body is None:
                    buf = bytearray()
                    for chunk in res.iter_bytes(65536):
                        buf.extend(chunk)
                        if len(buf) > MAX_IMAGE:
                            raise ValueError("Ảnh vượt giới hạn.")
                    return verify_image(key, bytes(buf))
                return
        except httpx.HTTPStatusError as exc:
            if attempt == 2 or exc.response.status_code not in (429,500,502,503,504):
                raise
        except httpx.TransportError:
            if attempt == 2:
                raise
        time.sleep(2**attempt)


def send_images(rpc, images, notify):
    from concurrent.futures import ThreadPoolExecutor
    keys = sorted(images)
    missing = []
    for i in range(0,len(keys),200):
        batch = keys[i:i+200]
        present = rpc("assets",batch)
        missing.extend(k for k in batch if k not in present)
    def upload(key):
        asset(rpc,key,images[key].read_bytes())
    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0,len(missing),8):
            for i,_ in enumerate(pool.map(upload,missing[start:start+8]),start+1):
                notify(f"Đang gửi ảnh {i}/{len(missing)}")
    return len(missing)

def upload(rpc, index, name, site, base, notify):
    rows, images = collect(index)
    version = check(rows)
    current = rpc("projects").get(rpc.project, {})
    if current.get("version","") not in (base,version):
        raise ValueError("Dữ liệu nguồn trên cloud đã đổi. Mở bản mới vào thư mục khác trước.")
    count = send_images(rpc, images, notify)
    notify("Đang lưu danh mục…")
    if not rpc("upload", dict(name=name,site=site,rows=rows,base=base,version=version)).get("ok"):
        raise ValueError("Dự án vừa thay đổi trên máy khác. Chưa ghi đè.")
    return version, len(rows), count


def download(rpc, target, name, site, notify, *, fetch=asset):
    import tempfile
    import shutil
    content = rpc("download")
    rows = content.get("rows",[])
    version = check(rows)
    if (content.get("name"),content.get("site"),content.get("version")) != (name,site,version):
        raise ValueError("Sai phiên bản, dự án hoặc website.")
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists() or target.is_symlink():
        raise ValueError("Thư mục đã tồn tại. Chọn tên khác.")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        root = Path(tmp)/"project"
        entries = []
        for i,row in enumerate(rows,1):
            key, product = row.get("image"),row["product"].copy()
            stem = f"products/{i:05d}"
            picture = stem+"_img.png" if key else ""
            if key:
                product['Ảnh'] = Path(picture).name
            if i%25==1 and shutil.disk_usage(target.parent).free < 16*1024*1024:
                raise ValueError("Ổ đĩa gần đầy. Giải phóng dung lượng rồi mở lại từ cloud.")
            if key and fetch:
                notify(f"Đang nhận ảnh {i}/{len(rows)}")
                body = fetch(rpc,key)
                (root/picture).parent.mkdir(parents=True,exist_ok=True)
                (root/picture).write_bytes(verify_image(key,body))

            write_record(root/(stem+".json"),product)
            entries.append(dict(id=i,cloud_id=row["id"],cloud_image=key,sku=str(product.get("Mã sản phẩm") or ""),
                page=row.get("page",1),stt=row.get("stt"),title=row.get("title",""),path="",
                status="done",image_status="done" if picture else "missing",image_path=picture,
                json_status="done",json_path=stem+".json"))
        notify("Đang hoàn tất dự án…")
        write_record(root/"metadata.json",entries)
        write_record(root/"project.json",dict(format="catalogue-v1",kind="pdf",imported=True,cloud=True))
        if target.exists() or target.is_symlink():
            raise ValueError("Trùng thư mục. Chọn tên khác.")
        root.rename(target)
    return version,len(rows),len({r["image"] for r in rows if r["image"]}) if fetch else 0

def cached_image(rpc, key, cache):
    """Cache is disposable. Project photos are independent copies."""
    import tempfile
    if not HASH.fullmatch(key) or cache.resolve()!=cache.absolute():
        raise ValueError("Thư mục đệm không hợp lệ.")
    path = cache/(key+".asset")
    cache.mkdir(parents=True,exist_ok=True)
    if path.is_file() and not path.is_symlink() and path.stat().st_size<=MAX_IMAGE:
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest()==key:
            body=verify_image(key,data)
            try:
                path.touch(exist_ok=True)
            except OSError:
                pass
            return body
    data = asset(rpc,key)
    with tempfile.NamedTemporaryFile(dir=cache,delete=False) as f:
        temp = Path(f.name)
        f.write(data)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return data


def hydrate(rpc, index, cache, notify, only=None):
    import os
    import tempfile
    root = index.parent.resolve()
    count = 0
    for row in read(index):
        key = row.get("cloud_image")
        if not key:
            continue
        pic = root/row["image_path"]
        if (only and pic!=only) or pic.exists():
            continue
        if (not re.fullmatch(r"products/[0-9]{5}_img\.png",row["image_path"]) or
                pic.parent.resolve()!=root/"products" or pic.is_symlink()):
            raise ValueError("Đường dẫn ảnh không hợp lệ.")
        notify(f"Đang tải ảnh {count+1} · {row['sku']}")
        data = cached_image(rpc,key,cache)
        with tempfile.NamedTemporaryFile(dir=pic.parent,delete=False) as f:
            temp = Path(f.name)
            f.write(data)
        try:
            if os.name=="nt":
                temp.rename(pic)
            else:
                os.link(temp,pic)
            count+=1
        finally:
            temp.unlink(missing_ok=True)
    return count


def extend_catalogue(rpc,index,name,site,base):
    """Commit new rows by replacing the index last. Keep existing paths and sidecars."""
    content=rpc("download")
    rows=content["rows"]
    version=check(rows)
    if (content.get("site"),content.get("name"),content.get("version"))!=(site,name,version):
        raise ValueError("Sai dự án hoặc phiên bản cloud.")
    root=index.parent.resolve()
    entries=read(index)
    local,_=collect(index)
    before=check(local)
    if before==version:
        return version
    if before!=base:
        raise ValueError("Danh mục ở cả hai máy đã thay đổi. Giữ bản trên máy để đối chiếu.")
    old={row["id"]:(row,e) for row,e in zip(local,entries)}
    incoming={r["id"]:r for r in rows}
    if any(incoming.get(k)!=r for k,(r,_) in old.items()):
        raise ValueError("Có sản phẩm bị sửa hoặc xóa. Mở bản cloud riêng để đối chiếu.")
    new=[]
    folder=root/"products"
    if folder.resolve()!=folder:
        raise ValueError("Thư mục sản phẩm bị chuyển hướng.")
    folder.mkdir(exist_ok=True)
    pos=len(entries)
    for r in rows:
        if r["id"] in old:
            new.append(old[r["id"]][1])
            continue
        while True:
            pos+=1
            stem=f"products/{pos:05d}"
            if not any(folder.glob(f"{pos:05d}*")):
                break
        product=r["product"].copy()
        key=r.get("image")
        picture=stem+"_img.png" if key else ""
        if key:
            product["Ảnh"]=Path(picture).name
        with (root/(stem+".json")).open("x",encoding="utf8") as f:
            json.dump(product,f,ensure_ascii=False)
        new.append(dict(id=pos,cloud_id=r["id"],cloud_image=key,sku=str(product.get("Mã sản phẩm") or ""),
            page=r.get("page",1),stt=r.get("stt"),title=r.get("title",""),path="",status="done",
            image_status="done" if key else "missing",image_path=picture,json_status="done",json_path=stem+".json"))
    if read(index)!=entries:
        raise ValueError("Danh mục vừa thay đổi. Đồng bộ lại.")
    write_record(index,new)
    return version
