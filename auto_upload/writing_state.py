"""Product writing states shared by the table, preview and filters."""
from auto_upload.content.seo_checks import MIN_WORDS, MAX_WORDS

STATES = ("Chưa viết", "Chờ viết", "Chờ sửa", "Đang viết", "Đang sửa", "Cần xử lý",
          "Chờ duyệt", "Đã duyệt", "Lỗi")
ACTIVE = {"Đang viết", "Đang sửa"}


def needs_edit(article, report):
    return (bool(article.get("editorial_blocks")) or
            any(value is False and not label.startswith("GTIN")
                for label, value in report["checks"].items()))


def writing_state(row, activity=None):
    """Queue state overlays saved content without replacing its approval."""
    if row.get("remote_writing") in ACTIVE:
        return row["remote_writing"]
    if activity:
        stage = activity[0]
        if stage in ACTIVE:
            return stage
        if stage in ("Chờ viết", "Chờ sửa"):
            return stage
        return "Cần xử lý"
    if (row.get("duplicate") or not row.get("sku") or row.get("needs_identity")
            or row.get("pending") or ((row.get("has_candidate") or row.get("pending_draft")) and not row.get("ok"))):
        return "Cần xử lý"
    if row.get("valid"):
        if row.get("ok"):
            return "Đã duyệt"
        if (row.get("needs_repair") or row.get("requires_review") or row.get("seo_duplicates")
                or not MIN_WORDS <= (row.get("words") or 0) <= MAX_WORDS):
            return "Cần xử lý"
        return "Chờ duyệt"
    if row.get("error"):
        return "Lỗi"
    if row.get("incomplete"):
        return "Cần xử lý"
    return "Chưa viết"

def ranked_issues(row):
    from auto_upload.product_review import failure, issue
    issues=list(row.get("problems",()))
    if row.get("duplicate") or (not row.get("sku") and not row.get("pending")):
        issues.append(issue("SOURCE_CONFLICT","Trùng SKU" if row.get("duplicate") else "Thiếu SKU",
                            "Kiểm tra mã trước khi viết.",level="source"))
    if row.get("error"):
        issues.append(failure(row["error"]))
    if row.get("pending") or row.get("needs_identity"):
        issues.append(issue("SOURCE_CONFLICT",row.get("reason") or "Chờ xác nhận",
                            "Xác nhận thông tin trong Nhập dữ liệu.",level="source"))
    if row.get("pending_draft") or row.get("has_candidate"):
        issues.append(issue("SOURCE_CONFLICT","Có bản sửa dở","Xem lại bản sửa trước khi viết tiếp.",level="source"))
    elif row.get("incomplete"):
        issues.append(issue("SOURCE_CONFLICT",row.get("reason") or "Thiếu dữ liệu","Kiểm tra bài và dữ liệu nguồn.",level="source"))
    priority={"SOURCE_CONFLICT":0,"UNSUPPORTED_CLAIM":0,"MISSING_IMAGE":1,
              "DUPLICATE_CONTENT":2,"WORD_COUNT_LOW":2,"WORD_COUNT_HIGH":2,
              "MISSING_PRICE":4,"MISSING_GTIN":5}
    unique={(i["code"],i["text"]):i for i in issues}
    return sorted(unique.values(),key=lambda i:-1 if i["level"]=="system" else priority.get(i["code"],3))


def issue_caption(issues):
    if not issues:
        return "—"
    first=issues[0]
    return {"API_429":"API 429","API_503":"API 503","TIMEOUT":"Quá thời gian",
            "TECHNICAL":"Lỗi xử lý"}.get(first["code"],first["text"].split(" · ")[0])

HINTS = {
    "Chưa viết": "Chọn sản phẩm rồi bấm Viết bài AI.",
    "Chờ viết": "Xem thứ tự hoặc tiếp tục trong Hàng đợi AI.",
    "Chờ sửa": "Đã có bản nháp. Tích dòng rồi bấm Tiếp tục sửa.",
    "Đang viết": "Nhấp đúp để theo dõi nội dung đang viết.",
    "Đang sửa": "Nhấp đúp để xem quá trình biên tập.",
    "Cần xử lý": "Nhấp đúp để kiểm tra dữ kiện và nội dung.",
    "Chờ duyệt": "Xem trước rồi chọn Duyệt bài.",
    "Đã duyệt": "Mở Đăng và lịch để kiểm tra trạng thái website.",
    "Lỗi": "Xem nhật ký và thử lại khi đã xử lý nguyên nhân.",
}


def writing_tip(state, detail):
    return "\n".join(filter(None,(state,detail if detail!=state else "",HINTS[state])))


def display_blocks(blocks):
    labels={"verify":"Cần đối chiếu bài với nguồn", "title":"Tên bài", "seo_title":"Tiêu đề SEO",
            "meta_description":"Mô tả meta","short_description":"Mô tả ngắn","content_html":"Nội dung bài",
            "keywords":"Thẻ sản phẩm","focus_keyword":"Cụm từ khóa","image_alt":"Mô tả ảnh"}
    return list(dict.fromkeys(labels.get(x,x) for x in blocks))
