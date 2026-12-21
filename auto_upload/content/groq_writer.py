"""Groq Writer V1: section-level constraints, evidence pruning and local SEO."""
import re
from pydantic import BaseModel,Field
from auto_upload.content.gemini_content import check_public, slugify
from auto_upload.content.editorial_standard import fix_container_sentence, safe_text

VERSION="groq-writer-v6"


class Paragraph(BaseModel):
    first:str
    second:str
    third:str
    fourth:str

    def text(self,neutralize=False):
        sentences=(fix_container_sentence(sentence) if neutralize else sentence
                   for value in self.model_dump().values()
                   for sentence in re.split(r"(?<=[.!?…])\s+",value.strip()))
        return " ".join(sentence for sentence in sentences if usable(sentence))


MISLEADING = re.compile(
    r"khối lượng[^.!?]{0,65}(?:với|vượt|tương đương)[^.!?]{0,65}dung tích|"
    r"(?:nhiệt độ|chịu nhiệt)[^.!?]{0,95}(?:xác định|suy ra|để biết)[^.!?]{0,50}lò vi sóng|"
    r"giảm (?:thời gian|nhiệt độ)|độ cao tối đa|ký hiệu trên bề mặt|"
    r"giới hạn chịu nhiệt được ghi trên hộp|độ ẩm phòng[^.!?]*thời gian|"
    r"(?:khối lượng[^.!?]{0,55}(?:tương đương|tính thể tích|ước tính thể tích|vừa trong)|"
    r"(?:so sánh|đối chiếu)[^.!?]{0,45}thể tích[^.!?]{0,45}khối lượng|"
    r"chuyển đổi sang lít|đặt hộp (?:trong|vào) môi trường|"
    r"đo nhiệt độ thực tế khi sử dụng|hộp ổn định trong mọi môi trường|"
    r"lặp lại quá trình khi nhiệt độ|ngưỡng biến dạng|giảm thiểu nguy cơ hỏng|"
    r"duy trì chất lượng thực phẩm|giữ bột mì khô lâu dài|"
    r"biến thể[^.!?]{0,80}độ dày[^.!?]{0,50}chịu nhiệt)|"
    r"[\u3400-\u9fff]",re.I)


def usable(text):
    if not text or MISLEADING.search(text):
        return False
    try:
        check_public(text)
    except ValueError:
        return False
    return True


class Chapter(BaseModel):
    heading:str
    situation:Paragraph
    example:Paragraph
    comparison:Paragraph
    decision:Paragraph


class Chapters(BaseModel):
    one:Chapter
    two:Chapter
    three:Chapter
    four:Chapter
    five:Chapter
    six:Chapter


class Draft(BaseModel):
    focus_keyword:str
    title:str
    introduction:str
    meta_description:str
    keywords:list[str]=Field(min_length=10)
    sections:Chapters


PROMPT="""Viết bài tư vấn chọn sản phẩm, tiếng Việt tự nhiên. Ưu tiên độ chính xác.
Trả đủ sáu mục one đến six. Mỗi mục gồm bốn đoạn khác ý: situation, example, comparison, decision.
Mỗi đoạn có bốn câu hoàn chỉnh, mỗi câu 15–18 từ cách nhau bằng dấu cách.
Nhắm 220–234 từ mỗi mục trước khi biên tập. Đừng kết thúc mục khi mới nêu vài ý ngắn.
Mỗi câu phải đóng góp việc mới: câu hỏi thực tế, thao tác đối chiếu, ví dụ giả định hoặc tiêu chí quyết định.
Ví dụ giả định mô tả việc người mua làm. Không dự đoán kết quả tốt, lượng dùng, độ vừa hay hiệu năng.
Viết bằng các động từ như đo, đong, đọc, so, hỏi, kiểm tra. Không dùng lời khen hay hứa hẹn.
Chỉ nhắc thông số đúng nguyên nghĩa. Không gán chiều cho bộ số đo chưa có nhãn.
Không suy diễn độ kín, chống tràn, độ bền, trọng lượng, an toàn, cách dùng hay chuyển giữa thiết bị.
Không chép ý đã dùng ở mục khác. Không đưa giá, nguồn Internet, nhận xét hay thông tin bán hàng.
Đặt nguyên cụm chính trong câu đầu mục one, three, five và trong tiêu đề của đúng năm mục.
Meta 140–155 ký tự, có cụm chính. Trả đúng 10 thẻ duy nhất gắn với tên hoặc dữ kiện nguồn.
Nếu không đủ căn cứ, nêu câu hỏi cụ thể cần kiểm tra. Không kéo dài bằng cách thêm đặc tính."""


