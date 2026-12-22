"""Keyboard navigation without changing the checked batch."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QLineEdit,QListWidget,QVBoxLayout


def choose(manager,fold):
    dialog=QDialog(manager)
    dialog.setWindowTitle("Tìm nhanh · Enter để mở · Esc để đóng")
    dialog.resize(620,420)
    layout=QVBoxLayout(dialog)
    field=QLineEdit()
    field.setPlaceholderText("Tên trang, sản phẩm hoặc SKU…")
    results=QListWidget()
    layout.addWidget(field)
    layout.addWidget(results)
    choices=[]

    def refresh(text):
        query=fold(text)
        results.clear()
        choices.clear()
        for i,button in enumerate(manager.nav):
            if button.isEnabled() and query in fold(button.text()):
                results.addItem("Trang   ·   "+button.text())
                choices.append((i,None))
        for row in manager.items:
            if query in row["_search"]:
                results.addItem(f'{row["sku"]}   ·   {row["name"]}')
                choices.append((1,row["path"]))
                if len(choices)>=60:break
        results.setCurrentRow(0)

    field.textChanged.connect(refresh)
    field.returnPressed.connect(dialog.accept)
    results.itemActivated.connect(dialog.accept)
    from PySide6.QtGui import QShortcut
    for key,step in (Qt.Key_Down,1),(Qt.Key_Up,-1):
        shortcut=QShortcut(key,field)
        shortcut.setContext(Qt.WidgetShortcut)
        shortcut.activated.connect(lambda delta=step:results.setCurrentRow(
            max(0,min(results.count()-1,results.currentRow()+delta))))
    refresh("")
    accepted=dialog.exec()
    index=results.currentRow()
    dialog.deleteLater()
    if accepted and index>=0:return choices[index]
