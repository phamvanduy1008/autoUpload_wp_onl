"""Desktop channel profiles. CLI and the default channel retain their .env configuration."""
import json
import os
import uuid
from urllib.parse import urlsplit
from auto_upload.pdf.product_json import write_record

active = None
KEYS = ("GEMINI_API_KEY","CATALOGUE_WP_PASSWORD","CATALOGUE_WOO_KEY","CATALOGUE_WOO_SECRET")


AI_KEYS=("GEMINI_API_KEY","GROQ_API_KEY","OPENROUTER_API_KEY")


def environment():
    return dict(name="Mặc định · .env",url=os.getenv("CATALOGUE_WP_URL","").rstrip("/"),
                user=os.getenv("CATALOGUE_WP_USER",""),mode=os.getenv("CATALOGUE_WP_MODE","wp"),
                model=os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite",
                fallback=os.getenv("GEMINI_FALLBACK_MODELS",os.getenv("GEMINI_FALLBACK_MODEL","")))


def branded():
    if active is None:return True
    return urlsplit(active["url"]).hostname in {"89khamthien.com","bia89khamthien.com",
        "ruoumanh89khamthien.com","ruouphache89khamthien.com","ruouvang89khamthien.com"}


def credential_id(profile,key):
    from hashlib import sha256
    scope=json.dumps([profile["url"],profile["user"],profile["id"]])
    return "channel-"+sha256(scope.encode()).hexdigest()+":"+key


class Channels:
    def __init__(self,home):
        self.path=home/"channels.json"
        self.default=environment()
        data=json.loads(self.path.read_text("utf8")) if self.path.exists() else {}
        self.items={"":dict(self.default)}
        self.items[""].update(data.get("default_ai",{}))
        for key,profile in data.get("channels",{}).items():
            if key and profile.get("id")==key:self.items[key]=profile
        self.current=data.get("active","")
        if self.current not in self.items:self.current=""
        self.use(self.current,persist=False)

    def use(self,key,persist=True):
        global active
        profile=self.items[key]
        if persist:
            write_record(self.path,dict(active=key,default_ai={k:self.items[""][k] for k in ("model","fallback","ai") if k in self.items[""]},channels={k:v for k,v in self.items.items() if k}))
        self.current=key
        active=profile
        return profile

    def save(self,key,fields,values,vault,service):
        from auto_upload.publishing.wordpress_client import valid_url
        profile={k:fields[k].strip() for k in self.default}
        url=profile["url"]=valid_url(profile["url"])
        parsed=urlsplit(url)
        if parsed.port==0 or any(c.isspace() or c in "@\\?#" for c in url) or "/wp-admin" in url or "/wp-json" in url:
            raise ValueError("Nhập địa chỉ gốc HTTPS của website.")
        if not profile["name"] or not profile["user"] or profile["mode"] not in ("wp","woo"):
            raise ValueError("Điền tên kênh, tài khoản và chế độ WordPress.")
        if not profile["model"] or "," in profile["model"]:raise ValueError("Chọn một model chính.")
        old=self.items.get(key) if key else None
        if old and old["url"]!=url:raise ValueError("Hãy tạo kênh mới khi đổi website.")
        if any(k and k!=key and p["url"]==url for k,p in self.items.items()):
            raise ValueError("Website đã có trong danh sách. Chọn kênh đó để sửa.")
        key=key or uuid.uuid4().hex
        profile["id"]=key
        if old and "ai" in old:profile["ai"]=old["ai"]
        elif "ai" in fields:profile["ai"]=fields["ai"]
        secrets={}
        for name in (*KEYS,*AI_KEYS[1:]):
            if profile["mode"]=="wp" and name.startswith("CATALOGUE_WOO"):continue
            value=values.get(name,"").strip()
            if not value and old and (old["user"]==profile["user"] or name in AI_KEYS):
                value=vault.get_password(service,credential_id(old,name))
            if not value and name not in AI_KEYS:raise ValueError("Thiếu "+name)
            if value:secrets[name]=value
        return self._commit(key,profile,old,secrets,vault,service)

    def save_ai(self,config,model,fallback,values,vault,service):
        key=self.current
        old=self.items[key]
        profile=dict(old,ai=config,model=model,fallback=fallback)
        secrets={k:v.strip() for k,v in values.items() if k in AI_KEYS and v.strip()}
        return self._commit(key,profile,old,secrets,vault,service)

    def _commit(self,key,profile,old,secrets,vault,service):
        original={}
        try:
            for name,value in secrets.items():
                target=credential_id(profile,name) if key else "desktop-default:"+name
                previous=vault.get_password(service,target)
                if previous==value:continue
                original[target]=previous
                vault.set_password(service,target,value)
                if vault.get_password(service,target)!=value:raise OSError("Credential Manager")
            self.items[key]=profile
            return self.use(key)
        except Exception:
            if old:self.items[key]=old
            else:self.items.pop(key,None)
            for target,value in original.items():
                if value is None:
                    if vault.get_password(service,target) is not None:vault.delete_password(service,target)
                else:vault.set_password(service,target,value)
            raise
