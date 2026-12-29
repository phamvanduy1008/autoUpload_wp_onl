"""Local article preview, also exportable as a self-contained HTML file."""
import base64
from html import escape
import json

from auto_upload.content.gemini_content import IMAGE_MARKERS, digest, validate, public_data
from auto_upload.content.product_summary import replace_summary,center_figure
from auto_upload.content.seo_checks import audit
from auto_upload.content.product_assets import photo_path
from auto_upload.content.contact_footer import append_contact_footer


def render_preview(path,ai=None,price_override=None,qt=False,store=None):
    product = json.loads(path.read_text("utf8"))
    if ai is None:
        ai = json.loads(path.with_name(path.stem+"_ai.json").read_text("utf8"))
    if ai.get("source") != digest(product):
        raise ValueError("Dữ liệu sản phẩm đã thay đổi. Hãy viết lại bài.")
    data = validate(json.dumps(ai["content"]))
    info = audit(product,data)
    photo = photo_path(path,product)
    figure = "<p>Thiếu ảnh sản phẩm</p>"
    if photo.is_file():
        encoded = base64.b64encode(photo.read_bytes()).decode()
        url = f"data:image/png;base64,{encoded}"
        alt = escape(data["image_alt"])
        caption = escape(data["image_caption"])
        if qt:
            brand_image = f'<img src="{url}" width="240" alt="{alt}">'
            figure = f'<p align="center">{brand_image}</p><p align="center">{caption}</p>'
        else:
            figure = center_figure(f'<figure><img src="{url}" alt="{alt}"><figcaption>{caption}</figcaption></figure>')
    else:
        info["checks"]["Ảnh sản phẩm và ba vị trí ảnh"] = False
    body = replace_summary(data["content_html"],public_data(product),"<p>"+IMAGE_MARKERS[0]+"</p>",styled=True)
    from auto_upload.content.seo_v8 import titled_body
    body=titled_body(data["title"],body)
    for marker in IMAGE_MARKERS:
        body = body.replace("<p>"+marker+"</p>",figure).replace(marker,figure)
    if store is not None:
        from auto_upload.content.enrichment import related,related_html
        body+=related_html(related(product,store.site,store.product_links()))
    if data.get("studio_profile"):
        from auto_upload.content.studio_writer import display_html
        body=display_html(body)
    price = (f"{price_override:,}".replace(",",".")+" đ" if price_override is not None
             else product.get("Giá bán lẻ đề xuất") or "Chưa có giá")
    article = f"""<small>CATALOGUE STUDIO &nbsp; / &nbsp; XEM TRƯỚC</small>
    <h1>{escape(data['title'])}</h1>
    <p><b>{escape(str(price))} {'đ' if str(price).replace(',','').isdigit() else ''}</b>
    &nbsp; · &nbsp; SKU {escape(str(product.get('Mã sản phẩm')))}</p>
    <p>{escape(data['short_description'])}</p><hr>{append_contact_footer(body)}
    <hr><p><b>Thẻ sản phẩm</b><br>{escape(data['keywords_csv'])}</p>"""
    checks = info["checks"]
    good = sum(v is True for v in checks.values())
    bad = sum(v is False for v in checks.values())
    pending = len(checks)-good-bad
    colors = {True:("#087553","✓"),False:("#b42d39","✕"),None:("#9a6500","?")}
    lines = "".join(f'<p style="color:{colors[v][0]}"><b>{colors[v][1]}</b> &nbsp;{escape(label)}</p>'
                    for label,v in checks.items())
    note = escape(data["review_reason"]) if data["requires_review"] else ""
    if ai.get("editorial_blocks"):
        from auto_upload.writing_state import display_blocks
        note="Bản xem trước · "+escape(", ".join(display_blocks(ai["editorial_blocks"])))+"<br>"+note
    attempts = ai.get("attempts")
    count = len(attempts) if isinstance(attempts,list) else attempts if isinstance(attempts,int) else 1
    from auto_upload.content.gemini_content import slugify
    from auto_upload.content.seo_v8 import phrase_words
    tags=len({slugify(tag) for tag in data["keywords"]}-{""})
    from auto_upload.content.enrichment import vocabulary
    terms=vocabulary(product,data)
    from auto_upload.content.enrichment import schema_inputs
    schema,size,code=schema_inputs(product,data,photo,price_override)
    panel = f"""<small>{escape(ai['model'])} · {count or 1} lượt</small>
    <h2>Kiểm tra SEO trên máy</h2>
    <p><b style="color:#087553">{good} đạt</b> &nbsp; <b style="color:#b42d39">{bad} cần sửa</b>
    &nbsp; <b style="color:#9a6500">{pending} chờ Yoast</b></p>
    <p>{info['main_words']} từ · Mục tiêu {info['word_range'][0]}–{info['word_range'][1]} · {info['keyword_count']} lần dùng cụm chính</p>
    <p style="color:#a4411c">{note}</p>
    <hr><p><b>{escape(data['focus_keyword'])}</b></p>
    <small>{escape(data['slug'])}</small>
    <h3 style="color:#2056a6">{escape(data['seo_title'])}</h3>
    <p>{escape(data['meta_description'])}</p>
    <small>Tiêu đề {info['seo_title_chars']} ký tự · Meta {info['meta_chars']} ký tự</small>
    <hr><h3>Chuẩn hóa SEO</h3>
    <p>Cụm chính · {phrase_words(data['focus_keyword'])} từ<br>
    Tiêu đề phụ chứa cụm chính · {info['headings_with_keyword']}/{info['heading_count']}
    (mục tiêu {"2–4" if data.get("studio_profile") else info["heading_target"]})</p>
    <p><b>Product tags · {tags}/10</b><br>{escape(data["keywords_csv"])}</p>
    <small>Thẻ dự kiến trên máy. Kiểm tra lại trên WooCommerce sau khi lưu.</small>
    <hr><h3>Gợi ý từ khóa</h3>
    <p>{escape(ai.get("intent") or "")}<br>{escape(", ".join(ai.get("semantic_keywords") or []))}</p>
    <p>Thương hiệu · {escape(terms["brand"] or "Chưa xác nhận")}</p>
    <p>Cụm liên quan · {escape(", ".join(terms["related"]) or "Chưa đủ dữ kiện")}</p>
    <p>Đồng nghĩa · {escape(", ".join(terms["synonyms"]) or "Chưa có")}</p>
    <small>Gợi ý trên máy, chưa ghi vào Yoast Premium.</small>
    <hr><h3>Product Schema · dữ liệu trên máy</h3>
    <p>Tên · {escape(schema["name"])}<br>SKU · {escape(schema.get("sku","Thiếu"))}<br>
    GTIN · {escape(code or "Chưa có mã hợp lệ")}<br>
    Giá bán lẻ · {schema["offers"]["price"] if "offers" in schema else "Thiếu"} VND</p>
    <p>Ảnh · {size or "Không đọc được ảnh"}<br>ALT · {escape(data["image_alt"])}</p>
    <small>Cần kiểm tra URL ảnh và schema thực tế trên website.</small>
    <hr>{lines}"""
    return article,panel