def container_fields(public,focus,evidence):
    """Build a consistent snippet from explicitly stated food-container facts."""
    name=public["Tên sản phẩm"]
    desc=" ".join(public["Mô tả gốc"].split())
    if not re.match(r"hộp (?:nhựa )?đựng thực phẩm\b",name,re.I):
        return None
    focus=focus or re.match(r"hộp (?:nhựa )?đựng thực phẩm",name,re.I)[0]
    volume=re.search(r"Dung tích\s*:\s*(\d+)\s*ml(?:\s*x\s*(\d+)\s*ngăn)?",desc,re.I)
    if not volume or not re.search(r"\bnhựa PP\b",desc,re.I):
        return None
    label=f"{volume[1]} ml"
    capacity=f"có {volume[2]} ngăn, mỗi ngăn {label}" if volume[2] else f"có dung tích {label}"
    lid="Nắp dẻo." if "nắp dẻo" in name.casefold() else ""
    geometry="Dáng chữ nhật, màu đỏ." if "dáng chữ nhật, màu đỏ" in name.casefold() else ""
    bpa=" Nhựa PP không chứa BPA." if re.search(r"không chứa BPA",desc,re.I) else " Hộp làm từ nhựa PP."
    applications=[]
    if "gia vị" in desc.casefold() and "đồ khô" in desc.casefold():
        applications.append("Dùng để đựng thức ăn, gia vị và đồ khô.")
    elif "đồ khô" in desc.casefold():
        applications.append("Dùng để đựng thức ăn và đồ khô trong gia đình.")
    variants=[part for part in (lid,geometry,*applications,
        "Sản xuất tại Nhật Bản." if "sản xuất tại nhật" in desc.casefold() else "") if part]
    title=f"{focus} nắp dẻo, {volume[2]} ngăn {label}" if volume[2] and lid else name.split(" (",1)[0]
    if focus.casefold() not in title.casefold():
        title=focus+" – "+title
    variant=re.search(r"\b\d+\s*ml\s+([^,(]+)",name,re.I) if not volume[2] else None
    lead=focus+(" "+variant[1].strip() if variant else "")+" "+capacity+"."
    intro=lead+bpa
    candidates=[]
    from itertools import combinations
    for size in range(1,len(variants)+1):
        for tail in combinations(variants,size):
            text=intro+" "+" ".join(tail)
            if 140<=len(text)<=155 and safe_text(text,name+" "+desc,evidence):
                candidates.append(text)
    meta=min(candidates,key=lambda text:abs(147-len(text))) if candidates else ""
    confirmed=[lead, focus+" làm từ nhựa PP.", focus+" được dùng để đựng đồ khô." if "đồ khô" in desc.casefold() else ""]
    if not all(safe_text(fact,name+" "+desc,evidence) for fact in confirmed):
        return None
    return dict(focus=focus,title=title,lead=lead,meta=meta,confirmed=confirmed)





def framing(public):
    name=public["Tên sản phẩm"]
    if not name.casefold().startswith("hộp") or "thực phẩm" not in name.casefold():return ""
    if "ngăn" in name.casefold():
        return """Tách 6 chủ đề: hiểu dung tích mỗi ngăn, chọn nguyên liệu chia riêng, đo chỗ đặt,
chuẩn bị gia vị theo trình tự nấu một món cụ thể, phân biệt vật liệu và phạm vi sử dụng, khi nào nên chọn hộp chia ngăn.
Không gán đặc tính cho vách ngăn. Không suy đoán từng ngăn có nắp riêng."""
    return """Sáu góc riêng: chọn theo thể tích, cách so diện tích đặt hộp, nhận dạng biến thể,
tình huống cất đồ khô trong nhà, đọc giới hạn sử dụng, cân nhắc trước khi chọn.
Không gọi hộp là một ngăn hay nhiều ngăn. Không thêm nắp, gioăng hoặc quai nếu thiếu dữ liệu."""


