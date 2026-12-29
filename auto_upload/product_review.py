"""Diagnostics calculated from current article data, never from stale review prose."""
import re
from html import unescape

from auto_upload.content.gemini_content import slugify
from auto_upload.content.seo_checks import audit,normalize_sections,MIN_WORDS,MAX_WORDS
from auto_upload.content.seo_v8 import phrase_words

LABELS={
    "WORD_COUNT_LOW":"Thiếu từ","WORD_COUNT_HIGH":"Dài quá mức",
    "KEYWORD_DISTRIBUTION":"Phân bố từ khóa","KEYWORD_HEADING":"Từ khóa ở tiêu đề phụ",
    "KEYWORD_LENGTH":"Độ dài từ khóa","META_LENGTH":"Độ dài meta","TAG_COUNT":"Thẻ sản phẩm",
    "LONG_SENTENCE":"Câu dài","DUPLICATE_CONTENT":"Nội dung trùng",
    "UNSUPPORTED_CLAIM":"Thiếu căn cứ","SOURCE_CONFLICT":"Cần xác minh nguồn",
    "MISSING_PRICE":"Thiếu giá","MISSING_GTIN":"Thiếu GTIN","SEO":"SEO khác",
    "API_429":"Hạn mức API","API_503":"Dịch vụ bận","TIMEOUT":"Quá thời gian",
    "TECHNICAL":"Lỗi xử lý","MISSING_IMAGE":"Thiếu ảnh"
}


def issue(code,text,action,fragment="",level="edit"):
    return dict(code=code,text=text,action=action,fragment=fragment,level=level)


def length_issue(n):
    if n<MIN_WORDS:
        return issue("WORD_COUNT_LOW",f"Thiếu {MIN_WORDS-n} từ · hiện có {n}",
                     "Bổ sung theo nguồn để đạt 1.000–1.200 từ. Nếu thiếu căn cứ, yêu cầu thêm dữ kiện.")
    if n>MAX_WORDS:
        return issue("WORD_COUNT_HIGH",f"Thừa {n-MAX_WORDS} từ · hiện có {n}","Rút gọn câu lặp, giữ dữ kiện.")


def failure(message):
    m=re.search(r"([\d.]+)/1\.000 từ",message)
    if m and (item:=length_issue(int(m[1].replace(".","") or 0))):return item
    for token,code,action in [("429","API_429","Kiểm tra hạn mức trước khi thử lại."),
                              ("503","API_503","Thử lại sau hoặc chọn model dự phòng."),
                              ("timeout","TIMEOUT","Thử lại từ bản đã lưu."),
                              ("120 giây","TIMEOUT","Tiếp tục từ bản đã lưu.")]:
        if token in message.lower():return issue(code,message[:220],action,level="system")
    return issue("TECHNICAL",message[:220],"Xem lịch sử xử lý và kiểm tra cấu hình.",level="system")


def passages(html):
    for i,part in enumerate(re.split(r"<h3>.*?</h3>",normalize_sections(html),flags=re.S)[2:]):
        paragraphs=re.findall(r"<p>(.*?)</p>",part,re.S)
        for j,p in enumerate(p for p in paragraphs if "{{IMAGE_" not in p):
            yield f"{i}.{j}"," ".join(unescape(re.sub("<[^>]+>","",p)).split())


