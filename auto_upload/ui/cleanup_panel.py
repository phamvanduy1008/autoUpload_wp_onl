"""Local, idle-only housekeeping with an explicit dry run."""
from PySide6.QtCore import QThread, QTimer, QDate
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)
from auto_upload import HOME, ROOT
from auto_upload.retention import sweep


class CleanupJob(QThread):
    def __init__(self,parent,days,remove):
        super().__init__(parent)
        self.days,self.remove = days,remove
        self.result = None

    def run(self):
        try:
            self.result = sweep(HOME, ROOT/"output", self.days,remove=self.remove)
        except (OSError, RuntimeError):
            pass


class CleanupPanel(QWidget):
    job = None

    def __init__(self, manager):
        super().__init__()
        self.manager = manager
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,10,0,8)
        line = QHBoxLayout()
        layout.addLayout(line)
        line.addWidget(QLabel("Tự dọn tệp tạm sau"))
        self.days = QComboBox()
        for n in (3,7,14,30,0):
            self.days.addItem(f"{n} ngày" if n else "Tắt",n)
        stored = str(manager.settings.value("cleanup/days","7"))
        index = self.days.findData(int(stored)) if stored in ("3","7","14","30","0") else -1
        self.days.setCurrentIndex(index if index >= 0 else self.days.findData(7))
        self.days.currentIndexChanged.connect(self.changed)
        line.addWidget(self.days)
        line.addStretch()
        self.scan = QPushButton("Xem dung lượng có thể dọn")
        self.scan.clicked.connect(lambda:self.start(False))
        line.addWidget(self.scan)
        info = QLabel("Chỉ dọn HTML xem trước, ảnh đệm Cloud không dùng và cache AI có bản tương ứng trên máy. Giữ bài chính, ảnh, bản dở và lịch sử.")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.summary = QLabel(str(manager.settings.value("cleanup/summary","")))
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.scan.setEnabled(bool(self.days.currentData()))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.idle)
        self.timer.start(15*60*1000)
        QTimer.singleShot(60000,self.idle)

    def changed(self):
        days = self.days.currentData()
        self.manager.settings.setValue("cleanup/days",days)
        self.scan.setEnabled(bool(days))
        self.summary.setText("Đã lưu thời hạn." if days else "Đã tắt dọn tự động.")

    def idle(self):
        m = self.manager
        if (not self.days.currentData() or self.job or m.job or QApplication.activeModalWidget()
                or getattr(m,"daily_job",None) or m.channel_panel.cloud.worker or m.channel_panel.testing
                or m.pdf.proc or m.imports.board.job or m.imports.photo.job or m.imports.board.reference):
            return
        if m.settings.value("cleanup/date") != QDate.currentDate().toString("yyyy-MM-dd"):
            self.start(True)

    def start(self,remove):
        if not self.days.currentData() or self.job or not self.manager.free():return
        self.setEnabled(False)
        self.summary.setText("Đang kiểm tra tệp tạm…")
        self.job = CleanupJob(self,self.days.currentData(),remove)
        self.job.finished.connect(self.done)
        self.job.start()

    def done(self):
        job,self.job = self.job,None
        self.setEnabled(True)
        job.deleteLater()
        if job.result is None:
            self.summary.setText("Chưa kiểm tra được thư mục. Sẽ thử lại sau.")
            return
        count,size,errors = job.result
        prefix = "Đã dọn" if job.remove else "Có thể dọn"
        text = f"{prefix} {count} tệp · {size/1048576:.2f} MB · {errors} tệp bận"
        if job.remove:
            date = QDate.currentDate().toString("yyyy-MM-dd")
            text = date+" · "+text
            self.manager.settings.setValue("cleanup/date",date)
            self.manager.settings.setValue("cleanup/summary",text)
        self.summary.setText(text)
