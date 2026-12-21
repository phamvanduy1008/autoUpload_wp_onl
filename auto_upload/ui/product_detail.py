"""Product inspection without changing list selection or filters."""
from html import escape
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor,QTextCharFormat
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QPushButton,QLabel,QWidget,
    QComboBox,QSplitter,QTextBrowser,QPlainTextEdit,QListWidget,QListWidgetItem,QMessageBox,QStackedWidget,QButtonGroup)
from auto_upload.automation import read,pending_preview,audit
from auto_upload.catalogue_jobs import article_for
from auto_upload.product_review import diagnose,load,LABELS
from auto_upload.ui.article_preview import render_preview
from auto_upload.ui.theme import STATUS


def browser():
    view=QTextBrowser()
    view.setOpenLinks(False)
    view.setObjectName("article")
    view.document().setDocumentMargin(20)
    view.document().setDefaultStyleSheet("h1{font-size:19pt;color:#132f47} h3{color:#10685e} p{line-height:145%}")
    return view


def button(layout,title,fn,primary=False):
    b=QPushButton(title)
    b.setAutoDefault(False)
    if primary:b.setObjectName("primary")
    b.clicked.connect(lambda:fn())
    layout.addWidget(b)
    return b


class ProductDetail(QDialog):
    def __init__(self,manager,rows,index):
        super().__init__(manager)
        self.manager,self.rows=manager,rows
        self.setWindowTitle("Chi tiết sản phẩm")
        self.resize(1220,790)
        box=QVBoxLayout(self)
        box.setContentsMargins(18,16,18,16)
        nav=QHBoxLayout()
        box.addLayout(nav)
        button(nav,"‹  Sản phẩm",self.reject)
        self.title=QLabel()
        self.title.setObjectName("sectionTitle")
        self.title.setWordWrap(True)
        self.title.setTextFormat(Qt.PlainText)
        nav.addWidget(self.title,1)
        self.pos=QLabel()
        nav.addWidget(self.pos)
        self.prev=button(nav,"‹  Trước",lambda:self.open_row(self.index-1))
        self.next=button(nav,"Sau  ›",lambda:self.open_row(self.index+1))
        self.summary=QLabel()
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setObjectName("summary")
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.tabs=QHBoxLayout()
        box.addLayout(self.tabs)
        self.stack=QStackedWidget()
        self.buttons=QButtonGroup(self)
        box.addWidget(self.stack,1)
        split=QSplitter()
        split.setChildrenCollapsible(False)
        self.article=browser()
        split.addWidget(self.article)
        side=QWidget()
        right=QVBoxLayout(side)
        right.setContentsMargins(12,0,0,0)
        self.problem_title=QLabel("Cần xử lý")
        self.problem_title.setObjectName("sectionTitle")
        right.addWidget(self.problem_title)
        self.category=QComboBox()
        self.category.currentIndexChanged.connect(self.filter_problems)
        right.addWidget(self.category)
        self.problems=QListWidget()
        self.problems.setWordWrap(True)
        self.problems.setSpacing(4)
        right.addWidget(self.problems,3)
        self.hint=QTextBrowser()
        self.hint.setOpenLinks(False)
        right.addWidget(self.hint,2)
        self.fix=button(right,"Sửa lỗi này bằng AI",self.fix_one,True)
        self.right=right
        split.addWidget(side)
        split.setSizes([760,408])
        self.add_page("Tổng quan",split)
        self.html=QPlainTextEdit()
        self.html.setReadOnly(True)
        self.add_page("HTML",self.html)
        self.seo=browser()
        self.add_page("SEO",self.seo)
        self.source=browser()
        self.add_page("Dữ liệu gốc",self.source)
        self.history=browser()
        self.add_page("Lịch sử",self.history)
        notes=QWidget()
        form=QVBoxLayout(notes)
        form.addWidget(QLabel("Ghi chú được gửi tới AI ở lần viết tiếp theo. Không nhập mật khẩu, giá sỉ hay dữ liệu riêng tư."))
        self.fields=[]
        for label in ("Chỉ sản phẩm này","Mọi sản phẩm cùng nhóm","Toàn dự án","Dữ kiện bổ sung đã xác nhận cho sản phẩm"):
            form.addWidget(QLabel(label))
            field=QPlainTextEdit()
            field.setPlaceholderText("Tối đa 2.000 ký tự")
            form.addWidget(field)
            self.fields.append(field)
        button(form,"Lưu ghi chú",self.store_notes,True)
        self.note_tab=self.add_page("Ghi chú",notes)
        versions=QWidget()
        version_box=QVBoxLayout(versions)
        tools=QHBoxLayout()
        version_box.addLayout(tools)
        self.choose=QComboBox()
        tools.addWidget(self.choose,1)
        self.restore=button(tools,"Khôi phục bản này",self.restore_selected)
        self.diff=browser()
        version_box.addWidget(self.diff)
        self.add_page("Phiên bản",versions)
        self.choose.currentIndexChanged.connect(self.compare_selected)
        self.tabs.addStretch()
        self.stack.currentChanged.connect(lambda i:self.buttons.button(i).setChecked(True))
        self.footer=QHBoxLayout()
        box.addLayout(self.footer)
        self.edit=button(self.footer,"Sửa nội dung",lambda:self.run("edit"))
        self.footer.addStretch()
        self.rewrite=button(self.footer,"Viết lại",lambda:self.run("write"),True)
        self.approve=button(self.footer,"Duyệt bài",lambda:self.run("approve"))
        self.problems.currentRowChanged.connect(self.explain)
        self.open_row(index)

    def add_page(self,name,widget):
        index=self.stack.addWidget(widget)
        b=button(self.tabs,name,lambda:self.stack.setCurrentIndex(index))
        b.setCheckable(True)
        self.buttons.addButton(b,index)
        b.setChecked(index==0)
        return b

    def open_row(self,index):
        if not 0<=index<len(self.rows):return
        if hasattr(self,"row") and not self.leave_notes():return
        self.index=index
        r=self.row=self.rows[index]
        self.pos.setText(f"{index+1} / {len(self.rows)}")
        self.prev.setEnabled(index>0)
        self.next.setEnabled(index+1<len(self.rows))
        self.title.setText(r["name"])
        path=r["path"]
        p=self.product=read(path)
        from auto_upload.product_review import notes
        self.initial=notes(path,p)
        for field,value in zip(self.fields,self.initial):field.setPlainText(value)
        self.note_tab.setText("Ghi chú"+(" •" if any(self.initial) else ""))
        pending=pending_preview(path,p)
        self.ai=a=pending or (article_for(path,p) if r["valid"] else None)
        self.pending=bool(pending)
        summary=[f'SKU {r["sku"] or "—"}',f'{r["price"]:,} đ' if r["price"] else "Chưa có giá",
                 "Bản chờ sửa" if pending else r["state"],STATUS.get(r["remote"],"Chưa đồng bộ")]
        photo=r["photo"]
        image=f'<p align="center"><img src="{escape(photo.resolve().as_uri())}" width="200"></p>' if photo.is_file() else ""
        source=image+"<h2>"+escape(r["name"])+"</h2><p>"+escape(str(p.get("Mô tả sản phẩm") or "Chưa có mô tả")).replace("\n","<br>")+"</p>"
        for field,values in (p.get("Thông tin từ mô tả") or {}).items():
            source+=f"<p><b>{escape(field)}</b> · {escape(', '.join(map(str,values)) if isinstance(values,list) else str(values))}</p>"
        self.source.setHtml(source)
        if a:
            main,panel=render_preview(path,a,r["price"],qt=True,store=self.manager.store)
            report=audit(p,a["content"])
            summary.extend([f'{report["main_words"]:,} từ',f'SEO {sum(x is True for x in report["checks"].values())}/19',
                            a["model"],f'{(a.get("usage") or {}).get("total") or 0:,} token'])
            self.html.setPlainText(a["content"]["content_html"])
        else:
            main="<h3>Chưa có bản bài viết để xem</h3><p>Dữ liệu gốc của sản phẩm</p>"+source
            panel="Chưa có nội dung để chấm SEO."
            self.html.clear()
        self.article.setHtml(main)
        self.seo.setHtml(panel)
        self.summary.setText("   ·   ".join(summary))
        events=load(path)["events"]
        self.events=events
        from auto_upload.product_review import versions
        from auto_upload.automation import digest
        from datetime import datetime
        self.versions=list(versions(path,p))
        self.choose.blockSignals(True)
        self.choose.clear()
        for file,value in self.versions:
            score=audit(p,value["content"])
            at=datetime.fromtimestamp(file.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
            self.choose.addItem(f'{at} · {value.get("model","AI")} · {score["main_words"]} từ · {file.stem[:8]}')
        self.choose.blockSignals(False)
        self.compare_selected(self.choose.currentIndex())
        logs=[]
        for e in reversed(events):
            logs.append(f'<h3>{escape(e["at"])} · {escape(e["stage"])}</h3><p>{escape(e.get("model",""))} · {e.get("words") or "—"} từ · {e.get("tokens") or "—"} token</p>')
            logs.extend("<p>"+escape(v)+"</p>" for v in e["issues"])
            if e["resolved"]:logs.append("<b>Đã xử lý</b> · "+escape(", ".join(LABELS.get(v,v) for v in e["resolved"])))
        logs.append("<h3>Nhật ký công việc</h3>")
        logs.extend("<p>"+escape(" · ".join([at,job,msg]))+"</p>" for at,sku,job,msg in
                    self.manager.store.project_events([r["sku"]],limit=5000,writing=True) if sku==r["sku"])
        self.history.setHtml("".join(logs))
        self.issues=diagnose(p,a,price=r["price"],error=r["error"],duplicates=r["seo_duplicates"],flags=r["flags"])
        if a:
            from auto_upload.ui.quality import annotate
            from auto_upload.product_review import issue
            for msg in annotate(self.article,p,a["content"]):
                text,_,why=msg.partition(" — ")
                if not any(x["fragment"]==text for x in self.issues):
                    self.issues.append(issue("UNSUPPORTED_CLAIM",why or text,"Đối chiếu với mô tả gốc.",text))
        self.marks=[]
        self.fix.setEnabled(False)
        self.problems.clear()
        self.hint.clear()
        from collections import Counter
        counts=Counter(i["code"] for i in self.issues)
        self.problem_title.setText(f"Vấn đề cần xem  ·  {len(counts)} nhóm")
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem(f"Tất cả ({len(self.issues)})")
        for code,n in counts.items():self.category.addItem(f"{LABELS[code]} ({n})",code)
        self.category.setVisible(len(counts)>1)
        self.category.blockSignals(False)
        self.fix.setVisible(bool(a))
        for issue in self.issues:
            kind={"source":"Xác nhận","edit":"Biên tập","system":"Kỹ thuật"}[issue["level"]]
            item=QListWidgetItem(kind+"   ·   "+issue["text"])
            cursor=self.article.document().find(issue["fragment"]) if issue["fragment"] else None
            if cursor and not cursor.isNull():
                fmt=QTextCharFormat()
                fmt.setBackground(QColor("#ffc7cd" if issue["code"]=="UNSUPPORTED_CLAIM" else "#ffe3a5"))
                fmt.setForeground(QColor("#472a14"))
                fmt.setToolTip(issue["action"])
                cursor.mergeCharFormat(fmt)
            self.marks.append(cursor)
            item.setToolTip(issue["action"])
            self.problems.addItem(item)
        if self.issues:self.problems.setCurrentRow(0)
        else:self.hint.setPlainText("Chưa phát hiện vấn đề." if a else "Chọn Viết bài để bắt đầu.")
        self.edit.setVisible(bool(r["valid"] and not pending))
        self.approve.setVisible(bool(a))
        self.edit.setEnabled(r["valid"] and not pending)
        self.approve.setEnabled(r["valid"] and not (pending or r["ok"] or r["duplicate"] or a.get("editorial_blocks")))
        self.rewrite.setText("Viết lại" if a or r["error"] else "Viết bài")
        self.rewrite.setEnabled(bool(r["sku"]) and not r["duplicate"])

    def compare_selected(self,i):
        from auto_upload.product_review import compare
        self.restore.setEnabled(i>=0)
        if i<0:
            self.diff.setPlainText("Chưa có phiên bản khác khớp nguồn hiện tại.")
            return
        selected=self.versions[i][1]["content"]
        before=self.ai["content"] if self.ai else {"content_html":""}
        self.diff.setHtml("<h3>Thay đổi so với bài đang xem</h3>"+compare(before,selected))

    def restore_selected(self):
        from auto_upload.automation import digest
        if not self.leave_notes():return
        i=self.choose.currentIndex()
        if i<0:return
        file,value=self.versions[i]
        if QMessageBox.question(self,"Khôi phục","Lưu lại bản hiện tại trước khi khôi phục phiên bản đã chọn?")!=QMessageBox.Yes:return
        try:
            if digest(read(file))!=digest(value):raise ValueError("Phiên bản đã thay đổi.")
            self.manager.save_version(self.row,value)
            self.accept()
        except (ValueError,OSError) as exc:QMessageBox.warning(self,"Phiên bản",str(exc))

    def filter_problems(self):
        code=self.category.currentData()
        first=None
        for i,item in enumerate(self.issues):
            hidden=bool(code and code!=item["code"])
            self.problems.item(i).setHidden(hidden)
            if not hidden and first is None:first=i
        if first is not None:self.problems.setCurrentRow(first)

    def explain(self,i):
        if not 0<=i<len(self.issues):return
        item=self.issues[i]
        from auto_upload.product_review import targets
        self.fix.setEnabled(bool(self.ai and targets(self.ai["content"],item)[0] and not self.row["duplicate"] and self.row["sku"]))
        cursor=self.marks[i]
        if cursor and not cursor.isNull():
            self.article.setTextCursor(cursor)
            self.article.ensureCursorVisible()
        else:
            cursor=self.article.textCursor()
            cursor.clearSelection()
            self.article.setTextCursor(cursor)
        self.hint.setPlainText(item["text"]+"\n\n"+item["action"]+"\n\n"+item["fragment"])

    def fix_one(self):
        from auto_upload.automation import digest
        if not self.leave_notes():return
        problem=self.issues[self.problems.currentRow()]
        if QMessageBox.question(self,"Sửa một lỗi",problem["text"]+"\nGửi nguồn và phần liên quan cho AI? Bản cũ được giữ trong lịch sử.")!=QMessageBox.Yes:return
        self.accept()
        self.manager.launch("Viết lại",[dict(self.row,edit_issue=problem,edit_hash=digest(self.ai),pending_edit=self.pending)])

    def store_notes(self):
        from auto_upload.product_review import save_notes
        try:
            values=[f.toPlainText().strip() for f in self.fields]
            save_notes(self.row["path"],self.product,values)
            self.initial=values
            self.note_tab.setText("Ghi chú"+(" •" if any(values) else ""))
            self.summary.setText("Đã lưu ghi chú · Áp dụng ở lần viết tiếp theo")
            return True
        except (OSError,ValueError) as exc:
            QMessageBox.warning(self,"Không thể lưu ghi chú",str(exc))
            return False

    def leave_notes(self):
        if [f.toPlainText().strip() for f in self.fields]==self.initial:return True
        choice=QMessageBox.question(self,"Ghi chú","Lưu thay đổi trước khi tiếp tục?",
            QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Save)
        return choice==QMessageBox.Discard or (choice==QMessageBox.Save and self.store_notes())

    def reject(self):
        if self.leave_notes():super().reject()

    def run(self,action):
        if not self.leave_notes():return
        self.manager.table.setCurrentCell(self.manager.rows.index(self.row),3)
        self.accept()
        if action=="edit":self.manager.edit(self.row)
        else:self.manager.action("Duyệt" if action=="approve" else "Viết lại",single=True)