STYLE = """
body{font:16px/1.65 'Segoe UI',sans-serif;background:#edf2f3;color:#203345;margin:0}
main{max-width:1240px;margin:32px auto;display:grid;grid-template-columns:1.9fr 1fr;gap:24px}
article,aside{background:white;padding:36px;border-radius:14px;overflow-wrap:anywhere}
aside{align-self:start;font-size:14px;position:sticky;top:16px;max-height:calc(100vh - 112px);overflow:auto}
aside p{margin:9px 0}h1,h2,h3{line-height:1.26}h3{color:#11695d;margin-top:1.6em}
small{color:#526777}hr{border:none;border-top:1px solid #dbe5e8;margin:22px 0}
@media(max-width:800px){main{display:block;margin:8px}article,aside{padding:18px}aside{max-height:none}}
"""


def export(path,price_override=None,store=None,ai=None):
    article,panel = render_preview(path,ai,price_override=price_override,store=store)
    target = path.with_name(path.stem+"_preview.html")
    target.write_text('<!doctype html><html lang="vi"><meta charset="utf-8">'
                      '<meta name="viewport" content="width=device-width,initial-scale=1">'
                      '<title>Catalogue Studio · Xem trước SEO</title><style>'+STYLE+
                      '</style><main><article>'+article+'</article><aside>'+panel+'</aside></main></html>',"utf8")
    return target


def show(parent,path,ai=None):
    from PySide6.QtWidgets import QDialog,QHBoxLayout,QTextBrowser
    article,panel = render_preview(path,ai,qt=True)
    dialog = QDialog(parent)
    dialog.setWindowTitle("Xem trước bài viết và kiểm tra SEO")
    dialog.resize(1200,810)
    layout = QHBoxLayout(dialog)
    for html,weight in ((article, 2),(panel,1)):
        view = QTextBrowser()
        view.setStyleSheet("background:white; padding:16px; border:0; font:11pt 'Segoe UI'")
        view.setHtml(html)
        layout.addWidget(view,weight)
    dialog.exec()
