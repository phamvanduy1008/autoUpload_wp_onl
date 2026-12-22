"""Rich-text editing for local catalogue articles."""
import json
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QKeySequence, QShortcut, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextListFormat
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTextEdit, QTabWidget, QVBoxLayout, QWidget,
)

from auto_upload.content.gemini_content import IMAGE_MARKERS, clean_html, public_data, validate
from auto_upload.content.product_summary import HEADER, summary
from auto_upload.content.seo_checks import main_words


HEADING = re.compile(r"<h3>.*?</h3>",re.S)
BLOCK_END = re.compile(r"</(?:p|ul|ol|table|h4)>",re.S)


def body_only(html):
    """Catalogue specifications and image slots are generated outside the editor."""
    before,marker,after=html.partition(IMAGE_MARKERS[0])
    if marker and before.startswith("<h3>Thông tin sản phẩm</h3>"):
        html=after.removeprefix("</p>")
    for marker in IMAGE_MARKERS:
        html=re.sub(r"<p>\s*"+re.escape(marker)+r"\s*</p>","",html)
        html=html.replace(marker,"")
    return html


def assemble_body(prose,product):
    def image(index):
        return "<p>"+IMAGE_MARKERS[index]+"</p>"
    headings=list(HEADING.finditer(prose))
    if len(headings)<2:
        return summary(public_data(product))+image(0)+prose+image(1)+image(2)
    after_second=headings[2].start() if len(headings)>2 else len(prose)
    last_start=headings[-1].end()
    ends=list(BLOCK_END.finditer(prose,last_start))
    # With two headings, both images end up in the last section, in their required order.
    after_last=ends[(len(ends)-1)//2].end() if ends else len(prose)
    if after_last<after_second:after_last=len(prose)
    return (summary(public_data(product))+image(0)+prose[:after_second]+image(1)
            +prose[after_second:after_last]+image(2)+prose[after_last:])


def editorial_html(html):
    """Keep content formatting and discard external resources and pasted theme styles."""
    match=re.search(r"<body\b[^>]*>(.*)</body\s*>",html,re.I|re.S)
    if match:html=match[1]
    html=re.sub(r"<(/?)(?:h[12])\b[^>]*>",r"<\1h3>",html,flags=re.I)
    html=re.sub(r"<(/?)(?:h[56])\b[^>]*>",r"<\1h4>",html,flags=re.I)
    html=re.sub(r"<(/?)b\s*>",r"<\1strong>",html,flags=re.I)
    html=re.sub(r"<(/?)i\s*>",r"<\1em>",html,flags=re.I)
    def span(match):
        attrs,content=match.groups()
        if re.search(r"font-weight\s*:\s*(?:bold|[6-9]00)\b",attrs,re.I):
            content="<strong>"+content+"</strong>"
        if re.search(r"font-style\s*:\s*italic\b",attrs,re.I):
            content="<em>"+content+"</em>"
        return content
    # Qt exports bold and italic as CSS spans. Use semantic tags for publishing.
    spans=re.compile(r"<span\b([^>]*)>((?:(?!<span\b).)*?)</span>",re.I|re.S)
    while spans.search(html):
        html=spans.sub(span,html)
    html=clean_html(html)
    return re.sub(r"<p>\s*(?:<br\s*/?>|&nbsp;|\u00a0)?\s*</p>","",html).strip()


class ArticleTextEdit(QTextEdit):
    def insertFromMimeData(self,source):
        if source.hasHtml():
            self.paste_html(editorial_html(source.html()))
        elif source.hasText():
            text=source.text()
            if re.search(r"^#{1,6} +\S|^[-*] +\S|^\d+[.)] +\S",text,re.M):
                from PySide6.QtGui import QTextDocument
                markdown=QTextDocument()
                markdown.setMarkdown(text)
                self.paste_html(editorial_html(markdown.toHtml()))
            else:
                self.insertPlainText(text)


    def paste_html(self,html):
        cursor=self.textCursor()
        start=cursor.selectionStart()
        cursor.setPosition(start)
        at_start=cursor.positionInBlock()==0
        edit=self.textCursor()
        edit.beginEditBlock()
        self.insertHtml(html)
        # Qt may inherit the receiving block type for the first pasted heading.
        heading=re.match(r"<h([34])>",html)
        if at_start and heading:
            cursor.setPosition(start)
            fmt=cursor.blockFormat()
            fmt.setHeadingLevel(int(heading[1]))
            cursor.setBlockFormat(fmt)
        edit.endEditBlock()


class ArticleEditor(QDialog):
    fields=(
        ("focus_keyword","Cụm từ khóa chính"),("seo_title","Tiêu đề SEO"),("slug","Đường dẫn"),
        ("meta_description","Mô tả meta"),("short_description","Mô tả ngắn"),
    )

    def __init__(self,content,product,parent=None):
        super().__init__(parent)
        self.original=content
        self.product=product
        self.value=None
        self.setWindowTitle("Soạn bài sản phẩm")
        self.resize(1020,min(740,self.screen().availableGeometry().height()-60))
        outer=QVBoxLayout(self)
        outer.setContentsMargins(18,14,18,14)
        outer.setSpacing(9)
        label=QLabel("Tiêu đề bài viết")
        label.setObjectName("fieldLabel")
        outer.addWidget(label)
        self.title=QLineEdit(content["title"])
        label.setBuddy(self.title)
        outer.addWidget(self.title)
        self.tabs=QTabWidget()
        self.tabs.setObjectName("articleEditorTabs")
        outer.addWidget(self.tabs,1)
        writing=QWidget()
        layout=QVBoxLayout(writing)
        self.tabs.addTab(writing,"Nội dung")
        toolbar=QHBoxLayout()
        layout.addLayout(toolbar)
        self.blocks=QComboBox()
        self.blocks.addItems(["Đoạn văn","Tiêu đề mục (H3)","Tiêu đề phụ (H4)"])
        self.blocks.setAccessibleName("Định dạng đoạn")
        self.blocks.activated.connect(self.set_heading)
        toolbar.addWidget(self.blocks)
        self.bold=self.tool(toolbar,"Đậm",self.toggle_bold,checkable=True)
        self.italic=self.tool(toolbar,"Nghiêng",self.toggle_italic,checkable=True)
        self.tool(toolbar,"Danh sách",lambda:self.set_list(QTextListFormat.ListDisc))
        self.tool(toolbar,"Đánh số",lambda:self.set_list(QTextListFormat.ListDecimal))
        self.tool(toolbar,"Dán",lambda:self.editor.paste())
        self.tool(toolbar,"Xóa định dạng",self.clear_format)
        toolbar.addStretch()
        self.undo=self.tool(toolbar,"Hoàn tác",lambda:self.editor.undo())
        self.redo=self.tool(toolbar,"Làm lại",lambda:self.editor.redo())
        self.editor=ArticleTextEdit()
        self.editor.setObjectName("editorCanvas")
        self.editor.setAccessibleName("Nội dung bài viết")
        self.editor.setPlaceholderText("Dán hoặc nhập bài viết tại đây")
        self.editor.document().setDefaultStyleSheet(
            "h3{font-size:20px;margin-top:18px} h4{font-size:16px;margin-top:12px} p{margin:0 0 12px}")
        self.editor.setHtml(body_only(content["content_html"]))
        self.editor.document().setDocumentMargin(16)
        self.editor.document().setUndoRedoEnabled(True)
        self.editor.document().setModified(False)
        layout.addWidget(self.editor,1)
        self.count=QLabel()
        self.count.setObjectName("stats")
        layout.addWidget(self.count)
        self.editor.textChanged.connect(self.update_count)
        self.editor.currentCharFormatChanged.connect(self.sync_toolbar)
        self.editor.cursorPositionChanged.connect(self.sync_toolbar)
        self.editor.undoAvailable.connect(self.undo.setEnabled)
        self.editor.redoAvailable.connect(self.redo.setEnabled)
        self.undo.setEnabled(False)
        self.redo.setEnabled(False)

        seo=QWidget()
        seo_layout=QVBoxLayout(seo)
        form=QFormLayout()
        form.setVerticalSpacing(10)
        seo_layout.addLayout(form)
        seo_layout.addStretch()
        self.seo={}
        self.meta_count=QLabel()
        self.meta_count.setObjectName("stats")
        self.short_count=QLabel()
        self.short_count.setObjectName("stats")
        for key,caption in self.fields:
            if key in ("meta_description","short_description"):
                field=QTextEdit()
                field.setAcceptRichText(False)
                field.setPlainText(content[key])
                field.setFixedHeight(76)
            else:field=QLineEdit(content[key])
            self.seo[key]=field
            form.addRow(caption,field)
            if key=="meta_description":
                form.addRow("",self.meta_count)
                field.textChanged.connect(self.update_meta)
            elif key=="short_description":
                form.addRow("",self.short_count)
                field.textChanged.connect(self.update_meta)
        self.seo["focus_keyword"].textChanged.connect(self.update_meta)
        self.tabs.addTab(seo,"SEO")
        self.update_meta()

        hint=QLabel("Thông số và ba vị trí ảnh được lấy từ catalogue khi lưu. Bản lưu nằm trên máy.")
        hint.setWordWrap(True)
        hint.setObjectName("headerSub")
        outer.addWidget(hint)
        buttons=QDialogButtonBox(QDialogButtonBox.Cancel)
        self.recovery_label=QLabel()
        outer.addWidget(self.recovery_label)
        self.recovery_label.hide()
        buttons.button(QDialogButtonBox.Cancel).setText("Hủy")
        save=buttons.addButton("Lưu phiên bản mới  ·  Ctrl+S",QDialogButtonBox.AcceptRole)
        save.setObjectName("primary")
        buttons.accepted.connect(self.submit)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        for shortcut,callback in ((QKeySequence.Bold,self.toggle_bold),
                                  (QKeySequence.Italic,self.toggle_italic),(QKeySequence.Save,self.submit)):
            binding=QShortcut(shortcut,self)
            binding.setContext(Qt.WidgetWithChildrenShortcut)
            binding.activated.connect(callback)
        self.update_count()
        self.sync_toolbar()
        self.editor.setFocus()

    def enable_recovery(self,path):
        from PySide6.QtCore import QTimer
        self.recovery_path=path
        self.recovery_owned=False
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(900)
        self.timer.timeout.connect(self.backup)
        self.draft_fields=dict(self.seo,title=self.title)
        if path.is_file():
            try:
                data=json.loads(path.read_text(encoding="utf8"))
                if not isinstance(data,dict) or not isinstance(data.get("body_changed"),bool) or not all(
                        isinstance(data.get(k),str) for k in (*self.draft_fields,"body")):
                    raise ValueError()
            except (ValueError,OSError):
                QMessageBox.warning(self,"Bản nháp","Không đọc được bản nháp. Đang mở phiên bản đã lưu.")
                data=None
            if data and QMessageBox.question(self,"Khôi phục bản nháp","Mở lại nội dung chưa lưu của bài này?",
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.Yes)==QMessageBox.Yes:
                for key,field in self.draft_fields.items():
                    if isinstance(field,QTextEdit):field.setPlainText(data[key])
                    else:field.setText(data[key])
                if data["body_changed"]:
                    self.editor.setHtml(data["body"])
                    self.editor.document().setModified(True)
            else:
                from uuid import uuid4
                try:path.rename(path.with_suffix(f".{uuid4().hex}.bak"))
                except OSError:
                    self.recovery_label.setText("Không thể cất bản nháp cũ · Tự lưu tạm tắt")
                    self.recovery_label.show()
                    return
        self.recovery_owned=True
        self.recovery_label.show()
        self.recovery_label.setText("Tự lưu nháp trên máy · Đóng cửa sổ để tiếp tục sau")
        for field in (*self.draft_fields.values(),self.editor):
            field.textChanged.connect(lambda *_:self.timer.start())
        self.finished.connect(self.flush_backup)

    def flush_backup(self,*_):
        if self.timer.isActive():
            self.timer.stop()
            self.backup()

    def backup(self):
        from auto_upload.pdf.product_json import write_record
        data={k:(w.toPlainText() if isinstance(w,QTextEdit) else w.text()) for k,w in self.draft_fields.items()}
        data.update(body=self.editor.toHtml(),body_changed=self.editor.document().isModified())
        try:
            write_record(self.recovery_path,data)
            self.recovery_label.setText("Đã lưu nháp trên máy · Ctrl+S để tạo phiên bản mới")
        except OSError:
            self.recovery_label.setText("Không thể tự lưu nháp · Hãy sao chép nội dung trước khi đóng")

    def clear_recovery(self):
        if not self.recovery_owned:return
        try:self.recovery_path.unlink(missing_ok=True)
        except OSError:pass

    @staticmethod
    def tool(layout,text,action,checkable=False):
        button=QPushButton(text)
        button.setFocusPolicy(Qt.NoFocus)
        button.setCheckable(checkable)
        if checkable:button.setObjectName("editorToggle")
        button.clicked.connect(action)
        layout.addWidget(button)
        return button

    def sync_toolbar(self,*_):
        self.bold.setChecked(self.editor.fontWeight()>=QFont.Bold)
        self.italic.setChecked(self.editor.fontItalic())
        level=self.editor.textCursor().blockFormat().headingLevel()
        self.blocks.setCurrentIndex({3:1,4:2}.get(level,0))

    def set_heading(self,index):
        cursor=self.editor.textCursor()
        cursor.beginEditBlock()
        if cursor.currentList():
            cursor.currentList().remove(cursor.block())
        fmt=QTextBlockFormat()
        fmt.setHeadingLevel((0,3,4)[index])
        fmt.setTopMargin(12 if index else 0)
        fmt.setBottomMargin(7)
        cursor.mergeBlockFormat(fmt)
        char=QTextCharFormat()
        char.setFontPointSize((11,15,12)[index])
        char.setFontWeight(QFont.Bold if index else QFont.Normal)
        if not cursor.hasSelection():cursor.select(QTextCursor.BlockUnderCursor)
        cursor.mergeCharFormat(char)
        cursor.endEditBlock()
        self.editor.setFocus()

    def toggle_bold(self):
        if not self.tabs.currentIndex():
            self.editor.setFontWeight(QFont.Normal if self.editor.fontWeight()>=QFont.Bold else QFont.Bold)

    def toggle_italic(self):
        if not self.tabs.currentIndex():self.editor.setFontItalic(not self.editor.fontItalic())

    def set_list(self,style):
        cursor=self.editor.textCursor()
        if cursor.currentList() and cursor.currentList().format().style()==style and not cursor.hasSelection():
            cursor.currentList().remove(cursor.block())
        else:cursor.createList(style)
        self.editor.setFocus()

    def clear_format(self):
        cursor=self.editor.textCursor()
        if not cursor.hasSelection():cursor.select(QTextCursor.BlockUnderCursor)
        cursor.setCharFormat(QTextCharFormat())
        self.editor.setFocus()

    def update_count(self):
        prose=editorial_html(self.editor.toHtml())
        words=main_words(HEADER+prose)
        headings=len(HEADING.findall(prose))
        self.count.setText(f"{words:,} từ thân bài   ·   {headings}/6 tiêu đề mục")

    def update_meta(self):
        from auto_upload.content.seo_checks import plain
        focus=plain(self.seo["focus_keyword"].text())
        pattern=re.compile(r"(?<!\w)"+re.escape(focus)+r"(?!\w)")
        for field,label,low,high,unit in (
            ("meta_description",self.meta_count,140,155,"ký tự"),
            ("short_description",self.short_count,20,49,"từ"),
        ):
            value=self.seo[field].toPlainText().strip()
            size=len(value) if field=="meta_description" else len(value.split())
            has_key=bool(focus and pattern.search(plain(value)))
            status="Có cụm chính" if has_key else "Thiếu cụm chính"
            mark="✓" if has_key and low<=size<=high else "!"
            label.setText(f"{mark}  {size} {unit}  ·  Mục tiêu {low}–{high}  ·  {status}")

    def submit(self):
        content=dict(self.original,title=self.title.text().strip())
        for key,field in self.seo.items():
            content[key]=(field.toPlainText() if isinstance(field,QTextEdit) else field.text()).strip()
        if self.editor.document().isModified():
            prose=editorial_html(self.editor.toHtml())
            if not self.editor.toPlainText().strip():
                QMessageBox.warning(self,"Nội dung trống","Hãy nhập hoặc dán nội dung trước khi lưu.")
                return
            content["content_html"]=assemble_body(prose,self.product)
        if content==self.original:
            self.reject()
            return
        content["requires_review"]=True
        content["review_reason"]="Bài đã chỉnh trên máy. Cần duyệt lại."
        try:
            self.value=validate(json.dumps(content,ensure_ascii=False))
        except ValueError as exc:
            QMessageBox.warning(self,"Chưa lưu được bài",str(exc) if type(exc) is ValueError else
                                "Kiểm tra tiêu đề, từ khóa, mô tả SEO và đường dẫn không dấu.")
            return
        self.accept()
