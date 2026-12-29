"""Optional release lookup and a strictly allowlisted diagnostic report."""
import json
import platform
from pathlib import Path

import httpx
from PySide6 import __version__ as qt_version
from PySide6.QtCore import QThread, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox

VERSION = "1.0.0-rc.3"
REPO = "phamvanduy1008/autoUpload_wp"


class Lookup(QThread):
    def run(self):
        self.tag = ""
        try:
            response = httpx.get(f"https://api.github.com/repos/{REPO}/releases/latest",timeout=8)
            response.raise_for_status()
            self.tag = response.json()["tag_name"].removeprefix("v")
        except (httpx.HTTPError,ValueError,KeyError):
            pass


def update(panel):
    if getattr(panel,"lookup",None):
        return
    task = panel.lookup = Lookup(panel)
    def done():
        panel.lookup = None
        task.deleteLater()
        if not task.tag:
            QMessageBox.information(panel,"Phiên bản","Chưa đọc được bản phát hành công khai.")
        elif task.tag == VERSION:
            QMessageBox.information(panel,"Phiên bản","Bạn đang dùng bản mới nhất.")
        elif QMessageBox.question(panel,"Phiên bản",f"Đang dùng {VERSION}. Bản công khai {task.tag}. Mở GitHub để kiểm tra?")==QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl(f"https://github.com/{REPO}/releases/latest"))
    task.finished.connect(done)
    task.start()


def diagnostics(panel):
    m = panel.manager
    path,_ = QFileDialog.getSaveFileName(panel,"Xuất thông tin chẩn đoán","catalogue-diagnostics.json","JSON (*.json)")
    if not path:return
    report = dict(version=VERSION,windows=platform.release(),python=platform.python_version(),
                  pyside=qt_version,products=len(m.items),written=sum(bool(r.get("valid")) for r in m.items),
                  duplicate_rows=sum(bool(r.get("duplicate")) for r in m.items),
                  conflicts=len(getattr(panel.cloud,"conflicts",{})),cloud_configured=bool(getattr(panel.cloud,"config",{})))
    try:
        with Path(path).open("x",encoding="utf8") as f:
            json.dump(report,f,indent=2)
        m.status.setText("Đã xuất thông tin kỹ thuật và số lượng. Không chứa khóa và nội dung bài.")
    except OSError:
        QMessageBox.warning(panel,"Chẩn đoán","Chọn tên tệp mới trong thư mục có quyền ghi.")
