"""Run a small controlled comparison without replacing articles or creating queue jobs."""
import time
from PySide6.QtCore import QThread,Signal
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QLabel,QTableWidget,QTableWidgetItem,
    QAbstractItemView,QHeaderView,QHBoxLayout,QPushButton,QMessageBox)
from auto_upload.ai_routes import Writer
from auto_upload.automation import read,FAST_VERSION
from auto_upload.catalogue_jobs import friendly
from auto_upload.content.batch_rate import BatchRate
from auto_upload.content.gemini_content import prepare,digest
from auto_upload.content.optimized_writer import optimized
from auto_upload.content.seo_checks import audit


def sample(row,model,client,rate):
    from auto_upload.content.template_prompt import load,instructions
    from auto_upload.product_review import context
    path=row["path"]
    product=read(path)
    enriched,notes=context(path,product)
    settings={"default":instructions(load(product) if product.get("Dữ liệu cột") else None)+notes,"repairs":0}
    key,parts,_=prepare(path,enriched,model,settings,False)
    article=optimized(client,rate,model,key,parts,FAST_VERSION,enriched,"fast",settings,"")
    from auto_upload.content.seo_checks import editorial_issues
    article["editorial_blocks"]=editorial_issues(enriched,article)
    article["source"]=digest(product)
    report=audit(product,article["content"])
    score=sum(v is True for v in report["checks"].values())
    return article,f'{score}/{len(report["checks"])} · {report["main_words"]} từ'


class Trial(QThread):
    result=Signal(int,object,str)
    def run(self):
        rate=BatchRate()
        client=None
        i=0
        self.status="Đã chạy xong · Kết quả chỉ giữ đến khi đóng cửa sổ."
        try:
            client=Writer(self.model,"")
            for i,row in enumerate(self.rows):
                if self.isInterruptionRequested():
                    self.status="Đã dừng."
                    break
                rate.begin()
                self.result.emit(i,None,"Đang viết…")
                start=time.monotonic()
                try:
                    article,score=sample(row,self.model,client,rate)
                    self.result.emit(i,article,score+f' · {article["usage"]["total"]} token · {len(article["calls"])} lượt · {time.monotonic()-start:.1f}s')
                except Exception as exc:
                    self.result.emit(i,None,friendly(exc))
                    if getattr(exc,"code",None) in (401,402,403,404,429):
                        self.status="Đã dừng · Kiểm tra khóa, model hoặc hạn mức."
                        break
        except Exception as exc:
            self.status=friendly(exc)
        finally:
            rate.close(client)
            if client:client.close()


class Comparison(QDialog):
    def __init__(self,parent,rows):
        super().__init__(parent)
        self.setWindowTitle("So sánh AI · Không thay bài đã lưu")
        self.resize(1100,440)
        self.results={}
        layout=QVBoxLayout(self)
        model=parent.model.currentText()
        layout.addWidget(QLabel(f"Viết thử {len(rows)} bài bằng {model}"))
        note=QLabel("Dùng dữ liệu chữ, không đổi model. Mỗi bài có thể cần nhiều lượt API để đủ độ dài. Có thể tính phí theo tài khoản. Nhấp đúp cột bài để xem.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table=t=QTableWidget(len(rows),3)
        t.setHorizontalHeaderLabels(["Sản phẩm","Bản đã lưu · SEO nội bộ","Bản thử · SEO nội bộ"])
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        t.verticalHeader().setDefaultSectionSize(62)
        for i,r in enumerate(rows):
            line=f'{r["model"]} · {r["score"]} · {r["words"]} từ · {r["usage"].get("total",0)} token'
            for j,text in enumerate((r["name"],line,"Chưa chạy")):
                t.setItem(i,j,QTableWidgetItem(text))
        layout.addWidget(t)
        self.status=QLabel("Kết quả thử chỉ giữ trong cửa sổ này.")
        layout.addWidget(self.status)
        bar=QHBoxLayout()
        bar.addStretch()
        layout.addLayout(bar)
        self.stop=QPushButton("Đóng")
        self.start=QPushButton("Bắt đầu so sánh")
        self.start.setObjectName("primary")
        bar.addWidget(self.stop)
        bar.addWidget(self.start)
        self.job=Trial(self)
        self.job.rows=rows
        self.job.model=model
        self.job.result.connect(self.receive)
        self.job.finished.connect(self.done_trial)
        self.start.clicked.connect(self.begin)
        self.stop.clicked.connect(self.reject)
        t.cellDoubleClicked.connect(self.preview)

    def begin(self):
        self.start.setEnabled(False)
        self.stop.setText("Dừng sau bài này")
        self.job.start()

    def done_trial(self):
        self.status.setText(self.job.status)
        self.stop.setText("Đóng")

    def receive(self,i,data,text):
        self.table.item(i,2).setText(text)
        if data:self.results[i]=data

    def preview(self,i,j):
        from auto_upload.ui.article_preview import show
        if j==1 or (j==2 and i in self.results):
            show(self,self.job.rows[i]["path"],self.results[i] if j==2 else None)

    def closeEvent(self,event):
        if self.job.isRunning():
            self.reject()
            event.ignore()
        else:super().closeEvent(event)

    def reject(self):
        if self.job.isRunning():
            self.job.requestInterruption()
            self.status.setText("Đang chờ bài hiện tại hoàn tất…")
        else:super().reject()


def compare(parent):
    if not parent.free():return
    rows=parent.picked()
    if not 1<=len(rows)<=5 or not all(r["valid"] for r in rows):
        return QMessageBox.information(parent,"So sánh AI","Tích từ 1 đến 5 sản phẩm đã có bài trên máy.")
    dialog=Comparison(parent,rows)
    dialog.exec()
    dialog.deleteLater()
