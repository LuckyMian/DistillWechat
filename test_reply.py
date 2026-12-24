import unittest
from unittest.mock import Mock, patch

import numpy as np

import reply


class ReplyTest(unittest.TestCase):
    chats = [(1,'测试群','项目群')]
    layout = ([('测试群',100)],'测试群',(307,82,870,494),61,1)
    blank = np.zeros((641,882,3),dtype=np.uint8)
    button = [('发送',.99,[(87,12),(115,12),(115,28),(87,28)])]

    def test_ai_disclosure(self):
        expected='收到（本条通过AI发送）'
        for text in ('收到',expected,'收到（本条内容由AI回复）(本条由 AI 回复)','收到（本条消息来自AI）'):
            self.assertEqual(reply.ai_draft(text),expected)
        self.assertEqual(reply.ai_draft('  '),'')
        self.assertEqual(reply.ai_draft(reply.AI_SUFFIX),'')
        reply.validate(1,reply.ai_draft('字'*80),self.chats)
        with self.assertRaises(RuntimeError):
            reply.validate(1,reply.AI_SUFFIX,self.chats)
        self.assertTrue(reply.draft_matches([('收到(本条通过Al发送)',.99,[])],expected))
        self.assertTrue(reply.draft_matches([
            ('下载还在跑,下完我检查一遍,今晚给你准信.',.97,[]),
            ('（本条通过AI发送）',.99,[]),
        ], '下载还在跑，下完我检查一遍，今晚给你准信。（本条通过AI发送）'))
        self.assertFalse(reply.draft_matches([('收到',.99,[])],expected))

    def test_invalid(self):
        for value in ('',' ','a\nb',' a','a'*81,'\t','\x0d'):
            with self.assertRaises(RuntimeError):
                reply.validate(1,value,self.chats)
        for chats in ([],[(1,'测试群','不监控')],self.chats+[(2,'测试群','项目群')]):
            with self.assertRaises(RuntimeError):
                reply.validate(1,'收到',chats)

    def test_draft(self):
        frame = self.blank.copy()
        frame[515:525,320:340] = 255
        with patch.object(reply.vision,'recognize',return_value=self.button):
            with self.assertRaisesRegex(RuntimeError,'草稿'):
                reply.inspect_editor(frame,self.layout,'测试群')

    def test_file_reply_ocr(self):
        expected = '收到文件示例.docx，我稍后会查看文件并回复（本条消息来自AI）'
        observed = expected.replace('docx','docX').replace('AI','Al')
        for text in (observed, observed.replace('）',')')):
            with patch.object(reply.vision,'recognize',side_effect=[
                    self.button, [(text,.94,[])]]):
                self.assertEqual(reply.inspect_editor(
                    self.blank,self.layout,'测试群',expected), (833,606))
        for text in (observed.replace('示例','示列'), observed.replace('docX','doc'),
                     observed.replace('会','不会'), observed.split('（')[0],
                     observed + '其他', observed.replace('稍后','稍 后')):
            self.assertFalse(reply.draft_matches([(text,.99,[])], expected))
        self.assertFalse(reply.draft_matches([(observed,.89,[])], expected))
        self.assertFalse(reply.draft_matches([(observed,.99,[])]*2, expected))
        self.assertFalse(reply.draft_matches([('编号Al',.99,[])], '编号AI'))

    def exercise(self, readback='收到', final=None, changed=False, unlocked=False):
        driver = self.driver = Mock()
        if unlocked: driver.lease=None
        driver.grab.return_value = self.blank
        other = (self.layout[0],'另一群',*self.layout[2:])
        frames = [other,self.layout,self.layout,other if changed else self.layout,final or self.layout]
        with patch.object(reply.history,'visible',side_effect=frames), \
             patch.object(reply,'type_text'), \
             patch.object(reply.vision,'recognize',side_effect=[
                 self.button,self.button,self.button,[(readback,.99,[])],self.button]):
            reply.send_reply(1,'收到',self.chats,driver)

    def test_switch_focus_send(self):
        self.exercise()
        self.assertEqual(self.driver.send.call_count,3)
        self.assertEqual(self.driver.send.call_args.args[1],(833,606))

    def test_unlocked_send_and_interrupt(self):
        self.exercise(unlocked=True)
        self.assertEqual(self.driver.send.call_count,3)
        driver=Mock(lease=None)
        driver.check.side_effect=RuntimeError('已检测到操作')
        with self.assertRaisesRegex(RuntimeError,'已检测到操作'):
            reply.send_reply(1,'收到',self.chats,driver)
        driver.send.assert_not_called()

    def test_offscreen_target_rechecked_before_typing(self):
        driver = Mock()
        start = ([('另一群',40)],'另一群',*self.layout[2:])
        found = (self.layout[0],*start[1:])
        with patch('wx_access.reveal_session',return_value='scrolled'), \
             patch.object(reply.history,'visible',side_effect=[start,found,start]) as visible, \
             patch.object(reply,'type_text') as typing, self.assertRaisesRegex(RuntimeError,'标题'):
            reply.send_reply(1,'收到',self.chats,driver)
        self.assertTrue(visible.call_args_list[0].kwargs['capture'])
        driver.send.assert_called_once_with(driver.grab.return_value,(135,115))
        typing.assert_not_called()

    def test_duplicate_offscreen_target_never_clicked(self):
        driver = Mock()
        start = ([('另一群',40)],'另一群',*self.layout[2:])
        with patch('wx_access.reveal_session',return_value='duplicate'), \
             patch.object(reply.history,'visible',return_value=start), self.assertRaisesRegex(RuntimeError,'同名'):
            reply.send_reply(1,'收到',self.chats,driver)
        driver.send.assert_not_called()

    def test_no_click_after_change(self):
        for options in (dict(changed=True),dict(readback='收到其他内容')):
            with self.assertRaises(RuntimeError):
                self.exercise(**options)
            self.assertEqual(self.driver.send.call_count,2)

    def test_uncertain_never_retries(self):
        with self.assertRaisesRegex(RuntimeError,'结果未知'):
            self.exercise(final=([],'',None,61,1))
        self.assertEqual(self.driver.send.call_count,3)

    def test_company_revision_confirmation(self):
        import tempfile
        from app import Desk,QWidget,application
        from PySide6.QtWidgets import QPushButton,QPlainTextEdit
        from PySide6.QtTest import QTest
        qt=application()
        with tempfile.TemporaryDirectory() as home:
            root=QWidget()
            d=Desk(root,home)
            try:
                i=d.store.add('项目甲','内部项目群')
                d.store.ingest(i,[('甲','调大标题')],'窗口 OCR')
                d.current=i
                d.details()
                ui=d.composer
                self.assertFalse(ui.organize.isHidden())
                d.store.set_domain(i,'个人')
                d.details()
                self.assertTrue(ui.organize.isHidden())
                d.store.set_domain(i,'公司')
                d.details()
                ui.edit.setText('原草稿')
                d.running=True
                d.next=float('inf')
                d.lease=Mock()
                d.work=lambda run,finish:finish(run())
                d.boards.token='fake'
                with patch('teaching_ui.knowledge.analyze',return_value=[['调大标题','待改','甲','','调大标题']]), \
                     patch('history_capture.Driver'),patch('wx_access.publish') as send:
                    for action in ('否','关闭','是'):
                        win=ui.show_revisions()
                        buttons={b.text():b for b in win.findChildren(QPushButton)}
                        self.assertFalse(buttons['是'].isEnabled())
                        QTest.qWait(180)
                        self.assertEqual(win.findChild(QPlainTextEdit).toPlainText(),'❌1 调大标题')
                        send.assert_not_called()
                        if action=='关闭': win.close()
                        else: buttons[action].click()
                    send.assert_called_once()
                    self.assertEqual(send.call_args.args[1],i)
                    self.assertEqual(send.call_args.args[-1],'❌1 调大标题（本条通过AI发送）')
                    self.assertEqual(ui.edit.text(),'原草稿')
                    d.store.set_domain(i,'个人')
                    ui.send_reviewed((i,'项目甲'),'❌1 调大标题')
                    send.assert_called_once()
            finally:
                d.running=False
                d.store.db.close()
                root.close()
                root.deleteLater()

    def test_composer_drafts_and_cancel(self):
        import tempfile
        from app import Desk, QWidget, application, QMessageBox
        qt = application()
        with tempfile.TemporaryDirectory() as home:
            root = QWidget()
            desk = Desk(root,home)
            try:
                one = desk.store.add('项目甲','项目群')
                two = desk.store.add('项目乙','项目群')
                desk.current = one
                desk.details()
                ui = desk.composer
                ui.edit.setText('收到')
                desk.current = two
                desk.details()
                self.assertFalse(ui.edit.text())
                desk.current = one
                desk.details()
                self.assertEqual(ui.edit.text(),'收到')
                desk.running = True
                with patch.object(QMessageBox,'exec',return_value=QMessageBox.No), \
                     patch.object(desk,'work') as work:
                    ui.send()
                    work.assert_not_called()
                self.assertEqual(ui.edit.text(),'收到')
            finally:
                desk.running = False
                desk.store.db.close()
                root.close()
                root.deleteLater()
