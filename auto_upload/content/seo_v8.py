"""Shared presentation and editorial rules for product descriptions."""
from html import escape
import re


def titled_body(title,body):
    lead="<p>"+escape(title.strip())+"</p>"
    body=body.lstrip()
    while body.startswith(lead):
        body=body[len(lead):].lstrip()
    return lead+"\n"+body


def phrase_words(text):
    return len(re.findall(r"\w+(?:[-’']\w+)*",text))


def preferred_phrase(name):
    # Only take a model/brand token immediately preceding the documented volume.
    match=re.search(r"^Hộp đựng thực phẩm\b.*?\b([A-ZĐ][^\W\d_]{2,}),?\s+\d+\s*ml\b",name)
    return "Hộp đựng thực phẩm "+match[1] if match else ""


def heading_target(count):
    # Preserve short, source-limited articles. Never fabricate a section for a score.
    return min(count,5) if count<4 else count-1


def tags_for(content,product):
    from auto_upload.content.gemini_content import slugify
    labels={}
    for value in [*content["keywords"],content["focus_keyword"],content["title"],
                  product.get("Danh mục hàng"),product.get("Nguồn gốc SP")]:
        tag=str(value or "").strip()
        if "," not in tag and slugify(tag):
            labels.setdefault(slugify(tag),tag)
        if len(labels)==10:
            return list(labels.values())
    raise ValueError("Thiếu thẻ khác nhau. Cần bổ sung thẻ theo dữ liệu gốc.")


def container_copy(c,product,key):
    """Use this layout only when each feature is present in the catalogue."""
    name=product["Tên sản phẩm"]
    desc=" ".join(product.get("Mô tả sản phẩm","").lower().split())
    size=re.search(r"(\d+)ml x (\d+) ngăn",desc)
    if not (size and f"nắp dẻo chia {size[2]} ngăn" in name.lower()
            and all(t in desc for t in ("nhựa pp","gia vị","đồ khô","tủ đông","lò vi sóng","sản xuất tại nhật"))):
        return
    volume,n=size.groups()
    title=f"{key} nắp dẻo chia {n} ngăn"
    description=f"{key} có {n} ngăn, mỗi ngăn {volume} ml. Hộp nhựa PP có nắp dẻo, dùng để chia thức ăn, gia vị và đồ khô. Sản phẩm được sản xuất tại Nhật Bản."
    c.update(title=title,seo_title=f"{title}, mỗi ngăn {volume} ml",short_description=description,
             meta_description=description,image_alt=title,image_title=title,image_caption=title,
             keywords=[key,f"Hộp đựng thực phẩm {n} ngăn","Hộp nhựa PP","Hộp đựng gia vị",
                       "Hộp đựng đồ khô","Hộp nắp dẻo","Hộp thực phẩm Nhật Bản",
                       f"Hộp chia ngăn {volume} ml","Hộp dùng trong tủ đông","Hộp dùng trong lò vi sóng"])
    return [f"Kích thước của {key} có vừa kệ bếp?",f"{key} làm từ chất liệu gì?",
            f"Dùng {key} để chia gia vị và đồ khô","Gợi ý chia nguyên liệu cho một bữa ăn",
            f"Cách dùng và bảo quản {key}",f"Khi nào nên chọn {key}?"]


