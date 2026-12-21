import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from ledger import Store
import period_report as report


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
