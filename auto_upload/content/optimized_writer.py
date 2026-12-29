"""Compact and staged product writing with measured streaming calls."""
import json
import re
import random
import time
from html import escape
from types import SimpleNamespace

import httpx
from google.genai import types
from pydantic import BaseModel, Field, ValidationError
from auto_upload.content.model_pool import GEMMA_4_31B, InvalidModelOutput, google_config, google_json, model_order
from auto_upload.content.gemini_content import IMAGE_MARKERS, result, slugify
from auto_upload.content.batch_rate import BatchRate, BudgetExpired
from auto_upload.content.seo_checks import audit, length_range
from auto_upload.content import fast_editor, editorial_standard as standard
from auto_upload.content.editorial_standard import unverified
from auto_upload.content.fact_guard import Evidence,focus_hint,measures,normal,verified_snippet


class Section(BaseModel):
    heading: str
    paragraphs: list[str] = Field(min_length=1)


class Article(BaseModel):
    focus_keyword: str
    introduction: str
    sections: list[Section] = Field(min_length=3,max_length=6)
    review_reason: str


class SearchFields(BaseModel):
    title: str
    seo_title: str
    meta_description: str
    short_description: str
    keywords: list[str] = Field(min_length=10,max_length=10)
    image_alt: str
    image_caption: str
    suggested_category: str


class Complete(Article,SearchFields):
    pass


FastDraft = Complete


RULES = standard.RULES
BODY = """Cụm chính ít nhất 4 từ, ưu tiên 4–7 từ và thương hiệu có căn cứ. Dùng nguyên cụm trong mở bài,
5 trong 6 tiêu đề chính và thân ít nhất ba mục. Thân bài bắt buộc 1.000–1.200 từ, mục tiêu 1.100 từ tiếng Việt.
Không tính mở bài, thông số, tiêu đề, chú thích ảnh, liên hệ. Chia thành 6 mục khác nhau,
mỗi mục khoảng 180 từ, 4 đoạn 45–48 từ, mỗi đoạn 4 câu ngắn, trung bình 11–12 từ/câu.
Giải thích ý nghĩa thông số và giới hạn thực tế, cách đối chiếu nhu cầu của người mua,
minh họa bằng tình huống giả định có căn cứ. Không lặp ý, không thêm đặc tính để kéo dài.
Không lặp ý hay đưa đánh giá, không suy ra
khả năng dùng lò hay chống rò từ nhiệt độ vật liệu. Thiếu căn cứ ghi review_reason, đủ thì để trống."""
SEO = """Dùng nguyên cụm chính trong title, đầu seo_title (50–60 ký tự), meta_description
(140–155 ký tự), short_description (20–49 từ) và image_alt. Đúng 10 thẻ tiếng Việt có dấu, liên quan trực tiếp, không dấu phẩy, không trùng slug."""


def assemble(body,seo):
    html = ["<h3>Thông tin sản phẩm</h3>",f"<p>{IMAGE_MARKERS[0]}</p>",f"<p>{escape(body.introduction)}</p>"]
    for i,section in enumerate(body.sections):
        html.append(f"<h3>{escape(section.heading)}</h3>")
        for j,para in enumerate(section.paragraphs):
            if i==len(body.sections)-1 and len(section.paragraphs)>1 and j==len(section.paragraphs)//2:
                html.append(f"<p>{IMAGE_MARKERS[2]}</p>")
            html.append(f"<p>{escape(para)}</p>")
        if i==len(body.sections)-1 and len(section.paragraphs)==1:
            html.append(f"<p>{IMAGE_MARKERS[2]}</p>")
        if i==1:
            html.append(f"<p>{IMAGE_MARKERS[1]}</p>")
    slug = slugify(seo.title)
    focus = slugify(body.focus_keyword)
    if focus not in slug:
        slug = focus+"-"+slug
    return dict(**seo.model_dump(),focus_keyword=body.focus_keyword,slug=slug,
                content_html="".join(html),keywords_csv=", ".join(seo.keywords),
                image_title=seo.title,requires_review=bool(body.review_reason.strip()),
                review_reason=body.review_reason)


def flag_unsupported(product,content):
    source = " ".join(str(product.get(field) or "") for field in ("Tên sản phẩm","Mô tả sản phẩm"))
    text = " ".join(str(v) for k,v in content.items() if k!="review_reason")
    for pattern,reason in [
        (r"tay cầm[^.<>]{0,35}bên hông","Cần xác minh vị trí tay cầm."),
        (r"chính hãng","Cần xác minh nguồn hàng chính hãng."),
        (r"phản hồi tích cực|khách hàng đánh giá","Thiếu nguồn cho nhận xét của khách hàng."),
    ]:
        if re.search(pattern,text,re.I) and not re.search(pattern,source,re.I):
            content["requires_review"] = True
            if reason not in content["review_reason"]:
                content["review_reason"] = (content["review_reason"]+" "+reason).strip()


def overload_delay(exc, attempt):
    """Honor server retry hints without tying up a batch indefinitely."""
    response = getattr(exc,"response",None)
    header = getattr(response,"headers",{}).get("Retry-After","")
    hints = [int(header)] if str(header).isdigit() else []
    for hint in re.findall(r"retryDelay['\"]?\s*:\s*['\"](\d+(?:\.\d+)?)s",str(getattr(exc,"details",""))):
        hints.append(int(float(hint))+1)
    return max([random.randint(3,5), *hints])


class CallLog(list):
    def __init__(self,fallback,notify):
        super().__init__()
        self.fallback=fallback
        self.notify=notify
        self.writer=None
        self.route=None
        self.defer_edits=False


def stream(client,model,parts,prompt,schema,stage,log,rate,level="LOW",notify=None):
    def request(name):
        thinking="LOW" if name in ("gemini-4-hydrogen","gemini-3.8-flash") and level=="MINIMAL" else level
        if name==GEMMA_4_31B:
            thinking="MINIMAL"
        return _request(client,name,parts,prompt,schema,stage,log,rate,thinking,notify)
    if not isinstance(log,CallLog) or not log.fallback:
        return request(model)
    notify=notify or log.notify
    allowed=model_order(model,log.fallback)
    first=log.route if log.route in allowed else allowed[0]
    alternatives=",".join(route for route in allowed if route!=first)
    parsed,used=rate.models.run(first,alternatives,request,notify)
    log.route=used
    if not log.writer and stage in ("fast","compact","body","examples"):
        log.writer=used
    return parsed


