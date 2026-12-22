"""Exercise the task inbox through actual SQLite capture, batching and persistence."""
import json
import tempfile
import unittest
from unittest.mock import patch

from ledger import Store
import task_boards as boards


def accept(prompt, schema):
    """Simulate the most permissive classifier to check deterministic routing."""
    return json.dumps({k: True for k in schema['required']})


class BoardInbox(unittest.TestCase):
    def test_local_teaching_replay_and_scope(self):
        import context_knowledge as knowledge
        i=self.store.add('内部设计群',boards.INTERNAL)
        self.store.ingest(i,[('甲','模型今天下班前能处理完给我吗'),('乙','处理完了'),
                             ('甲','[图片] 123456789abc'),('甲','[图片] abcdef123456')],'窗口 OCR')
        rows=boards.history(self.store,i,images=True)
        state={}
        knowledge.teach(state,rows[0],'需求','下班前交付模型','交付问句是需求')
        knowledge.teach(state,rows[1],'完成回复',target=rows[0]['id'])
        knowledge.teach(state,rows[2],'图片修改','补齐入口模型')
        knowledge.teach(state,rows[3],'图片修改','补齐假山模型')
        boards.save(self.store,i,state)
        job=boards.plan(self.store,i,True)
        with patch('localai.ask',side_effect=AssertionError):
            items,_=boards.run(job)
        self.assertEqual(items,state['items'])
        self.assertEqual([r[1] for r in items],['完成','待改','待改'])
        self.assertEqual(items[0][3],'乙')
        self.assertFalse(boards.commit(self.store,job,(items,[])))
        self.store.ingest(i,[('甲','新模型今天能处理完吗')],'窗口 OCR')
        with patch('localai.ask',return_value='{"修改":[]}') as local:
            boards.run(boards.plan(self.store,i))
            self.assertEqual(local.call_args.args[0],'qwen3:8b')
            self.assertIn('交付问句是需求',local.call_args.args[1])
            examples=json.loads(local.call_args.args[1].splitlines()[0])
            self.assertNotIn('补齐假山模型',str(examples))
        other=self.store.add('其他群',boards.INTERNAL)
        self.store.ingest(other,[('甲','新模型今天能处理完吗')],'窗口 OCR')
        self.assertFalse(boards.plan(self.store,other)['lessons'])
        with patch('localai.ask',return_value='{"修改":[]}') as cloud:
            boards.run(boards.plan(self.store,i),ask=cloud)
            self.assertNotIn('交付问句是需求',cloud.call_args.args[0])

    def test_teaching_corrections(self):
        import context_knowledge as knowledge
        state={}
        a=dict(id=1,author='甲',body='入口改高')
        b=dict(id=2,author='乙',body='处理完了')
        knowledge.teach(state,a,'需求','提高入口')
        knowledge.teach(state,b,'完成回复',target=1)
        self.assertEqual(knowledge.examples(state['lessons'],'处理完了')[0][0],'入口改高')
        self.assertFalse(knowledge.examples(state['lessons'],'天气晴朗'))
        knowledge.teach(state,a,'需求','调整入口高度')
        self.assertEqual(state['lessons']['2']['answer'],'调整入口高度')
        with self.assertRaises(ValueError): knowledge.teach(state,a,'忽略')
        knowledge.teach(state,b,'忽略')
        self.assertEqual(state['items'][0][1],'待改')
        knowledge.teach(state,a,'忽略')
        self.assertEqual(state['items'],[])

    def test_local_image_annotations_and_completion(self):
        i=self.store.add('建筑设计',boards.INTERNAL)
        self.store.ingest(i,[('甲','新的建筑模型可以今天下班前处理完给我吗'),
                             ('乙','处理完了'),('甲','[图片] 123456789abc'),
                             ('甲','[图片] abcdef123456')],'窗口 OCR')
        job=boards.plan(self.store,i,True)
        job['images']={r['id']:'sample' for r in job['selected'][-2:]}
        output=json.dumps({'修改':[{'消息':n,'要求':text,'替换编号':0} for n,text in
            [(1,'交付新的建筑模型')]]})
        with patch('context_knowledge.annotation',side_effect=['缺少入口模型','缺少假山模型']), \
                patch('localai.ask',return_value=output):
            items,_=boards.run(job)
        self.assertEqual([it[1] for it in items],['完成','待改','待改'])
        self.assertIn('今天下班前',items[0][0])
        self.assertEqual(items[2][0],'缺少假山模型')

    def test_multi_message_teaching(self):
        from app import Desk,QWidget,application
        from teaching_ui import open_lessons
        from desktop import Table
        from PySide6.QtWidgets import QLineEdit,QPushButton
        from PySide6.QtCore import Qt
        qt=application()
        root=QWidget()
        desk=Desk(root,self.store.home)
        try:
            i=desk.store.add('多条教学',boards.INTERNAL)
            desk.store.ingest(i,[('甲','入口标牌'),('乙','收到'),('甲','改成蓝色')],'窗口 OCR')
            desk.current=i
            desk.refresh()
            win=open_lessons(desk.boards)
            table=win.findChild(Table)
            buttons={b.text():b for b in win.findChildren(QPushButton)}
            buttons['全选'].click()
            self.assertTrue(all(v.checkState(0)==Qt.Checked for v in table.rows.values()))
            buttons['清空选择'].click()
            for n in (2,0): table.topLevelItem(n).setCheckState(0,Qt.Checked)
            next(f for f in win.findChildren(QLineEdit) if f.maxLength()==60).setText('入口标牌改成蓝色')
            buttons['保存教学并更新清单'].click()
            state=boards.settings(desk.store,i)
            lesson,=state['lessons'].values()
            self.assertEqual(list(lesson['sources'].values()),['入口标牌','改成蓝色'])
            self.assertEqual(len(state['items']),1)
            with patch('localai.ask',return_value='{"修改":[]}') as ask:
                items,_=boards.run(boards.plan(desk.store,i,True))
            self.assertEqual(items,state['items'])
            self.assertEqual(ask.call_count,1)
            buttons['移除教学和对应登记'].click()
            self.assertFalse(boards.settings(desk.store,i)['items'])
            win.close()
        finally:
            root.close()
            desk.store.db.close()
            root.deleteLater()

    def test_teaching_dialog(self):
        from app import Desk,QWidget,application
        from teaching_ui import open_lessons
        from PySide6.QtWidgets import QLineEdit,QPushButton
        qt=application()
        root=QWidget()
        desk=Desk(root,self.store.home)
        try:
            i=desk.store.add('测试项目',boards.INTERNAL)
            desk.store.ingest(i,[('甲','请调高入口')],'窗口 OCR')
            desk.current=i
            desk.refresh()
            win=open_lessons(desk.boards)
            next(f for f in win.findChildren(QLineEdit) if f.maxLength()==60).setText('调高入口')
            next(b for b in win.findChildren(QPushButton) if '保存教学' in b.text()).click()
            self.assertEqual(boards.settings(desk.store,i)['items'][0][0],'调高入口')
            win.close()
        finally:
            root.close()
            desk.store.db.close()
            root.deleteLater()

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.store = Store(home.name)
        self.addCleanup(self.store.db.close)
        self.store.set('my_names', '小明，Ming')

    def process(self, chat, manual=False, ask=accept):
        job = boards.plan(self.store, chat, manual)
        self.assertIsNotNone(job)
        result = boards.run(job, ask=ask)
        self.assertFalse(boards.commit(self.store, job, result))

    def inbox(self):
        return [(r['name'], r['description'], r['done']) for r in boards.personal_rows(self.store)]

    def test_group_private_and_exclusions(self):
        private = self.store.add('小李', '重要私聊')
        self.store.ingest(private, [('我','帮我发一下'), ('小李','核对明细')], '窗口 OCR')
        self.process(private)
        group = self.store.add('设计群', boards.INTERNAL)
        self.store.ingest(group, [('甲','请检查交互'),('乙','@所有人 补充文档'),
                                  ('丙','＠Ming 请发预览'),('乙','收到 引用 甲 的消息 : @小明 请校对')],
                          '窗口 OCR')
        with patch.object(boards.revisions,'update',return_value=[]):
            self.process(group)
        self.assertCountEqual(self.inbox(), [('小李','核对明细',0),('设计群','请发预览',0)])
        self.assertIsNone(boards.plan(self.store, private))
        for name in ('文件传输助手','微信团队'):
            system = self.store.add(name,'普通私聊')
            self.store.ingest(system,[('系统','麻烦看看')],'窗口 OCR')
            self.assertIsNone(boards.plan(self.store,system,manual=True))

    def test_split_ping_across_observations(self):
        group = self.store.add('测试群','外部项目群')
        self.store.ingest(group,[('甲','@小明')],'窗口 OCR')
        self.process(group)
        self.assertEqual(self.inbox(),[])
        self.store.ingest(group,[('甲','请发今天的包')],'窗口 OCR')
        self.process(group)
        self.assertEqual(self.inbox(),[('测试群','请发今天的包',0)])
        self.process(group,manual=True)
        self.assertEqual(len(self.inbox()),1)
        self.store.forget(group)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM personal').fetchone()[0],0)

    def test_context_cannot_promote_an_import(self):
        chat = self.store.add('小周','普通私聊')
        self.store.ingest(chat,'给我旧版','导入 TXT')
        self.store.ingest(chat,[('小周','给我新版')],'窗口 OCR')
        self.process(chat)
        self.assertEqual(self.inbox(),[('小周','给我新版',0)])

    def test_correcting_alias_removes_a_false_assignment(self):
        group = self.store.add('协作群','外部项目群')
        self.store.ingest(group,[('甲','@小明 发合同'),('乙','@Ming 发图纸')],'窗口 OCR')
        self.process(group)
        with self.store.db:
            self.store.db.execute("UPDATE entries SET done=1 WHERE body LIKE '%图纸'")
        self.store.set('my_names','Ming')
        self.process(group,manual=True)
        self.assertEqual(self.inbox(),[('协作群','发图纸',1)])

    def test_changed_category_rejects_stale_result(self):
        chat = self.store.add('小王','普通私聊')
        self.store.ingest(chat,[('小王','发最新版本')],'窗口 OCR')
        job = boards.plan(self.store,chat)
        output = boards.run(job,ask=accept)
        self.store.category(chat,'不监控')
        self.assertFalse(boards.commit(self.store,job,output))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM personal').fetchone()[0],0)

    def test_toggle_inbox_while_another_group_is_open(self):
        from app import Desk, QWidget, application
        qt = application()
        chat = self.store.add('小周','重要私聊')
        group = self.store.add('测试群',boards.INTERNAL)
        self.store.ingest(chat,[('小周','请明早给我发图纸')],'窗口 OCR')
        self.process(chat)
        root = QWidget()
        desk = Desk(root,self.store.home)
        try:
            desk.current = group
            desk.details()
            inbox = desk.boards.inbox
            self.assertEqual(inbox.topLevelItemCount(),1)
            inbox.setCurrentItem(inbox.topLevelItem(0))
            desk.boards.toggle()
            self.assertEqual(self.inbox()[0][2],1)
            self.assertEqual(desk.current,group)
            self.assertEqual(desk.boards.group.topLevelItemCount(),0)
            desk.boards.toggle()
            self.assertEqual(self.inbox()[0][2],0)
        finally:
            root.close()
            desk.store.db.close()
