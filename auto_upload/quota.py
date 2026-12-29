"""Local, key-specific snapshots of provider rate headers. Never store response bodies."""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
import math
import re
import time

from auto_upload import HOME
from auto_upload.pdf.product_json import write_record

VN=timezone(timedelta(hours=7))


def clock(stamp):
    return datetime.fromtimestamp(stamp,VN).strftime("%d/%m %H:%M:%S")


def duration(value):
    if not value or len(value)>60:return 0
    parts=re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)",value)
    if not parts or "".join(a+b for a,b in parts)!=value:return 0
    scale={"ms":.001,"s":1,"m":60,"h":3600,"d":86400}
    return math.ceil(sum(float(a)*scale[b] for a,b in parts))


def seconds(headers,now):
    value=headers.get("retry-after","")
    if re.fullmatch(r"\d{1,8}(\.\d+)?",value):return math.ceil(float(value))
    if value:
        try:return max(0,math.ceil(parsedate_to_datetime(value).timestamp()-now))
        except (ValueError,TypeError,OverflowError,OSError):pass
    value=headers.get("x-ratelimit-reset","")
    if re.fullmatch(r"\d{10}|\d{13}",value):
        return max(0,math.ceil(int(value)/(1000 if len(value)==13 else 1)-now))
    return 0


def snapshot(headers,now):
    result={"at":int(now)}
    for name in ("requests","tokens"):
        for field in ("remaining","limit"):
            value=headers.get(f"x-ratelimit-{field}-{name}","")
            if re.fullmatch(r"\d{1,14}",value):result[field+"_"+name]=int(value)
        delay=duration(headers.get("x-ratelimit-reset-"+name,""))
        if 0<delay<=604800:result["reset_"+name]=math.ceil(now+delay)
    return result


def location(route,key):
    token=sha256((route+"\0"+key).encode()).hexdigest()
    return HOME/"quota"/(token+".json")


def read(route,key):
    if not key:return {}
    try:
        data=json.loads(location(route,key).read_text("utf8"))
        if isinstance(data,dict) and all(type(v)==int and 0<=v<10**14 for v in data.values()):
            if 0<data.get("at",0)<=time.time()+60 and all(data.get("reset_"+k,0)<=data["at"]+604800 for k in ("requests","tokens")):
                return data
    except (OSError,ValueError):pass
    return {}


def observe(route,key,response,code,error=None):
    now=time.time()
    headers=dict(response.headers)
    error=error if isinstance(error,dict) else {}
    meta=error.get("metadata")
    extra=meta.get("headers") if isinstance(meta,dict) else None
    if isinstance(extra,dict):
        for k,v in extra.items():headers.setdefault(k.lower(),str(v))
    info=snapshot(headers,now)
    groq=route.startswith("groq:")
    if groq and len(info)>1 and (200<=code<300 or code==429):
        try:write_record(location(route,key),info)
        except OSError:pass
    if code!=429:return "",0
    message=str(error.get("message",""))[:1500].lower()
    if "per day" in message or "daily" in message or "per-day" in message or "free-models-per-day" in message:
        reason="Đã chạm giới hạn ngày. Kiểm tra hạn mức tài khoản."
    elif "upstream" in message or "temporarily rate" in message:
        reason="Nhà cung cấp đang giới hạn model. Thử model khác."
    elif groq and info.get("remaining_requests")==0:
        reason="Đã hết lượt gọi trong ngày."
    elif "per minute" in message or "per-minute" in message or (groq and info.get("remaining_tokens")==0):
        reason="Đã chạm giới hạn theo phút."
    else:
        reason="Dịch vụ giới hạn lượt gọi. Chưa rõ do model hay tài khoản."
    wait=seconds(headers,now)
    if groq and not wait:
        hint=re.search(r"try again in\s+([\d.]+(?:ms|[smhd])(?:[\d.]+(?:ms|[smhd]))*)",message)
        wait=duration(hint[1]) if hint else 0
        if not wait:
            wait=max([0]+[info.get("reset_"+k,0)-int(now) for k in ("requests","tokens")
                          if info.get("remaining_"+k)==0])
    if 0<wait<=604800:reason+=" Thử lại sau "+clock(now+wait)+" (giờ VN)."
    else:
        wait=0
        reason+=" Chưa có giờ thử lại."
    return reason,wait


def summary(info,now=None):
    if not info:return "Chưa có số dư. Bấm Test AI ở dòng Groq để cập nhật."
    now=time.time() if now is None else now
    lines=[]
    for k,label in (("requests","Lượt/ngày"),("tokens","Token/phút")):
        left=info.get("remaining_"+k)
        limit=info.get("limit_"+k)
        reset=info.get("reset_"+k)
        line=label+"   "+(f"{left:,}" if left is not None else "—")+" / "+(f"{limit:,}" if limit else "—")
        if reset:
            line+=("   ·   Đã qua mốc hồi hạn mức" if reset<=now else "   ·   Hồi hạn mức "+clock(reset))
        lines.append(line)
    return "\n".join(lines)
