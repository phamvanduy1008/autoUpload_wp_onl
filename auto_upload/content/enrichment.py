"""Catalogue-local vocabulary and verified publication context."""
from collections import Counter,defaultdict
from auto_upload.content.gemini_content import slugify,public_data


class TagLibrary:
    def __init__(self,rows=()):
        self.names=defaultdict(Counter)
        for row in rows:
            self.add(row.get("tags",[]))

    def add(self,tags):
        seen=set()
        for name in tags:
            slug=slugify(name)
            if slug and slug not in seen:
                self.names[slug][name.strip()]+=1
                seen.add(slug)

    def entries(self):
        for slug,variants in self.names.items():
            best=max(variants,key=lambda k:(not k.isascii(),variants[k],k))
            yield best,sum(variants.values()),slug

    def suggest(self,product):
        public=public_data(product)
        source="-"+slugify(" ".join(public.get(k) or "" for k in
                        ("Tên sản phẩm","Mô tả gốc","Danh mục","Nguồn gốc")))+"-"
        return [name for name,n,slug in sorted(self.entries(),key=lambda t:-t[1])
                if n>=2 and len(slug)>3 and "-"+slug+"-" in source][:10]


def related(product,site,rows):
    from urllib.parse import urlsplit
    from auto_upload.content.gemini_content import check_public
    words=slugify(product.get("Tên sản phẩm") or "").split("-")
    pairs=set(zip(words,words[1:]))
    found={}
    for sku,pid,status,name,url in rows:
        if not name or not url or status!="publish" or sku==product.get("Mã sản phẩm"):continue
        try:
            parsed=urlsplit(url)
            if (parsed.scheme!="https" or parsed.netloc!=urlsplit(site).netloc or parsed.fragment
                    or "\\" in url or parsed.username or "preview" in url.lower()):continue
            check_public(name)
        except ValueError:continue
        terms=slugify(name).split("-")
        score=len(pairs.intersection(zip(terms,terms[1:])))
        if score>=2 and url not in found:found[url]=(score,sku,pid,name,url)
    return sorted(found.values(),reverse=True)[:2]


def related_html(links):
    from html import escape
    if not links:return ""
    items="".join(f'<li><a href="{escape(url,quote=True)}">{escape(name)}</a></li>'
                  for _,_,_,name,url in links)
    return "<p><strong>Sản phẩm liên quan</strong></p><ul>"+items+"</ul>"


def verified_links(product,store,publisher):
    links=related(product,store.site,store.product_links())
    if not links:return []
    ids={pid:sku for _,sku,pid,_,_ in links}
    rows=publisher.request("GET",publisher.route,params={"include":",".join(map(str,ids)),
        "status":"publish","_fields":"id,sku,status,name,permalink"})
    return related(product,store.site,[(r["sku"],r["id"],r["status"],r["name"],r.get("permalink"))
                   for r in rows if r.get("id") in ids and ids[r["id"]]==r.get("sku")])

def vocabulary(product,content):
    """Never guess a brand from a capitalized word or from country of origin."""
    public=public_data(product)
    brand=public.get("Thương hiệu") or product.get("Thương hiệu") or []
    if isinstance(brand,str):brand=[brand]
    brands={str(x).strip() for x in brand if x}
    focus=content["focus_keyword"]
    title=public["Tên sản phẩm"] or ""
    source="-"+slugify(title+" "+(public.get("Mô tả gốc") or ""))+"-"
    groups=(("hộp đựng thực phẩm","hộp đựng thức ăn"),("khăn lau kính","khăn vệ sinh kính"),
            ("găng tay","bao tay"),("túi zip","túi khóa zip"),("nước rửa bát","nước rửa chén"),
            ("chổi phủi bụi","chổi quét bụi"),("bình đựng nước","bình nước"))
    variants=[]
    for group in groups:
        for term in group:
            if term in focus.casefold() and term in title.casefold():
                variants.extend(focus.casefold().replace(term,other,1) for other in group if other!=term)
    phrases=[tag for tag in content["keywords"] if len(tag.split())>=2
             and slugify(tag)!=slugify(focus) and "-"+slugify(tag)+"-" in source]
    return {"brand":next(iter(brands)) if len(brands)==1 else "",
            "synonyms":variants[:3],"related":list(dict.fromkeys(phrases))[:4]}

def schema_inputs(product,content,photo,override=None):
    """Inspect local inputs only. WooCommerce owns the rendered Product markup."""
    from PIL import Image
    from auto_upload.content.seo_checks import gtin
    price=override if override is not None else (product.get("Giá quy đổi (VND)") or {}).get("Giá bán lẻ đề xuất")
    schema={"@context":"https://schema.org","@type":"Product","name":content["title"],
            "description":content["short_description"]}
    if product.get("Mã sản phẩm"):schema["sku"]=str(product["Mã sản phẩm"])
    brand=vocabulary(product,content)["brand"]
    if brand:schema["brand"]={"@type":"Brand","name":brand}
    code=gtin(product)
    if code:schema["gtin"+str(len(code))]=code
    if type(price) is int and price>0:
        schema["offers"]={"@type":"Offer","price":price,"priceCurrency":"VND"}
    try:
        with Image.open(photo) as image:
            size=f"{image.width} × {image.height} px"
            image.verify()
    except (OSError,ValueError,SyntaxError,Image.DecompressionBombError):
        size=""
    return schema,size,code
