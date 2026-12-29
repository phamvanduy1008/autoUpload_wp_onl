"""Local review and per-model summaries for saved articles."""
from collections import defaultdict
from html import unescape
import re
import json
from auto_upload.content.fact_guard import Evidence
from auto_upload.content.gemini_content import public_data
from auto_upload.content.seo_checks import normalize_sections
from PySide6.QtGui import QTextCharFormat,QColor
from PySide6.QtWidgets import (QDialog,QHBoxLayout,QVBoxLayout,QTableWidget,QTableWidgetItem,
    QLabel,QDoubleSpinBox,QAbstractItemView)


def annotate(browser,product,content):
    source=public_data(product)
    source.pop("Giá bán lẻ tham khảo",None)
    evidence=Evidence(json.dumps(source,ensure_ascii=False)+" Xuất xứ: "+source["Nguồn gốc"])
    html=normalize_sections(content["content_html"])
    html=re.sub(r"<(table|figure)\b.*?</\1>","",html,flags=re.S|re.I)
    notes=list(evidence.conflicts)
    fmt=QTextCharFormat()
    fmt.setBackground(QColor("#ffe399"))
    fmt.setForeground(QColor("#562d05"))
    doc=browser.document()
    for block in re.findall(r"<(?:p|li|h3)\b[^>]*>(.*?)</(?:p|li|h3)>",html,re.S|re.I):
        text=" ".join(unescape(re.sub(r"<[^>]*>","",block)).split())
        for sentence in re.split(r"(?<=[.!?])\s+",text):
            reasons=evidence.issues(sentence)
            if not reasons:continue
            notes.append(sentence+" — "+", ".join(reasons))
            cursor=doc.find(sentence)
            if not cursor.isNull():
                fmt.setToolTip(", ".join(reasons))
                cursor.mergeCharFormat(fmt)
    for key in ("title","short_description","seo_title","meta_description","image_alt"):
        for issue in evidence.field_issues(key,content.get(key) or ""):
            notes.append(key+" · "+issue)
    return list(dict.fromkeys(notes))


def metrics(rows):
    groups=defaultdict(lambda:[0]*7)
    for row in rows:
        if not row.get("valid"):continue
        m=groups[row["group"],row["model"]]
        m[0]+=1
        m[1]+=int(row["score"].split("/")[0])
        m[2]+=row["seconds"]
        for call in row.get("calls",[]):
            if not isinstance(call,dict):continue
            stat=groups[row["group"],call.get("model") or row["model"]]
            stat[3]+=1
            stat[4]+=not call.get("error")
            usage=call.get("usage") or {}
            stat[5]+=usage.get("input") or 0
            stat[6]+=(usage.get("output") or 0)+(usage.get("thinking") or 0)
    return groups


def snapshot(rows):
    saved=[r for r in rows if r.get("valid")]
    calls=[c for r in saved for c in r.get("calls",[]) if isinstance(c,dict)]
    return [("Bài đã lưu",len(saved)),("SEO từ 15/19",sum(int(r["score"].split("/")[0])>=15 for r in saved)),
            ("Cần xử lý",sum(r.get("state")=="Cần xử lý" for r in saved)),
            ("Lỗi viết gần nhất",sum(bool(r.get("error")) for r in rows)),
            ("Lượt API lỗi",sum(bool(c.get("error")) for c in calls)),
            ("Token",sum((r.get("usage") or {}).get("total") or 0 for r in saved))]


def model_summary(rows):
    groups=defaultdict(list)
    for row in rows:
        if row.get("valid"):groups[row["model"]].append(row)
    for model,items in sorted(groups.items()):
        n=len(items)
        scores=[int(r["score"].split("/")[0]) for r in items]
        tokens=[r["usage"].get("total") for r in items if r.get("usage",{}).get("total")]
        durations=[r["seconds"] for r in items if r["seconds"]>0]
        average=lambda values:f"{sum(values)/len(values):,.1f}" if values else "—"
        yield (model,n,average(scores),f"{sum(s>=15 for s in scores)}/{n}",
               average(tokens),average(durations),sum(bool(r.get("seo_duplicates")) for r in items))


