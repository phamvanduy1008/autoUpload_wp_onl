"""Explicit scope and budget for a sequential Gemini batch."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox,QDialog,QHBoxLayout,QLabel,QPushButton,
                               QSpinBox,QVBoxLayout,QComboBox)


def prioritize(parent,job):
    from PySide6.QtWidgets import QListWidget,QAbstractItemView,QMessageBox
    pending=[r for r in job.rows if r["sku"] not in job.started_skus and not r.get("repair_hash")
             and r["sku"] not in job.skipped]
    if not pending:
        return QMessageBox.information(parent,"Hàng đợi","Không còn bài chờ viết.")
    dialog=QDialog(parent)
    dialog.setWindowTitle("Ưu tiên bài chờ viết")
    dialog.resize(630,450)
    layout=QVBoxLayout(dialog)
    layout.addWidget(QLabel("Kéo bài lên trên để viết trước. Bài đã bắt đầu và lượt sửa giữ nguyên."))
    items=QListWidget()
    items.setDragDropMode(QAbstractItemView.InternalMove)
    for row in sorted(pending,key=lambda r:job.priority.get(r["sku"],len(job.priority))):
        items.addItem(f'{row["sku"]}   ·   {row.get("name","")}')
        items.item(items.count()-1).setData(Qt.UserRole,row["sku"])
    layout.addWidget(items)
    save=QPushButton("Áp dụng cho lượt đang chạy")
    save.setObjectName("primary")
    save.clicked.connect(dialog.accept)
    layout.addWidget(save)
    job.finished.connect(dialog.reject)
    if dialog.exec() and parent.job is job:
        job.priority={items.item(i).data(Qt.UserRole):i for i in range(items.count())}
    dialog.deleteLater()


class WritingDialog(QDialog):
    def __init__(self,parent,scope,rows):
        super().__init__(parent)
        self.setWindowTitle("Viết tự động")
        self.setMinimumWidth(520)
        self.rows=rows
        layout=QVBoxLayout(self)
        layout.setContentsMargins(22,20,22,20)
        layout.setSpacing(12)
        def label(text,role=""):
            widget=QLabel(text)
            widget.setTextFormat(Qt.PlainText)
            widget.setWordWrap(True)
            widget.setObjectName(role)
            layout.addWidget(widget)
            return widget
        label(scope,"sectionTitle")
        label("V11 · Viết một lượt theo dữ liệu từng sản phẩm. Kiểm tra nguồn và SEO trên máy, lưu nháp khi cần đối chiếu. Chạy theo nhóm, không theo ô tìm kiếm hay dấu tích.")
        from auto_upload.job_queue import outside_range
        self.groups={id(r):("length" if outside_range(r) else "quality" if r["valid"] else "failed" if r["error"] else "missing") for r in rows}
        errors=list(self.groups.values()).count("failed")
        lengths=list(self.groups.values()).count("length")
        quality=list(self.groups.values()).count("quality")
        self.quality=QCheckBox(f"Viết lại bài đã lưu cần kiểm tra ({quality})")
        missing=len(rows)-errors-lengths-quality
        self.length=QCheckBox(f"Viết lại bài ngoài độ dài mục tiêu ({lengths})")
        self.missing=QCheckBox(f"Chưa có nội dung ({missing})")
        self.failed=QCheckBox(f"Thử lại bài lỗi chưa có nội dung ({errors})")
        for box,count in [(self.missing,missing),(self.failed,errors),(self.length,lengths),(self.quality,quality)]:
            box.setChecked(bool(count) and box in (self.missing,self.failed))
            box.setEnabled(bool(count))
            layout.addWidget(box)
        count_row=QHBoxLayout()
        layout.addLayout(count_row)
        count_row.addWidget(QLabel("Số bài"))
        self.limit=QSpinBox()
        self.limit.setRange(1,len(rows))
        self.limit.setValue(min(5,len(rows)))
        count_row.addWidget(self.limit)
        for n in (5,10,25,None):
            b=QPushButton(str(n or "Tất cả"))
            b.clicked.connect(lambda checked=False,num=n:self.limit.setValue(num or len(rows)))
            count_row.addWidget(b)
        label(f"Model chính · {parent.model.currentText()}")
        opts=QHBoxLayout()
        layout.addLayout(opts)
        self.backup=QCheckBox("Dùng model dự phòng khi lỗi tạm thời")
        self.backup.setChecked(bool(parent.fallbacks.text().strip()))
        self.backup.setEnabled(self.backup.isChecked())
        from auto_upload import channels,ai_routes
        if ai_routes.free_provider(channels.active or {})=="groq":
            self.backup.setChecked(True)
            self.backup.setEnabled(False)
            self.backup.setText("Groq Free · tự đổi 3 model, hết lượt sẽ chờ và tự tiếp tục")
        layout.addWidget(self.backup)
        self.review_after=QCheckBox("Mở danh sách chờ duyệt sau khi kiểm tra · không đăng web")
        self.review_after.setChecked(True)
        layout.addWidget(self.review_after)
        self.estimate=label("","summary")
        self.stats=[r for r in parent.items if r["valid"] and r["usage"].get("total")]
        footer=QHBoxLayout()
        layout.addLayout(footer)
        footer.addStretch()
        cancel=QPushButton("Hủy")
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.submit=QPushButton()
        self.submit.setObjectName("primary")
        self.submit.clicked.connect(self.accept)
        footer.addWidget(self.submit)
        for sig in (self.quality.toggled,self.missing.toggled,self.length.toggled,self.failed.toggled,self.limit.valueChanged,
                    self.backup.toggled):
            sig.connect(self.refresh)
        self.refresh()

    def refresh(self,*args):
        candidates=[r for r in self.rows if getattr(self,self.groups[id(r)]).isChecked()]
        self.limit.setMaximum(max(1,len(candidates)))
        self.chosen=[dict(r,repairs=0,use_fallback=self.backup.isChecked())
                     for r in candidates[:self.limit.value()]]
        n=len(self.chosen)
        self.submit.setText(f"Bắt đầu viết ({n})")
        self.submit.setEnabled(bool(n))
        if not n:
            self.estimate.setText("Chọn nhóm cần xử lý. Bài đã lưu chỉ được sửa khi bạn tích chọn.")
            return
        text="STT "+", ".join(str(r["stt"] or r["sku"]) for r in self.chosen[:8])
        if n>8:text+=f" và {n-8} bài khác"
        if self.stats:
            tokens=n*sum(r["usage"]["total"] for r in self.stats)/len(self.stats)
            samples=[r["seconds"] for r in self.stats if r["seconds"]>0]
            text+=f"\nƯớc tính theo {len(self.stats)} bài đã lưu · {tokens:,.0f} token"
            if samples:text+=f" · {n*sum(samples)/len(samples)/60:.1f} phút gọi API, chưa tính thời gian chờ"
        self.estimate.setText(text)
