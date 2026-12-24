import tempfile
import unittest
from unittest.mock import Mock,patch

from app import Desk,QWidget,application
import action_ui
import habits
import memory_ui
import shadow_reply
import task_boards
import wx_memory as mem


class TwinTest(unittest.TestCase):
    def test_assistant_follows_ocr_and_remembers_conversation_separately(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QDialog,QPlainTextEdit,QPushButton
        from desktop import Table
        import reply_coach as coach
        def click(text):
            next(b for b in win.findChildren(QPushButton) if b.text()==text).click()
        def send(text):
            next(e for e in win.findChildren(QPlainTextEdit) if not e.isReadOnly()).setPlainText(text)
            click('发送给助手')
            next(t for t in win.findChildren(QTimer) if t.interval()==100 and t.isActive()).timeout.emit()
        self.s.ingest(self.i,[('甲','在吗'),('我','在的')],'窗口 OCR')
        other=self.s.add('另一会话')
        mem.remember(self.s,other,'偏好','问候','另一会话的偏好')
        self.d.boards.token='fake'
        with patch('context_reply_ui.threading') as threads,patch('task_boards.deepseek') as cloud:
            threads.Thread.side_effect=lambda target,daemon:Mock(start=target)
            win=self.d.composer.handle()
            self.s.ingest(self.i,[('甲','项目开会吗 @小王 @小李')],'窗口 OCR')
            next(t for t in win.findChildren(QTimer) if t.interval()==1500).timeout.emit()
            self.assertEqual(win.findChild(Table).topLevelItemCount(),3)
            cloud.return_value.side_effect=[
                '{"回答":"消息末尾提到两个人。","微信草稿":"","习惯建议":""}',
                '{"回答":"你刚才说的是讨论分工。","微信草稿":"","习惯建议":""}']
            send('先讨论分工')
            popup=next(p for p in win.findChildren(QDialog) if p.isVisibleTo(win))
            click('确认发给 DeepSeek')
            next(t for t in win.findChildren(QTimer) if t.interval()==100 and t.isActive()).timeout.emit()
            self.assertIn('小李',cloud.return_value.call_args.args[0])
            self.assertNotIn('另一会话的偏好',cloud.return_value.call_args.args[0])
            with patch('context_reply_ui.QInputDialog.getMultiLineText',return_value=('遇到多人点名先确认分工',True)):
                click('记住习惯')
            self.assertEqual(len(mem.entries(self.s,self.i)),2)
            win.reject()
            win=self.d.composer.handle()
            click('清空勾选')
            send('我刚才说什么？')
            popup=next(p for p in win.findChildren(QDialog) if p.isVisibleTo(win))
            click('确认发给 DeepSeek')
            next(t for t in win.findChildren(QTimer) if t.interval()==100 and t.isActive()).timeout.emit()
            self.assertIn('先讨论分工',cloud.return_value.call_args.args[0])
            self.assertIn('遇到多人点名先确认分工',cloud.return_value.call_args.args[0])
            self.assertEqual(len(coach.thread(self.s,self.i)),2)
            self.assertFalse(coach.thread(self.s,other))
            self.assertFalse(self.d.composer.edit.text())
            with patch('context_reply_ui.confirm',return_value=True): click('清空对话')
            self.assertFalse(coach.thread(self.s,self.i))
            self.assertEqual(len(mem.entries(self.s,self.i)),2)
            win.reject()

    def test_assistant_dual_review_only_sends_edited_preview(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QDialog,QPlainTextEdit,QPushButton,QComboBox,QDialog,QLineEdit
        import reply_coach as coach
        self.s.ingest(self.i,[('甲','模拟原文要删除')],'窗口 OCR')
        def click(text):
            next(b for b in win.findChildren(QPushButton) if b.text()==text and b.isVisibleTo(win)).click()
        def finish():
            next(t for t in win.findChildren(QTimer) if t.interval()==100 and t.isActive()).timeout.emit()
        with patch('context_reply_ui.threading') as threads,patch('task_boards.deepseek') as cloud:
            threads.Thread.side_effect=lambda target,daemon:Mock(start=target)
            cloud.return_value.return_value='{"回答":"建议先确认","微信草稿":"确认下时间？","习惯建议":""}'
            self.d.boards.token='fake'
            win=self.d.composer.handle()
            click('分析消息')
            finish()
            cloud.assert_not_called()
            popup=win.findChild(QDialog)
            popup.reject()
            self.assertFalse(coach.thread(self.s,self.i))
            cloud.assert_not_called()
            next(e for e in win.findChildren(QPlainTextEdit) if not e.isReadOnly()).setPlainText('帮我看看')
            click('发送给助手')
            finish()
            popup=next(p for p in win.findChildren(QDialog) if p.isVisibleTo(win))
            preview=popup.findChild(QPlainTextEdit)
            preview.setPlainText('仅发送这一行')
            click('确认发给 DeepSeek')
            finish()
            prompt=cloud.return_value.call_args.args[0]
            self.assertIn('仅发送这一行',prompt)
            self.assertNotIn('模拟原文要删除',prompt)
            self.assertEqual(win.findChild(QLineEdit).text(),'确认下时间？（本条通过AI发送）')
            self.assertFalse(self.d.composer.edit.text())
            self.assertEqual(coach.thread(self.s,self.i)[0]['助手'],'DeepSeek')
            win.reject()

    def test_teach_image_checks_minimum_and_keeps_marker(self):
        import json
        import reply_lessons as lessons
        marker='[图片] 123456abcdef'
        rows=[dict(id=1,author='甲',marker=marker,body='[图片识别文字]\n内存：48GB')]
        turns=['内存需要达到 48G，满足就回复通过，然后加上（本条内容由AI回复）']
        answers=[dict(reason='检查内存',reply='通过'),dict(reason='内存达标',applies=True,reply='通过')]
        ask=Mock(side_effect=[json.dumps(a) for a in answers])
        rule=lessons.learn(rows,turns,llm=ask)
        self.assertEqual(rule['sample'],[['甲',marker]])
        self.assertEqual(rule['reply'],'通过（本条内容由AI回复）')
        for call in ask.call_args_list:
            self.assertIn('已达到教学最低要求48GB',call.args[0])
        self.assertEqual(lessons.checked_reply(dict(applies=True,reply=''),turns),'')

    def test_image_reply_rechecks_empty_legacy_example(self):
        import json
        import reply_lessons as lessons
        from chat_media import extract
        from sample_ui import media_sample
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QPlainTextEdit,QLineEdit
        clip=extract(media_sample())[0]
        self.s.store_capture(self.i,[('甲',clip.marker)],[clip])
        rows=task_boards.history(self.s,self.i,images=True)
        state=task_boards.settings(self.s,self.i)
        state['reply_examples']=[dict(ids=[rows[0]['id']],sample=lessons.sample(rows),
            turns=['内存需要达到 48G，不满足说明原因'],reason='旧图未识别',reply='')]
        task_boards.save(self.s,self.i,state)
        answers=[dict(example=1,reason='配置单',reply='核对内存'),
                 dict(applies=True,reason='未达到要求',reply='内存只有32GB')]
        self.d.boards.token='fake'
        with patch('context_reply_ui.threading') as threads,patch('vision.recognize',
                return_value=[('RAM: 32 GB',.99,[]),('错误',.3,[])]) as ocr,patch(
                'task_boards.deepseek') as cloud:
            ask=cloud.return_value
            ask.side_effect=[json.dumps(a) for a in answers]
            threads.Thread.side_effect=lambda target,daemon:Mock(start=target)
            win=self.d.composer.handle()
            timers=win.findChildren(QTimer)
            next(t for t in timers if t.isSingleShot()).timeout.emit()
            next(t for t in timers if not t.isSingleShot() and t.isActive()).timeout.emit()
            ocr.assert_called_once()
            self.assertEqual(win.findChild(QLineEdit).text(),'内存只有32GB（本条通过AI发送）')
            self.assertIn('RAM: 32 GB',next(e for e in win.findChildren(QPlainTextEdit) if e.isReadOnly()).toPlainText())
            for call in ask.call_args_list:
                self.assertIn('RAM: 32 GB',call.args[0])
                self.assertNotIn('错误',call.args[0])
            self.assertIn('未达到教学最低要求48GB',ask.call_args.args[0])
            win.reject()
        with self.assertRaisesRegex(ValueError,'采集大图'):
            lessons.read_pictures(rows,{})
        with patch('vision.recognize',return_value=[]),self.assertRaisesRegex(ValueError,'采集大图'):
            lessons.read_pictures(rows,task_boards.image_paths(self.s,self.i,rows))

    def test_reply_context_teach_and_reuse(self):
        import json
        from desktop import Table
        from PySide6.QtCore import Qt,QTimer
        from PySide6.QtWidgets import QPushButton,QPlainTextEdit,QLineEdit
        self.s.ingest(self.i,[('甲','你好'),('甲','文山配楼.docx10.8M微信电脑版'),('甲','@云天明')],'窗口 OCR')
        def click(text):
            next(b for b in win.findChildren(QPushButton) if b.text()==text).click()
        self.d.boards.token='fake'
        with patch('context_reply_ui.threading') as threads,patch('assistant_actions.deepseek') as cloud, \
                patch('task_boards.deepseek') as api:
            ask=api.return_value
            ask.side_effect=[json.dumps(r) for r in [
                    dict(reason='点名并发文件',reply='已收到文件文山配楼.docx，稍后会查看'),
                    dict(回复='已收到文件文山配楼.docx，稍后会查看'),
                    dict(reason='符合',example=1,reply=''),
                    dict(reason='找到新文件',applies=True,reply='已收到'),
                    dict(回复='已收到文件新版.pdf，稍后会查看')]]
            threads.Thread.side_effect=lambda target,daemon:Mock(start=target)
            win=self.d.composer.handle()
            table=win.findChild(Table)
            self.assertEqual(table.topLevelItemCount(),3)
            click('清空勾选')
            for n in (1,2): table.topLevelItem(n).setCheckState(0,Qt.Checked)
            edit=next(e for e in win.findChildren(QPlainTextEdit) if not e.isReadOnly())
            edit.setPlainText('这种@云天明就是找我，文件发给我的，可以回复 已收到文件xxx，稍后会查看')
            click('教助手并拟回复')
            win.findChild(QTimer).timeout.emit()
            self.assertNotIn('你好',ask.call_args.args[0])
            self.assertEqual(win.findChild(QLineEdit).text(),'已收到文件文山配楼.docx，稍后会查看（本条通过AI发送）')
            win.reject()
            self.s.ingest(self.i,[('乙','@云天明'),('乙','新版.pdf2.1MB微信电脑版')],'窗口 OCR')
            self.d.running=True
            self.d.composer.observe(self.i)
            self.assertIn(self.i,self.d.composer.suggestions)
            win=self.d.composer.handle()
            timers=win.findChildren(QTimer)
            next(t for t in timers if t.isSingleShot()).timeout.emit()
            next(t for t in timers if not t.isSingleShot() and t.isActive()).timeout.emit()
            click('放入回复框')
            self.assertEqual(self.d.composer.edit.text(),'已收到文件新版.pdf，稍后会查看（本条通过AI发送）')
            self.assertEqual(ask.call_count,5)
            self.assertIn('新版.pdf',ask.call_args.args[0])
            cloud.assert_not_called()

    def test_teaching_is_never_prefixed_to_quoted_reply(self):
        import reply_lessons as a
        import json
        intro='@云天明 就是找我 这个跟着发的文件明显是发给我的 这里就回复 '
        turns=[intro+'“收到文件xxxx，我稍后会查看文件并回复（本条消息来自AI）”']
        rows=[dict(id=n,author='筷子',body=b) for n,b in enumerate(['文山配楼.docx10.8M微信电脑版','@云天明'])]
        ask=Mock(return_value=json.dumps({'1':'文山配楼.docx'}))
        reply=a.draft(rows,turns,llm=ask)
        self.assertEqual(reply,'收到文件文山配楼.docx，我稍后会查看文件并回复（本条消息来自AI）')
        self.assertNotIn('就是找我',ask.call_args.args[0])
        self.assertEqual(a.clean_reply(intro+reply,turns),'')
        self.assertEqual(a.draft(rows,turns,llm=Mock(return_value=json.dumps({'1':'上次文件.docx'}))),'')
        self.assertEqual(a.draft(rows,['对方着急时就回「我确认后告诉你」'],llm=ask),'我确认后告诉你')
        self.assertEqual(a.quoted(['不要回复“可以”']),'')
        self.assertEqual(a.quoted(['不要回复“可以”，改成“我看看”']),'我看看')

    def test_semantic_reply_learning(self):
        import reply_lessons as lessons
        import json
        def rows(*messages):
            return [dict(id=n,author='对方',body=m) for n,m in enumerate(messages)]
        answers=[
            dict(reason='缺少细节',条件='评价含糊',策略='先追问',reply='哪里不合适？'),
            dict(回复='哪里不合适？'),
            dict(example=1,reason='缺少具体意见',reply=''),
            dict(applies=True,reason='对方没有明确问题',reply='是构图还是材质？'),
            dict(回复='是构图还是材质？'),
            dict(example=0,reason='问题已经明确',reply='不应显示'),
            dict(example=1,reason='可能相似',reply=''),
            dict(applies=False,reason='已经解决',reply='不应显示')]
        ask=Mock(side_effect=[json.dumps(r) for r in answers])
        rule=lessons.learn(rows('效果不太行'),['问哪里不好','只问构图还是材质'],llm=ask)
        current=rows('这个渲染有点怪','你能优化下吗')
        result=lessons.infer(current,[rule],public=True,llm=ask)
        self.assertEqual(result['reply'],'是构图还是材质？')
        self.assertIs(result['source'],rule)
        self.assertIn('只问构图还是材质',ask.call_args.args[0])
        self.assertFalse(lessons.infer(rows('构图太挤了'),[rule],llm=ask)['reply'])
        self.assertFalse(lessons.infer(rows('算了','改好了'),[rule],llm=ask)['reply'])
        silent=lessons.learn(rows('仅供参考'),['无需回复'],llm=Mock(return_value=json.dumps(dict(reason='只需要知道',reply=''))))
        self.assertEqual(silent['reply'],'')

    def test_portable_library(self):
        import reply_library as lib
        import reply_lessons as lessons
        import json
        from pathlib import Path
        root=Path(self.s.home)
        item=dict(context='下午方便开会吗',intent='安排讨论时间',strategy='先确认时间段',
                  avoid='已经安排好时',source='Daily',ref='10')
        example=dict(sample=[['甲','我的私有消息']],turns=['等通知'],reason='仅供参考',reply='',ids=[12])
        with patch('reply_library.folder',return_value=root/'a'):
            self.assertEqual(lib.merge_public([item]),1)
            self.assertEqual(lib.merge_public([item]),0)
            lib.export_file(root/'public.json')
            lib.export_file(root/'private.json',[example],'测试小组')
            self.assertNotIn('我的私有消息',(root/'public.json').read_text(encoding='utf8'))
            self.assertFalse(lib.eligible(dict(item,strategy='分享自己的个人经历')))
        with patch('reply_library.folder',return_value=root/'b'):
            lib.merge_public(lib.read_file(root/'public.json')['items'])
            saved=[]
            private=lib.read_file(root/'private.json')['items']
            self.assertEqual(lib.merge_personal(saved,private),1)
            self.assertEqual(lib.merge_personal(saved,private),0)
            self.assertEqual(saved[0]['ids'],[])
            self.assertEqual(saved[0]['turns'],example['turns'])
            ask=Mock(return_value=json.dumps(dict(example=1,reason='约时间',reply='下午几点？')))
            result=lessons.infer([dict(body='下午方便开会吗',author='甲')],[],public=True,llm=ask)
            self.assertEqual(result['public'],item)
            self.assertEqual(result['reply'],'下午几点？')
            from reply_library_ui import open_library
            from PySide6.QtWidgets import QComboBox,QLineEdit,QListWidget,QPlainTextEdit
            win=open_library(self.root,self.s,self.i,lambda:None)
            win.findChild(QComboBox).setCurrentIndex(1)
            self.assertIn('先确认时间段',win.findChild(QPlainTextEdit).toPlainText())
            win.findChild(QLineEdit).setText('不存在')
            self.assertEqual(win.findChild(QListWidget).count(),0)
            win.reject()
            (root/'bad.json').write_text('{"format":"invalid"}')
            with self.assertRaises(ValueError): lib.read_file(root/'bad.json')

    def test_conversational_document_lesson(self):
        import assistant_actions as a
        import json
        from PySide6.QtWidgets import QPushButton,QPlainTextEdit
        from PySide6.QtCore import QTimer
        self.s.ingest(self.i,[('甲','测试.docx10.8M微信电脑版'),('甲','@云天明')],'窗口 OCR')
        rows=task_boards.history(self.s,self.i,images=True)
        self.d.details()
        for item in self.d.entries.rows.values(): item.setSelected(True)
        self.d.details()
        self.assertEqual(len(self.d.entries.selectedItems()),2)
        answer=dict(tool=a.CLI,goal='判断用途',why='仅点名时收纳',collect=True,
                    addressed=True,aliases=['云天明'],detail='配楼建模照片')
        self.d.boards.token='test'
        with patch('action_ui.threading') as threads,patch('task_boards.deepseek',return_value=Mock(return_value=json.dumps(answer))):
            threads.Thread.side_effect=lambda target,daemon:Mock(start=target)
            win=action_ui.open_action(self.d)
            timer=win.findChild(QTimer)
            timer.timeout.emit()
            def click(name):
                next(b for b in win.findChildren(QPushButton) if b.text()==name).click()
            edit=win.findChildren(QPlainTextEdit)[1]
            for msg in ('@我就收纳，交给DeepSeek','欧阳老师也是我'):
                edit.setPlainText(msg)
                click('教助手 / 继续纠正')
                timer.timeout.emit()
            click('记住处理方式')
            file=self.s.home/'测试.docx'
            file.write_bytes(b'test')
            with patch('action_ui.QFileDialog.getOpenFileName',return_value=(str(file),'')), \
                    patch('assistant_actions.doc_text',return_value='无文字'), \
                    patch('assistant_actions.cli',return_value='dsh'),patch('assistant_actions.deepseek') as cloud:
                self.d.boards.token='test'
                click('执行任务')
                timer.timeout.emit()
                self.assertTrue(a.attachment(self.s,self.i,file.name).is_file())
                self.assertIn('配楼建模照片',win.findChild(QPlainTextEdit).toPlainText())
                cloud.assert_not_called()
            win.reject()
        rules=task_boards.settings(self.s,self.i)['routes']
        self.assertEqual(len(rules[0]['dialogue']),2)
        self.assertEqual(rules[0]['ids'],[r['id'] for r in rows])
        batch=[dict(id=901,author='乙',body='新.docx'),dict(id=902,author='乙',body='欧阳老师，请看')]
        self.assertEqual(a.bundle(batch,rules),batch)
        self.assertEqual(a.plan(batch,[],rules)['tool'],a.CLI)
        batch[1]['body']='@云天明明'
        self.assertEqual(a.plan(batch,[],rules)['tool'],a.API)
        batch[1].update(body='@云天明',author='丙')
        self.assertEqual(a.bundle(batch,rules),batch[-1:])
        batch[0].update(stamp='2026-01-01 10:00')
        batch[1].update(author='乙',stamp='2026-01-01 11:00')
        self.assertEqual(a.bundle(batch,rules),batch[-1:])

    def test_assistant_document_review(self):
        import assistant_actions as a
        from PySide6.QtWidgets import QPushButton,QPlainTextEdit
        from PySide6.QtCore import QTimer
        from zipfile import ZipFile
        file=self.s.home/'测试.docx'
        with ZipFile(file,'w') as z:
            z.writestr('word/document.xml','<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:t>改标题</w:t></w:p>')
        self.s.archive(self.i,file)
        self.s.ingest(self.i,[('甲','测试.docx10.8M微信电脑版')],'窗口 OCR')
        rows=task_boards.history(self.s,self.i,images=True)
        state={}
        a.teach(state,rows,a.CLI,'提取修改要求','读附件')
        task_boards.save(self.s,self.i,state)
        self.assertEqual(a.plan([dict(id=100,body='新.docx')],[],state['routes'])['tool'],a.CLI)
        self.d.boards.token='test'
        with patch('assistant_actions.cli',return_value='dsh'),patch('assistant_actions.deepseek') as run,patch('action_ui.confirm',return_value=False) as ask:
            with patch('action_ui.threading') as threads:
                threads.Thread.side_effect=lambda target,daemon:Mock(start=target)
                win=action_ui.open_action(self.d)
                timer=win.findChild(QTimer)
                timer.timeout.emit()
                btn=next(b for b in win.findChildren(QPushButton) if b.text()=='执行任务')
                btn.click()
                timer.timeout.emit()
            self.assertIn('改标题',win.findChild(QPlainTextEdit).toPlainText())
            ask.assert_not_called()
            btn.click()
            ask.assert_called_once()
            run.assert_not_called()
            win.reject()

    def test_assistant_boundaries(self):
        import assistant_actions as a
        job=dict(target='怎么改',memories=[],profile='',rows=[])
        ask=Mock(return_value='{"text":"标题改蓝色，对吗？"}')
        self.assertIn('蓝色',a.compose(job,'核对修改','','怎么改','改成蓝色',ask)['text'])
        self.assertIn('改成蓝色',ask.call_args.args[0])
        with self.assertRaises(ValueError):
            a.plan([dict(id=1,body='hello',author='甲')],[],[],Mock(return_value='{"tool":"shell","goal":"x","why":"y"}'))
        with patch('assistant_actions.cli',return_value='dsh'),patch('subprocess.run',return_value=Mock(returncode=0,stdout='ok')) as run:
            self.assertEqual(a.deepseek('private text','test'),'ok')
            self.assertEqual(run.call_args.kwargs['input'],'private text')
            self.assertNotIn('private text',run.call_args.args[0])
            self.assertIn('read-only',run.call_args.args[0])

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
            self.assertEqual(self.d.composer.edit.text(),'图发我瞅瞅（本条通过AI发送）')
            send.assert_not_called()
        self.d.current=self.s.add('同事','普通私聊')
        self.d.details()
        self.assertEqual(self.t.reply.text(),'')
        self.assertFalse(self.d.composer.edit.text())

    def test_disclosure_after_edit_and_chat_switch(self):
        composer=self.d.composer
        composer.put_ai_draft('好的')
        composer.edit.setText('我看看')
        composer.select(None)
        composer.select(self.s.chat(self.i))
        with patch.object(self.d,'running',True),patch.object(self.d,'lease',Mock()),patch(
                'reply_ui.QMessageBox') as box:
            composer.send()
            self.assertTrue(box.return_value.setText.call_args.args[0].endswith('我看看（本条通过AI发送）'))
            composer.edit.clear()
            composer.edit.setText('手写')
            composer.send()
            self.assertTrue(box.return_value.setText.call_args.args[0].endswith('手写（本条通过AI发送）'))

    def test_confirm_without_taking_over_wechat(self):
        d=self.d
        d.work=lambda run,finish:finish(run())
        with patch('reply_ui.QMessageBox') as box,patch('history_capture.Driver') as driver,patch(
                'reply.send_reply') as send,patch.object(d,'lease_factory') as lease:
            dialog=box.return_value
            for running in (False,True):
                d.running=running
                d.composer.put_ai_draft('确认')
                dialog.clickedButton.return_value=None
                d.composer.send()
                send.assert_not_called()
                dialog.clickedButton.return_value=dialog.addButton.return_value
                d.composer.send()
                send.assert_called_once_with(self.i,'确认（本条通过AI发送）',unittest.mock.ANY,driver.return_value)
                self.assertIsNone(driver.return_value.lease)
                self.assertFalse(d.composer.pending)
                send.reset_mock()
            lease.assert_not_called()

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
