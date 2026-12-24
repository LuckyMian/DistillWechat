import json
import tempfile
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from ledger import Store
import task_boards as boards
import wx_access


class ChecklistDelivery(unittest.TestCase):
    def setUp(self):
        home=tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.store=Store(home.name)
        self.addCleanup(self.store.db.close)
        self.i=self.store.add('示例项目群',boards.INTERNAL)
        self.name=self.store.chat(self.i)['name']
        self.chats=[(self.i,self.name,boards.INTERNAL)]

    def process(self,text,manual=False):
        self.store.ingest(self.i,[('甲',text)],'窗口 OCR')
        job=boards.plan(self.store,self.i,manual)
        suggested=[] if '已改' in text else [{'消息':1,'要求':'按钮换成蓝色','替换编号':0}]
        result=boards.run(job,lambda *_:json.dumps({'修改':suggested}))
        return boards.commit(self.store,job,result)

    def test_per_group_permission_and_history(self):
        self.assertFalse(self.process('按钮换成蓝色'))
        state=boards.settings(self.store,self.i)
        state['publish']=self.name
        boards.save(self.store,self.i,state)
        self.assertFalse(self.process('按钮换成蓝色',manual=True))
        self.assertTrue(self.process('按钮已改好了'))
        self.assertEqual(boards.settings(self.store,self.i)['items'][0][3],'甲')
        self.assertFalse(self.process('按钮已改好了！'))
        self.store.forget(self.i)
        self.assertEqual(boards.settings(self.store,self.i),{})

    def test_changed_category_or_ambiguous_recipient(self):
        for chats in [[(self.i,self.name,'普通私聊')],self.chats+[(2,self.name,boards.INTERNAL)]]:
            driver=Mock()
            with self.assertRaises(RuntimeError):
                wx_access.publish(driver,self.i,chats,'❌1 按钮换成蓝色')
            driver.grab.assert_not_called()

    def simulate(self,after,fail=False,brief=False,session_reads=None):
        import history_capture as h
        self.driver=driver=Mock()
        expected='【当日简报】\n已完成设计' if brief else '✅1 放大标题\n❌2 按钮换成蓝色'
        layout=([(self.name,90)],self.name,(300,80,800,430),61,1)
        root=Mock()
        value=root.EditControl.return_value.GetValuePattern.return_value
        value.Value=''
        def write(text):
            value.Value=text
        value.SetValue.side_effect=write
        def click(*args):
            value.Value=''
            if fail: raise RuntimeError('操作中断')
        driver.send.side_effect=click
        with patch.object(wx_access,'sessions',return_value=[self.name],side_effect=session_reads), \
             patch.object(wx_access,'controls',side_effect=lambda:nullcontext(root)), \
             patch.object(wx_access,'title',return_value=self.name), \
             patch.object(wx_access,'messages',return_value=[]), \
             patch.object(h,'visible',side_effect=[layout,(layout[0],after,*layout[2:])]), \
             patch('autochat.is_group_frame',return_value=True), \
             patch('reply.inspect_editor'),patch('reply.send_button',return_value=(800,600)):
            deliver=wx_access.send_brief if brief else wx_access.publish
            deliver(driver,self.i,self.chats,expected)
        value.SetValue.assert_called_once_with(expected)

    def test_search_sections_and_exact_identity(self):
        header=lambda s: Mock(ClassName='mmui::XTableCell',Name=s)
        item=lambda s: Mock(ClassName='mmui::SearchContentCellView',Name=s,AutomationId='search_item_'+s)
        target=item(self.name)
        for section in ('群聊','最常使用'):
            rows=[header(section),target,header('搜索网络结果'),header(self.name)]
            self.assertIs(wx_access.group_result(rows,self.name),target)
        for rows in ([header('联系人'),target],[header('聊天记录'),target],
                     [header('群聊'),target,target],[header('群聊'),item(self.name+'二')],
                     [header('群聊'),target,header('联系人'),target]):
            with self.assertRaises(RuntimeError):
                wx_access.group_result(rows,self.name)

    def test_search_delivery_and_changed_members(self):
        for brief in (True,False):
            with patch('wx_access.search_group',return_value=8) as search, \
                 patch('wx_access.group_size',return_value=8):
                self.simulate(self.name,brief=brief,session_reads=[[]]+[[self.name]]*3)
                search.assert_called_once_with(self.driver,self.name)
                self.driver.send.assert_called_once()
        with patch('wx_access.search_group',return_value=8), \
             patch('wx_access.group_size',side_effect=[8,9]):
            with self.assertRaisesRegex(RuntimeError,'成员数变化'):
                self.simulate(self.name,session_reads=[[]]+[[self.name]]*3)
            self.driver.send.assert_not_called()

    def test_no_search_on_duplicates_or_missing_private_chat(self):
        with patch('wx_access.search_group') as search:
            with self.assertRaises(RuntimeError):
                self.simulate(self.name,session_reads=[[self.name]*2])
            with patch('wx_access.sessions',return_value=[]),self.assertRaises(RuntimeError):
                wx_access.send_brief(Mock(),self.i,[(self.i,'甲','普通私聊')],'简报')
            search.assert_not_called()

    def test_member_header(self):
        with patch('wx_access.title_label') as label:
            label.return_value.Name=self.name
            parent=label.return_value.GetParentControl.return_value
            parent.Name=self.name+'(8)'
            self.assertEqual(wx_access.group_size(None,self.name),8)
            for parent.Name in (self.name,self.name+'(0)','其他群(8)'):
                with self.assertRaises(RuntimeError):
                    wx_access.group_size(None,self.name)

    def test_verified_multiline(self):
        self.simulate(self.name)
        self.driver.send.assert_called_once()

    def test_brief_delivery(self):
        self.simulate(self.name,brief=True)
        self.driver.send.assert_called_once()
        with self.assertRaisesRegex(RuntimeError,'标题'):
            self.simulate('别的群',brief=True)
        self.driver.send.assert_not_called()
        for chats in ([(self.i,self.name,'不监控')],self.chats+[(2,self.name,boards.INTERNAL)]):
            with self.assertRaises(RuntimeError):
                wx_access.send_brief(Mock(),self.i,chats,'今日进展')

    def test_change_after_draft(self):
        with self.assertRaisesRegex(RuntimeError,'标题'):
            self.simulate('别的群')
        self.driver.send.assert_not_called()

    def test_unknown_does_not_repeat_click(self):
        with self.assertRaisesRegex(RuntimeError,'未知'):
            self.simulate(self.name,True)
        self.driver.send.assert_called_once()

    def test_remote_error_does_not_disclose_token(self):
        with patch('http.client.HTTPSConnection') as conn:
            conn.return_value.getresponse.return_value.status=401
            with self.assertRaisesRegex(RuntimeError,'401') as err:
                boards.deepseek('dummy-key')('hello',{})
            self.assertNotIn('dummy-key',str(err.exception))
            conn.return_value.close.assert_called_once()

    def test_echo_and_mention_preserve_original_text(self):
        from wx_access import restore_quotes
        original='✅1 首页标题改成24\n❌2 底部按钮换成蓝色'
        rows=[('我','1首页标题改成24× 2底部按钮换成蓝色'),('乙','@测试员请核对')]
        restore_quotes(rows,[original,'@测试员 请核对'])
        self.assertEqual(rows,[('我',original),('乙','@测试员 请核对')])
        self.store.ingest(self.i,rows,'窗口 OCR')
        self.assertEqual([r['body'] for r in boards.history(self.store,self.i)],['@测试员 请核对'])

    def test_automatic_baseline_change_then_silent_chat(self):
        from app import Desk, QWidget, application

        qt=application()
        root=QWidget()
        d=Desk(root,self.store.home)
        self.addCleanup(d.store.db.close)
        self.addCleanup(root.close)
        d.current=self.i
        d.running=True
        d.lease=Mock()
        panel=d.boards
        panel.token='fake'
        boards.save(d.store,self.i,{'publish':self.name})
        def inline(run,finish): finish(run())
        d.work=inline
        def step(text,change):
            self.store.ingest(self.i,[('甲',text)],'窗口 OCR')
            panel.observe(self.i,True,True)
            panel.pending[self.i]=(0,panel.pending[self.i][1])
            with patch('task_boards.run',return_value=(change,[])), \
                 patch('board_ui.threading.Thread') as thread:
                thread.side_effect=lambda target,daemon: Mock(start=target)
                panel.tick()
                panel.tick()
        proposed=[['标题放大','待改','甲','','标题放大']]
        done=[['标题放大','完成','甲','甲','标题已改好']]
        with patch('wx_access.publish') as publish, patch('history_capture.Driver'):
            step('标题放大',proposed)
            self.assertFalse(panel.outbox)
            step('标题已改好',done)
            self.assertIn(self.i,panel.outbox)
            step('收到',done)
            panel.outbox[self.i]=0
            panel.tick()
            panel.tick()
            publish.assert_called_once()
            self.assertEqual(publish.call_args.args[-1],'✅1 标题放大（本条通过AI发送）')
            self.assertEqual(len(boards.settings(self.store,self.i)['events']),2)

    def test_late_backfill_does_not_close_newer_request(self):
        self.store.ingest(self.i,[('甲','按钮换成蓝色','2026-01-06 15:00')],'窗口 OCR')
        job=boards.plan(self.store,self.i)
        boards.commit(self.store,job,([['按钮换成蓝色','待改','甲','','按钮换成蓝色']],[]))
        self.store.ingest(self.i,[('乙','按钮已改好','2026-01-06 11:00')],'窗口 OCR')
        job=boards.plan(self.store,self.i)
        result=boards.run(job,Mock(side_effect=AssertionError))
        self.assertEqual(result[0][0][1],'待改')
        self.assertFalse(boards.commit(self.store,job,result))
