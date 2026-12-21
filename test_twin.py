import tempfile
import unittest
from unittest.mock import Mock,patch

from app import Desk,QWidget,application
import habits
import memory_ui
import shadow_reply
import task_boards
import wx_memory as mem


class TwinTest(unittest.TestCase):
    def setUp(self):
        self.qt=application()
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=QWidget()
        self.d=Desk(self.root,tmp.name)
        self.s=self.d.store
        self.addCleanup(self.s.db.close)
        self.addCleanup(self.root.close)
        self.i=self.s.add('测试小组','内部项目群')
        self.d.current=self.i
        self.d.refresh()
        self.t=self.d.twin

    def test_cross_batch_order_and_replay(self):
        with patch('ledger.now',return_value='2026-01-01 12:00:00'):
            for text,reply in [('标题显示不对','图发我瞅瞅'),('按钮有问题','发张截图我看看')]:
                self.s.ingest(self.i,[('甲',text),('我',reply)],'窗口 OCR')
                self.t.observe(self.i)
        self.assertEqual([r['context'] for r in mem.entries(self.s,self.i)],['按钮有问题','标题显示不对'])
        self.assertIn('先要截图',habits.habits(mem.entries(self.s,self.i))[0][1])
        self.s.ingest(self.i,[('甲','页面打不开')],'窗口 OCR')
        job=memory_ui.lesson(self.s,self.i)
        self.assertIn('先要截图',job['profile'])
        first=memory_ui.lesson(self.s,self.i,self.s.rows(self.i)[0]['id'])
        self.assertEqual(first['memories'],[])
        self.assertEqual(first['actual'],'图发我瞅瞅')

    def test_review_edit_and_draft_only(self):
        self.s.ingest(self.i,[('甲','帮我看下')],'窗口 OCR')
        self.d.tabs.setCurrentIndex(self.t.tab)
        job=memory_ui.lesson(self.s,self.i)
        self.t.show(job,dict(text='收到',reason='测试',refs=[]))
        self.t.reply.setText('图发我瞅瞅')
        self.t.teach()
        latest=memory_ui.lesson(self.s,self.i)
        result=shadow_reply.draft(latest['rows'],latest['memories'],ask=Mock(side_effect=AssertionError))
        self.assertEqual(result['text'],'图发我瞅瞅')
        with patch('reply.send_reply') as send:
            self.t.use()
            self.assertEqual(self.d.composer.edit.text(),'图发我瞅瞅')
            send.assert_not_called()
        self.d.current=self.s.add('同事','普通私聊')
        self.d.details()
        self.assertEqual(self.t.reply.text(),'')
        self.assertFalse(self.d.composer.edit.text())

    def test_ignored_category_and_learning_off(self):
        self.s.ingest(self.i,[('甲','来了吗'),('我','在')],'窗口 OCR')
        self.t.learn.setChecked(False)
        self.t.observe(self.i)
        self.assertFalse(mem.entries(self.s,self.i))
        self.s.category(self.i,'不监控')
        self.t.learn.setChecked(True)
        self.t.observe(self.i)
        self.assertFalse(mem.entries(self.s,self.i))

    def test_project_feedback_is_chat_scoped(self):
        self.s.ingest(self.i,[('甲','把封面换成蓝色')],'窗口 OCR')
        mem.remember(self.s,self.i,'清单纠正','把封面换成蓝色','封面主色调整为蓝色')
        job=task_boards.plan(self.s,self.i)
        output=task_boards.run(job,lambda *_:'{"修改":[]}')
        self.assertEqual(output[0][0][0],'封面主色调整为蓝色')
        other=self.s.add('其他工程','内部项目群')
        self.s.ingest(other,[('甲','把封面换成蓝色')],'窗口 OCR')
        job=task_boards.plan(self.s,other)
        self.assertFalse(job['corrections'])

    def test_learn_repeated_decision_and_correct(self):
        self.s.ingest(self.i,[('甲','标题显示不对'),('我','图发我瞅瞅'),('甲','按钮有问题'),
                              ('我','发张截图我看看'),('甲','这里点击有问题')],'窗口 OCR')
        self.t.observe(self.i)
        job=memory_ui.lesson(self.s,self.i)
        ask=Mock(side_effect=AssertionError)
        automatic=shadow_reply.draft(job['rows'],job['memories'],ask=ask)
        self.assertEqual(automatic['text'],'发张截图我看看')
        self.t.show(job,automatic)
        self.t.use()
        self.t.sent(self.i,'我先过一遍哈')
        fresh=memory_ui.lesson(self.s,self.i)
        self.assertEqual(shadow_reply.draft(fresh['rows'],fresh['memories'],ask=ask)['text'],
                         '我先过一遍哈')
        self.assertFalse(habits.reusable(fresh['memories'],'这里有问题，截图已发'))

    def test_history_all_keeps_account_and_chat_scope(self):
        other=self.s.add('测试乙','普通私聊')
        for i in (self.i,other):
            self.s.ingest(i,[('甲','收到没'),('我','收到')],'窗口 OCR')
        with patch('memory_ui.QInputDialog.getItem',return_value=('本账号全部允许监控的会话',True)):
            self.t.history()
        self.assertEqual(len(mem.entries(self.s,self.i)),1)
        self.assertEqual(len(mem.entries(self.s,other)),1)
        self.assertIn('2 条',mem.profile(self.s))
        self.s.forget(self.i)
        self.assertEqual(len(mem.entries(self.s,other)),1)
