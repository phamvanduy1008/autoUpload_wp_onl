from PySide6.QtCore import Qt,QThread,QTimer
from PySide6.QtWidgets import QButtonGroup,QStackedWidget,QGridLayout,QMenu
from auto_upload import ai_routes as ai
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QComboBox,QLabel,
    QLineEdit,QPushButton,QCheckBox,QMessageBox,QScrollArea,QDialog)
from auto_upload import automation
from auto_upload.channels import KEYS
from auto_upload.content.model_pool import model_order

PROVIDER_NAMES={"gemini":"Gemini","groq":"Groq","openrouter":"OpenRouter"}


def heading(text):
    label=QLabel(text)
    label.setObjectName("sectionTitle")
    return label


def btn(text,callback,primary=False):
    b=QPushButton(text)
    if primary:b.setObjectName("primary")
    b.clicked.connect(lambda _:callback())
    return b


class ChannelDialog(QDialog):
    def __init__(self,panel,new):
        super().__init__(panel)
        self.panel=panel
        channels=panel.manager.channels
        self.key="" if new else channels.current
        self.base=channels.items[channels.current]
        self.clone=not new and not self.key
        self.setWindowTitle("Thêm kênh" if new else "Chỉnh sửa kênh")
        self.resize(650,min(760,self.screen().availableGeometry().height()-80))
        layout=QVBoxLayout(self)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        area=QWidget()
        scroll.setWidget(area)
        layout.addWidget(scroll)
        form=QFormLayout(area)
        form.setVerticalSpacing(7)
        self.fields={}
        def field(key,title,value="",hint=""):
            edit=QLineEdit(value)
            edit.setPlaceholderText(hint)
            self.fields[key]=edit
            form.addRow(title,edit)
            return edit
        form.addRow(heading("Website WordPress"))
        field("name","Tên kênh","" if new else self.base["name"] if self.key else self.base["url"].removeprefix("https://"),"Ví dụ · Cửa hàng Hà Nội")
        field("url","Website","" if new else self.base["url"],"https://example.com").setReadOnly(bool(self.key))
        mode=self.mode=QComboBox()
        mode.addItem("WooCommerce · Sản phẩm","woo")
        mode.addItem("WordPress · Bài viết","wp")
        if not new:mode.setCurrentIndex(mode.findData(self.base["mode"]))
        form.addRow("Chế độ",mode)
        field("user","Tên đăng nhập","" if new else self.base["user"])
        def password(key,title):
            edit=field(key,title,hint="Để trống để giữ khóa hiện có" if not new else "")
            edit.setEchoMode(QLineEdit.Password)
            edit.setStyleSheet("QLineEdit { lineedit-password-character: 42; }")
            return edit
        password(KEYS[1],"Mật khẩu ứng dụng")
        woo=[password(KEYS[2],"Consumer Key · ck_"),password(KEYS[3],"Consumer Secret · cs_")]
        def toggle():
            for edit in woo:form.setRowVisible(edit,mode.currentData()=="woo")
        mode.currentIndexChanged.connect(toggle)
        toggle()
        self.status=QLabel("Test chỉ đọc, không đăng bài.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        info=QLabel("Khi lưu, tạo bản riêng từ .env và giữ nguyên tệp gốc." if self.clone else
                    "Khóa được lưu trong Windows Credential Manager. Khi đổi tài khoản, nhập lại mật khẩu và khóa WooCommerce.")
        info.setWordWrap(True)
        layout.addWidget(info)
        row=QHBoxLayout()
        layout.addLayout(row)
        row.addWidget(btn("Test WordPress / Woo",self.check))
        row.addStretch()
        row.addWidget(btn("Hủy",self.reject))
        row.addWidget(btn("Lưu và dùng kênh",self.submit,True))

    def reject(self):
        if not self.panel.testing:super().reject()

    def check(self):
        from auto_upload.publishing.wordpress_client import Publisher,valid_url
        try:
            url=valid_url(self.fields["url"].text().strip())
            user=self.fields["user"].text().strip()
            mode=self.mode.currentData()
            keys=[self.fields[k].text().strip() for k in KEYS[1:]]
            if url==self.base["url"] and user==self.base["user"] and (self.key or self.clone):
                for i,name in enumerate([f"wp:{url}:{user}","woo-key:"+url,"woo-secret:"+url]):
                    if not keys[i] and (not i or mode=="woo"):
                        keys[i]=automation.secret(name,KEYS[i+1])
            if not user or not keys[0] or (mode=="woo" and not all(keys)):
                raise ValueError("Điền đủ tài khoản, mật khẩu ứng dụng và khóa theo chế độ.")
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        def check():
            pub=Publisher(dict(url=url,user=user,mode=mode,consumer_key=keys[1]),keys[0],keys[2],":memory:")
            try:
                pub.check()
                return "Đã kết nối WordPress"+(" và WooCommerce" if mode=="woo" else "")
            finally:pub.close()
        self.panel.probe(self,self.status,check)

    def submit(self):
        manager=self.panel.manager
        if not manager.free():return
        fields={k:v.text().strip() for k,v in self.fields.items() if k not in KEYS}
        fields["mode"]=self.mode.currentData()
        fields.update(model=self.base["model"],fallback=self.base["fallback"])
        values={k:self.fields[k].text().strip() for k in KEYS[1:]}
        url=self.base["url"]
        try:
            if self.clone:
                names=["gemini",f'wp:{url}:{self.base["user"]}',"woo-key:"+url,"woo-secret:"+url]
                for i,k in enumerate(KEYS):
                    if i and (not self.clone or fields["url"].rstrip("/")!=url or fields["user"]!=self.base["user"]):continue
                    if values.get(k) or (i>1 and fields["mode"]!="woo"):continue
                    try:values[k]=automation.secret(names[i],k) if i else ai.saved_key("gemini")
                    except ValueError:pass
                if fields["url"].rstrip("/")==url and self.base.get("ai"):
                    fields["ai"]=self.base["ai"]
                    for provider in ai.URL:values[ai.KEY[provider]]=ai.saved_key(provider)
            manager.channels.save(self.key,fields,values,automation.vault,automation.SERVICE)
        except ValueError as exc:
            return QMessageBox.warning(self,"Kiểm tra cấu hình",str(exc))
        except Exception:
            return QMessageBox.warning(self,"Chưa lưu được","Kiểm tra quyền ghi dữ liệu và Windows Credential Manager.")
        self.panel.apply()
        self.accept()


