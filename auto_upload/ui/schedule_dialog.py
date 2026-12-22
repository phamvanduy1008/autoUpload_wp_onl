"""Consecutive publication dates, in Vietnam time."""
from collections import defaultdict
from datetime import datetime, time, timedelta
from PySide6.QtCore import QDate, QTime, QDateTime, Qt, QLocale
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QDateEdit,
    QGridLayout,QSpinBox,QTimeEdit,QSizePolicy,QTableWidget,QTableWidgetItem,QHeaderView,QPushButton,QWidget,
    QMessageBox,QDateTimeEdit,QAbstractItemView,QListWidget,QCalendarWidget,QButtonGroup)
from PySide6.QtGui import QTextCharFormat,QColor
from auto_upload.ui.theme import colors
from auto_upload.catalogue_jobs import VN,now,MIN_LEAD,from_server


def daily_times(count, first, limit, start_time=time(8), end_time=time(20)):
    """Spread each day's share evenly over the chosen interval, inclusive."""
    if not 1 <= limit <= 721:
        raise ValueError("Chọn từ 1 đến 721 bài mỗi ngày.")
    span=(end_time.hour-start_time.hour)*60+end_time.minute-start_time.minute
    if span<0 or min(count,limit)>span+1:
        raise ValueError("Khung giờ quá ngắn. Mỗi bài cần một phút riêng.")
    result=[]
    for offset in range(0,count,limit):
        start=datetime.combine(first+timedelta(days=offset//limit),start_time,VN)
        size=min(limit,count-offset)
        result.extend(start+timedelta(minutes=round(i*span/max(1,size-1))) for i in range(size))
    return result


def interval_times(count, first, days, per_day, start, minutes):
    """Repeat the same clock slots daily, never carry overflow to another date."""
    if min(days,per_day,minutes)<1 or count<0:
        raise ValueError("Số ngày, số bài và khoảng cách phải lớn hơn 0.")
    if count>days*per_day:
        raise ValueError(f"Đã chọn {count} bài, lịch chỉ đủ {days*per_day} bài.")
    if start.hour*60+start.minute+(min(count,per_day)-1)*minutes>=1440:
        raise ValueError("Giờ đăng vượt qua nửa đêm. Hãy giảm khoảng cách hoặc số bài mỗi ngày.")
    initial=datetime.combine(first,start,VN)
    return [initial+timedelta(days=i//per_day,minutes=(i%per_day)*minutes)
            for i in range(count)]


def label(text,name):
    widget=QLabel(text)
    widget.setObjectName(name)
    widget.setWordWrap(True)
    return widget


def blocker(row):
    if row.get("needs_identity"):return "Cần xác nhận sản phẩm"
    if row.get("remote")=="unknown":return "Cần đồng bộ lại"
    if row.get("remote")=="future" and not row.get("due"):return "Cần đồng bộ lịch"
    if not row.get("pid") and row.get("photo") and not row["photo"].is_file():return "Thiếu ảnh sản phẩm"
    if not row["sku"] or row.get("duplicate"):
        return "Kiểm tra SKU"
    if row["pid"]:
        if row["remote"]=="publish":return "Đã đăng"
        if row["remote"] not in ("draft","future"):return "Cần bản nháp"
    else:
        if "valid" in row and not row["valid"]:return "Cần viết bài"
        if "price" in row and not row["price"]:return "Thiếu giá bán lẻ"
        if not row["ok"]:return "Cần duyệt bài" if row.get("valid") else "Cần viết bài"
    return ""


def immediate_blocker(row):
    reason=blocker(row)
    if reason:return reason
    if row["pid"]:
        if row["remote"]=="future" and not row.get("due"):return "Cần đồng bộ lịch"
    else:
        if row.get("remote"):return "Cần đồng bộ website"
        if not row.get("valid"):return "Cần viết bài"
        if not row.get("price"):return "Thiếu giá bán lẻ"
        if row.get("photo") and not row["photo"].is_file():return "Thiếu ảnh sản phẩm"
    return ""


def publication_source(row):
    if not row["pid"]:return "Bài mới"
    return ("Đã hẹn #" if row["remote"]=="future" else "Nháp #")+str(row["pid"])


class SchedulePanel(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        layout=QVBoxLayout(self)
        layout.setContentsMargins(14,10,14,10)
        layout.setSpacing(5)
        header=QHBoxLayout()
        header.addWidget(label("Xuất bản · UTC+7","sectionTitle"),1)
        self.month=QPushButton("Lịch tháng")
        header.addWidget(self.month)
        layout.addLayout(header)
        tabs=QHBoxLayout()
        layout.addLayout(tabs)
        self.modes=QButtonGroup(self)
        self.immediate=QPushButton("Đăng ngay")
        self.scheduled=QPushButton("Chia lịch")
        for button in (self.immediate,self.scheduled):
            button.setCheckable(True)
            button.setObjectName("importTab")
            self.modes.addButton(button)
            tabs.addWidget(button,1)
        self.quick=QWidget()
        layout.addWidget(self.quick,1)
        quick=QVBoxLayout(self.quick)
        quick.setContentsMargins(0,6,0,0)
        self.quick_summary=label("","summary")
        quick.addWidget(self.quick_summary)
        self.selection=QListWidget()
        self.selection.setWordWrap(True)
        self.selection.setAlternatingRowColors(True)
        self.selection.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.selection.setMinimumWidth(0)
        quick.addWidget(self.selection,1)
        self.quick_note=label("","status")
        quick.addWidget(self.quick_note)
        self.publish=QPushButton("Đăng công khai ngay")
        self.publish.setObjectName("publish")
        quick.addWidget(self.publish)
        self.calendar=QWidget()
        layout.addWidget(self.calendar,1)
        self.immediate.toggled.connect(self.quick.setVisible)
        self.immediate.toggled.connect(self.calendar.setHidden)
        self.immediate.setChecked(True)
        layout=QVBoxLayout(self.calendar)
        layout.setContentsMargins(0,4,0,0)
        layout.setSpacing(6)
        fields=QGridLayout()
        fields.setColumnStretch(0,1)
        fields.setColumnStretch(1,1)
        fields.setHorizontalSpacing(12)
        fields.setVerticalSpacing(3)
        self.notice=label("","warning")
        layout.addWidget(self.notice)
        layout.addLayout(fields)
        self.date=QDateEdit(QDate(now().date()+timedelta(days=1)))
        self.date.setMinimumDate(QDate(now().date()))
        self.date.setMaximumDate(QDate(2099,12,31))
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("dd/MM/yyyy")
        self.day_count=QSpinBox()
        self.day_count.setRange(1,9999)
        self.limit=QSpinBox()
        self.limit.setRange(1,1440)
        self.limit.setValue(5)
        self.start=QTimeEdit(QTime(8,0))
        self.start.setDisplayFormat("HH:mm")
        self.interval=QSpinBox()
        self.interval.setRange(1,1439)
        self.interval.setValue(60)
        self.interval.setSuffix(" phút")
        self.interval.setToolTip("Ví dụ 30 phút, 60 phút (1 giờ) hoặc 120 phút (2 giờ)")
        for i,(title,field) in enumerate([("Ngày bắt đầu",self.date),("Số ngày liên tiếp",self.day_count),
                ("Số bài mỗi ngày",self.limit),("Giờ bắt đầu mỗi ngày",self.start)]):
            field.setMinimumWidth(0)
            field.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
            fields.addWidget(label(title,"fieldLabel"),2*(i//2),i%2)
            fields.addWidget(field,2*(i//2)+1,i%2)
        fields.addWidget(label("Cách mỗi bài","fieldLabel"),4,0)
        self.interval.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        fields.addWidget(self.interval,4,1)
        self.fit=QPushButton()
        self.fit.clicked.connect(lambda:self.day_count.setValue(self.needed_days()))
        layout.addWidget(self.fit)
        self.summary=label("","summary")
        layout.addWidget(self.summary)
        self.days=QTableWidget(0,3)
        self.days.setHorizontalHeaderLabels(["Ngày","Số bài","Giờ đăng"])
        self.days.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.days.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.days.setShowGrid(False)
        self.days.setAlternatingRowColors(True)
        self.days.verticalHeader().hide()
        self.days.verticalHeader().setDefaultSectionSize(33)
        self.days.horizontalHeader().setMinimumSectionSize(46)
        self.days.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeToContents)
        self.days.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeToContents)
        self.days.horizontalHeader().setSectionResizeMode(2,QHeaderView.Stretch)
        self.days.setMinimumHeight(82)
        self.days.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        layout.addWidget(self.days,1)
        self.days.setToolTip("Giờ Việt Nam · Có thể sửa từng giờ ở bước xem trước.")
        self.preview=QPushButton("Xem trước lịch")
        self.preview.setObjectName("primary")
        layout.addWidget(self.preview)
        self.count=0
        self.date.dateChanged.connect(self.refresh)
        self.start.timeChanged.connect(self.refresh)
        for field in (self.day_count,self.limit,self.interval):
            field.valueChanged.connect(self.refresh)
        self.update_rows([])

    def update_rows(self,rows):
        self.count=len(rows)
        self.selection.clear()
        invalid=0
        for row in rows:
            reason=immediate_blocker(row)
            invalid+=bool(reason)
            title=row.get("web_name") if row["pid"] else None
            name=title or row.get("name") or row["sku"]
            detail=reason or publication_source(row)
            self.selection.addItem(f'{name}\n{row["sku"]}  ·  {detail}')
            item=self.selection.item(self.selection.count()-1)
            item.setData(Qt.UserRole,row.get("path"))
            item.setToolTip(f'{name} · {row["sku"]} · {detail}\nBấm để xem trong bảng')
            if reason:item.setForeground(QColor(colors()["amber"]))
        self.quick_summary.setText(f"{self.count-invalid}/{self.count} bài sẵn sàng đối chiếu"
                                   if rows else "Chọn một hoặc nhiều bài trong bảng")
        note="Sau khi xác nhận, các bài sẽ được đăng lần lượt, không cần đặt giờ."
        if invalid:note=f"{invalid} bài chưa đủ điều kiện sẽ bị bỏ qua. Kiểm tra trước khi đăng."
        elif any(r.get("remote")=="future" for r in rows):
            note="Bài đã hẹn sẽ công khai ngay thay cho lịch cũ. Dùng nội dung đang lưu trên web."
        self.quick_note.setText(note)
        self.publish.setEnabled(bool(rows) and invalid<len(rows))
        self.publish.setText(f"Kiểm tra để đăng ({self.count-invalid})" if rows else "Đăng công khai ngay")
        reasons=list(filter(None,map(blocker,rows)))
        blocked=len(reasons)
        self.schedule_ready=len(rows)-blocked
        self.notice.setText(f"{self.schedule_ready}/{len(rows)} bài có thể hẹn · " + " · ".join(dict.fromkeys(reasons)) if reasons else "")
        self.notice.setToolTip("\n".join(dict.fromkeys(reasons)))
        self.notice.setVisible(bool(blocked))
        self.refresh()

    def needed_days(self):
        return (self.count+self.limit.value()-1)//self.limit.value()

    def add_day(self,date,count,hours,tooltip=""):
        index=self.days.rowCount()
        self.days.insertRow(index)
        for col,text in enumerate((date,count,hours)):
            cell=QTableWidgetItem(text)
            if col==1:cell.setTextAlignment(Qt.AlignCenter)
            cell.setToolTip(tooltip or text)
            self.days.setItem(index,col,cell)

    def refresh(self,*_):
        days,limit=self.day_count.value(),self.limit.value()
        capacity=days*limit
        self.days.setRowCount(0)
        self.times=[]
        self.preview.setEnabled(False)
        self.preview.setText("Xem trước lịch")
        self.fit.setVisible(self.count>capacity)
        self.fit.setText(f"Dùng {self.needed_days()} ngày để xếp đủ {self.count} bài")
        self.interval.setEnabled(limit>1)
        first=self.date.date().toPython()
        start=self.start.time().toPython()
        gap=self.interval.value()
        try:
            times=interval_times(self.count,first,days,limit,start,gap)
            if not times:
                times=interval_times(limit,first,days,limit,start,gap)
        except ValueError as error:
            self.summary.setText(str(error))
            return
        if not self.count:
            self.summary.setText(f"{days} ngày × {limit} bài = {capacity} bài  ·  Hãy tích bài để chia lịch.")
            hours=times[0].strftime("%H:%M")
            if len(times)>1:hours+=f" – {times[-1]:%H:%M}"
            self.add_day("Giờ mẫu",str(limit),hours)
            return
        self.times=times
        self.preview.setText(f"Xem trước lịch ({self.count} bài)")
        self.preview.setEnabled(bool(self.schedule_ready))
        detail=(f"{days} ngày × {limit} bài = {capacity} bài" if self.count==capacity
                else f"{self.count}/{capacity} bài  ·  Dùng {self.needed_days()}/{days} ngày")
        if self.needed_days()==1:
            hours=f"{times[0]:%H:%M}"
            if len(times)>1:hours+=f" – {times[-1]:%H:%M}"
            self.summary.setText(f"{len(times)} bài · {times[0]:%d/%m/%Y} · {hours}")
        else:
            self.summary.setText(f"{detail}  ·  Đến {times[-1]:%d/%m/%Y}")
        for offset in range(0,self.count,limit):
            group=times[offset:offset+limit]
            hours="  ·  ".join(t.strftime("%H:%M") for t in group)
            brief=hours if len(group)<=3 else f"{group[0]:%H:%M} – {group[-1]:%H:%M}"
            self.add_day(f"{group[0]:%d/%m/%Y}",str(len(group)),brief,hours)


def overdue(row):
    return bool(row.get("remote")=="future" and row.get("due") and from_server(row["due"])<now())


class WeekDay(QListWidget):
    def __init__(self,owner):
        super().__init__()
        self.owner=owner
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setWordWrap(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def dragEnterEvent(self,event):
        if event.source() in self.owner.week:event.acceptProposedAction()

    def dragMoveEvent(self,event):
        if event.source() in self.owner.week:event.acceptProposedAction()

    def dropEvent(self,event):
        source=event.source()
        if source in self.owner.week and source!=self and source.currentItem():
            self.owner.propose(source.currentItem().data(Qt.UserRole),self.day)
            event.setDropAction(Qt.CopyAction)
            event.accept()


class MonthDialog(QDialog):
    def __init__(self,rows,parent=None):
        super().__init__(parent)
        self.setWindowTitle("Lịch tháng · giờ Việt Nam")
        self.resize(1060,700)
        layout=QVBoxLayout(self)
        layout.addWidget(label("Lịch đã đồng bộ của catalogue đang mở","sectionTitle"))
        split=QHBoxLayout()
        layout.addLayout(split,1)
        self.rows=rows
        self.proposal=None
        self.by_date=defaultdict(list)
        for row in rows:
            if row.get("due"):
                when=from_server(row["due"])
                self.by_date[when.date()].append((when,row["sku"],row["name"]))
        self.calendar=QCalendarWidget()
        self.calendar.setSelectedDate(QDate(now().date()))
        self.calendar.setLocale(QLocale(QLocale.Vietnamese,QLocale.Vietnam))
        self.calendar.setFirstDayOfWeek(Qt.Monday)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        split.addWidget(self.calendar,1)
        self.entries=QListWidget()
        split.addWidget(self.entries,1)
        marked=QTextCharFormat()
        palette=colors()
        marked.setBackground(QColor(palette["blueFill"]))
        marked.setForeground(QColor(palette["blue"]))
        weekend=QTextCharFormat()
        weekend.setForeground(QColor(palette["muted"]))
        for weekday in (Qt.Saturday,Qt.Sunday):
            self.calendar.setWeekdayTextFormat(weekday,weekend)
        for day in self.by_date:
            self.calendar.setDateTextFormat(QDate(day),marked)
        layout.addWidget(label("Tuần đang chọn · Kéo bài sang ngày khác để đề xuất đổi lịch. Chỉ gửi sau khi xác nhận.","summary"))
        strip=QGridLayout()
        layout.addLayout(strip,1)
        self.week=[]
        self.headers=[]
        for i in range(7):
            column=WeekDay(self)
            self.week.append(column)
            self.headers.append(label("","fieldLabel"))
            strip.addWidget(self.headers[-1],0,i)
            strip.addWidget(column,1,i)
            strip.setColumnStretch(i,1)
        self.move=QPushButton("Chọn ngày trên lịch để xem tuần")
        self.move.setEnabled(False)
        self.move.clicked.connect(self.accept)
        layout.addWidget(self.move)
        self.calendar.selectionChanged.connect(self.refresh)
        self.refresh()

    def propose(self,sku,day):
        row=next(r for r in self.rows if r["sku"]==sku and r.get("due"))
        when=datetime.combine(day,from_server(row["due"]).time(),VN)
        self.proposal=(row,when)
        self.move.setEnabled(not blocker(row))
        self.move.setText(blocker(row) or f"Xem trước lịch mới · {sku} · {when:%d/%m/%Y %H:%M}")

    def refresh(self):
        day=self.calendar.selectedDate().toPython()
        self.proposal=None
        self.move.setEnabled(False)
        self.move.setText("Kéo bài sang ngày khác để đổi lịch")
        for i,col in enumerate(self.week):
            col.clear()
            col.day=day+timedelta(days=i-day.weekday())
            slots=self.by_date.get(col.day,[])
            self.headers[i].setText(f"{col.day:%d/%m}  ·  {len(slots)} bài")
            for when,sku,name in sorted(slots):
                col.addItem(f"{when:%H:%M} · {sku}\n{name}")
                item=col.item(col.count()-1)
                item.setData(Qt.UserRole,sku)
                item.setToolTip(name)
                if when<now():item.setForeground(QColor(colors()["amber"]))
        self.entries.clear()
        for when,sku,name in sorted(self.by_date.get(day,[])):
            self.entries.addItem(f"{when:%H:%M} · {sku} · {name}")
        if not self.entries.count():
            self.entries.addItem(f"{day:%d/%m/%Y} · Chưa có lịch đã đồng bộ")


class PlanDialog(QDialog):
    def __init__(self,rows,remote,parent=None,times=None,end_time=time(20)):
        super().__init__(parent)
        self.setWindowTitle("Xác nhận lịch xuất bản")
        self.resize(900,600)
        selected={r["sku"] for r in rows}
        self.busy={from_server(due).replace(second=0,microsecond=0) for sku,(_,st,due) in remote.items()
                   if due and sku not in selected}
        outer=QVBoxLayout(self)
        outer.setContentsMargins(22,20,22,20)
        outer.setSpacing(12)
        outer.addWidget(label(f"Xem trước lịch  ·  {len(rows)} bài","headerTitle"))
        outer.addWidget(label(f"{parent.site if parent else ''}   ·   Giờ Việt Nam (UTC+7)   ·   Chỉnh ngày giờ ngay trong bảng.","headerSub"))
        self.table=QTableWidget(len(rows),3)
        self.table.setHorizontalHeaderLabels(["SKU","Sản phẩm","Ngày giờ công khai"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        self.table.setColumnWidth(0,150)
        self.table.setColumnWidth(2,240)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        outer.addWidget(self.table)
        self.edits=[]
        self.blocked=sum(bool(blocker(r)) for r in rows)
        times=times or daily_times(len(rows),now().date()+timedelta(days=1),5)
        used=set(self.busy)
        occupied=set(times)
        adjusted=[]
        for position,scheduled in enumerate(times):
            candidate=scheduled
            if candidate in used and end_time is not None:
                end=scheduled.replace(hour=end_time.hour,minute=end_time.minute)
                if position+1<len(times):
                    end=min(end,times[position+1]-timedelta(minutes=1))
                candidate=next((scheduled+timedelta(minutes=offset)
                                for offset in range(1,int((end-scheduled).total_seconds()/60)+1)
                                if scheduled+timedelta(minutes=offset) not in used | occupied),scheduled)
            used.add(candidate)
            adjusted.append(candidate)
        for i,(r,t) in enumerate(zip(rows,adjusted,strict=True)):
            name=(f'#{r["pid"]} · '+(r.get("web_name") or r["name"])) if r["pid"] else "Tạo nháp · "+r["name"]
            if r.get("due"):name=f'Đổi lịch {from_server(r["due"]):%d/%m %H:%M} · '+name
            if blocker(r):name=blocker(r)+" · "+r["name"]
            for j,value in enumerate((r["sku"],name)):
                cell=QTableWidgetItem(value)
                cell.setToolTip(value)
                self.table.setItem(i,j,cell)
            edit=QDateTimeEdit(QDateTime(QDate(t.date()),QTime(t.hour,t.minute)))
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("dd/MM/yyyy   HH:mm")
            self.edits.append(edit)
            self.table.setCellWidget(i,2,edit)
        self.hint=label(f"{self.blocked} bài chưa thể hẹn. Quay lại để bỏ chọn hoặc xử lý các dòng này." if self.blocked else
                        "Bài có ID dùng nội dung đang lưu trên web. Nếu vừa sửa bài trên máy, hãy cập nhật nháp trước. Bài mới dùng bản đã duyệt trên máy.","summary")
        if not self.blocked and adjusted!=list(times):
            self.hint.setText(self.hint.text()+" Một số giờ đã dịch để tránh lịch đã đồng bộ.")
        if not self.blocked and self.busy.intersection(adjusted):
            self.hint.setText("Có giờ trùng với lịch đã đồng bộ. Hãy chỉnh các giờ được đánh dấu trước khi gửi.")
            for edit,t in zip(self.edits,adjusted):
                if t in self.busy:
                    edit.setStyleSheet("border:1px solid "+colors()["red"]+";")
                    edit.setToolTip("Giờ đã có bài khác")
        outer.addWidget(self.hint)
        line=QHBoxLayout()
        outer.addLayout(line)
        line.addStretch()
        for title,fn in [("Quay lại",self.reject),("Gửi lịch lên web",self.submit)]:
            b=QPushButton(title)
            b.setAutoDefault(False)
            if title.startswith("Gửi"):
                b.setObjectName("primary")
                b.setEnabled(bool(rows) and not self.blocked)
            b.clicked.connect(fn)
            line.addWidget(b)

    def submit(self):
        if self.blocked or not self.edits:return
        times=[datetime.combine(e.date().toPython(),e.time().toPython(),VN) for e in self.edits]
        seen=set(self.busy)
        for i,t in enumerate(times):
            if t in seen or t<now()+MIN_LEAD:
                self.table.scrollToItem(self.table.item(i,0))
                self.edits[i].setFocus()
                reason="Trùng giờ với sản phẩm khác." if t in seen else "Chọn giờ cách hiện tại ít nhất 5 phút."
                QMessageBox.warning(self,"Lịch",f"{t:%d/%m/%Y %H:%M} · {reason}")
                return
            seen.add(t)
        self.times=times
        self.accept()


def confirm_batch(parent,rows,site):
    dialog=QDialog(parent)
    dialog.setWindowTitle("Đối chiếu trước khi gửi")
    dialog.resize(970,460)
    layout=QVBoxLayout(dialog)
    eligible=[r for r in rows if not r.get("blocked")]
    immediate=rows[0]["operation"]=="Đăng ngay"
    layout.addWidget(label(f"{site}  ·  {len(eligible)}/{len(rows)} bài hợp lệ","sectionTitle"))
    notice="Bài đã có ID dùng nội dung và giá trên web. Bài lỗi được bỏ qua."
    if immediate and any(r["remote"]=="future" for r in eligible):
        notice+=" Đăng ngay sẽ thay thế lịch cũ."
    layout.addWidget(label(notice,"summary"))
    table=QTableWidget(len(rows),7)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setHorizontalHeaderLabels(["SKU","Sản phẩm","Giá máy","Giá web","Đang bán","Thời điểm","Kiểm tra"])
    layout.addWidget(table,1)
    for i,r in enumerate(rows):
        values=(r["sku"],r.get("web_name") or r["name"],r.get("price") or "—",r.get("web_price","—"),
                r.get("actual","—"),"Ngay" if immediate else r["when"].strftime("%d/%m/%Y %H:%M"),
                r.get("blocked") or publication_source(r))
        for j,v in enumerate(values):
            cell=QTableWidgetItem(str(v))
            cell.setToolTip(str(v))
            if r.get("blocked"):cell.setForeground(QColor(colors()["amber"]))
            table.setItem(i,j,cell)
    table.resizeColumnsToContents()
    table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
    table.setColumnWidth(6,210)
    buttons=QHBoxLayout()
    layout.addLayout(buttons)
    cancel=QPushButton("Quay lại")
    cancel.clicked.connect(dialog.reject)
    cancel.setDefault(True)
    buttons.addWidget(cancel)
    send=QPushButton(("Đăng công khai ngay" if immediate else "Gửi lịch lên web")+f" ({len(eligible)})")
    send.setObjectName("publish")
    send.setEnabled(bool(eligible))
    send.setAutoDefault(False)
    send.clicked.connect(dialog.accept)
    buttons.addWidget(send)
    return eligible if dialog.exec() else []
