"""Project handoff runs off the UI thread with a separate database connection."""
from pathlib import Path
from PySide6.QtCore import QThread, Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QCheckBox, QLineEdit, QDialogButtonBox,
    QFileDialog, QMessageBox, QProgressBar)
from auto_upload.catalogue_jobs import Registry
from auto_upload.projects import Projects
from auto_upload.transfer import export_zip, import_zip, inspect_zip
from auto_upload.ui.import_pane import label


class TransferJob(QThread):
    def __init__(self, manager, path, options, name=None):
        super().__init__(manager)
        self.home = manager.projects.root.parent
        self.output = manager.projects.output
        self.site = manager.store.site
        self.source = manager.project
        self.path, self.options, self.name = path, options, name
        self.error = None

    def run(self):
        try:
            projects = Projects(self.home, self.output)
            store = Registry(self.site, self.home/"desktop.sqlite")
            try:
                if self.name is None:
                    self.result = export_zip(projects,self.source,store,self.path,**self.options)
                else:
                    from auto_upload.safety import checkpoint,space
                    from zipfile import ZipFile
                    with ZipFile(self.path) as z:
                        space(self.output,sum(i.file_size for i in z.infolist()))
                    checkpoint(self.home)
                    self.result = import_zip(projects,store,self.path,self.name,**self.options)
                    self.entries = projects.entries
            finally:
                store.close()
        except Exception as exc:
            self.error = str(exc)[:400] or type(exc).__name__


class Busy(QDialog):
    def reject(self):
        # Keep the manager locked until the worker has closed its files.
        pass


def counts(info):
    return (f'{info["products"]} sản phẩm  ·  {info["articles"]} bài viết  ·  '
            f'{info["approved"]} đã duyệt  ·  {info["links"]} liên kết web')


def restore_project(manager):
    if not manager.free():return
    title = "Khôi phục dự án từ bản sao lưu"
    dlg = QDialog(manager)
    dlg.setWindowTitle(title)
    dlg.setFixedWidth(510)
    box = QVBoxLayout(dlg)
    box.setSpacing(12)
    def check(text,checked=False):
        b=QCheckBox(text)
        b.setChecked(checked)
        box.addWidget(b)
        return b
    path,_=QFileDialog.getOpenFileName(manager,title,"","Catalogue Studio (*.zip)")
    if not path:return
    try:
        info=inspect_zip(path)
        suggested=info["name"]
        if not isinstance(suggested,str):raise ValueError()
    except Exception:
        QMessageBox.warning(manager,title,"ZIP hỏng hoặc không phải bản xuất Catalogue Studio.")
        return
    box.addWidget(label(counts(info),"heading"))
    box.addWidget(label("Tên dự án trên máy này"))
    name=QLineEdit(suggested)
    box.addWidget(name)
    tip=label("")
    box.addWidget(tip)
    if info["wholesale"] or info["pdf"]:
        box.addWidget(label("Gói có dữ liệu nội bộ. Kiểm tra trước khi chia sẻ tiếp."))
    reviews=check(f'Khôi phục ghi chú AI và lịch sử biên tập ({info["reviews"]} sản phẩm) · chỉ chọn khi tin nguồn')
    reviews.setVisible(bool(info["reviews"]))
    approved=check(f'Giữ trạng thái duyệt ({info["approved"]} bài)',bool(info["approved"]))
    approved.setEnabled(bool(info["approved"]))
    box.addWidget(label("Chỉ giữ dấu duyệt nếu bạn tin tưởng người gửi. Dấu duyệt áp dụng cho kênh đang chọn."))
    history=check("Nhập liên kết và trạng thái đăng từ website gốc")
    history.setVisible(bool(info["links"]))
    history.setEnabled(bool(manager.store.site and manager.store.site==info["site"]))
    if info["links"]:
        box.addWidget(label(f'Kênh gốc · {info["site"]}. Chỉ nhập vào đúng kênh và giữ liên kết đã có.'))
    buttons=QDialogButtonBox()
    buttons.addButton("Hủy",QDialogButtonBox.RejectRole)
    ok=buttons.addButton(title,QDialogButtonBox.AcceptRole)
    ok.setObjectName("primary")
    box.addWidget(buttons)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    def validate_name(text):
        try:
            tip.setText(str(manager.projects.destination(text)))
            ok.setEnabled(True)
        except (ValueError,OSError) as exc:
            tip.setText(str(exc))
            ok.setEnabled(False)
    name.textChanged.connect(validate_name)
    validate_name(name.text())
    if not dlg.exec():return
    options=dict(reviews=reviews.isChecked(),approvals=approved.isChecked() and approved.isEnabled(),history=history.isChecked())
    options["checksum"]=info["checksum"]
    wait=Busy(manager)
    wait.setWindowTitle(title)
    wait.setWindowFlag(Qt.WindowCloseButtonHint,False)
    wait.setMinimumWidth(390)
    layout=QVBoxLayout(wait)
    layout.addWidget(label("Đang kiểm tra và khôi phục dữ liệu…"))
    bar=QProgressBar()
    bar.setRange(0,0)
    layout.addWidget(bar)
    job=TransferJob(manager,Path(path),options,name.text())
    job.finished.connect(wait.accept)
    job.start()
    wait.exec()
    job.wait()
    job.deleteLater()
    if job.error:
        QMessageBox.warning(manager,title,job.error)
        return
    project,stats=job.result
    manager.projects.entries=job.entries
    manager.activate(project)
    location=Path(project["index"]).parent
    QMessageBox.information(manager,title,counts(stats)+"\n"+str(location))


class VerifyJob(QThread):
    def run(self):
        from auto_upload.safety import verify
        try:
            count,issues=verify(self.index)
            self.result=f"{count} sản phẩm · {len(issues)} vấn đề"
            self.details="\n".join(issues)
        except Exception as exc:
            self.result="Kiểm tra bị gián đoạn"
            self.details=str(exc)


def check_files(manager):
    wait=Busy(manager)
    wait.setWindowTitle("Kiểm tra dữ liệu")
    layout=QVBoxLayout(wait)
    layout.addWidget(label("Đang đọc ảnh và đối chiếu nội dung với dữ liệu gốc…"))
    bar=QProgressBar()
    bar.setRange(0,0)
    layout.addWidget(bar)
    job=VerifyJob(manager)
    job.index=manager.index
    job.finished.connect(wait.accept)
    job.start()
    wait.exec()
    job.wait()
    result=QMessageBox(manager)
    result.setText(job.result)
    if job.details:result.setDetailedText(job.details)
    result.exec()
    job.deleteLater()


class BackupJob(QThread):
    def run(self):
        from auto_upload.safety import checkpoint,space
        try:
            if self.index:space(self.index.parent)
            checkpoint(self.home,self.rows,self.photos)
            self.error=""
        except Exception as exc:
            self.error=str(exc) or type(exc).__name__


def protect_batch(manager,home,rows,photos):
    wait=Busy(manager)
    wait.setWindowTitle("Bảo vệ dữ liệu")
    layout=QVBoxLayout(wait)
    layout.addWidget(label("Đang sao lưu trước khi thay đổi dữ liệu…"))
    job=BackupJob(manager)
    job.index,job.home,job.rows,job.photos=manager.index,home,rows,photos
    job.error="Chưa hoàn tất sao lưu"
    job.finished.connect(wait.accept)
    job.start()
    wait.exec()
    job.wait()
    job.deleteLater()
    if job.error:
        QMessageBox.warning(manager,"Chưa thể sao lưu",job.error)
        return False
    return True
