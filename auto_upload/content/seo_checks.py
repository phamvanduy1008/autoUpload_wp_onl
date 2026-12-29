"""Preflight checks for the WooCommerce editor. None means site verification required."""
import re
from html import unescape

YOAST = {"focus_keyword": "_yoast_wpseo_focuskw", "seo_title": "_yoast_wpseo_title",
         "meta_description": "_yoast_wpseo_metadesc"}


def gtin(product):
    for field in ("GTIN", "EAN", "Barcode", "Mã vạch", "UPC"):
        value = str(product.get(field) or "").strip()
        if re.fullmatch(r"[0-9]{8}|[0-9]{12,14}", value):
            total = sum(int(n)*(1 if i%2==0 else 3) for i,n in enumerate(reversed(value)))
            if total%10==0 and len(set(value))>1:
                return value
    return None


def plain(html):
    text = unescape(re.sub(r"<[^>]+>|\{\{IMAGE_\d+\}\}", " ", html))
    return " ".join(text.casefold().split())


MIN_WORDS = 1000
MAX_WORDS = 1200


def content_range(content):
    profile=content.get("studio_profile") or ""
    if re.fullmatch(r"v11-[0-4]",profile):
        from .studio_writer import RANGES
        return RANGES[int(profile[-1])]
    return MIN_WORDS,MAX_WORDS


def length_range(product):
    return MIN_WORDS, MAX_WORDS


def normalize_sections(html):
    html=re.split(r"<h[23]\b[^>]*>\s*(?:<[^>]+>\s*)*THÔNG TIN LIÊN HỆ",html,flags=re.I)[0]
    return re.sub(r"<(/?)h[23]\b[^>]*>",r"<\1h3>",html,flags=re.I)


def main_words(html):
    """Count only article sections, excluding the lead, headings, specs, media and footer."""
    html=normalize_sections(html)
    html=re.sub(r"<(table|figure|figcaption|script|style)\b[^>]*>.*?</\1\s*>"," ",html,flags=re.I|re.S)
    sections=re.split(r"<h3\b[^>]*>.*?</h3\s*>",html,flags=re.I|re.S)
    main=re.sub(r"<h[1-6]\b[^>]*>.*?</h[1-6]\s*>"," "," ".join(sections[2:]),flags=re.I|re.S)
    return len(re.findall(r"\w+",plain(main)))


def require_length(content):
    words=main_words(content.get("content_html") or "")
    if content.get("studio_profile") or 'class="studio-v11"' in (content.get("content_html") or ""):
        if words<1:raise ValueError("Chưa có nội dung chính")
        return words
    if words<MIN_WORDS:
        raise ValueError(f"Thân bài chỉ có {words}/1.000 từ. Cần viết lại hoặc bổ sung dữ kiện.")
    if words>MAX_WORDS:
        raise ValueError(f"Thân bài có {words} từ. Cần rút gọn còn tối đa 1.200 từ.")
    return words


def editorial_issues(product, data, *, path=None):
    """Only count checks we can run locally; never manufacture a missing GTIN."""
    if data["content"].get("studio_profile"):
        from .studio_writer import issues
        blocked=issues(product,data["content"])
        for key,items in data.get("fact_check",{}).items():
            if key!="source":blocked.extend(str(x) for x in items)
        return list(dict.fromkeys(blocked))
    report = audit(product, data["content"])
    issues = [label for label,passed in report["checks"].items()
              if passed is False and not label.startswith("GTIN")]
    from auto_upload.content.gemini_content import slugify
    tags=data["content"].get("keywords",[])
    if len({slugify(tag) for tag in tags}-{""})!=10:
        issues.append("Cần 10 thẻ sản phẩm có đường dẫn khác nhau")
    issues.extend(field for field in data.get("fact_check",{}) if field!="source")
    if data.get("editorial_standard"):
        from auto_upload.content.editorial_standard import layout_issues, source_issues
        issues.extend(layout_issues(data["content"]))
        if path is not None and path.with_name(path.stem+"_notes.json").exists():
            from auto_upload.product_review import context
            product,_=context(path,product)
        issues.extend(source_issues(product,data["content"]))
    return issues


def audit(product, data):
    from auto_upload.content.seo_v8 import phrase_words,heading_target
    from auto_upload.content.gemini_content import slugify
    html = normalize_sections(data["content_html"])
    headings = re.findall(r"<h3>(.*?)</h3>",html,re.S)
    sections = re.split(r"<h3>.*?</h3>",html,flags=re.S)[2:]
    intro = html.partition("{{IMAGE_1}}")[2].partition("<h3>")[0]
    key = plain(data["focus_keyword"])
    pattern = re.compile(r"(?<!\w)"+re.escape(key)+r"(?!\w)")
    def contains(value):
        return bool(key and pattern.search(plain(value)))
    seo = plain(data["seo_title"])
    short = data["short_description"]
    meta = data["meta_description"]
    slug = set(data["slug"].split("-"))
    terms = set(slugify(key).split("-"))-{""}
    count = len(pattern.findall(plain(html))) if key else 0
    distribution = sum(contains(section) for section in sections)
    heading_count=len(headings[1:])
    target=heading_target(heading_count)
    h_count = sum(contains(h) for h in headings[1:])
    words = main_words(html)
    has_image = bool(product.get("Ảnh"))
    adaptive=bool(data.get("studio_profile"))
    low,high=content_range(data) if adaptive else length_range(product)
    tests = {
        "ALT có nội dung": has_image and bool(plain(data["image_alt"])),
        ("ALT mô tả ảnh" if adaptive else "Từ khóa trong ALT"): has_image and (bool(plain(data["image_alt"])) if adaptive else contains(data["image_alt"])),
        "Ảnh sản phẩm và ba vị trí ảnh": has_image and html.count("{{IMAGE_")==3,
        "Từ khóa trong giới thiệu": contains(intro),
        "Mật độ từ khóa theo Yoast": None,
        "Phân bố từ khóa trong phần chính": distribution>=(min(3,len(sections)) if adaptive else 3),
        "Từ khóa đầu tiêu đề SEO": bool(key and seo.startswith(key) and contains(seo)),
        ("Độ dài tiêu đề SEO" if adaptive else "Độ dài cụm từ khóa"): (50<=len(data["seo_title"])<=60 if adaptive else phrase_words(key)>=4),
        "Từ khóa trong mô tả meta": contains(meta),
        "Độ dài mô tả meta": 140<=len(meta)<=155,
        "Từ khóa đã dùng trên website": None,
        "Mô tả ngắn": 20<=len(short.split())<=49 and contains(short),
        "GTIN có nguồn và đúng số kiểm tra": bool(gtin(product)),
        "SKU": bool(product.get("Mã sản phẩm")),
        "Từ khóa trong slug": len(slug & terms)>len(terms)/2,
        "Từ khóa trong tiêu đề phụ": 3<=heading_count<=6 and (2<=h_count<=4 if adaptive else h_count==target),
        "Độ dài nội dung chính": low<=words<=high,
        "Tên sản phẩm chứa từ khóa": contains(data["title"]),
        "Chiều rộng tiêu đề SEO theo Yoast": None,
    }
    return {"word_range":[low,high],"checks":tests,"main_words":words,"keyword_count":count,
            "heading_count":heading_count,"heading_target":target,
            "sections_with_keyword":distribution,"headings_with_keyword":h_count,
            "seo_title_chars":len(data["seo_title"]),"meta_chars":len(meta),
            "short_words":len(short.split()),"review":data["review_reason"]}