def _request(client,model,parts,prompt,schema,stage,log,rate,level,notify):
    config = types.GenerateContentConfig(system_instruction=prompt,response_mime_type="application/json",
        response_json_schema=schema.model_json_schema(),max_output_tokens=1800 if stage=="examples" else 16000,
        thinking_config=types.ThinkingConfig(thinking_level=level))
    config = google_config(model,config)
    if model.startswith("groq:"):
        config.max_output_tokens={"verify":900,"patch":1800,"supplement":3600}.get(stage,config.max_output_tokens)
    overloaded = any(e.get("error")=="503" and e.get("model")==model for e in log)
    for attempt in range(2):
        label={"supplement":"Bù phần thiếu","expand":"Viết bổ sung","verify":"Đối chiếu dữ kiện","template":"Tạo prompt","examples":"Tạo ví dụ","fast":"Viết nội dung","patch":"Sửa bài"}.get(stage,stage)
        if notify:notify("Chờ API",label+" · chờ lượt gọi")
        rate.wait()
        if notify:notify(label,f"{model} · lần {attempt+1}/2")
        start = time.monotonic()
        entry = dict(stage=stage,attempt=attempt+1,level=level,model=model)
        log.append(entry)
        fragments = []
        print(model,stage,attempt+1,flush=True)
        try:
            unary=":" in model or not overloaded and stage in ("fast","verify","patch","examples","template","supplement") and "flash-lite" in model.lower()
            if isinstance(rate,BatchRate):
                if stage=="fast" and rate.preview:unary=False
                entry["transport"]="unary" if unary else "stream"
                chunks=rate.request(client,model,parts,config,stage,not unary)
            elif unary:
                entry["transport"] = "unary"
                chunks = [client.models.generate_content(model=model,contents=parts,config=config)]
            else:
                entry["transport"] = "stream"
                chunks = client.models.generate_content_stream(model=model,contents=parts,config=config)
            for chunk in chunks:
                if chunk.text:
                    if not fragments and entry.get("transport")!="unary":
                        entry["first_text_s"] = round(time.monotonic()-start,2)
                    fragments.append(chunk.text)
                if chunk.model_version:
                    entry["version"] = chunk.model_version
                usage = chunk.usage_metadata
                if usage:
                    entry["usage"] = dict(input=usage.prompt_token_count or 0,output=usage.candidates_token_count or 0,
                                          thinking=usage.thoughts_token_count or 0,total=usage.total_token_count)
            try:
                parsed=schema.model_validate_json(google_json(model,"".join(fragments)))
            except ValidationError as exc:
                raise InvalidModelOutput("AI trả JSON sai cấu trúc, không thể dùng bản này.") from exc
            if notify:
                total=entry.get("usage",{}).get("total")
                notify("Kiểm tra",f"{label} · {total} token" if total else label)
            return parsed
        except Exception as exc:
            code = getattr(exc,"code",None)
            if isinstance(exc,InvalidModelOutput) and getattr(exc,"usage",None):
                u=exc.usage
                entry["usage"]=dict(input=u.get("prompt_tokens",0),output=u.get("completion_tokens",0),
                                    thinking=0,total=u.get("total_tokens",0))
                if isinstance(rate,BatchRate):rate.tokens+=entry["usage"]["total"] or 0
            entry["error"] = str(code or type(exc).__name__)
            print("Error",entry["error"],flush=True)
            if getattr(log,"single_pass",False):
                if fragments:
                    raise ValueError("Đã nhận nội dung nhưng chưa xác thực được JSON. Giữ bản khôi phục.") from exc
                if isinstance(exc,InvalidModelOutput):
                    raise ValueError("AI trả JSON không hợp lệ. Giữ nguyên bài hiện tại.") from exc
                raise
            # Preserve the per-article budget for another configured route.
            if isinstance(rate,BatchRate) and getattr(log,"fallback",None) and (
                code in (429,500,502,503,504) or isinstance(exc,(TimeoutError,httpx.TransportError))
            ):
                order=model_order(model,log.fallback)
                if len(order)>1 or getattr(log,"route",None) not in (None,model):
                    raise
            if code==503:
                overloaded = True
                entry["retry_after"] = overload_delay(exc,attempt)
                if entry["retry_after"]>90:
                    raise
            if code==429 and isinstance(rate,BatchRate):
                if notify and ":" in model:notify("Hạn mức",str(exc))
                pause=getattr(exc,"retry_seconds",0) or 0
                if not (model.startswith("groq:") and "theo phút" in str(exc) and
                        attempt==0 and 0<pause<=45 and pause+20<rate.remaining()):
                    raise
                entry["retry_after"]=int(pause)+9
            if code==429:
                message = str(getattr(exc,"message",""))
                entry["quota"] = re.findall(r"(?:quota|metric)[: ]+([\w./_-]+)",message,re.I)
                entry["daily"] = bool(re.search(r"per.?day|daily|requestsperday",str(getattr(exc,"details","")),re.I))
                delay = re.search(r"retry in ([\d.]+)s",message,re.I)
                if delay:
                    entry["retry_after"] = int(float(delay[1]))+1
                if entry["daily"] or entry.get("retry_after",0)>90:
                    raise
            if code==400 and model!=GEMMA_4_31B and level=="MINIMAL" and "think" in str(exc).lower() and attempt<1:
                level = "LOW"
                config.thinking_config = types.ThinkingConfig(thinking_level=level)
                continue
            if attempt==1 or (code not in (429,500,502,503,504) and not isinstance(exc,(httpx.TransportError,TimeoutError))):
                raise
        finally:
            if fragments and getattr(log,"single_pass",False):log.raw_response="".join(fragments)
            entry["seconds"] = round(time.monotonic()-start,2)
            if notify:
                info=entry.get("error") or str(entry.get("usage",{}).get("total") or 0)+" token"
                notify("Lượt gọi",f'{model} · {entry["seconds"]}s · {info}')
        delay=max(entry.get("retry_after",0),2**(attempt+1))
        reason="503 · AI tạm thời không sẵn sàng" if entry["error"]=="503" else entry["error"]
        if notify:notify("Thử lại",f'{reason} · chờ {delay}s trước lần {attempt+2}/2')
        if isinstance(rate,BatchRate):rate.sleep(delay)
        else:time.sleep(delay)


def write_article(client,rate,model,key,contents,version,product,mode,log,custom="",repairs=0,notify=None,distinct=False,
                  revision=None):
    rules = RULES+"\n"+custom
    if mode=="fast":
        return fast_article(client,rate,model,key,contents,version,product,log,rules,repairs,
                            notify=notify,distinct=distinct,revision=revision)
    if mode=="compact":
        full = stream(client,model,contents,rules+BODY+SEO,Complete,"compact",log,rate)
        body = Article.model_validate(full.model_dump())
        seo = SearchFields.model_validate(full.model_dump())
    else:
        body = stream(client,model,contents,rules+BODY,Article,"body",log,rate)
        summary = dict(focus_keyword=body.focus_keyword,introduction=body.introduction,
                       headings=[s.heading for s in body.sections])
        seo = stream(client,model,[contents[0].parts[0],json.dumps(summary,ensure_ascii=False)],
                     rules+SEO,SearchFields,"seo",log,rate)
    def evaluate(body,seo):
        from auto_upload.content.gemini_content import public_data
        public=public_data(product)
        checked=Complete.model_validate(body.model_dump()|seo.model_dump())
        standard.polish(checked,public,Evidence(standard.source_text(public)))
        response = SimpleNamespace(text=json.dumps(assemble(checked,SearchFields.model_validate(checked.model_dump()))),usage_metadata=None,
                                   model_version=log[-1].get("version"))
        data = result(response,model,key,version,mode,product)
        flag_unsupported(product,data["content"])
        return data

    article = evaluate(body,seo)
    history = []
    for turn in range(repairs):
        report = audit(product,article["content"])
        from auto_upload.content.seo_checks import editorial_issues
        failed = editorial_issues(product,article)
        body_issue = bool(report["review"] or standard.layout_issues(article["content"]) or any(
            label.startswith(("Từ khóa trong giới thiệu","Phân bố","Từ khóa trong tiêu đề phụ","Độ dài nội dung chính"))
            for label in failed))
        if not failed and not body_issue:
            break
        feedback = json.dumps({"issues":failed,"review":report["review"],
                               "focus_keyword":body.focus_keyword},ensure_ascii=False)
        history.append({"issues":failed,"words":report["main_words"],"review":report["review"]})
        try:
            new_body,new_seo = body,seo
            if body_issue:
                new_body = stream(client,model,[*contents[0].parts,feedback,body.model_dump_json()],
                                  rules+BODY+" Sửa phần bài theo lỗi, giữ nguyên cụm chính.",
                                  Article,"revise_body",log,rate)
                if new_body.focus_keyword!=body.focus_keyword:
                    continue
            else:
                new_seo = stream(client,model,[contents[0].parts[0],feedback,seo.model_dump_json()],
                                 rules+SEO+" Chỉ sửa các trường chưa đạt.",SearchFields,"revise_seo",log,rate)
            candidate = evaluate(new_body,new_seo)
            updated = audit(product,candidate["content"])
            def rank(scores):
                return (not scores["review"],sum(v is True for v in scores["checks"].values()),
                        -abs(scores["main_words"]-1100))
            if rank(updated)>rank(report):
                article,body,seo = candidate,new_body,new_seo
        except Exception as exc:
            article["rewrite_error"] = type(exc).__name__
            break
    article["attempts"] = [{"mode":mode},*history]
    article["calls"] = log
    article["usage"] = {k:sum(e.get("usage",{}).get(k) or 0 for e in log) for k in ("input","output","thinking","total")}
    return article


