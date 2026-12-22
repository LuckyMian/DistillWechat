import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from ledger import Store
import period_report as report


def brief_json(progress):
    return json.dumps({'项目列表':[dict(项目='工程',关键进展=progress,已定事项='',风险与待确认='',下一步='')]})


class PeriodTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.s = Store(tmp.name)
        self.addCleanup(self.s.db.close)
        self.start = '2026-12-21 09:00:00'
        self.end = '2026-12-21 18:00:00'

    def group(self,name,owner='公司',cat='项目群'):
        i = self.s.add(name,cat)
        self.s.set_domain(i,owner)
        self.s.ingest(i,'2026-12-21 08:59:59 甲：之前\n2026-12-21 09:00 甲：请修改颜色\n'
                        '2026-12-21 18:00:00 甲：还是照旧\n2026-12-21 18:00:01 甲：之后')
        return i

    def test_brief_names(self):
        import brief_names
        from unittest.mock import Mock
        names=brief_names.parse('小王 = 王工\n小王-设计就是王明\nwxid_123 是 王明')
        for bad in ('未填写','我=张三','甲=乙\n甲=丙','甲=乙\n乙=丙'):
            with self.assertRaises(ValueError): brief_names.parse(bad)
        row=dict(id=1,会话='小王-设计',分类='普通私聊',时间=self.start,
                 发言人='wxid_123',正文='@小王-设计 联系小王和wxid_123，保留wxid_1234')
        ask=Mock(return_value=brief_json('wxid_123负责联系小王'))
        result=report.document('测试',[row],ask,lambda *_:True,brief=True,names=names)
        self.assertIn('王明负责联系王工',result)
        message=json.loads(ask.call_args.args[0].splitlines()[-1])
        self.assertEqual(message['会话'],'王明')
        self.assertEqual(message['发言人'],'王明')
        self.assertEqual(message['正文'],'@王明 联系王工和王明，保留wxid_1234')
        self.assertEqual(row['发言人'],'wxid_123')
        numbers=brief_names.BriefNames({'2026':'王工'})
        self.assertEqual(numbers.replace('@2026 核对 2026-12-21，金额 2026 元'),
                         '@王工 核对 2026-12-21，金额 2026 元')
        report.document('测试',[row],ask,lambda *_:True,names=names)
        self.assertIn('小王-设计',ask.call_args.args[0])

    def test_learning_window(self):
        import brief_names
        from desktop import application
        from PySide6.QtWidgets import QPlainTextEdit,QPushButton,QTreeWidget
        qt=application()
        self.group('小明','个人','普通私聊')
        win=brief_names.learn(None,self.s)
        tree=win.findChild(QTreeWidget)
        tree.itemDoubleClicked.emit(tree.topLevelItem(0),0)
        editor=win.findChild(QPlainTextEdit)
        self.assertIn(' = ',editor.toPlainText())
        editor.setPlainText('小明 = 王明')
        next(b for b in win.findChildren(QPushButton) if b.text()=='保存学习').click()
        self.assertEqual(brief_names.load(self.s),{'小明':'王明'})
        win=brief_names.learn(None,self.s)
        editor=win.findChild(QPlainTextEdit)
        self.assertEqual(editor.toPlainText(),'小明 = 王明')
        editor.clear()
        next(b for b in win.findChildren(QPushButton) if b.text()=='保存学习').click()
        self.assertEqual(brief_names.load(self.s),{})

    def test_learning_context_and_scope(self):
        import learning
        from unittest.mock import Mock
        chat=self.group('设计组')
        other=self.group('另一个项目')
        excluded=self.group('忽略','公司','不监控')
        with self.assertRaises(ValueError): learning.context(self.s,excluded,'问题')
        learning.save(self.s,0,'notes',{'文风':'只写重点'})
        learning.save(self.s,other,'notes',{'分工':'其他项目分工'})
        learning.save(self.s,chat,'notes',{'分工':'小陈审核'})
        first=learning.context(self.s,chat,'谁审核？')
        self.assertEqual(len(first['微信摘录']),4)
        self.assertNotIn('其他项目分工',str(first))
        self.assertFalse(learning.context(self.s,0,'问题')['微信摘录'])
        ask=Mock(return_value=json.dumps(dict(回答='他只审核。',建议=[
            dict(类型='记忆',主题='分工',内容='张工审核，小陈出图'),
            dict(类型='称呼',主题='wxid_abc',内容='张工')])))
        turn=learning.respond(ask,first)
        learning.save(self.s,chat,'thread',[turn])
        self.assertEqual(learning.notes(self.s,chat)['分工'],'小陈审核')
        self.assertEqual(learning.context(self.s,chat,'他是谁？')['最近对话'],[turn])
        learning.confirm(self.s,chat,[turn])
        self.assertEqual(learning.notes(self.s,chat),{'分工':'张工审核，小陈出图'})
        self.assertEqual(learning.context(self.s,chat,'wxid_abc')['相关称呼'],{'wxid_abc':'张工'})
        rows=report.records(self.s,self.start,self.end,chat=chat)
        memories=learning.report_notes(self.s,rows)
        summarize=Mock(return_value=brief_json('已整理'))
        report.document('今日',rows,summarize,lambda *_:True,brief=True,memories=memories)
        prompt=summarize.call_args.args[0]
        self.assertIn('张工审核，小陈出图',prompt)
        self.assertIn('只写重点',prompt)
        self.assertNotIn('其他项目分工',prompt)
        self.s.forget(chat)
        self.assertFalse(learning.notes(self.s,chat))
        self.assertFalse(learning.read(self.s,chat,'thread'))
        self.assertTrue(learning.notes(self.s,0))
        for raw in ('失败','null','{"回答":"好","建议":[{}]}'):
            with self.assertRaises(ValueError):
                learning.respond(Mock(return_value=raw),first)

    @patch('learning_ui.task_boards.deepseek')
    def test_learning_dialogue(self,deepseek):
        import learning,learning_ui
        from desktop import application
        from types import SimpleNamespace
        from PySide6.QtWidgets import QPushButton,QPlainTextEdit,QWidget,QTextBrowser
        from PySide6.QtCore import QTimer,Qt
        qt=application()
        root=QWidget()
        root.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(root.close)
        d=SimpleNamespace(store=self.s,root=root,boards=SimpleNamespace(token='test'))
        win=learning_ui.open_chat(d,root,'简报原文')
        buttons={b.text():b for b in win.findChildren(QPushButton)}
        edit=next(e for e in win.findChildren(QPlainTextEdit) if not e.isReadOnly())
        timer=next(t for t in win.findChildren(QTimer) if t.parent() is win)
        def send(text,answer,proposal):
            edit.setPlainText(text)
            deepseek.return_value.return_value=json.dumps(dict(回答=answer,建议=[dict(类型='记忆',主题='格式',内容=proposal)]))
            with patch('learning_ui.threading.Thread') as worker:
                buttons['发送给 DeepSeek · Ctrl+Enter'].click()
                worker.call_args.kwargs['target']()
            timer.timeout.emit()
        send('简报太长了','只写重点吗？','只写重点')
        self.assertIn('简报原文',deepseek.return_value.call_args.args[0])
        send('对，但要保留期限','明白了','精简并保留期限')
        self.assertIn('只写重点吗？',deepseek.return_value.call_args.args[0])
        self.assertFalse(learning.notes(self.s,0))
        buttons['记住这些'].click()
        self.assertEqual(learning.notes(self.s,0),{'格式':'精简并保留期限'})
        win.close()
        reopened=learning_ui.open_chat(d)
        self.assertIn('明白了',reopened.findChild(QTextBrowser).toPlainText())
        reopened.close()

    def test_migration(self):
        path = self.home/'legacy'
        path.mkdir()
        db = sqlite3.connect(path/'local.db')
        db.executescript("CREATE TABLE chats(id INTEGER PRIMARY KEY,name TEXT,cat TEXT,folder TEXT,config TEXT);"
                         "INSERT INTO chats VALUES(1,'历史','项目群','目录','区域');")
        db.close()
        legacy = Store(path)
        self.addCleanup(legacy.db.close)
        self.assertEqual(legacy.chat(1)['domain'],'未划分')
        legacy.set_domain(1,'公司')
        self.assertEqual(legacy.chat(1)['config'],'区域')
        self.assertEqual(legacy.chat(1)['folder'],'目录')
        legacy.set('default_domain','个人')
        self.assertEqual(legacy.chat(legacy.add('新会话'))['domain'],'个人')
        self.assertEqual(legacy.chat(legacy.add('历史'))['domain'],'公司')

    def test_scope_time_and_exclusion(self):
        self.group('工程')
        self.group('家人','个人')
        self.group('同事','公司','重要私聊')
        self.group('忽略','公司','不监控')
        def read(**kwargs):
            return report.records(self.s,self.start,self.end,**kwargs)
        self.assertEqual(len(read()),6)
        self.assertEqual(len(read(domain='公司')),4)
        self.assertEqual(len(read(category='项目群')),4)
        rows=read(changes=True)
        self.assertEqual([r['正文'] for r in rows],['请修改颜色','还是照旧'])
        self.assertTrue(all(r['会话']=='工程' for r in rows))
        with self.assertRaises(ValueError): report.records(self.s,self.end,self.start)

    def test_context_report(self):
        i=self.group('工程')
        md=self.s.report(i).read_text(encoding='utf-8-sig')
        self.assertIn('修改意见线索与上下文',md)
        self.assertIn('上下文 #',md)
        self.s.set_domain(i,'个人')
        self.assertNotIn('修改意见线索与上下文',self.s.report(i).read_text(encoding='utf-8-sig'))

    @patch('project_ai.localai.ask')
    def test_all_text_and_context(self,ask):
        data = [dict(id=i,会话='工程',正文='消息'+str(i),发言人='甲') for i in range(1,140)]
        data.append(dict(id=140,会话='工程',正文='长'*3200+'末尾',发言人='甲'))
        data.append(dict(id=141,会话='其他',正文='不同项目',发言人='乙'))
        ask.return_value = '{"结果":[]}'
        result = report.summarize(data,False,lambda *_:True)
        self.assertEqual(len(result),2)
        payloads=[json.loads(c.args[1].split('资料如下。')[1]) for c in ask.call_args_list]
        self.assertTrue(payloads[1]['前文'])
        self.assertFalse(payloads[-1]['前文'])
        self.assertEqual(''.join(r['正文'] for p in payloads for r in p['本批']),''.join(r['正文'] for r in data))
        self.assertTrue(all(c.args[0]=='qwen3:4b' for c in ask.call_args_list))

    @patch('project_ai.localai.ask')
    def test_changes(self,ask):
        self.group('工程')
        data=report.records(self.s,self.start,self.end,changes=True)
        item=dict(内容='颜色',原要求='照旧',最新意见='照旧',负责人='',期限='',状态='已取消',依据=[data[1]['id']])
        ask.return_value=json.dumps(dict(结果=[item]))
        result=report.render('测试',data,report.summarize(data,True,lambda *_:True),True)
        self.assertIn('请修改颜色',result)
        self.assertIn('最新意见 照旧',result)
        self.assertIn('原要求 待核对',result)
        self.assertIn('撤销或恢复原要求的线索',result)
        self.assertIn('还是照旧',result)
        self.assertIn('重点复核',ask.call_args.args[1])

    def test_filters_and_preview(self):
        from app import Desk,application,QWidget
        from PySide6.QtWidgets import QPushButton,QDateTimeEdit,QPlainTextEdit
        from PySide6.QtCore import QDateTime,Qt
        import period_ui
        qt=application()
        root=QWidget()
        root.setAttribute(Qt.WA_DontShowOnScreen)
        desk=Desk(root,self.home/'ui')
        try:
            desk.demo()
            desk.domain.setCurrentText('公司')
            desk.change_domain(None)
            desk.domain_filter.setCurrentText('公司')
            desk.refresh()
            self.assertEqual(len(desk.list.rows),1)
            desk.cat_filter.setCurrentText('普通私聊')
            desk.refresh()
            self.assertFalse(desk.tasks.rows)
            self.assertFalse(desk.list.rows)
            i=desk.store.add('工作','项目群')
            desk.store.set_domain(i,'公司')
            desk.store.ingest(i,'2026-12-21 12:00 李：请改颜色')
            win=period_ui.choose(desk,True)
            for field,value in zip(win.findChildren(QDateTimeEdit),(self.start,self.end)):
                field.setDateTime(QDateTime.fromString(value,'yyyy-MM-dd HH:mm:ss'))
            next(b for b in win.findChildren(QPushButton) if b.text()=='预览修改线索').click()
            self.assertIn('请改颜色',win.findChild(QPlainTextEdit).toPlainText())
            win.close()
        finally:
            desk.store.db.close()
            root.close()
            root.deleteLater()

    def test_document_batches(self):
        from unittest.mock import Mock
        data=[dict(id=1,会话='甲',时间=self.start,发言人='乙',正文='长'*32000+'末尾')]
        ask=Mock(return_value='## 要点')
        result=report.document('测试',data,ask,lambda *_:True)
        self.assertIn('分段记录',result)
        self.assertIn('末尾',ask.call_args_list[-2].args[0])
        self.assertIn('合并',ask.call_args.args[0])
        ask.reset_mock()
        ask.return_value=brief_json('已出图')
        brief=report.document('测试',data,ask,lambda *_:True,brief=True,memories={'通用':{'文风':'少写闲话'}})
        expected='【当日简报】测试\n\n一、关键进展\n• 工程｜已出图\n\n二、已定事项\n暂无\n\n三、风险与待确认\n暂无\n\n四、下一步\n暂无'
        self.assertEqual(brief,expected)
        self.assertIn('合并',ask.call_args.args[0])
        for call in ask.call_args_list:
            self.assertEqual(call.args[1],report.BRIEF_SCHEMA)
            self.assertIn('少写闲话',call.args[0])
        short=[dict(data[0],正文='短')]
        retry=Mock(side_effect=['## 格式错误',brief_json('已出图')])
        self.assertEqual(report.document('测试',short,retry,lambda *_:True,brief=True),expected)
        self.assertEqual(retry.call_count,2)
        with self.assertRaisesRegex(RuntimeError,'格式校验失败'):
            report.document('测试',short,Mock(return_value='{}'),lambda *_:True,brief=True)
        with self.assertRaisesRegex(RuntimeError,'生成失败'):
            report.document('测试',data,Mock(side_effect=[brief_json('进展'),RuntimeError('失败')]),lambda *_:True,brief=True)
        ask.reset_mock()
        self.assertEqual(report.document('测试',data,ask,lambda *_:False),'')
        ask.assert_not_called()
        ask.return_value=''
        with self.assertRaisesRegex(RuntimeError,'空白'):
            report.document('测试',data,ask,lambda *_:True)

    @patch('http.client.HTTPSConnection')
    def test_document_retry_and_merge_failure(self,conn):
        import task_boards
        response=conn.return_value.getresponse.return_value
        response.status=200
        def reply(reason,text):
            return json.dumps({'choices':[{'finish_reason':reason,'message':{'content':text}}]}).encode()
        response.read.side_effect=[reply('length','截断的内容'),reply('stop','## 第一部分'),
                                   reply('stop','## 第二部分'),reply('content_filter','')]
        self.group('工程')
        data=report.records(self.s,self.start,self.end)
        doc=report.document('测试',data,task_boards.deepseek('dummy'),lambda *_:True)
        self.assertNotIn('截断的内容',doc)
        self.assertIn('第一部分',doc)
        self.assertIn('第二部分',doc)
        self.assertIn('合并失败',doc)
        requests=[json.loads(c.args[2]) for c in conn.return_value.request.call_args_list]
        self.assertNotIn('response_format',requests[0])
        self.assertGreater(requests[0]['max_tokens'],2500)
        self.assertNotIn('还是照旧',requests[1]['messages'][1]['content'])
        self.assertIn('还是照旧',requests[2]['messages'][1]['content'])

    @patch('task_boards.deepseek')
    def test_chat_document(self,deepseek):
        from types import SimpleNamespace
        from app import application,QWidget
        from PySide6.QtWidgets import QPushButton,QDateTimeEdit,QPlainTextEdit
        from PySide6.QtCore import QDateTime,Qt,QTime
        from PySide6.QtCore import QTimer
        import period_ui
        qt=application()
        root=QWidget()
        root.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(root.close)
        self.group('工程')
        self.group('家人','个人','普通私聊')
        self.group('忽略','公司','不监控')
        desk=SimpleNamespace(root=root,store=self.s,boards=SimpleNamespace(token='test'))
        deepseek.return_value.return_value='## 讨论结果'
        now=QDateTime.currentDateTime()
        win=period_ui.choose(desk)
        from PySide6.QtWidgets import QDateEdit,QComboBox
        fields=win.findChildren(QDateEdit)
        self.assertEqual(len(fields),2)
        self.assertTrue(all(f.calendarPopup() for f in fields))
        boxes=[b for b in win.findChildren(QComboBox) if b.accessibleName() in
               [name+unit for name in ('开始','结束') for unit in '时分秒']]
        self.assertEqual([b.count() for b in boxes],[24,60,60]*2)
        def clock(n):
            return QTime(*(b.currentIndex() for b in boxes[n:n+3]))
        self.assertEqual(clock(0),period_ui.morning(now).time())
        self.assertLessEqual(abs(now.secsTo(QDateTime(fields[1].date(),clock(3)))),2)
        for hour,expected in [(3,0),(9,6)]:
            now.setTime(QTime(hour,30))
            self.assertEqual(period_ui.morning(now).time(),QTime(expected,0))
        for field,value in zip(fields,(self.start,self.end)):
            field.setDate(QDateTime.fromString(value,'yyyy-MM-dd HH:mm:ss').date())
        for box,n in zip(boxes,[9,0,0,18,0,0]):
            box.setCurrentIndex(n)
        deepseek.assert_not_called()
        buttons={b.text():b for b in win.findChildren(QPushButton)}
        # Drive only this dialog's worker and timer, avoiding unrelated queued desktop events.
        with patch('period_ui.threading.Thread') as thread:
            buttons['发送至 DeepSeek 并生成'].click()
            thread.call_args.kwargs['target']()
        next(t for t in win.findChildren(QTimer) if t.parent() is win).timeout.emit()
        save=buttons['导出 Markdown']
        self.assertTrue(save.isEnabled(),win.findChild(QPlainTextEdit).toPlainText())
        deepseek.assert_called_once_with('test')
        prompt=deepseek.return_value.call_args.args[0]
        self.assertIn('工程',prompt)
        self.assertIn('家人',prompt)
        self.assertNotIn('"忽略"',prompt)
        self.assertNotIn('之前',prompt)
        path=self.home/'out.md'
        with patch('period_ui.save_file',return_value=str(path)):
            save.click()
        self.assertIn('2 个会话 · 4 条记录',path.read_text(encoding='utf-8-sig'))
        self.group('设计组','公司','内部项目群')
        self.group('其他组','个人','内部项目群')
        category=next(b for b in win.findChildren(QComboBox) if b.accessibleName()=='分类')
        owner=next(b for b in win.findChildren(QComboBox) if b.accessibleName()=='归属')
        category.setCurrentText('内部项目群')
        self.assertFalse(save.isEnabled())
        self.assertFalse(win.findChild(QPlainTextEdit).toPlainText())
        owner.setCurrentText('公司')
        with patch('period_ui.threading.Thread') as thread:
            buttons['发送至 DeepSeek 并生成'].click()
            thread.call_args.kwargs['target']()
        next(t for t in win.findChildren(QTimer) if t.parent() is win).timeout.emit()
        prompt=deepseek.return_value.call_args.args[0]
        self.assertIn('设计组',prompt)
        for excluded in ('其他组','工程','家人','之前','之后'):
            self.assertNotIn(excluded,prompt)
        self.assertIn('公司 · 内部项目群',win.findChild(QPlainTextEdit).toPlainText())
        self.assertTrue(save.isEnabled())
        boxes[0].setCurrentIndex(12)
        self.assertFalse(save.isEnabled())
        buttons['今早至今'].click()
        self.assertFalse(save.isEnabled())
        buttons['今天'].click()
        self.assertEqual(clock(0),QTime(0,0))
        self.assertEqual(category.currentText(),'内部项目群')
        self.assertEqual(owner.currentText(),'公司')
        from unittest.mock import Mock
        desk.generation,desk.lease,desk.capture,desk.busy=1,None,None,False
        desk.composer=SimpleNamespace(pending=False)
        desk.brief_pending=False
        desk.link,desk.status=Mock(),Mock()
        desk.work=lambda fn,callback:callback(fn())
        rows=report.records(self.s,self.start,self.end,'内部项目群','公司')
        self.s.set('brief_names',json.dumps({'甲':'王明'}))
        self.s.set('learning:0:notes',json.dumps({'表达':'先写交付'}))
        deepseek.return_value.return_value=brief_json('已出图')
        with patch('period_ui.threading.Thread') as thread,patch('period_report.records',return_value=rows) as query:
            buttons['生成当日简报'].click()
            self.assertTrue(query.call_args.args[1].endswith('00:00:00'))
            self.assertEqual(query.call_args.args[3:],('内部项目群','公司'))
            thread.call_args.kwargs['target']()
        self.assertIn('王明',deepseek.return_value.call_args.args[0])
        next(t for t in win.findChildren(QTimer) if t.parent() is win).timeout.emit()
        editor=win.findChild(QPlainTextEdit)
        self.assertFalse(editor.isReadOnly())
        self.assertIn('【当日简报】',editor.toPlainText())
        self.assertIn('四、下一步',editor.toPlainText())
        self.s.set('learning:0:notes','{}')
        buttons['本次记忆'].click()
        from PySide6.QtWidgets import QDialog
        detail=next(v for v in win.findChildren(QDialog) if '已读取的知识库' in v.windowTitle())
        self.assertIn('先写交付',detail.findChild(QPlainTextEdit).toPlainText())
        detail.close()
        editor.setPlainText('已核对\n进展')
        target=next(b for b in win.findChildren(QComboBox) if b.accessibleName()=='收件会话')
        self.assertFalse(buttons['发送简报'].isEnabled())
        target.setCurrentText('家人')
        self.assertEqual(self.s.pref('brief_target'),str(target.currentData()))
        with patch('period_ui.confirm_brief',side_effect=[False,True,True]),patch('history_capture.Driver'),patch('wx_access.send_brief') as send:
            buttons['发送简报'].click()
            send.assert_not_called()
            desk.busy=True
            with patch('period_ui.QTimer') as timer:
                buttons['发送简报'].click()
                self.assertTrue(desk.brief_pending)
                desk.generation+=1
                timer.singleShot.call_args.args[-1]()
                self.assertFalse(desk.brief_pending)
                send.assert_not_called()
                buttons['发送简报'].click()
                self.assertFalse(buttons['发送简报'].isEnabled())
                send.assert_not_called()
                desk.busy=False
                timer.singleShot.call_args.args[-1]()
            self.assertFalse(desk.brief_pending)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[1],target.currentData())
            self.assertEqual(send.call_args.args[-1],'已核对\n进展')
            self.assertFalse(buttons['发送简报'].isEnabled())
        win.close()