def diagnose(product,article=None,*,price=None,error="",duplicates=(),flags=()):
    issues=[]
    if error:issues.append(failure(error))
    if article:
        c=article["content"]
        report=audit(product,c)
        targets={
            "Phân bố từ khóa trong phần chính":("KEYWORD_DISTRIBUTION",f'{report["sections_with_keyword"]}/3 mục tối thiểu',"Dùng nguyên cụm chính tự nhiên trong ít nhất ba mục."),
            "Từ khóa trong tiêu đề phụ":("KEYWORD_HEADING",f'{report["headings_with_keyword"]}/{report["heading_count"]} tiêu đề chứa cụm chính',f'Dùng cụm chính trong {report["heading_target"]} tiêu đề phụ.'),
            "Độ dài cụm từ khóa":("KEYWORD_LENGTH",f'{phrase_words(c["focus_keyword"])} từ',"Chọn cụm chính từ 4 từ trở lên."),
            "Độ dài mô tả meta":("META_LENGTH",f'{report["meta_chars"]} ký tự',"Viết mô tả meta 140–155 ký tự."),
        }
        if item:=length_issue(report["main_words"]):issues.append(item)
        for label,ok in report["checks"].items():
            if ok is not False or label.startswith(("GTIN","Độ dài nội dung")):continue
            if label in targets:
                code,value,action=targets[label]
                issues.append(issue(code,LABELS[code]+" · "+value,action))
            elif label in ("SKU","Ảnh sản phẩm và ba vị trí ảnh"):
                issues.append(issue("SOURCE_CONFLICT" if label=="SKU" else "MISSING_IMAGE",label,"Kiểm tra dữ liệu gốc.",level="source"))
            else:issues.append(issue("SEO",label,"Điều chỉnh trường này theo cụm từ khóa chính."))
        tags=len({slugify(t) for t in c["keywords"]}-{""})
        if tags!=10:issues.append(issue("TAG_COUNT",f"{tags}/10 thẻ khác nhau","Dùng 10 thẻ riêng biệt đúng nguồn."))
        paras=dict(passages(c["content_html"]))
        key=" ".join(c["focus_keyword"].casefold().split())
        for item in issues:
            if item["code"]=="KEYWORD_DISTRIBUTION":
                item["fragment"]=next((p for ref,p in paras.items() if ref.endswith(".0") and key not in p.casefold()),"")
            if item["code"]=="KEYWORD_HEADING":
                headings=re.findall(r"<h3>(.*?)</h3>",normalize_sections(c["content_html"]),re.S)[1:]
                missing=report["headings_with_keyword"]<report["heading_target"]
                item["fragment"]=next((unescape(h) for h in headings if (key not in h.casefold())==missing),"")
        for key,p in paras.items():
            for number,sentence in enumerate(re.split(r"(?<=[.!?…])\s+",p),1):
                count=len(re.findall(r"\w+",sentence))
                if count>20:
                    i,j=map(int,key.split("."))
                    issues.append(issue("LONG_SENTENCE",f"Mục {i+1}, đoạn {j+1}, câu {number} · {count} từ","Tách câu, giữ nguyên ý.",sentence))
        for key,values in article.get("fact_check",{}).items():
            for value in values:
                if key=="source":
                    issues.append(issue("SOURCE_CONFLICT",str(value),"Đối chiếu nguồn trước khi viết.",level="source"))
                else:
                    ref=value if key=="verify" else key
                    text=paras.get(ref,"")
                    match=re.fullmatch(r"(\d+\.\d+)\.(\d+)",ref)
                    if match:
                        from auto_upload.content.editorial_standard import sentence_spans
                        paragraph=paras.get(match[1],"")
                        offsets=sentence_spans(paragraph)
                        number=int(match[2])
                        if number<len(offsets):
                            a,b=offsets[number]
                            text=paragraph[a:b]
                    issues.append(issue("UNSUPPORTED_CLAIM","Cần đối chiếu · "+(text[:85] or str(value)),
                                        "Bỏ nhận định nếu nguồn không xác nhận.",text))
        if report["checks"]["GTIN có nguồn và đúng số kiểm tra"] is False:
            issues.append(issue("MISSING_GTIN","Chưa có mã vạch hợp lệ","Chỉ bổ sung nếu có nguồn xác nhận.",level="source"))
    for msg in duplicates:issues.append(issue("DUPLICATE_CONTENT",str(msg),"Đổi góc viết hoặc cụm từ khóa để phân biệt sản phẩm."))
    for msg in flags:
        if msg not in duplicates:issues.append(issue("SOURCE_CONFLICT",str(msg),"Kiểm tra dữ liệu gốc.",level="source"))
    if not (price or (product.get("Giá quy đổi (VND)") or {}).get("Giá bán lẻ đề xuất")):
        issues.append(issue("MISSING_PRICE","Chưa có giá bán lẻ","Nhập giá trước khi đăng.",level="source"))
    return issues


def journal(path):
    return path.with_name(path.stem+"_review.json")


def load(path):
    import json
    file=journal(path)
    return json.loads(file.read_text("utf8")) if file.exists() else {"events":[]}