def optimized(client,rate,model,key,contents,version,product,mode,settings,fallback=None,notify=None):
    from auto_upload.content.gemini_content import public_data
    data = public_data(product)
    categories = settings.get("categories",{})
    custom = settings.get("default","")+"\n"+categories.get(data["Nhóm hàng"],categories.get(data["Danh mục"],""))
    log = CallLog(fallback,notify)
    log.defer_edits=settings.get("defer_edits",False)
    log.first_pass=settings.get("first_pass",False)
    if settings.get("studio_v11"):
        from .studio_writer import write
        try:
            draft=write(client,rate,model,key,version,product,settings,log,notify)
        except Exception:
            if getattr(log,"raw_response",""):
                settings["recovery_text"]=log.raw_response
            raise
    else:
        draft = write_article(client,rate,model,key,contents,version,product,mode,log,custom,
                              repairs=settings.get("repairs",2),notify=notify,distinct=settings.get("distinct",False),revision=settings.get("revision"))
    draft["calls"]=list(log)
    if log.writer and log.writer!=model:
        draft["requested_model"]=model
        draft["model"]=log.writer
    if log:
        draft["model_version"]=next((e.get("version") for e in log if not e.get("error")),None)
    return draft


def edit_error(exc):
    from auto_upload.ai_routes import AIError
    return str(exc) if isinstance(exc,(AIError,InvalidModelOutput)) else type(exc).__name__


class Fix(BaseModel):
    id: str
    text: str = Field(min_length=1)


class Patches(BaseModel):
    edits: list[Fix]


def word_count(text):
    return len(re.findall(r"\w+", text))


def trim_excess(body):
    """Only discard complete trailing paragraphs, preserving focus and structure."""
    removed = []
    total = sum(word_count(p) for s in body.sections for p in s.paragraphs)
    while total > 1200:
        options = [(sum(map(word_count,s.paragraphs)), i) for i,s in enumerate(body.sections)
                   if len(s.paragraphs)>2 and body.focus_keyword.casefold() not in s.paragraphs[-1].casefold()
                   and total-word_count(s.paragraphs[-1])>=1050]
        if not options:
            break
        _, i = max(options)
        total -= word_count(body.sections[i].paragraphs.pop())
        removed.append(i)
    return removed


def container_seo(public):
    """Derive a short product name and snippet from the catalogue, without guessing a brand."""
    name = public["Tên sản phẩm"]
    volumes = public["Thông số"].get("Dung tích",[])
    match = re.search(r"\b([A-ZĐ][\w-]+)\s+(\d+)\s*[mM][lL]\s*$",name)
    if not (re.match(r"Hộp đựng thực phẩm\b",name,re.I) and match and
            len(volumes)==1 and re.fullmatch(match[2]+r"\s*ml",volumes[0],re.I)):
        return "", ""
    focus = f"Hộp đựng thực phẩm {match[1]} {match[2]}ml"
    desc = " ".join(public["Mô tả gốc"].split())
    parts = []
    for pattern,label in [(r"Thân bằng nhựa [^.]*\bPP\b[^.]*không chứa BPA","thân nhựa PP không chứa BPA"),
                          (r"nắp bằng nhựa PE mềm dẻo","nắp PE mềm dẻo"),
                          (r"có tay cầm","tay cầm")]:
        if re.search(pattern,desc,re.I):
            parts.append(label)
    origin = public["Nguồn gốc"]
    if origin and ("sản xuất tại "+origin in desc or
                   (origin=="Nhật Bản" and "sản xuất tại Nhật." in desc)):
        focus_line = f"{focus} sản xuất tại {origin}"
    else:
        focus_line = focus
    if len(parts)>=2 and re.search(r"thức ăn.*gia vị.*đồ khô",desc,re.I):
        for verb in ("đựng và bảo quản","bảo quản","đựng"):
            for prefix in ("Bạn có thể dùng hộp để","Hộp dùng để","Dùng để"):
                meta = (focus_line+(", có " if focus_line!=focus else " có ")+", ".join(parts[:-1])+" và "+parts[-1]+". "
                        +prefix+" "+verb+" thức ăn, gia vị và đồ khô.")
                if 140<=len(meta)<=155:
                    return focus,meta
    return focus,""


def compact_container_name(value,focus,name):
    """Keep the volume next to the product type only when both match the source."""
    m=re.fullmatch(r"hộp nhựa (\d+ml)",focus,re.I)
    if not m:return value
    pattern=r"\bhộp nhựa đựng thực phẩm "+re.escape(m[1])+r"\b"
    if not re.search(pattern,name,re.I):return value
    return re.sub(pattern,lambda v:v[0][:1]+focus[1:].lower(),value,flags=re.I)