def normalize(product,ai):
    """Produce a local proposal without mutating the selected article."""
    import json
    from copy import deepcopy
    from auto_upload.content.gemini_content import digest,slugify,validate
    from auto_upload.content.seo_checks import audit,require_length
    if ai.get("source")!=digest(product):
        raise ValueError("Nguồn đã thay đổi, hãy kiểm tra bài trước.")
    result=deepcopy(ai)
    c=result["content"]
    if c.get("studio_profile"):
        c["slug"]=slugify(c["title"])
        result["content"]=validate(json.dumps(c))
        result["seo_preflight"]=audit(product,result["content"])
        return result
    if ai.get("normalized_v8")==digest(c):
        return result
    name=product["Tên sản phẩm"].strip()
    old=c["focus_keyword"].strip()
    preferred=preferred_phrase(name)
    key=preferred or (old if phrase_words(old)>=4 else name.split(",")[0].strip())
    if phrase_words(key)<4:
        raise ValueError("Cần bổ sung cụm từ khóa có ít nhất 4 từ.")
    c["focus_keyword"]=key
    headings=container_copy(c,product,key) if preferred else None
    pattern=re.compile(r"(?<!\w)"+re.escape(old)+r"(?!\w)",re.I)
    def edit(text):
        if old.casefold()==key.casefold() or key.casefold() in text.casefold():
            return text
        return pattern.sub(lambda m:key,text)
    for field in ("title","seo_title","image_alt","meta_description","short_description"):
        c[field]=edit(c[field])
    if key.casefold() not in c["title"].casefold():
        c["title"]=name if key.casefold() in name.casefold() else c["title"]
    if not c["seo_title"].casefold().startswith(key.casefold()):
        c["seo_title"]=key
    if key.casefold() not in c["image_alt"].casefold():
        c["image_alt"]=key
    if not audit(product,c)["checks"]["Từ khóa trong slug"]:
        c["slug"]=slugify(c["title"] if key.casefold() in c["title"].casefold() else key)
    c["keywords"]=tags_for(c,product)
    parts=re.split(r"<h3>(.*?)</h3>",c["content_html"],flags=re.S)
    indices=list(range(3,len(parts),2))
    target=heading_target(len(indices))
    match=re.compile(r"(?<!\w)"+re.escape(escape(key))+r"(?!\w)",re.I)
    if headings and len(indices)==len(headings):
        for i,h in zip(indices,headings):
            parts[i]=escape(h)
    else:
        for i in indices:
            parts[i]=edit(parts[i]) if "<" not in parts[i] else parts[i]
        hits=[i for i in indices if match.search(parts[i])]
        for i in hits[target:]:
            rest=match.sub("",parts[i]).strip(" –-:").strip()
            if rest and "<" not in rest and not rest.lower().endswith((" của"," về"," cho"," với")):
                parts[i]=rest
        for i in indices:
            if sum(bool(match.search(parts[j])) for j in indices)>=target:
                break
            if not match.search(parts[i]):
                parts[i]=escape(key)+" – "+parts[i]
    for i in range(2,len(parts),2):
        before,marker,text=parts[i].rpartition("{{IMAGE_1}}")
        if i==2 and not marker:
            raise ValueError("Thiếu ảnh mở đầu.")
        text=re.sub(r"(<[^>]*>)|([^<]+)",lambda m:m[1] or edit(m[2]),text)
        if headings:
            text=text.replace("Nhà sản xuất đã chọn lọc kỹ càng nguyên liệu này.",
                              "Khi xem nhãn hộp, bạn có thể tìm ký hiệu PP để đối chiếu chất liệu.")
            text=text.replace("Giới hạn từng bộ phận được nhà sản xuất quy định rất rõ ràng.",
                              "Khi đọc thông số chịu nhiệt, bạn cần phân biệt mức ghi cho hộp với mức riêng cho nắp.")
            text=text.replace("Phần nắp dẻo cũng tuân theo các thông số kỹ thuật chung.",
                              "Thông số chung của hộp chưa cho biết giới hạn nhiệt riêng của nắp dẻo.")
        parts[i]=before+marker+text
    c["content_html"]=parts[0]+"".join("<h3>"+h+"</h3>"+s for h,s in zip(parts[1::2],parts[2::2]))
    c=validate(json.dumps(c))
    require_length(c)
    if c==ai["content"]:
        return deepcopy(ai)
    before=audit(product,ai["content"])["checks"]
    after=audit(product,c)["checks"]
    lost=[k for k,v in before.items() if v is True and after[k] is False]
    if lost:
        raise ValueError("Giữ bản cũ để tránh giảm SEO ở mục "+", ".join(lost))
    c["requires_review"]=True
    note=c["review_reason"].strip()
    if re.fullmatch(r"Kiểm tra lại \d+ từ, các mục: (?:short_description|seo_title|focus_keyword|, )+",note):
        note=""
    c["review_reason"]="Đã chuẩn hóa SEO trên máy. Cần duyệt lại. "+note
    result.pop("repair_body",None)
    result.update(content=c,key="v8-"+digest(c),normalized_v8=digest(c),seo_preflight=audit(product,c))
    return result