def generate(public,source,rules,preferred,evidence,request):
    from auto_upload.content.optimized_writer import Complete
    fields=container_fields(public,preferred,evidence)
    if fields:
        preferred=fields["focus"]
    # Keep common editorial guidance and only the context supplied for this product.
    from auto_upload.content.editorial_standard import RULES
    context=rules.removeprefix(RULES).strip()
    prompt=PROMPT+"\n"+framing(public)
    if context:
        prompt+="\n"+context
    if preferred:
        prompt+="\nCụm chính bắt buộc: "+preferred
    if fields:
        prompt+="""\nTrong bốn đoạn của mỗi mục chỉ viết lời tư vấn đối chiếu, không nhắc lại tên mẫu, không dùng
chữ số, số viết bằng chữ, đơn vị, giá trị ước lượng hoặc thông số. Code sẽ chèn dữ kiện sản phẩm sau.
Không hướng dẫn làm gì với chiếc hộp cụ thể. Chỉ nói cách tự đánh giá nhu cầu trước khi mua.
Ví dụ phù hợp: Nếu bạn chuẩn bị bữa sáng, hãy đong thử lượng yến mạch thường dùng.
Tránh các cụm "các ngăn", "ngăn chia", "nắp", "kín", "tủ lạnh", "nhiệt kế", "đảm bảo", "an toàn".
Mỗi câu mới phải dùng được độc lập và khác ý, viết khoảng 15–17 từ.
Không so khối lượng với thể tích. Không suy khả năng vào lò từ mức nhiệt. Không nói có vạch, nhãn hoặc ký hiệu in trên hộp.
Viết tự nhiên như đang nói với người mua. Tránh lặp mẫu "ghi lại", "hỏi mình", "nếu không", "dựa trên phép đo".
Chỉ dùng chữ tiếng Việt. Không dùng ký tự Hán. Không nhắc "đánh giá mức độ".
"""
        if fields["meta"]:
            prompt+="\nSao chép nguyên meta_description: "+fields["meta"]
    draft=request([source],prompt,Draft,"fast")
    focus=preferred or draft.focus_keyword.strip()
    if not safe_text(focus,public["Tên sản phẩm"]+" "+public["Mô tả gốc"],evidence):
        focus=""
    if not preferred and len(focus.split())<4:
        words=public["Tên sản phẩm"].split()
        if len(words)>=4:focus=" ".join(words[:5]).strip(",.-")
    if not focus:raise ValueError("Groq chưa trả cụm từ khóa.")
    original=draft.focus_keyword.strip()
    if original and original.casefold()!=focus.casefold() and len(original.split())>=2:
        # Keep identifying words such as the capacity when extending a short phrase.
        if original.casefold().startswith("hộp nhựa ") and focus.casefold().startswith("hộp nhựa "):
            def expand(text):
                return re.sub(re.escape(original),lambda _:focus+original[len("hộp nhựa"):],text,flags=re.I)
            draft.title=expand(draft.title)
            draft.introduction=expand(draft.introduction)
            draft.meta_description=expand(draft.meta_description)
            for _,chapter in draft.sections:
                for _,paragraph in chapter:
                    if isinstance(paragraph,Paragraph):
                        for field,value in paragraph:
                            setattr(paragraph,field,expand(value))
    tags={}
    for tag in [*draft.keywords,focus,public["Tên sản phẩm"],public["Danh mục"]]:
        tag=tag.strip()
        if tag and "," not in tag and slugify(tag) and usable(tag) and not re.search(r"\ban toàn\b",tag,re.I):
            tags.setdefault(slugify(tag),tag)
    if fields and len(tags)<10:
        for term in ("Hộp nhựa PP",fields["title"],fields["lead"].rstrip("."),
                     "Hộp đựng thức ăn" if "thức ăn" in public["Mô tả gốc"].casefold() else ""):
            if term and "," not in term:tags.setdefault(slugify(term),term)
    sections=[dict(heading=s.heading if usable(s.heading) else focus,paragraphs=[p.text(neutralize=bool(fields)) for p in (s.situation,s.example,s.comparison,s.decision)])
              for _,s in draft.sections]
    if fields:
        for i,fact in zip((0,2,4),fields["confirmed"]):
            if fact:
                # Replace a lead sentence so word count is still governed by the writer and shared trim.
                first=sections[i]["paragraphs"][0]
                tail=re.split(r"(?<=[.!?…])\s+",first,maxsplit=1)
                sections[i]["paragraphs"][0]=" ".join((fact,*tail[1:]))
        draft.title=fields["title"]
        draft.introduction=fields["lead"]
        if fields["meta"]:
            draft.meta_description=fields["meta"]
    for field in ("title","introduction","meta_description"):
        if not usable(getattr(draft,field)):
            setattr(draft,field,public["Tên sản phẩm"])
    body=Complete(**(draft.model_dump()|dict(sections=sections,focus_keyword=focus,keywords=list(tags.values())[:10])),
                  review_reason="",seo_title=draft.title,short_description=draft.meta_description,
                  image_alt=draft.title,image_caption=public["Tên sản phẩm"],suggested_category=public["Danh mục"])
    return body


class Extra(BaseModel):
    section:int
    paragraph:Paragraph


class Extension(BaseModel):
    additions:list[Extra]=Field(max_length=18)


def extend(body,n,source,call):
    """Request only missing paragraphs. The normal assessment checks the merged draft."""
    count=min(18,(1100-n+43)//44)
    outline=[(i,s.heading,[p[:55] for p in s.paragraphs]) for i,s in enumerate(body.sections)]
    prompt=f"""Viết thêm {count} đoạn MỚI cho bài về {body.focus_keyword}. Mỗi đoạn 4 câu,
mỗi câu 12–16 từ, một câu mỗi trường. section là số mục tính từ 0. Ưu tiên mục ngắn.
Nguồn đầu tiên là căn cứ duy nhất. Dữ liệu sau là dàn ý để tránh lặp.
Dùng ví dụ giả định và câu hỏi đối chiếu khi mua. Không thêm tính năng hay hứa hẹn.
Dùng nguyên cụm chính ở đoạn đầu, giữa và cuối."""
    extension=call([source,str(outline)],prompt,Extension,"supplement")
    for item in extension.additions:
        if 0<=item.section<len(body.sections):
            body.sections[item.section].paragraphs.append(item.paragraph.text())