def record(path,product,article=None,error="",stage="Lưu bài"):
    from datetime import datetime
    from auto_upload.automation import digest,write_record
    data=load(path)
    events=data["events"]
    issues=[failure(error)] if error else diagnose(product,article)
    active=sorted({i["code"] for i in issues})
    before=next((x for x in reversed(events) if x.get("version")),{})
    version=""
    if article:
        version=digest(article)
        if events and events[-1].get("version")==version:return
    report=audit(product,article["content"]) if article else {}
    events.append(dict(at=datetime.now().astimezone().isoformat(timespec="seconds"),stage=stage,
        version=version,codes=active,issues=list(dict.fromkeys(i["text"] for i in issues)),
        resolved=sorted(set(before.get("codes",[]))-set(active)) if article else [],
        words=report.get("main_words"),score=sum(v is True for v in report.get("checks",{}).values()),
        model=(article or {}).get("model",""),tokens=((article or {}).get("usage") or {}).get("total")))
    data["sku"]=product.get("Mã sản phẩm")
    write_record(journal(path),data)


def archive(path,article):
    from auto_upload.automation import digest,write_record
    write_record(path.parent/(path.stem+"_versions")/(digest(article)+".json"),article)


def record_error(row,message,stage):
    from auto_upload.automation import read,digest
    try:
        path=row["path"]
        product=read(path)
        if digest(product)==row["source"]:record(path,product,error=message,stage=stage)
    except (KeyError,OSError,ValueError):
        # SQLite also records the error if the product file or disk is unavailable.
        return


def scopes(path,product,root=None):
    root=root or next((p for p in path.parents if (p/"metadata.json").exists()),path.parent)
    return (path.with_name(path.stem+"_notes.json"),root/"editorial_notes.json",product.get("Tiêu đề bảng") or "Khác")


def notes(path,product,root=None):
    from auto_upload.automation import read
    local,shared,group=scopes(path,product,root)
    common=read(shared) if shared.exists() else {}
    single=read(local) if local.exists() else {}
    return [single.get("note",""),common.get("groups",{}).get(group,""),common.get("project",""),single.get("facts","")]


def save_notes(path,product,values,root=None):
    from auto_upload.automation import read,write_record
    from auto_upload.content.gemini_content import check_public
    for value in values:
        if not isinstance(value,str) or len(value)>2000:raise ValueError("Mỗi ô tối đa 2.000 ký tự.")
        check_public(value)
    local,shared,group=scopes(path,product,root)
    common=read(shared) if shared.exists() else {}
    previous=notes(path,product,root)
    if previous[1:3]!=values[1:3]:
        common.setdefault("groups",{})[group]=values[1]
        common["project"]=values[2]
        write_record(shared,common)
    if previous[0]!=values[0] or previous[3]!=values[3]:
        write_record(local,dict(note=values[0],facts=values[3]))


def context(path,product):
    from auto_upload.content.gemini_content import check_public
    single,group,project,facts=notes(path,product)
    for text in (single,group,project,facts):check_public(text)
    events=load(path)["events"]
    codes=next((e["codes"] for e in reversed(events) if e["version"]),[])
    history=[LABELS[k] for k in codes if k in LABELS and not k.startswith("MISSING")]
    lines=[label+" · "+text for label,text in (("Dự án",project),("Nhóm",group),("Sản phẩm",single)) if text]
    if events and not events[-1].get("version"):
        history.extend(LABELS[k] for k in events[-1]["codes"] if k in LABELS and k.startswith("WORD_COUNT"))
    if history:lines.append("Kiểm tra lại các lỗi lần trước · "+", ".join(history))
    if facts:
        desc=(product.get("Mô tả sản phẩm") or "")+"\nDữ kiện người dùng xác nhận · "+facts
        product={**product,"Mô tả sản phẩm":desc}
    return product,("\nGhi chú biên tập. Không thay đổi dữ kiện gốc.\n"+"\n".join(lines)) if lines else ""