def local_cleanup(body,source,public):
    """Remove unsupported standalone claims before paying for targeted rewrites."""
    unsupported = [p for p in (
        r"xếp chồng",r"ngăn (?:mát|đông|đá)",r"cánh cửa",r"lò vi sóng",r"máy rửa",
        r"bền bỉ",r"chống (?:tràn|rò)",r"một tay",r"luôn được giữ",r"giữ (?:độ )?tươi",
        r"quy trình gia công",r"kéo dài thời gian sử dụng",r"một cách khoa học",
        r"không phải tốn nhiều sức",r"tươi sống",r"bụi bẩn xâm nhập",r"chính hãng",
        r"bên hông",r"trên nắp",r"khử mùi",r"không (?:bám|ám) mùi"
    ) if not re.search(p,source,re.I)]
    evidence=Evidence(" ".join((public["Tên sản phẩm"],public["Mô tả gốc"],public.get("Nguồn gốc",""))))
    def clean(text):
        kept = []
        for sentence in re.split(r"(?<=[.!?…])\s+",text):
            if evidence.issues(sentence) or unverified(sentence,public["Mô tả gốc"]+" "+public["Tên sản phẩm"]):
                continue
            sentence = re.sub(r"^Bạn hãy ", "Hãy ",sentence)
            if (any(re.search(p,sentence,re.I) for p in unsupported)
                    and not re.search(r"\b(không|tránh|cấm|chưa|đừng)\b",sentence,re.I)):
                continue
            sentence = re.sub(r"^(?:Phần )?(?:thân|nắp) hộp được tích hợp thêm tay cầm",
                              "Hộp có tay cầm",sentence,flags=re.I)
            sentence = re.sub(r"^Theo hướng dẫn từ nhà sản xuất,", "Theo catalogue,",sentence)
            sentence = sentence.replace("Nhà sản xuất công bố","Theo catalogue,")
            if word_count(sentence)>20:
                sentence = re.sub(r"^(?:Với thiết kế [^,]+, |Nhờ đó, |Trước khi sử dụng lần đầu, )",
                                  "",sentence)
                sentence = sentence[:1].upper()+sentence[1:]
                for phrase,short in (("hỗ trợ người dùng","giúp bạn"),("gọn gàng hơn ",""),
                                     ("trong gia đình.","tại nhà.")):
                    if word_count(sentence)>20:
                        sentence = sentence.replace(phrase,short)
            kept.append(sentence)
        return " ".join(kept) or text
    def compact(value):
        return compact_container_name(value,body.focus_keyword,public["Tên sản phẩm"])
    for field in ("title","seo_title","short_description","image_alt","introduction","meta_description"):
        setattr(body,field,compact(getattr(body,field)))
    body.introduction = clean(body.introduction)
    if body.focus_keyword.casefold().startswith("hộp "):
        body.introduction = re.sub(r"Mẫu "+re.escape(body.focus_keyword)+r" này", "Hộp",body.introduction)
        body.image_caption = body.image_caption.replace("Hộp đựng thực phẩm "+body.focus_keyword,body.focus_keyword)
    body.short_description = clean(body.short_description)
    if "màu" not in source.casefold():
        body.image_alt = re.sub(r" màu (trắng|đen|xanh|đỏ|vàng|hồng)\b","",body.image_alt,flags=re.I)
    # Reuse a complete, checked description when a generated meta is unusable.
    if not 140<=len(body.meta_description)<=155 or evidence.field_issues("meta_description",body.meta_description):
        if (140<=len(body.short_description)<=155
                and body.focus_keyword.casefold() in body.short_description.casefold()
                and not evidence.field_issues("meta_description",body.short_description)):
            body.meta_description=body.short_description
    for s in body.sections:
        # Do not spend a patch request repeating a country already in the paragraph above.
        known=set()
        kept=[]
        for paragraph in s.paragraphs:
            origins=evidence.origins(normal(paragraph))
            if origins and origins<=known and re.fullmatch(
                    r"(?:sản phẩm(?: này)? )?(?:được )?sản xuất (?:trực tiếp )?tại (?:nhật(?: bản)?|trung quốc|hàn quốc|việt nam|thái lan|japan|china)[.!]?",normal(paragraph)):
                continue
            known.update(origins)
            kept.append(paragraph)
        s.paragraphs=kept
        s.paragraphs = [clean(compact(p.removeprefix(s.heading+" / "))) for p in s.paragraphs]
        if body.focus_keyword.casefold().startswith("hộp "):
            seen = False
            def limit_repetition(match):
                nonlocal seen
                if not seen:
                    seen = True
                    return match[0]
                return "Hộp" if match.start()==0 or match.string[:match.start()].rstrip().endswith(".") else "hộp"
            s.paragraphs = [re.sub(re.escape(body.focus_keyword)+r"(?!\w)",limit_repetition,p,flags=re.I)
                            for p in s.paragraphs]


