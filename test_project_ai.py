import json
import tempfile
import unittest
from unittest.mock import patch

from ledger import Store,CATS
import task_filter
import project_ai as ai


class ProjectTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.store = s = Store(home.name)
        self.addCleanup(s.db.close)
        self.ids = [s.add(n,CATS[0]) for n in ('甲方','设计')]
        for i in self.ids:
            s.ingest(i,[('甲','请修改尺寸'),('我','周五之前'),('甲','收到')],'窗口 OCR')

    def test_scope_and_search(self):
        ai.save_scope(self.store,'标牌',self.ids)
        self.assertEqual(ai.scopes(self.store)['标牌'],self.ids)
        self.store.category(self.ids[0],CATS[-1])
        self.assertEqual(ai.scopes(self.store)['标牌'],self.ids[1:])
        rows = ai.records(self.store,self.ids,'尺寸')
        self.assertEqual([r['会话'] for r in rows],['设计'])
        ai.save_scope(self.store,'标牌',[])
        self.assertFalse(ai.scopes(self.store))

    def test_context(self):
        rows = list(task_filter.candidates(self.store.db))
        tasks = [task_filter.candidate(r) for r in rows if r['body']=='周五之前']
        self.assertEqual(len(tasks),2)
        self.assertNotEqual(tasks[0][0],tasks[1][0])
        self.assertEqual(tasks[0][1],dict(前文='甲：请修改尺寸',目标='我：周五之前',后文='甲：收到'))

    @patch('project_ai.localai.ask')
    def test_citations_and_batches(self,ask):
        data = [dict(id=i,正文='改'*800) for i in range(1,7)]
        item = dict(内容='交图',负责人='我',期限='周五',状态='待办',依据=[1])
        ask.return_value = json.dumps(dict(结果=[item]))
        self.assertEqual(ai.extract('model','需求变更','',data),[item])
        self.assertGreater(ask.call_count,1)
        ask.reset_mock()
        self.assertEqual(ai.extract('model','项目概览','',data,lambda n,total:n<2),[])
        self.assertEqual(ask.call_count,1)
        for bad in [[],[True],[999]]:
            ask.return_value = json.dumps(dict(结果=[dict(item,依据=bad)]))
            with self.assertRaises(ValueError):
                ai.extract('model','待办提取','',data)

    def test_number_guard(self):
        for wrong in ('180:00mm','1800cm','800mm','1800.5mm'):
            item = dict(内容=wrong,负责人='我',期限='周五',状态='确认',依据=[2])
            ai.check_numbers(item,{1:dict(正文=wrong),2:dict(正文='改为1800mm')})
            self.assertEqual(item['内容'],'改为1800mm')
            self.assertEqual(item['状态'],'数字待核对')
        item = dict(内容='改为1800mm',负责人='我',期限='周五',状态='确认',依据=[2])
        ai.check_numbers(item,{2:dict(正文='改为1800mm')})
        self.assertEqual(item['状态'],'确认')

    def test_project_dialog(self):
        from desktop import application
        from PySide6.QtWidgets import QWidget,QLineEdit,QDialog,QPlainTextEdit,QListWidget
        from types import SimpleNamespace
        import project_ui
        qt = application()
        root = QWidget()
        d = SimpleNamespace(root=root,store=self.store,current=self.ids[0],model=QLineEdit())
        project_ui.choose(d)
        self.assertEqual(root.findChild(QListWidget).count(),2)
        data = ai.records(self.store,self.ids,'尺寸')
        from PySide6.QtCore import QEventLoop,QTimer
        root.findChild(QDialog).reject()
        loop = QEventLoop()
        check = QTimer()
        check.timeout.connect(lambda:loop.quit() if root.findChild(QPlainTextEdit) else None)
        check.start(30)
        QTimer.singleShot(3000,loop,loop.quit)
        item = dict(内容='修改',负责人='我',期限='待核对',状态='待办',依据=[data[0]['id']])
        with patch('project_ai.localai.ask',return_value=json.dumps(dict(结果=[item]))):
            project_ui.analyze(d,'test','项目概览','',data)
            loop.exec()
        check.stop()
        self.assertIn('请修改尺寸',root.findChild(QPlainTextEdit).toPlainText())
        for win in root.findChildren(QDialog): win.close()
        root.close()