def model_report(parent):
    dialog=QDialog(parent)
    dialog.setWindowTitle("Hiệu quả AI theo nhóm hàng")
    dialog.resize(1040,520)
    layout=QVBoxLayout(dialog)
    cards=QHBoxLayout()
    layout.addLayout(cards)
    results=list(model_summary(parent.items))
    if results:
        layout.addWidget(QLabel("Theo model của bản đã lưu · Token và thời gian gồm cả lượt sửa, nếu có"))
        summary=QTableWidget(len(results),7)
        summary.setHorizontalHeaderLabels(["Model","Số bài","SEO TB","Đạt ≥15","Token/bài","Giây/bài","Cảnh báo trùng"])
        summary.setEditTriggers(QAbstractItemView.NoEditTriggers)
        summary.setColumnWidth(0,270)
        summary.setColumnWidth(6,155)
        summary.setMaximumHeight(175)
        summary.verticalHeader().hide()
        for i,values in enumerate(results):
            for j,value in enumerate(values):
                cell=QTableWidgetItem(str(value))
                cell.setToolTip(str(value))
                summary.setItem(i,j,cell)
        layout.addWidget(summary)
    for label,value in snapshot(parent.items):
        widget=QLabel(f"{label}<br><b>{value:,}</b>")
        widget.setObjectName("summary")
        cards.addWidget(widget)
    hint=QLabel("Chỉ tính bản hiện tại có nhật ký. Tỷ lệ thành công tính theo lượt gọi có ghi nhận. Nhập đơn giá USD / triệu token để ước tính, gồm token suy luận.")
    hint.setWordWrap(True)
    layout.addWidget(hint)
    from auto_upload.token_prices import REFERENCE, prices_for, zero_price
    from auto_upload.content.model_pool import model_order
    stats=metrics(parent.items)
    models={model for _,model in stats}
    for model in model_order(parent.model.currentText(),parent.fallbacks.text()):
        if model not in models:
            stats["Cấu hình AI",model]
    hint.setText("USD / triệu token. Giá Groq tham khảo theo bảng giá công khai, có thể chỉnh. "
                 "Đây là ước tính, không xác định gói Free hay số tiền thực thu.")
    table=QTableWidget(len(stats),9)
    table.setHorizontalHeaderLabels(["Nhóm","Model","Bài","SEO TB","Giây/bài","Lượt OK","USD vào","USD ra","Ước tính"])
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    layout.addWidget(table)
    table.verticalHeader().setDefaultSectionSize(50)
    summary_cost=QLabel()
    summary_cost.setObjectName("sectionTitle")
    layout.addWidget(summary_cost)
    boxes={}
    def refresh(_=None):
        aggregate=0
        missing=set()
        for i,((_,model),counts) in enumerate(stats.items()):
            rates=[b.value() for b in boxes[model][:2]]
            cost=sum(a*b for a,b in zip(counts[5:],rates))/1e6
            if zero_price(model):
                table.setItem(i,8,QTableWidgetItem("Miễn phí"))
                continue
            if all(rates) and sum(counts[5:]):aggregate+=cost
            elif counts[3] or counts[0]:missing.add(model)
            table.setItem(i,8,QTableWidgetItem(f"${cost:.5f}" if all(rates) and sum(counts[5:]) else "—"))
        summary_cost.setText(f"Ước tính theo đơn giá · ${aggregate:.5f} USD"+(f"   ·   {len(missing)} model thiếu đơn giá hoặc token" if missing else ""))
    for i,((group,model),(n,score,seconds,total,ok,_,__)) in enumerate(stats.items()):
        for j,value in enumerate((group,model,str(n),f"{score/n:.1f}/19" if n else "—",
            f"{seconds/n:.1f}" if n else "—",f"{ok}/{total} · {ok/total:.0%}" if total else "—")):
            cell=QTableWidgetItem(value)
            cell.setToolTip(value)
            table.setItem(i,j,cell)
        for j in (6,7):
            spin=QDoubleSpinBox()
            spin.setDecimals(4)
            spin.setRange(0,99999)
            key=f"tokenPrices/{model}/{j}"
            spin.setValue(prices_for(parent.settings,model)[j-6])
            spin.setEnabled(not zero_price(model))
            if model in REFERENCE:
                spin.setToolTip(f"Giá Groq tham khảo · {REFERENCE[model][j-6]:g} USD / triệu token")
            boxes.setdefault(model,[]).append(spin)
            def sync(value,key=key,j=j,model=model):
                parent.settings.setValue(key,value)
                for other in boxes[model][j-6::2]:
                    other.blockSignals(True)
                    other.setValue(value)
                    other.blockSignals(False)
                refresh()
            spin.valueChanged.connect(sync)
            table.setCellWidget(i,j,spin)
    table.setColumnWidth(0,185)
    table.setColumnWidth(1,235)
    refresh()
    dialog.exec()