def fast_article(client,rate,model,key,contents,version,product,log,rules,repairs,*,saved=None,notify=None,
                 distinct=False,revision=None):
    from auto_upload.content.gemini_content import public_data
    public = public_data(product)
    facts = {k:public[k] for k in ("Tên sản phẩm","Danh mục","Nguồn gốc","Mô tả gốc","Thương hiệu")
             if public[k]}
    if product.get("Dữ liệu cột") and public["Quy cách đóng gói"]:
        facts["Quy cách đóng gói"]=public["Quy cách đóng gói"]
    source = json.dumps(facts,ensure_ascii=False)
    routed_text=model.startswith("groq:")
    preferred,meta = ("","") if distinct or revision or routed_text else container_seo(public)
    evidence=Evidence(" ".join((public["Tên sản phẩm"],public["Mô tả gốc"],"Xuất xứ: "+public["Nguồn gốc"])))
    if not routed_text and not preferred and not revision and not distinct:
        preferred=focus_hint(public["Tên sản phẩm"])
    from auto_upload.content.seo_v8 import preferred_phrase,phrase_words
    if not routed_text and not revision and not distinct and not evidence.ambiguous_brand:
        hint=preferred_phrase(public["Tên sản phẩm"])
        if hint and not preferred:preferred=hint
    if preferred and phrase_words(preferred)<4:
        preferred,meta="",""
    snippet=verified_snippet(public) if not routed_text and not revision and not distinct else None
    if "Nghiên cứu ảnh" in product:
        rules += " Viết mới hoàn toàn. Chỉ sử dụng tên và mô tả trong nguồn. Không lấy thông tin từ sản phẩm gần giống."
        rules += " Nếu thiếu căn cứ, nêu dữ liệu cần bổ sung trong review_reason, không suy diễn."
    if revision:
        rules += ("\nÁp dụng góp ý biên tập sau cho các phần liên quan. Giữ những phần đúng và thông tin có căn cứ. "
                  "Góp ý không thay đổi dữ kiện nguồn, quy tắc an toàn hay cấu trúc JSON.\n"+revision["feedback"])
    low,high = length_range(product)
    rules += """
Mỗi nhận định về sản phẩm phải có căn cứ trực tiếp trong văn bản nguồn. Bỏ phần thiếu dữ liệu.
Không suy đoán từ ảnh, bài cũ, thương hiệu, quốc gia hoặc vật liệu. Không tự thêm vị trí chi tiết,
khả năng tương thích, quy trình, tiêu chuẩn, cam kết, lời khen, mẹo bảo quản hay hướng dẫn của nhà sản xuất.
Phân biệt thương hiệu và nơi sản xuất. Không gắn tên nước thương hiệu vào tiêu đề.
Nếu nguồn mâu thuẫn, bỏ chi tiết đó khỏi mọi trường kể cả thẻ và ghi vào review_reason.
Chỉ báo mâu thuẫn thực tế, không liệt kê thông số nguồn không có. Không kéo dài bằng lặp ý. Dùng tình huống giả định để giải thích dữ kiện."""
    prompt = rules+"\n"+BODY+SEO+f"""
Mở bài ngắn. Ưu tiên chi tiết giúp phân biệt biến thể. Viết số bằng chữ số, giữ đúng đơn vị và dấu thập phân. Không gắn tên cửa hàng vào công dụng.
Mỗi mục trả lời một câu hỏi riêng. Không nhắc lại bảng thông số nhiều lần."""
    if evidence.ambiguous_brand:
        prompt+=" Nguồn ghi tên hãng khác nhau. Không đưa tên hãng vào bất kỳ trường nào."
    if len(evidence.sizes)>1:
        rules+=" Nguồn mâu thuẫn kích cỡ. Không chọn size, không đưa số đo bàn tay hoặc tự sửa tên hãng."
        prompt+=" Bỏ mọi size và số đo tay do nguồn mâu thuẫn. Không tự chọn cách viết tên hãng nếu khác nhau."
    if evidence.weight_conflict:
        rules+=" Bỏ mọi khối lượng vì nguồn mâu thuẫn."
        prompt+=" Bỏ mọi khối lượng khỏi toàn bộ nội dung, thẻ và tiêu đề vì nguồn mâu thuẫn."
        snippet=None
    if evidence.no_lcd:
        prompt+=" Ghi rõ không dùng trên màn hình LCD trong phần hướng dẫn. Không mở rộng danh sách bề mặt."
    if evidence.lids:
        prompt+=" Giữ đúng màu nắp. Không liệt kê các màu khác. Chỉ gọi tên dung tích danh định."
    if preferred:
        rules+=f' Giữ nguyên cụm "{preferred}" kể cả thứ tự từ. Không chèn thương hiệu vào giữa cụm.'
        prompt += f'\nBắt buộc dùng đúng cụm chính "{preferred}" tại mọi vị trí SEO. Đặt cụm trong 5/6 tiêu đề phụ, thay đổi vị trí và cách diễn đạt.'
    import auto_upload.content.container_writer as containers
    spec = containers.profile(public,preferred,meta) if not product.get("Dữ liệu cột") and "flash-lite" in model.lower() else None
    from auto_upload.content import column_writer
    columns = column_writer.brief_fields(product,public)
    from auto_upload.content import groq_writer
    groq=model.startswith("groq:") and not columns and not revision and bool(public["Mô tả gốc"])
    from auto_upload.content.seo_checks import editorial_issues
    column_verify_failed=False
    if columns:
        angle = column_writer.angle(product,distinct)
        labels = list(columns)
        if angle == 0 and "Ánh sáng" in labels:
            labels.remove("Ánh sáng")
            labels.insert(0,"Ánh sáng")
        plan = column_writer.Plan(lead=labels[0],review_reason="",topics=[
            column_writer.Topic(label=k,style="statement") for k in labels])
        base = column_writer.compose(public,columns,plan)
        row = {"name":public["Tên sản phẩm"],"fields":columns,"focus":base["focus_keyword"]}
        starting_points = column_writer.lighting_copy(base,columns,angle)
        task = column_writer.TASK+"\n"+column_writer.direction(columns,angle)
        inputs = [json.dumps(row,ensure_ascii=False)]
        if starting_points:
            inputs.append(json.dumps(starting_points,ensure_ascii=False))
            task += ("\nDùng ba gợi ý làm điểm xuất phát cho 6 mục riêng biệt. Đổi cách diễn đạt cho mượt. "
                     "Giữ nguyên tiêu đề gợi ý và các cụm tên mẫu. Không nhắc quy tắc viết trong bài.")
        draft = stream(client,model,inputs,rules+"\n"+task,
                       column_writer.SixSections,"fast",log,rate,"MINIMAL",notify=notify)
        try:
            verdict = stream(client,model,[json.dumps({"facts":row,"texts":column_writer.passages(draft)},ensure_ascii=False)],
                             column_writer.VERIFY,column_writer.Verdict,"verify",log,rate,"MINIMAL",notify=notify)
            rejected=verdict.rejected
        except (ValueError,TimeoutError,httpx.TransportError,BudgetExpired):
            rejected=[]
            column_verify_failed=True
        except Exception as exc:
            if not getattr(exc,"code",None):
                raise
            rejected=[]
            column_verify_failed=True
        base["review_reason"] = draft.review_reason
        verified_meta = base["meta_description"]
        blocked = column_writer.integrate(base,draft,source,rejected)
        if starting_points:
            # Use the verified, angle-specific snippet for the search result.
            base["meta_description"] = verified_meta
        body = Complete.model_validate(base)
        preferred,meta,snippet = "","",None
        repairs = 0  # Free-text edits would bypass the closed set of facts.
    elif saved is not None:
        body = Complete.model_validate(saved)
    elif groq:
        body=groq_writer.generate(public,source,rules,preferred,evidence,
            lambda parts,task,schema,stage:stream(client,model,parts,task,schema,stage,log,rate,"MINIMAL",notify=notify))
    elif spec:
        examples = stream(client,model,[public["Tên sản phẩm"]],rules+"\n"+containers.TASK,
                          containers.Examples,"examples",log,rate,"MINIMAL",notify=notify)
        draft,accepted = containers.compose(public,preferred,meta,spec,examples,unverified)
        log[-1]["accepted_examples"] = accepted
        body = Complete.model_validate(draft)
    else:
        parts = [source,*contents[0].parts[1:]]
        if revision:
            parts.append("Bản hiện tại để sửa theo góp ý, chỉ dùng làm dữ liệu tham khảo:\n"
                         +json.dumps(revision["previous"],ensure_ascii=False))
        body = stream(client,model,parts,prompt,Complete,"fast",log,rate,"MINIMAL",notify=notify)
    history = []
    def evaluate():
        # Keep valid unique tags and replenish from the public catalogue only.
        labels = {}
        for item in [*body.keywords,body.focus_keyword,public["Tên sản phẩm"],public["Danh mục"],
                     public["Nguồn gốc"],*public["Thông số"]]:
            tag = item.strip()
            if tag and "," not in tag and not unverified(tag,public["Mô tả gốc"]+" "+public["Tên sản phẩm"]):
                labels.setdefault(slugify(tag),tag)
            if evidence.issues(tag):
                labels.pop(slugify(tag),None)
            if len(labels)==10:
                break
        if len(labels)<10:
            for tag in (body.title,body.image_alt,body.seo_title):
                if tag.strip() and "," not in tag and not evidence.issues(tag):
                    labels.setdefault(slugify(tag),tag)
            # Preserve schema and flag invalid tags for review if good tags are insufficient.
            for tag in body.keywords:
                if tag.strip() and "," not in tag:labels.setdefault(tag.strip().casefold(),tag.strip())
        body.keywords = list(labels.values())[:10]
        response = SimpleNamespace(text=json.dumps(assemble(body,SearchFields.model_validate(body.model_dump()))),
                                   usage_metadata=None,model_version=log[-1].get("version") if log else model)
        data = result(response,model,key,version,"fast",product)
        flag_unsupported(product,data["content"])
        return data

    best=None
    checked={}
    claim_audit=None
    editor_error=""
    def edit(parts,instruction,schema,stage):
        # A short, self-contained verification prompt needs only the facts and candidate passages.
        prompt=instruction if stage=="verify" else rules+"\n"+instruction
        return stream(client,model,parts,prompt,schema,stage,log,rate,"MINIMAL",notify=notify)

    def assess():
        standard.polish(body,public,evidence)
        local_cleanup(body,source,public)
        fast_editor.polish(body,evidence)
        if groq and not body.seo_title.casefold().startswith(body.focus_keyword.casefold()):
            body.seo_title=body.focus_keyword[:1].upper()+body.focus_keyword[1:]
        trimmed=trim_excess(body)
        if not columns:
            fast_editor.repair_search(body,public,evidence,(low,high))
        candidate=evaluate()
        score=audit(product,candidate["content"])
        return candidate,score,trimmed

    # New Studio jobs finish verification in the same task, even with zero AI revisions.
    first_pass=getattr(log,"first_pass",False) and saved is None
    defer_edits=getattr(log,"defer_edits",False)
    inline=not first_pass and not columns and not repairs and isinstance(rate,BatchRate) and saved is None and not defer_edits
    for turn in range(repairs+1+int(inline)):
        if evidence.ambiguous_brand:
            def omit_brand(text):
                for word in evidence.ambiguous_brand:
                    text=re.sub(r"\b"+word+r"\b","",text,flags=re.I)
                return " ".join(text.split())
            for field in ("title","seo_title","short_description","image_alt","image_caption","introduction","meta_description"):
                setattr(body,field,omit_brand(getattr(body,field)))
            body.keywords=[omit_brand(t) for t in body.keywords]
            body.focus_keyword=omit_brand(body.focus_keyword) or "Sản phẩm"

            for section in body.sections:
                section.heading=omit_brand(section.heading)
                section.paragraphs=[omit_brand(t) for t in section.paragraphs]
        if preferred:
            body.focus_keyword = preferred
            if meta:
                body.meta_description = meta
        if preferred and not snippet:
            for field in ("title","seo_title","image_alt"):
                value=getattr(body,field).strip()
                if preferred.casefold() not in value.casefold():
                    continue
                if field=="seo_title" and not value.casefold().startswith(preferred.casefold()):
                    tail=re.sub(re.escape(preferred),"",value,count=1,flags=re.I).strip(" –-,:")
                    if tail and len(preferred+" – "+tail)<=60:
                        setattr(body,field,preferred+" – "+tail)
            if preferred.casefold() not in body.introduction.casefold() and preferred.casefold() in body.short_description.casefold():
                body.introduction=body.short_description
        if evidence.no_lcd and not any("lcd" in p.casefold() for s in body.sections for p in s.paragraphs):
            body.sections[-1].paragraphs[0]+=" Không dùng trên màn hình LCD."
        if snippet:
            body.focus_keyword,body.seo_title,body.meta_description=snippet
            body.title=body.seo_title
            body.short_description=body.meta_description
            body.image_alt=body.seo_title
            body.image_caption=public["Tên sản phẩm"]
            if preferred.casefold() not in body.introduction.casefold():
                body.introduction=body.meta_description
        before = sum(word_count(p) for s in body.sections for p in s.paragraphs)
        try:
            data,report,removed=assess()
        except ValueError as exc:
            if best is None:raise
            editor_error=edit_error(exc)
            break
        n=report["main_words"]
        from . import claim_review
        if (turn==0 and client is not None and not columns and not defer_edits
                and public["Mô tả gốc"].strip() and claim_review.needs_review(body,public)):
            # Verify before expanding. Never spend tokens padding an unsupported draft.
            previous=body.model_copy(deep=True)
            try:
                reviewed,changes,pending=claim_review.review(body,public,edit)
                claim_audit=dict(changes=changes,pending=pending)
                if not changes and not pending:
                    checked.update({f"{i}.{j}.{k}":p[a:b] for i,sec in enumerate(body.sections)
                                    for j,p in enumerate(sec.paragraphs)
                                    for k,(a,b) in enumerate(standard.sentence_spans(p))})
                if changes or pending:
                    notes=[f"Mục {r['section']+1} · {r['before'][:140]}" for r in pending]
                    if len(changes)>8 or any("chưa thể sửa cả mục" in r["before"] for r in pending):
                        # Only a saved article has an independent original on disk.
                        if saved is not None:
                            body=claim_review.reference(previous,public)
                            claim_audit["reference"]=True
                        notes.insert(0,"Nhiều câu thiếu nguồn. Giữ bản gốc để so sánh.")
                    else:
                        body=reviewed
                    if notify:notify("Đối chiếu",f"{len(changes)} câu đề xuất sửa · {len(pending)} cần xem lại")
                    data=evaluate()
                    report=audit(product,data["content"])
                    n=report["main_words"]
                    findings=evidence.inspect(data["content"])
                    if notes:findings["verify"]=notes
                    if changes and not notes:
                        findings["verify"]=["Đã sửa câu thiếu nguồn. Kiểm tra lại trước khi duyệt."]
                    history.append(dict(before=before,words=n,trimmed=removed,issues=list(findings)))
                    best=((),body,data,{},n,findings)
                    break
            except Exception as exc:
                body=previous
                editor_error=edit_error(exc)
                data=evaluate()
                history.append(dict(before=before,words=n,trimmed=removed,issues=["verify"]))
                best=((),body,data,{},n,{"verify":["Chưa xác minh được các câu nghi vấn."]})
                break
        if turn==0 and n<low and not defer_edits and (not first_pass or repairs) and (not columns or client is not None):
            # A bad edit, including an exhausted API budget, cannot erase the best draft.
            stages=["expand","supplement"] if n<700 and not columns else ["supplement","supplement"]
            if groq:stages=["supplement"]*2
            if first_pass:stages=["supplement"]
            for stage in stages:
                if n>=low:break
                previous=body.model_copy(deep=True)
                if notify:notify("Biên tập",f"{n} từ · còn thiếu {low-n} từ")
                try:
                    if groq:
                        groq_writer.extend(body,n,source,edit)
                    elif stage=="expand":
                        rewritten=edit([source,Article.model_validate(body.model_dump()).model_dump_json()],
                            BODY+f"\nBản hiện có {n} từ. Viết đủ 6 mục mới. Giữ cụm chính và đối chiếu nguồn đầu tiên.",
                            Article,stage)
                        if rewritten.focus_keyword.casefold()!=body.focus_keyword.casefold():
                            continue
                        body.sections=rewritten.sections
                        body.review_reason=rewritten.review_reason or body.review_reason
                    else:
                        fast_editor.additions(body,n,json.dumps(row,ensure_ascii=False) if columns else source,
                                              evidence,edit,unverified,strict=bool(columns))
                    new,score,trimmed=assess()
                    def rank(item,metrics):
                        return fast_editor.quality(metrics,evidence.inspect(item["content"]),[])
                    if rank(new,score)>rank(data,report):
                        data,report,removed=new,score,trimmed
                        n=report["main_words"]
                    else:
                        body=previous
                except Exception as exc:
                    body=previous
                    editor_error=edit_error(exc)
                    if notify:notify("Cần kiểm tra",f"Giữ bản {n} từ · {editor_error}")
                    break
        focus = body.focus_keyword
        todo = {}
        def request(field,value,reason):
            todo.setdefault(field,[value,[]])[1].append(reason)

        def check(field,value):
            for issue in evidence.field_issues(field,value):
                request(field,value,issue+". Đối chiếu nguồn hoặc bỏ ý này.")
            if unverified(value,public["Mô tả gốc"]+" "+public["Tên sản phẩm"]):
                request(field,value,"Bỏ khẳng định hay số đo thiếu nguồn, viết lại dựa trên dữ kiện gốc.")
            if field!="meta_description" and any(word_count(t)>20 for t in re.split(r"(?<=[.!?…])\s+",value)):
                request(field,value,"Tách câu dài, mỗi câu 10–16 từ.")
            for pat in (r"xếp chồng",r"ngăn (?:đông|đá)",r"lò vi sóng",r"máy rửa",r"chống (?:tràn|rò)",
                        r"bên hông",r"trên nắp",r"chính hãng",r"khử mùi",r"giữ (?:độ )?tươi",r"không (?:bám|ám) mùi"):
                if re.search(pat,value,re.I) and not re.search(pat,source,re.I):
                    request(field,value,"Bỏ ý thiếu nguồn: "+pat)
        if phrase_words(focus)<4:
            request("focus_keyword",focus,"Chọn 4–7 từ trong tên sản phẩm, dùng dữ kiện nguồn.")
        for k in ("title","seo_title","meta_description","short_description","image_alt","image_caption","introduction"):
            v = getattr(body,k)
            check(k,v)
            if k!="image_caption" and focus.casefold() not in v.casefold():
                request(k,v,"Thêm nguyên cụm chính.")
        if not 140<=report["meta_chars"]<=155:
            request("meta_description",body.meta_description,f'Hiện {report["meta_chars"]} ký tự, cần 145–150 ký tự.')
        if not 20<=report["short_words"]<=49:
            request("short_description",body.short_description,"Viết 25–35 từ.")
        if not body.seo_title.casefold().startswith(focus.casefold()) or not 50<=len(body.seo_title)<=60:
            request("seo_title",body.seo_title,"Mở đầu bằng cụm chính, dài 50–60 ký tự.")
        heads = report["headings_with_keyword"]
        target = report["heading_target"]
        dist = report["sections_with_keyword"]
        sizes = []
        for i,s in enumerate(body.sections):
            check(f"h{i}",s.heading)
            has = focus.casefold() in s.heading.casefold()
            if (heads<target and not has) or (heads>target and has):
                request(f"h{i}",s.heading,"Bỏ cụm chính." if has else "Thêm cụm chính.")
                heads += -1 if has else 1
            if dist<3 and focus.casefold() not in " ".join(s.paragraphs).casefold():
                request(f"{i}.0",s.paragraphs[0],"Thêm cụm chính.")
                dist += 1
            seen_origins=set()
            for j,v in enumerate(s.paragraphs):
                places=evidence.origins(normal(v))
                if places and places<=seen_origins and len(s.paragraphs)>1:
                    request(f"{i}.{j}",v,"Tránh lặp nơi sản xuất, chỉ nêu chi tiết khác có nguồn.")
                seen_origins.update(places)
                check(f"{i}.{j}",v)
            sizes.append((sum(map(word_count,s.paragraphs)),i))
        # Restore specific missing evidence alongside normal SEO edits.
        prose=normal(" ".join(p for section in body.sections for p in section.paragraphs))
        for term in ("chống thấm nước và dầu","tủ đông","chất tẩy rửa nhẹ","dùng 1 lần"):
            if term in evidence.source and term not in prose:
                para=body.sections[1].paragraphs[0]
                request("1.0",para,"Bổ sung chi tiết từ nguồn nếu phù hợp: "+term+". Giữ nguyên giới hạn sử dụng.")
        if n>high:
            excess=n-high
            for size,i in sorted(sizes,reverse=True):
                section=body.sections[i]
                j=max(range(len(section.paragraphs)),key=lambda j:word_count(section.paragraphs[j]))
                paragraph=section.paragraphs[j]
                request(f"{i}.{j}",paragraph,"Rút gọn còn 25 từ, chỉ giữ thông tin có nguồn.")
                excess-=max(0,word_count(paragraph)-25)
                if excess<=0:break
        findings=evidence.inspect(data["content"])
        sentence_targets={}
        # Recheck only new or changed passages, with a separate source-only prompt.
        if client is not None and not columns and defer_edits:
            findings["verify"]=["Đã lưu bản nháp, chờ đối chiếu dữ kiện ở hàng sửa."]
        if client is not None and not columns and not defer_edits and low<=n<=high:
            fields={k:getattr(body,k) for k in ("title","seo_title","meta_description","short_description",
                    "image_alt","image_caption","introduction")}
            for i,section in enumerate(body.sections):
                fields[f"h{i}"]=section.heading
                fields.update({f"{i}.{j}":v for j,v in enumerate(section.paragraphs)})
            fields.update({f"tag{i}":v for i,v in enumerate(body.keywords)})
            if not columns:
                # Use stable positions within this assessment. Keep metadata as whole fields.
                for key in tuple(fields):
                    if not re.fullmatch(r"\d+\.\d+",key):
                        continue
                    paragraph=fields.pop(key)
                    for index,(start,end) in enumerate(standard.sentence_spans(paragraph)):
                        sentence_id=f"{key}.{index}"
                        fields[sentence_id]=paragraph[start:end]
                        sentence_targets[sentence_id]=(key,start,end)
            changed={k:v for k,v in fields.items() if checked.get(k)!=v}
            local_rejections={k for k,v in changed.items() if standard.unsupported_claim(v,standard.source_text(public))}
            if changed:
                try:
                    ids={f"s{i}":k for i,k in enumerate(changed)} if groq else {k:k for k in changed}
                    payload={i:changed[k] for i,k in ids.items()}
                    verification=stream(client,model,[source,json.dumps(payload,ensure_ascii=False,separators=(",",":"))],
                        column_writer.VERIFY+" Trả nguyên khóa từ JSON, giữ cả tiền tố chữ và số, không trả câu văn. Nguồn đầu tiên là dữ kiện duy nhất. Chỉ trả ID có trong văn bản thứ hai. "
                        "Không bác bỏ ví dụ giả định hoặc gợi ý so sánh nếu không thêm thuộc tính.",
                        fast_editor.Review,"verify",log,rate,"MINIMAL",notify=notify)
                    if set(verification.rejected)-ids.keys():
                        raise ValueError("Mã đoạn không hợp lệ")
                    rejected={ids[i] for i in verification.rejected}|local_rejections
                    checked.update({k:v for k,v in changed.items() if k not in rejected})
                    for k in sorted(rejected):
                        if k in sentence_targets:
                            parent,_,_=sentence_targets[k]
                            todo.pop(parent,None)
                        request(k,fields[k],"Bỏ suy diễn. Thay bằng dữ kiện gốc hoặc câu hỏi trung lập, giữ độ dài.")
                    if rejected:
                        findings["verify"]=sorted(rejected)
                except Exception as exc:
                    editor_error="AI trả mã đoạn không hợp lệ khi đối chiếu nguồn" if str(exc)=="Mã đoạn không hợp lệ" else edit_error(exc)
                    findings["verify"]=["Chưa đối chiếu được bản mới với nguồn"]
        history.append(dict(before=before,words=n,trimmed=removed,issues=list(todo)))
        quality=fast_editor.quality(report,findings,todo)
        if best is None or quality>=best[0]:
            best=(quality,body.model_copy(deep=True),data,dict(todo),n,findings)
        if n<low and not saved:break
        if groq and n<low and saved:
            findings["verify"]=["Chưa đối chiếu vì bài còn thiếu độ dài."]
            break
        if editor_error and "verify" in findings:break
        if inline and turn==0:
            critical=any(passed is False and not label.startswith("GTIN")
                         for label,passed in report["checks"].items())
            critical=critical or bool(findings.keys()-{"source"})
            if not critical:break
        if turn<repairs+int(inline) and groq and findings.get("verify") and set(findings["verify"])<=sentence_targets.keys():
            cuts={}
            for field in findings["verify"]:
                key,start,end=sentence_targets[field]
                cuts.setdefault(key,[]).append((start,end))
            if n-sum(word_count(fields[k]) for k in findings["verify"])>=low+5:
                for key,ranges in cuts.items():
                    i,j=map(int,key.split("."))
                    value=body.sections[i].paragraphs[j]
                    for start,end in sorted(ranges,reverse=True):
                        value=value[:start]+value[end:]
                    body.sections[i].paragraphs[j]=" ".join(value.split())
                continue
        if groq and not findings and not editorial_issues(product,data) and set(todo)=={"seo_title"}:
            break
        if not todo or turn==repairs+int(inline):
            break
        try:
            batch=todo
            if model.startswith("groq:"):
                # Bound each JSON response. Re-evaluate remaining issues on the next pass.
                batch={}
                chars=0
                for field in sorted(todo,key=lambda k:0 if k in sentence_targets else 1 if k in ("meta_description","short_description") else 2):
                    size=len(str(todo[field][0]))
                    if batch and (len(batch)>=8 or chars+size>1250):continue
                    batch[field]=todo[field]
                    chars+=size
            patch = stream(client,model,[source,focus,json.dumps(batch,ensure_ascii=False,separators=(",",":"))],
                           "Đối chiếu theo nguồn đầu tiên. Giữ nguyên cụm chính trong phần có cụm. "
                           "Chỉ trả id và văn bản mới cho các trường cần sửa. "
                           "ID có ba phần là đúng một câu. Đổi câu thiếu căn cứ thành câu có nguồn hoặc lời khuyên trung lập. "
                           "Không thêm giá hay quảng cáo. Với thân bài, mỗi câu tối đa 20 từ và giữ độ dài gần bản gốc. "
                           "Nếu có ID meta_description, dùng nguyên cụm chính và đúng 140–155 ký tự. "
                           "Nếu có ID short_description, dùng nguyên cụm chính và đúng 20–49 từ. "
                           "Với đoạn chỉ thiếu cụm chính, thay một cách gọi sản phẩm bằng cụm chính, giữ nguyên các câu còn lại.",
                           Patches,"patch",log,rate,log[-1]["level"] if log else "MINIMAL",notify=notify)
            changes = {e.id:e.text.strip() for e in patch.edits}
            # Keep edits local and avoid shortening an otherwise complete article.
            # Accept a safe subset. Unresolved fields are checked again on the next pass.
            changes={k:v for k,v in changes.items() if k in batch and v and not evidence.field_issues(k,v) and not unverified(v,source) and not re.search(r"[<>]|https?://|\{\{",v)}
            for field,valid in (("meta_description",lambda v:140<=len(v)<=155),
                                ("short_description",lambda v:20<=len(v.split())<=49)):
                if field in changes and (not valid(changes[field]) or focus.casefold() not in changes[field].casefold()):
                    del changes[field]
            if not changes:
                editor_error="AI không trả bản sửa hợp lệ cho các mục đã yêu cầu."
                break
            # Prefer verified sentence edits to a competing request to change a whole paragraph.
            # Apply right to left so the offsets of earlier sentences remain valid.
            localized={}
            for field,value in changes.items():
                if field in sentence_targets:
                    key,start,end=sentence_targets[field]
                    if (standard.safe_text(value,standard.source_text(public),evidence)
                            and groq_writer.usable(value)
                            and all(word_count(value[a:b])<=20 for a,b in standard.sentence_spans(value))):
                        if not re.search(r'[.!?…]["”’)]*$',value):
                            value+="."
                        localized.setdefault(key,[]).append((start,end,value))
            for key,edits in localized.items():
                i,j=map(int,key.split("."))
                paragraph=body.sections[i].paragraphs[j]
                updated=paragraph
                for start,end,value in sorted(edits,reverse=True):
                    updated=updated[:start]+value+updated[end:]
                delta=word_count(updated)-word_count(paragraph)
                if not low<=n<=high or low<=n+delta<=high:
                    n+=delta
                    body.sections[i].paragraphs[j]=updated
            for field,value in changes.items():
                if field in sentence_targets or field in localized:
                    continue
                if "." in field:
                    i,j = map(int,field.split("."))
                    delta=word_count(value)-word_count(body.sections[i].paragraphs[j])
                    if low<=n<=high and not low<=n+delta<=high:
                        continue
                    n+=delta
                    body.sections[i].paragraphs[j:j+1] = [value]
                elif field.startswith("tag"):
                    body.keywords[int(field[3:])]=value
                elif re.fullmatch(r"h\d",field):
                    body.sections[int(field[1])].heading = value
                else:
                    setattr(body,field,value)
        except Exception as exc:
            editor_error = edit_error(exc)
            break
    _,body,data,todo,n,findings=best
    if claim_audit:data["claim_audit"]=claim_audit
    if editor_error:data["rewrite_error"]=editor_error
    final_checks=audit(product,data["content"])["checks"]
    for label,passed in final_checks.items():
        if passed is False and not label.startswith("GTIN"):
            todo.setdefault(label,"SEO chưa đạt")
    if phrase_words(body.focus_keyword)<4:
        todo["focus_keyword"] = "Cụm chính cần ít nhất 4 từ"
    if any(unverified(tag,public["Mô tả gốc"]+" "+public["Tên sản phẩm"]) for tag in body.keywords):
        todo["keywords"] = "Từ khóa thiếu nguồn"
    if column_verify_failed:
        findings["verify"]=["Chưa đối chiếu được bản nháp theo cột. Đã giữ bản xem trước."]
    data["fact_check"]=findings
    if findings.get("verify"):
        # Resolve IDs against the chosen snapshot, not the last attempted edit.
        for index,ref in enumerate(findings["verify"]):
            if re.fullmatch(r"\d+\.\d+\.\d+",ref):
                i,j,k=map(int,ref.split("."))
                value=body.sections[i].paragraphs[j]
                start,end=standard.sentence_spans(value)[k]
                findings["verify"][index]=f"Mục {i+1}, đoạn {j+1} · {value[start:end][:150]}"
    if findings:
        content=data["content"]
        content["requires_review"]=True
        content["review_reason"]+=" "+" · ".join(f"{k}: {', '.join(v)}" for k,v in findings.items())
    if todo:
        content = data["content"]
        content["requires_review"] = True
        content["review_reason"] += f" Kiểm tra lại {n} từ, các mục: "+", ".join(todo)
    if "Nghiên cứu ảnh" in product and not public["Mô tả gốc"]:
        data["content"]["requires_review"]=True
        data["content"]["review_reason"]+=" Chỉ có tên sản phẩm. Đọc lại nội dung trước khi đăng."
    if columns:
        data["column_plan"]=dict(angle=angle,rejected=blocked)
    elif product.get("Dữ liệu cột") and not product.get("Mô tả sản phẩm"):
        data["content"]["requires_review"]=True
        data["content"]["review_reason"]+=" Dữ liệu cột ít, cần đối chiếu các nhận định với dòng gốc."
    layout=standard.layout_issues(data["content"])
    if layout:
        data["content"]["requires_review"]=True
        for issue in layout:
            if issue not in data["content"]["review_reason"]:
                data["content"]["review_reason"]+=" "+issue
    if not first_pass and not columns and isinstance(rate,BatchRate) and (repairs==0 or (groq and saved is not None)) and (todo or findings or layout):
        data["repair_body"]=body.model_dump()
    if groq:data["writer"]=groq_writer.VERSION

    data.update(calls=log,attempts=history,usage={k:sum(e.get("usage",{}).get(k) or 0 for e in log)
                                               for k in ("input","output","thinking","total")})
    return data
