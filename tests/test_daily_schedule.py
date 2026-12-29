from datetime import date,timedelta,time
import os
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QMessageBox
from auto_upload.ui.schedule_dialog import daily_times,interval_times,PlanDialog,SchedulePanel,now
from auto_upload.catalogue_jobs import utc_string


class DailyTest(unittest.TestCase):
    def dispose_widgets(self,*widgets):
        from PySide6.QtCore import QEvent
        for w in widgets:
            w.close()
            w.deleteLater()
        QApplication.sendPostedEvents(None,QEvent.DeferredDelete)

    def test_weekend_year_boundary_and_last_day(self):
        start=date(2027,12,31)
        times=daily_times(12,start,5)
        self.assertEqual([t.date() for t in times],
            [start]*5+[date(2028,1,1)]*5+[date(2028,1,2)]*2)
        self.assertEqual([t.hour for t in times[:5]],[8,11,14,17,20])
        self.assertEqual(len(set(daily_times(926,start,721))),926)
        self.assertEqual(daily_times(1,start,1)[0].hour,8)

    def test_custom_window(self):
        from datetime import time
        first=date(2027,1,1)
        times=daily_times(4,first,3,time(9,15),time(10,15))
        self.assertEqual([t.time() for t in times],[time(9,15),time(9,45),time(10,15),time(9,15)])
        with self.assertRaises(ValueError):
            daily_times(3,first,3,time(8),time(8,1))

    def test_fixed_intervals(self):
        first=date(2027,12,31)
        plan=interval_times(4,first,2,2,time(8),45)
        self.assertEqual([(t.date(),t.time()) for t in plan],[
            (first,time(8)),(first,time(8,45)),
            (date(2028,1,1),time(8)),(date(2028,1,1),time(8,45))])
        ten=interval_times(10,first,1,10,time(8),60)
        self.assertEqual([t.hour for t in ten],list(range(8,18)))
        self.assertTrue(all(t.utcoffset()==timedelta(hours=7) for t in ten))
        self.assertEqual(interval_times(3,first,2,2,time(8),45),plan[:3])
        self.assertEqual(interval_times(2,first,1,2,time(23,29),30)[-1].time(),time(23,59))
        with self.assertRaises(ValueError):
            interval_times(2,first,1,2,time(23,30),30)
        with self.assertRaises(ValueError):
            interval_times(5,first,2,2,time(8),30)

    def test_publish_batch_without_dates(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        app=QApplication.instance() or QApplication([])
        panel=SchedulePanel()
        self.addCleanup(self.dispose_widgets,panel)
        rows=[dict(name="Item",pid=i+1,remote="draft",sku=str(i)) for i in range(4)]
        rows[0].update(remote="future",due=now().isoformat())
        panel.interval.setValue(800)
        panel.update_rows(rows)
        self.assertTrue(panel.calendar.isHidden())
        self.assertEqual(panel.selection.count(),4)
        self.assertTrue(panel.publish.isEnabled())
        panel.scheduled.click()
        self.assertTrue(panel.quick.isHidden())
        self.assertFalse(panel.preview.isEnabled())
        panel.immediate.click()
        self.assertTrue(panel.publish.isEnabled())
        rows[1].update(remote="publish")
        panel.update_rows(rows)
        self.assertIn("3/4",panel.quick_summary.text())
        self.assertTrue(panel.publish.isEnabled())
        rows[1].update(pid=None,remote="",valid=False,ok=False)
        panel.update_rows(rows)
        self.assertIn("Cần viết bài",panel.selection.item(1).text())

    def test_batch_confirmation(self):
        from auto_upload.ui.schedule_dialog import confirm_batch,QDialog
        app=QApplication.instance() or QApplication([])
        rows=[dict(sku="1",pid=77,remote="future",operation="Đăng ngay",name="A"),
              dict(sku="2",pid=78,remote="draft",operation="Đăng ngay",name="B",blocked="Thiếu giá")]
        with patch.object(QDialog,"exec",return_value=0):
            self.assertEqual(confirm_batch(None,rows,"example.org"),[])
        with patch.object(QDialog,"exec",return_value=1):
            self.assertEqual(confirm_batch(None,rows,"example.org"),rows[:1])

    def test_week_proposal(self):
        from auto_upload.ui.schedule_dialog import MonthDialog,overdue
        app=QApplication.instance() or QApplication([])
        day=now()+timedelta(days=2)
        row=dict(sku="123",pid=77,remote="future",due=day.isoformat(),name="Hộp")
        panel=MonthDialog([row])
        self.addCleanup(self.dispose_widgets,panel)
        panel.propose("123",day.date()+timedelta(days=1))
        self.assertEqual(panel.proposal[1],day+timedelta(days=1))
        self.assertEqual(row["due"],day.isoformat())
        self.assertFalse(overdue(row))
        self.assertTrue(overdue(dict(row,due=(now()-timedelta(minutes=1)).isoformat())))

    def test_interval_panel(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        app=QApplication.instance() or QApplication([])
        panel=SchedulePanel()
        self.addCleanup(self.dispose_widgets,panel)
        rows=[dict(name="Item",pid=None,ok=True,sku=str(i)) for i in range(10)]
        panel.update_rows(rows)
        self.assertFalse(panel.preview.isEnabled())
        self.assertFalse(panel.fit.isHidden())
        panel.fit.click()
        self.assertEqual(panel.day_count.value(),2)
        self.assertEqual(len(panel.times),10)
        panel.limit.setValue(10)
        panel.day_count.setValue(1)
        self.assertEqual(panel.times[-1].hour,17)
        panel.interval.setValue(120)
        self.assertFalse(panel.preview.isEnabled())
        self.assertFalse(panel.times)
        panel.interval.setValue(30)
        self.assertEqual(panel.times[-1].time(),time(12,30))
        dialog=PlanDialog(rows,{"B":(11,"future",utc_string(panel.times[0]))},
                          times=panel.times,end_time=None)
        self.addCleanup(self.dispose_widgets,dialog)
        with patch.object(QMessageBox,"warning") as warning:
            dialog.submit()
            warning.assert_called_once()
        self.assertFalse(dialog.result())
        panel.update_rows([])
        self.assertFalse(panel.preview.isEnabled())
        app.processEvents()

    def test_preview_validation(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        app=QApplication.instance() or QApplication([])
        row=dict(name="Item",pid=None,ok=True,sku="A")
        times=daily_times(1,now().date()+timedelta(days=2),1)
        dialog=PlanDialog([row],{},times=times)
        dialog.submit()
        self.assertEqual(dialog.times,times)
        blocked=PlanDialog([dict(row,ok=False)],{},times=times)
        blocked.submit()
        self.assertFalse(blocked.result())
        conflict=PlanDialog([row],{"B":(1,"future",utc_string(times[0]))},times=times)
        conflict.submit()
        self.assertEqual(conflict.times,[times[0]+timedelta(minutes=1)])
        end=times[0].replace(hour=20)
        conflict=PlanDialog([row],{"B":(1,"future",utc_string(end))},times=[end])
        with patch.object(QMessageBox,"warning") as warning:
            conflict.submit()
            warning.assert_called_once()
        self.assertFalse(conflict.result())
        self.dispose_widgets(dialog,blocked,conflict)
        app.processEvents()
