import json
import tempfile
import unittest
from unittest.mock import patch, Mock

from ledger import Store, CATS
import task_filter as review


class FilterTests(unittest.TestCase):
    @patch('task_filter.task_boards.deepseek')
    def test_deepseek_classify_batch(self, deepseek):
        deepseek.return_value = Mock(return_value='{"0":false,"1":true}')
        result = review.classify(['今天周五啦：6天8亿票房', '请明天交模型'], token='dummy-key')
        self.assertEqual(result, {'0': False, '1': True})
        deepseek.assert_called_once_with('dummy-key')
        for bad in ['{}', '{"0":"false"}', 'invalid']:
            deepseek.return_value = Mock(return_value=bad)
            with self.assertRaises(ValueError):
                review.classify(['消息'], token='dummy-key')

    def test_preserve_manual_and_reveal_filtered(self):
        task = review.TaskReview.__new__(review.TaskReview)
        task.desk = Mock()
        task.desk.show_all.isChecked.return_value = False
        task.pending = {}
        task.cache = {}
        row = dict(source='窗口 OCR · 微信分组时间', body='[42条]今天周五啦：6天8亿票房')
        self.assertTrue(task.visible(row))
        key, text = task.pending.popitem()
        self.assertEqual(text, '今天周五啦：6天8亿票房')
        task.cache[key] = False
        self.assertFalse(task.visible(row))
        self.assertTrue(task.visible(dict(row, source='人工核对')))
        self.assertFalse(task.pending)
        task.desk.show_all.isChecked.return_value = True
        self.assertTrue(task.visible(row))

    def test_ui_tasks_exclude_list_summaries(self):
        from PySide6.QtWidgets import QWidget
        import app
        from desktop import application
        qt = application()
        with tempfile.TemporaryDirectory() as tmp:
            root = QWidget()
            desk = app.Desk(root, tmp)
            try:
                cid = desk.store.add('测试群', CATS[0])
                other = desk.store.add('其他群', CATS[0])
                desk.store.ingest(cid, '请明天提交方案', '列表摘要')
                desk.store.ingest(cid, '小林：请后天发我报价单', '窗口 OCR · 微信分组时间')
                desk.store.ingest(other, '王工：下周三前确认图纸', '窗口 OCR · 微信分组时间')
                desk.current = cid
                desk.refresh_tasks()
                qt.processEvents()
                self.assertEqual(desk.tasks.topLevelItemCount(), 1)
                self.assertIn('报价单', desk.tasks.topLevelItem(0).text(4))
            finally:
                desk.dafeiyu.toast.close()
                desk.store.db.close()
                root.close()

    @patch('task_filter.task_boards.deepseek')
    def test_no_work(self, deepseek):
        self.assertEqual(review.classify([], token='dummy'), {})
        deepseek.assert_not_called()
