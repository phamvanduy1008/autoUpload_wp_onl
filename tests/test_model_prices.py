import unittest
from unittest.mock import patch
from types import SimpleNamespace
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QWidget, QComboBox, QLineEdit, QDialog, QDoubleSpinBox
from auto_upload.content.batch_rate import BatchRate
from auto_upload.token_prices import prices_for, budget_notice
from auto_upload.ui.quality import model_report
from tempfile import TemporaryDirectory

QWEN="groq:qwen/qwen3.8-27b"


class PriceTests(unittest.TestCase):
    def test_budget(self):
        rate=BatchRate()
        self.addCleanup(rate.close,None)
        rate.cost_cap=.002
        with TemporaryDirectory() as d:
            s=QSettings(d+"/p.ini",QSettings.IniFormat)
            rates=prices_for(s,QWEN)
            self.assertEqual(rates,(.8,4.))
            self.assertIn("500 token",budget_notice(QWEN,.002,rates))
            rate.prices={QWEN:rates}
            cfg=SimpleNamespace(system_instruction="",response_json_schema="",max_output_tokens=5200)
            rate.allowance(QWEN,["x"*300],cfg)
            self.assertEqual(cfg.max_output_tokens,480)
            with self.assertRaises(ValueError):rate.allowance("unknown",[],cfg)
            rate.allowance("openrouter:openrouter/free",[],cfg)
            s.setValue("tokenPrices/"+QWEN+"/6",1.5)
            self.assertEqual(prices_for(s,QWEN),(1.5,4.))

    def test_report_before_first_article_and_after(self):
        app=QApplication.instance() or QApplication([])
        with TemporaryDirectory() as d,patch.object(QDialog,"exec",return_value=0):
            for items in ([],[dict(group="demo",valid=True,model=QWEN,score="15/19",seconds=1,usage={"total":53},calls=[])]):
                parent=QWidget()
                parent.settings=QSettings(d+"/p.ini",QSettings.IniFormat)
                parent.items=items
                parent.model=QComboBox()
                parent.model.addItem(QWEN)
                parent.fallbacks=QLineEdit("groq:openai/gpt-oss-120b")
                model_report(parent)
                boxes=parent.findChildren(QDoubleSpinBox)
                self.assertEqual(len(boxes),4)
                self.assertEqual(boxes[1].value(),4)
                parent.close()