class Probe(QThread):
    def run(self):
        import time
        start=time.monotonic()
        try:
            self.result=self.action()+f"  ·  {time.monotonic()-start:.1f} s"
        except Exception as exc:
            if isinstance(exc,ai.AIError) and exc.code==429:
                self.result=str(exc)
                return
            code=getattr(exc,"code",None) or getattr(getattr(exc,"response",None),"status_code",None)
            reason={400:"Model hoặc tham số không được hỗ trợ",401:"Kiểm tra khóa hoặc mật khẩu",
                    402:"Tài khoản không đủ hạn mức",403:"Kiểm tra quyền truy cập",404:"Không tìm thấy model hoặc endpoint",
                    429:"Hết hạn mức hoặc gửi quá nhanh",503:"Dịch vụ đang bận"}
            self.result=f"Chưa kết nối · {code or type(exc).__name__} · "+reason.get(code,"Kiểm tra mạng và cấu hình")
        finally:self.action=None


class ChannelPanel(QWidget):
    testing=False

    def probe(self,owner,label,action):
        if not self.manager.free():return
        self.testing=True
        label.setText("Đang kiểm tra…")
        owner.setEnabled(False)
        job=self.probe_job=Probe(self)
        job.action=action
        def done():
            self.testing=False
            owner.setEnabled(True)
            label.setText(job.result)
            self.refresh_quota()
            job.deleteLater()
        job.finished.connect(done)
        job.start()

    def __init__(self,manager):
        super().__init__()
        self.manager=manager
        layout=QVBoxLayout(self)
        layout.setSpacing(14)
        layout.addWidget(heading("Cài đặt theo kênh"))
        row=QHBoxLayout()
        layout.addLayout(row)
        self.picker=QComboBox()
        self.picker.setMinimumContentsLength(24)
        self.picker.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.picker,1)
        self.change=btn("Chuyển kênh",self.switch,True)
        row.addWidget(self.change)
        self.picker.currentIndexChanged.connect(self.selection_changed)
        row.addWidget(btn("+ Thêm kênh",lambda:self.edit(True)))
        tabs=QHBoxLayout()
        layout.addLayout(tabs)
        self.pages=QStackedWidget()
        layout.addWidget(self.pages)
        self.group=QButtonGroup(self)
        for i,title in enumerate(("WordPress & WooCommerce","AI viết bài","Dữ liệu và bảo mật","Đồng bộ")):
            button=QPushButton(title)
            button.setObjectName("importTab")
            button.setCheckable(True)
            self.group.addButton(button,i)
            tabs.addWidget(button)
            button.setChecked(i==0)
        self.group.idClicked.connect(self.pages.setCurrentIndex)
        tabs.addStretch()
        card=QWidget()
        card.setObjectName("panel")
        self.pages.addWidget(card)
        box=QVBoxLayout(card)
        box.setContentsMargins(20,18,20,18)
        box.setSpacing(12)
        self.current=heading("")
        self.current.setTextFormat(Qt.PlainText)
        box.addWidget(self.current)
        self.details=QLabel()
        self.details.setTextFormat(Qt.PlainText)
        box.addWidget(self.details)
        self.ai_page()
        row=QHBoxLayout()
        box.addLayout(row)
        row.addWidget(btn("Chỉnh sửa kênh đang dùng",lambda:self.edit(False),True))
        row.addWidget(btn("Kiểm tra kết nối",lambda:manager.launch("Kết nối",[{"sku":""}])))
        row.addStretch()
        self.connection=QLabel("Chưa kiểm tra kết nối")
        self.connection.setTextFormat(Qt.PlainText)
        box.addWidget(self.connection)
        self.note=QLabel()
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        box.addStretch()
        layout.addStretch()
        security=QWidget()
        security.setObjectName("panel")
        self.pages.addWidget(security)
        layout=QVBoxLayout(security)
        layout.setContentsMargins(20,18,20,18)
        layout.addWidget(heading("Dữ liệu và bảo mật"))
        row=QHBoxLayout()
        layout.addLayout(row)
        from auto_upload.automation import HOME
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        row.addWidget(btn("Kiểm tra dự án",manager.verify_project))
        row.addWidget(btn("Mở sao lưu",lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(HOME/"backups")))))
        row.addWidget(btn("Sao lưu cơ sở dữ liệu",manager.backup_databases))
        from auto_upload.ui.transfer_dialog import restore_project
        row.addWidget(btn("Khôi phục bản sao",lambda:restore_project(manager)))
        self.move=btn("Chuyển khóa .env vào Windows",manager.move_credentials)
        row.addWidget(self.move)
        row.addStretch()
        layout.addWidget(QLabel("Giờ Việt Nam · UTC+7    /    AI tối đa 10 yêu cầu/phút    /    Website 15 yêu cầu/phút"))
        from auto_upload.ui.cleanup_panel import CleanupPanel
        self.cleanup = CleanupPanel(manager)
        layout.addWidget(self.cleanup)
        from auto_upload.ui.cloud_panel import CloudPanel
        self.cloud = CloudPanel(manager)
        self.pages.addWidget(self.cloud)
        from auto_upload.ui.release import VERSION, diagnostics, update
        version=QHBoxLayout()
        version.addWidget(QLabel("Catalogue Studio "+VERSION))
        version.addStretch()
        version.addWidget(btn("Kiểm tra cập nhật",lambda:update(self)))
        version.addWidget(btn("Xuất chẩn đoán",lambda:diagnostics(self)))
        layout.addLayout(version)
        self.pages.currentChanged.connect(lambda i: self.cloud.refresh() if i == 3 else None)
        layout.addStretch()
        self.refresh()

    def selection_changed(self):
        different=self.picker.currentData()!=self.manager.channels.current
        self.change.setEnabled(different)
        if hasattr(self,"pages"):self.pages.setEnabled(not different)

    def edit(self,new):
        if self.manager.free():
            dialog=ChannelDialog(self,new)
            dialog.exec()
            dialog.deleteLater()

    def switch(self):
        m=self.manager
        if not m.free() or self.picker.currentData()==m.channels.current:return
        try:m.channels.use(self.picker.currentData())
        except OSError:return QMessageBox.warning(self,"Chưa chuyển được","Kiểm tra quyền ghi thư mục dữ liệu.")
        self.apply()

    def apply(self):
        m=self.manager
        p=m.channels.items[m.channels.current]
        m.site=m.store.site=p["url"]
        self.cloud.refresh()
        m.user=p["user"]
        m.woo_categories=[]
        m.selected.clear()
        m.latest_links.clear()
        m.links_button.setText("Link bài đăng")
        self.refresh()
        if m.index:m.reload()
        m.gen_log.history(m.store.project_events((r["sku"] for r in m.items),limit=50,writing=True))
        m.status.setText("Đang dùng "+m.site+" · Chưa kiểm tra kết nối")

    def refresh(self):
        m=self.manager
        c=m.channels
        self.picker.clear()
        for k,p in c.items.items():self.picker.addItem(p["name"]+"   ·   "+p["url"],k)
        self.picker.setCurrentIndex(self.picker.findData(c.current))
        p=c.items[c.current]
        self.selection_changed()
        m.site_label.setTextFormat(Qt.PlainText)
        m.site_label.setText(p["url"].removeprefix("https://") or "Chưa cấu hình website")
        self.current.setText("Đang dùng · "+p["name"])
        self.details.setText(p["url"]+"     /     "+p["user"]+"     /     "+("WooCommerce" if p["mode"]=="woo" else "WordPress"))
        m.model.clear()
        self.load_ai(p)
        self.connection.setText("Chưa kiểm tra kết nối")
        self.move.setVisible(not c.current)
        self.note.setText("Bài viết trên máy dùng chung theo dự án. Giá tùy chỉnh, duyệt bài và lịch trên web được tách theo website." if p["mode"]=="woo" else
                          "Kênh WordPress hỗ trợ kiểm tra kết nối. Đăng sản phẩm và hẹn giờ trong ứng dụng cần WooCommerce.")

    def ai_page(self):
        page=QWidget()
        page.setObjectName("panel")
        self.pages.addWidget(page)
        box=QVBoxLayout(page)
        box.setContentsMargins(20,16,20,16)
        box.setSpacing(10)
        # Keep applied routes separate from unsaved controls.
        self.manager.model=QComboBox()
        self.manager.fallbacks=QLineEdit()
        top=QHBoxLayout()
        top.addWidget(heading("AI viết và sửa bài"))
        top.addStretch()
        self.quick_ai=QPushButton("Đổi AI")
        self.bind_quick_ai(self.quick_ai)
        top.addWidget(self.quick_ai)
        product_button=getattr(self.manager,"write_ai_button",None)
        if isinstance(product_button,QPushButton):self.bind_quick_ai(product_button)
        self.only=QCheckBox("Chỉ miễn phí")
        self.free_source=QComboBox()
        self.free_source.addItem("OpenRouter Free","openrouter")
        self.free_source.addItem("Groq Free","groq")
        self.free_source.currentIndexChanged.connect(self.update_plan)
        top.addWidget(self.only)
        top.addWidget(self.free_source)
        box.addLayout(top)
        grid=QGridLayout()
        grid.setColumnStretch(1,4)
        grid.setColumnStretch(2,5)
        box.addLayout(grid)
        self.keys={}
        self.models={}
        self.tests={}
        self.use_ai={}
        self.primary=QButtonGroup(self)
        for i,title in enumerate(("Nhà cung cấp chính","Model","API key · để trống để giữ khóa đã lưu")):
            grid.addWidget(QLabel(title),0,i)
        for i,p in enumerate(ai.KEY,1):
            b=QPushButton(PROVIDER_NAMES[p])
            b.setObjectName("importTab")
            b.setCheckable(True)
            b.setProperty("provider",p)
            self.primary.addButton(b)
            grid.addWidget(b,i,0)
            combo=self.models[p]=QComboBox()
            combo.setMinimumContentsLength(16)
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            if p=="gemini":combo.setEditable(True)
            else:combo.addItems(ai.FREE_MODELS if p=="openrouter" else ai.MODELS)
            grid.addWidget(combo,i,1)
            key=self.keys[p]=QLineEdit()
            key.setEchoMode(QLineEdit.Password)
            grid.addWidget(key,i,2)
            self.tests[p]=btn("Test AI",lambda p=p:self.check_ai(p))
            grid.addWidget(self.tests[p],i,3)
            self.use_ai[p]=btn("Sử dụng AI này",lambda p=p:self.save_ai(p))
            self.use_ai[p].setToolTip("Chọn model của dòng này và lưu cấu hình AI cho kênh.")
            grid.addWidget(self.use_ai[p],i,4)
        self.gem_backup=QLineEdit()
        grid.addWidget(QLabel("Dự phòng Gemini"),4,0)
        grid.addWidget(self.gem_backup,4,1,1,4)
        row=QHBoxLayout()
        self.backup=QCheckBox("Tự đổi model khi hết quota")
        self.cross=QCheckBox("Cho phép chuyển sang nhà cung cấp khác đã có khóa")
        row.addWidget(self.backup)
        row.addWidget(self.cross)
        row.addStretch()
        box.addLayout(row)
        self.active_ai=QLabel()
        self.active_ai.setTextFormat(Qt.PlainText)
        self.active_ai.setObjectName("fieldLabel")
        self.active_ai.setWordWrap(True)
        box.addWidget(self.active_ai)
        self.plan=QLabel()
        self.plan.setTextFormat(Qt.PlainText)
        self.plan.setObjectName("summary")
        self.help=QLabel()
        self.result=QLabel()
        self.result.setTextFormat(Qt.PlainText)
        for w in (self.plan,self.help,self.result):
            w.setWordWrap(True)
            box.addWidget(w)
        links=QHBoxLayout()
        links.addWidget(heading("Hạn mức Groq"))
        links.addStretch()
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        links.addWidget(btn("Xem trên Groq",lambda:QDesktopServices.openUrl(QUrl("https://console.groq.com/settings/limits"))))
        box.addLayout(links)
        columns=QHBoxLayout()
        self.quota_cards={}
        for model in ai.MODELS:
            card=QLabel()
            card.setObjectName("summary")
            card.setTextFormat(Qt.PlainText)
            card.setWordWrap(True)
            columns.addWidget(card,1)
            self.quota_cards[model]=card
        box.addLayout(columns)
        self.quota_hint=QLabel("Còn lại / giới hạn tại lần gọi gần nhất · Giờ Việt Nam. Groq không trả số dư token/ngày hoặc ngày hết gói Free.")
        self.quota_hint.setWordWrap(True)
        box.addWidget(self.quota_hint)
        from PySide6.QtWidgets import QSpinBox,QDoubleSpinBox
        budget=QHBoxLayout()
        box.addLayout(budget)
        budget.addWidget(QLabel("Ngưỡng mỗi bài · áp dụng trên máy"))
        for key,field,unit in (("tokenCap",QSpinBox()," token"),("costCap",QDoubleSpinBox()," USD")):
            if key=="costCap":
                field.setDecimals(5)
                field.setSingleStep(.001)
            field.setRange(0,1000000)
            field.setSpecialValueText("Không giới hạn"+unit)
            field.setSuffix(unit)
            value=self.manager.settings.value(key,0)
            if isinstance(value,(int,float,str)):
                try:field.setValue((float if key=="costCap" else int)(value or 0))
                except (TypeError,ValueError,OverflowError):pass
            setattr(self,key,field)
            field.valueChanged.connect(lambda value,k=key:self.manager.settings.setValue(k,value))
            budget.addWidget(field,1)
        self.help_budget=help_budget=QLabel("Paid · Ngưỡng USD là ước tính theo giá token. Xem và chỉnh giá tại Báo cáo → Chất lượng và chi phí AI.")
        help_budget.setWordWrap(True)
        box.addWidget(help_budget)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.refresh_quota)
        self.timer.start(10000)
        self.keys["groq"].editingFinished.connect(self.refresh_quota)
        self.pages.currentChanged.connect(self.refresh_quota)
        actions=QHBoxLayout()
        actions.addStretch()
        actions.addWidget(btn("Hoàn tác",self.refresh))
        actions.addWidget(btn("Lưu AI cho kênh",self.save_ai,True))
        box.addLayout(actions)
        box.addStretch()
        self.primary.buttonClicked.connect(self.update_plan)
        for w in (self.only,self.backup,self.cross):w.toggled.connect(self.update_plan)
        for w in [*self.keys.values(),self.gem_backup]:w.textChanged.connect(self.update_plan)
        for w in self.models.values():w.currentTextChanged.connect(self.update_plan)

    def refresh_quota(self,*_):
        if getattr(self,"loading",True) or self.pages.currentIndex()!=1:return
        from auto_upload import quota
        key=self.keys["groq"].text().strip()
        if not key and "groq" in self.known:
            try:key=ai.saved_key("groq")
            except Exception:key=""
        for model,card in self.quota_cards.items():
            info=quota.read("groq:"+model,key)
            title="Qwen 3.8 27B" if model==ai.QWEN_GROQ else model.split("/")[-1].upper()
            if info:title+="   ·   Cập nhật "+quota.clock(info["at"])
            text=quota.summary(info)
            if not info and self.restricted()=="openrouter":text="Chỉ miễn phí đang khóa Groq. Chưa có số dư."
            elif not key:text="Chưa có khóa Groq."
            card.setText(title+"\n"+text)

    def load_ai(self,p):
        self.loading=True
        cfg=ai.settings(p)
        self.known=set()
        for name,key in self.keys.items():
            try:
                if ai.saved_key(name):self.known.add(name)
            except Exception:pass
            key.clear()
            key.setPlaceholderText("Đã có khóa" if name in self.known else "Dán khóa mới")
        g=self.models["gemini"]
        g.clear()
        g.addItems(self.google_choices(p))
        g.setCurrentText(p["model"])
        self.gem_backup.setText(p["fallback"])
        for name in ai.URL:self.models[name].setCurrentText(cfg[name])
        for b in self.primary.buttons():b.setChecked(b.property("provider")==cfg["provider"])
        self.free_source.setCurrentIndex(int(cfg["groq_free"]))
        self.only.setChecked(cfg["free"])
        self.backup.setChecked(cfg["backup"])
        self.cross.setChecked(cfg["cross"])
        self.loading=False
        self.update_plan()
        self.apply_routes()
        self.refresh_quota()
        self.result.setText("Đang dùng · "+self.manager.model.currentText())

    def restricted(self):
        return self.free_source.currentData() if self.only.isChecked() else ""

    def draft(self):
        cfg=dict(groq_free=self.restricted()=="groq",provider=self.primary.checkedButton().property("provider"),
                 backup=self.backup.isChecked(),cross=self.cross.isChecked() and not self.only.isChecked() and self.backup.isChecked(),
                 free=self.only.isChecked(),**{k:self.models[k].currentText() for k in ai.URL})
        return dict(ai=cfg,model=self.models["gemini"].currentText().strip(),fallback=self.gem_backup.text().strip())

    def routes(self,draft=None):
        return ai.order(draft if draft is not None else self.draft(),
                        self.known|{p for p,w in self.keys.items() if w.text().strip()})

    @staticmethod
    def google_choices(profile):
        return tuple(dict.fromkeys((*model_order(profile["model"],profile["fallback"]),ai.GEMMA_4_31B)))

    @staticmethod
    def route_label(route):
        provider,_,model=route.partition(":")
        if not model:return route
        if provider=="groq":
            return "Qwen 3.8 27B" if model==ai.QWEN_GROQ else "Groq "+model.removeprefix("openai/gpt-oss-").upper()
        if model=="openrouter/free":return "OpenRouter Free"
        return "OpenRouter · "+model.rsplit("/",1)[-1]

    def bind_quick_ai(self,button):
        menu=QMenu(button)
        button.setMenu(menu)
        menu.aboutToShow.connect(lambda:self.fill_ai_menu(menu))

    def saved_profile(self):
        channels=self.manager.channels
        return channels.items[channels.current]

    def fill_ai_menu(self,menu):
        menu.clear()
        profile=self.saved_profile()
        free=ai.free_provider(profile)
        current=self.manager.model.currentText()
        for provider,caption in PROVIDER_NAMES.items():
            group=menu.addMenu(caption)
            if free and provider!=free:
                group.setEnabled(False)
                group.addAction("Đang bật Chỉ miễn phí").setEnabled(False)
                continue
            if provider not in self.known:
                group.setEnabled(False)
                group.addAction("Chưa lưu API key").setEnabled(False)
                continue
            models=(self.google_choices(profile) if provider=="gemini"
                    else ai.MODELS if provider=="groq" else ai.FREE_MODELS)
            for model in models:
                route=model if provider=="gemini" else provider+":"+model
                action=group.addAction(self.route_label(route))
                action.setCheckable(True)
                action.setChecked(route==current)
                action.triggered.connect(lambda checked=False,p=provider,model_id=model:self.choose_ai(p,model_id))
        if not self.known:menu.addAction("Lưu API key trong Cài đặt để chọn AI.").setEnabled(False)

    def choose_ai(self,provider,model):
        manager=self.manager
        profile=self.saved_profile()
        config=ai.settings(profile)
        if not ai.allowed(provider,ai.free_provider(profile)) or provider not in self.known:return
        previous=self.manager.model.currentText()
        route=model if provider=="gemini" else provider+":"+model
        if previous==route:return
        before=self.draft()
        dirty=(before["ai"]!=config or before["model"]!=profile["model"] or
               before["fallback"]!=profile["fallback"] or any(w.text().strip() for w in self.keys.values()))
        config["provider"]=provider
        gemini,fallback=profile["model"],profile["fallback"]
        if provider=="gemini":
            fallback=",".join(route for route in model_order(gemini,fallback) if route!=model)
            gemini=model
        else:config[provider]=model
        try:
            ai.order(dict(profile,ai=config,model=gemini,fallback=fallback),self.known)
            profile=manager.channels.save_ai(config,gemini,fallback,{},automation.vault,automation.SERVICE)
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,"Đổi AI",str(exc))
            return
        if dirty:
            self.apply_routes(profile)
        else:
            self.load_ai(profile)
        manager.status.setText("AI cho lượt kế tiếp · "+self.route_label(route))

    def apply_routes(self,profile=None):
        m=self.manager
        try:routes=ai.order(profile,self.known) if profile is not None else self.routes()
        except ValueError:routes=[""]
        primary=routes[0]
        m.model.clear()
        m.model.addItem(primary)
        m.fallbacks.setText(",".join(routes[1:]))
        self.active_ai.setText(("Groq Free · " if ai.free_provider(self.saved_profile())=="groq" else "AI đang dùng · ")+(self.route_label(primary) or "Chưa cấu hình"))
        self.update_use_buttons()
        product_button=getattr(m,"write_ai_button",None)
        if isinstance(product_button,QPushButton):
            caption=self.route_label(primary)
            product_button.setText("AI · "+(caption if len(caption)<=29 else caption[:27]+"…") if caption else "Chọn AI")
            product_button.setToolTip(primary+"\nĐổi AI cho lượt viết hoặc sửa tiếp theo.")

    def update_use_buttons(self):
        active=self.manager.model.currentText()
        free=self.restricted()
        saved_free=ai.free_provider(self.saved_profile())
        for provider,button in self.use_ai.items():
            model=self.models[provider].currentText().strip()
            route=model if provider=="gemini" else provider+":"+model
            using=(route==active and bool(model) and not self.keys[provider].text().strip()
                   and free==saved_free)
            button.setText("Đang dùng" if using else "Sử dụng AI này")
            button.setEnabled(not using and (not free or provider==free))

    def update_plan(self,*_):
        if getattr(self,"loading",True):return
        free=self.restricted()
        self.refresh_quota()
        for b in self.primary.buttons():
            p=b.property("provider")
            enabled=not free or p==free
            if free and enabled:b.setChecked(True)
            for w in (b,self.models[p],self.keys[p],self.tests[p]):w.setEnabled(enabled)
        self.only.setText("Chỉ miễn phí" if free else "Chỉ miễn phí · đang tắt (Paid)")
        self.free_source.setVisible(bool(free))
        self.costCap.setVisible(not free)
        self.help_budget.setVisible(not free)
        self.backup.setEnabled(free!="groq")
        if free=="groq":self.backup.setChecked(True)
        if free:self.cross.setChecked(False)
        self.cross.setEnabled(not free and self.backup.isChecked())
        self.gem_backup.setEnabled(not free and self.backup.isChecked())
        try:
            labels=[self.route_label(route) for route in self.routes()]
            saved=self.saved_profile()
            draft=self.draft()
            changed=(draft["ai"]!=ai.settings(saved) or draft["model"]!=saved["model"]
                     or draft["fallback"]!=saved["fallback"] or any(w.text().strip() for w in self.keys.values()))
            prefix="Chưa lưu · Thứ tự sau khi lưu" if changed else "Thứ tự viết"
            self.plan.setText(prefix+"   ·   "+"   →   ".join(labels))
        except ValueError as exc:self.plan.setText(str(exc))
        self.help.setText("Groq Free · Dùng key thuộc gói Free của Groq. Không áp ngưỡng USD. Hết cả 3 model, giữ app mở để tự tiếp tục. Khóa các AI khác." if free=="groq" else
            "Chỉ model miễn phí của OpenRouter với giá tối đa 0. Tạm khóa Gemini, tra cứu ảnh và Groq. Hết lượt thì dừng." if free else
            "Test AI gửi một câu ngắn. Groq và Gemini có thể tính phí theo tài khoản. Ảnh và tra cứu chỉ dùng Gemini. Groq và OpenRouter nhận văn bản.")
        self.update_use_buttons()
        self.result.setText("Test AI chỉ kiểm tra dòng được chọn. “Sử dụng AI này” lưu cả cấu hình AI của kênh.")

    def check_ai(self,p):
        route=self.models[p].currentText().strip()
        if p!="gemini":route=p+":"+route
        free=self.restricted()
        if free and p!=free:return
        if p=="gemini" and not ai.google_model(route):
            return self.result.setText("Kiểm tra tên model Gemini hoặc Gemma.")
        try:key=self.keys[p].text().strip() or ai.saved_key(p)
        except Exception:return self.result.setText("Không đọc được Windows Credential Manager.")
        if not key:return self.result.setText("Nhập API key trước khi test.")
        self.probe(self,self.result,lambda:ai.probe_ai(route,key,free or False))

    def save_ai(self,provider=None):
        if not self.manager.free():return
        d=self.draft()
        if provider is not None:
            if not ai.allowed(provider,self.restricted()):return
            d["ai"]["provider"]=provider
        try:
            self.routes(d)
            p=d["ai"]["provider"]
            if not (self.keys[p].text().strip() or p in self.known):
                raise ValueError("Nhập khóa cho nhà cung cấp ưu tiên.")
            if not d["model"]:raise ValueError("Giữ lại model Gemini để dùng cho ảnh.")
            self.manager.channels.save_ai(d["ai"],d["model"],d["fallback"],
                {ai.KEY[k]:w.text() for k,w in self.keys.items() if ai.allowed(k,self.restricted())},automation.vault,automation.SERVICE)
        except ValueError as exc:return self.result.setText(str(exc))
        except Exception:return self.result.setText("Chưa lưu được. Kiểm tra Windows Credential Manager.")
        self.refresh()
        self.result.setText("Đã lưu · "+self.manager.model.currentText())