def targets(content,problem):
    """Return plain editable fields and positions in the original HTML."""
    html=content["content_html"]
    code=problem["code"]
    fields={}
    spans={}
    section=-1
    focus=content["focus_keyword"].casefold()
    headings=[]
    sections={}
    for m in re.finditer(r"<(h3|p)>(.*?)</\1>",html,re.S):
        kind,raw=m.groups()
        if kind=="h3":section+=1
        if "{{IMAGE_" in raw or "<" in raw or not raw.strip():continue
        key="part"+str(m.start())
        text=unescape(raw)
        spans[key]=m.span(2)
        if section>0 and kind=="h3":headings.append((key,text))
        elif section>0:sections.setdefault(section,[]).append((key,text))
        if kind=="p" and problem.get("fragment") and problem["fragment"] in text and code in ("LONG_SENTENCE","UNSUPPORTED_CLAIM"):
            from html import escape
            fragment=problem["fragment"]
            encoded=escape(fragment)
            offset=raw.find(encoded)
            if offset>=0 and raw.count(encoded)==1:
                spans[key]=(m.start(2)+offset,m.start(2)+offset+len(encoded))
                fields[key]=fragment
            else:
                fields[key]=text
            break
        if code=="SEO" and "giới thiệu" in problem["text"] and section==0 and kind=="p":fields[key]=text
    if code=="KEYWORD_DISTRIBUTION":
        missing=[v for v in sections.values() if all(focus not in t.casefold() for _,t in v)]
        fields.update(v[0] for v in missing[:max(0,3-len(sections)+len(missing))])
    if code=="KEYWORD_HEADING":
        from auto_upload.content.seo_v8 import heading_target
        delta=heading_target(len(headings))-sum(focus in t.casefold() for _,t in headings)
        fields.update([(k,t) for k,t in headings if (focus in t.casefold())==(delta<0)][:abs(delta)])
    if code in ("WORD_COUNT_LOW","WORD_COUNT_HIGH"):
        for v in sections.values():
            k,t=max(v,key=lambda x:len(x[1]))
            fields[k]=t
    if code=="META_LENGTH":fields["meta_description"]=content["meta_description"]
    if code=="KEYWORD_LENGTH":fields["focus_keyword"]=content["focus_keyword"]
    if code=="TAG_COUNT":fields.update({f"tag{i}":v for i,v in enumerate(content["keywords"])})
    if code=="SEO":
        for text,k in [("ALT","image_alt"),("mô tả meta","meta_description"),("Mô tả ngắn","short_description"),
                       ("Tên sản phẩm","title"),("tiêu đề SEO","seo_title"),("slug","slug")]:
            if text in problem["text"]:fields[k]=content[k]
    return fields,spans


def scoped_edits(fields,proposals):
    """Ignore unrelated fields, never infer a target from the order of edits."""
    accepted={}
    conflicts=set()
    for edit in proposals:
        key=edit.id.strip()
        if key not in fields and key.isdecimal() and "part"+key in fields:
            key="part"+key
        text=edit.text.strip()
        if key not in fields or not text or re.search(r"<|>|\{\{|https?://",text,re.I):
            continue
        if key in accepted and accepted[key]!=text:
            conflicts.add(key)
        accepted[key]=text
    return {k:v for k,v in accepted.items() if k not in conflicts and v!=fields[k].strip()}


def patch_article(path,product,row,client,rate,model,fallback,notify):
    import json
    from copy import deepcopy
    from html import escape
    from auto_upload.automation import read,sidecar,save,digest,pending_preview
    from auto_upload.content.gemini_content import public_data,validate
    from auto_upload.content.optimized_writer import CallLog,stream,Patches
    from auto_upload.content.fast_editor import Review
    from auto_upload.content.column_writer import VERIFY
    from auto_upload.content.seo_checks import editorial_issues
    from auto_upload.content.fact_guard import Evidence
    def latest():
        return pending_preview(path,product) if row.get("pending_edit") else read(sidecar(path))
    old=latest()
    if not old or digest(old)!=row["edit_hash"] or old.get("source")!=digest(product):
        raise ValueError("Bản cần sửa đã thay đổi.")
    problem=row["edit_issue"]
    c=deepcopy(old["content"])
    fields,spans=targets(c,problem)
    if not fields:raise ValueError("Chưa định vị được đoạn. Chọn Góp ý hoặc Viết lại.")
    enriched,notes=context(path,product)
    facts=public_data(enriched)
    source=json.dumps({k:facts[k] for k in ("Tên sản phẩm","Mô tả gốc","Thông số","Nguồn gốc","Thương hiệu")},ensure_ascii=False)
    log=CallLog(fallback,notify)
    from auto_upload.content.editorial_standard import RULES, VERSION
    instruction=(RULES+"\nChỉ sửa các trường được gửi, trả id và văn bản thuần tiếng Việt. Không thêm dữ kiện. "
                 "Giữ nguyên độ dài nếu không yêu cầu thay đổi. Không thêm URL, HTML. "+problem["text"]+". "+problem["action"]+notes)
    instruction+=" Chỉ dùng các id sau, giữ nguyên chữ và số: "+", ".join(fields)+". Không trả các mục không thay đổi."
    patch=stream(client,model,[source,c["focus_keyword"],json.dumps(fields,ensure_ascii=False)],
                 instruction,Patches,"patch",log,rate,notify=notify)
    edits=scoped_edits(fields,patch.edits)
    if not edits:
        return "Cần kiểm tra · AI chưa sửa đúng mục “"+problem["text"]+"”. Đã giữ bài. Mở Sửa bài để chỉnh trực tiếp."
    html=c["content_html"]
    for key,value in sorted(edits.items(),key=lambda kv:spans.get(kv[0],(-1,))[0],reverse=True):
        if key in spans:
            a,b=spans[key]
            html=html[:a]+escape(value)+html[b:]
        elif key.startswith("tag"):c["keywords"][int(key[3:])]=value
        else:c[key]=value
    c["content_html"]=html
    c=validate(json.dumps(c))
    data=deepcopy(old)
    data["content"]=c
    data.pop("repair_body",None)
    data.pop("previous",None)
    data.pop("normalized_v8",None)
    if digest(c)==digest(old["content"]):raise ValueError("AI chưa thay đổi nội dung.")
    verdict=stream(client,model,[source,json.dumps(edits,ensure_ascii=False)],VERIFY,Review,"verify",log,rate,notify=notify)
    before=audit(product,old["content"])
    after=audit(product,c)
    guard=Evidence(source)
    bad=guard.inspect(c)
    for k,v in (old.get("fact_check") or {}).items():
        if k=="verify":bad[k]=v
    if verdict.rejected:bad["verify"]=list(verdict.rejected)
    data["fact_check"]=bad
    data["editorial_standard"]=VERSION
    data["editorial_blocks"]=editorial_issues(enriched,data)
    lost=any(v is True and after["checks"][k] is False for k,v in before["checks"].items())
    prior=guard.inspect(old["content"])
    regression=bool(lost or verdict.rejected or any(set(v)-set(prior.get(k,[]))-set(old.get("fact_check",{}).get(k,[]))
                                                   for k,v in bad.items()))
    if regression:
        data["editorial_blocks"].append("Kiểm tra lại thay đổi")
    c["requires_review"]=True
    c["review_reason"]="Đã sửa theo góp ý · "+problem["text"]
    data.update(key="patch-"+digest(c),model=model,calls=list(log),attempts=[],usage={
        k:sum(x.get("usage",{}).get(k) or 0 for x in log) for k in ("input","output","thinking","total")})
    if digest(latest())!=row["edit_hash"] or digest(read(path))!=digest(product):
        raise ValueError("Bản gốc đã thay đổi, dừng lưu.")
    remaining=diagnose(product,data)
    unresolved=any(x["code"]==problem["code"] and
                   (x["fragment"]==problem.get("fragment") if problem["code"]=="LONG_SENTENCE" else x["text"]==problem["text"])
                   for x in remaining)
    if regression or unresolved:
        data["editorial_blocks"].append("Đề xuất cần đối chiếu")
        archive(path,data)
        record(path,product,data,stage="Đề xuất chưa đạt")
        return "Cần kiểm tra · giữ bài hiện tại, xem đề xuất trong lịch sử"
    save(path,product,data)
    return "Cần kiểm tra · đã lưu bản sửa một phần" if data["editorial_blocks"] else "Đã sửa · cần duyệt lại"


def versions(path,product):
    from auto_upload.automation import digest,read
    from auto_upload.content.gemini_content import validate
    import json
    source=digest(product)
    for f in sorted((path.parent/(path.stem+"_versions")).glob("*.json"),key=lambda x:x.stat().st_mtime,reverse=True):
        try:
            value=read(f)
            if not isinstance(value,dict) or value.get("source")!=source:continue
            validate(json.dumps(value["content"]))
            yield f,value
        except (KeyError,ValueError,TypeError,OSError):continue


def compare(before,after):
    from difflib import SequenceMatcher
    from html import escape
    def lines(content):
        base=[f"{k} · {content.get(k,'')}" for k in ("title","focus_keyword","seo_title","slug","short_description",
             "meta_description","image_alt","keywords_csv")]
        return base+[unescape(re.sub("<[^>]*>","",s)) for s in re.split(r"</(?:h3|p)>",content["content_html"]) if s.strip()]
    a,b=lines(before),lines(after)
    result=[]
    for kind,i,j,x,y in SequenceMatcher(None,a,b,autojunk=False).get_opcodes():
        if kind=="equal":continue
        for title,color,items in [("Đang xem","#9b2837",a[i:j]),("Phiên bản đã chọn","#00694f",b[x:y])]:
            if items:result.append(f'<p style="color:{color}"><b>{title}</b><br>'+ "<br>".join(map(escape,items))+"</p>")
    return "".join(result) or "Nội dung giống nhau."
