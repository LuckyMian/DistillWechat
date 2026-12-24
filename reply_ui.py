"""Desktop reply composer. Drafts live only for this process."""
import queue
import threading
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLineEdit, QMessageBox

from desktop import panel, button
import history_capture as history
import reply


class Composer:
    def __init__(self, desk):
        self.desk = desk
        self.drafts = {}
        self.ai_drafts = set()
        self.current = None
        self.pending = False
        self.suggestions={}
        self.waiting={}
        self.results=queue.Queue()
        self.planning=False
        bar = panel(desk.entries.parentWidget().layout(),True)
        self.edit = QLineEdit()
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self.changed)
        bar.addWidget(self.edit,1)
        self.organize = button(bar,'整理上下文',self.show_revisions)
        self.organize.setToolTip('整理最近 60 条正文和图片，预览修改意见，确认后发送到本群')
        self.organize.hide()
        self.assist=button(bar,'替我处理',self.handle)
        button(bar,'像我回复',lambda:desk.twin.generate(selected=True))
        self.submit = button(bar,'发送到微信',self.send,True)
        self.edit.returnPressed.connect(self.send)

    def put_ai_draft(self, text):
        text = reply.ai_draft(text)
        if not self.current or not text:
            return False
        self.ai_drafts.add(self.current)
        self.edit.setText(text)
        return True

    def changed(self, text):
        if self.current:
            self.drafts[self.current] = text
            if not text.strip():
                self.ai_drafts.discard(self.current)
        self.submit.setEnabled(bool(text.strip()) and not self.pending)

    def select(self, chat):
        self.organize.setVisible(self.company_project(chat))
        self.assist.setEnabled(bool(chat and chat['cat']!='不监控') and not self.pending)
        suggestion=self.suggestions.get(chat['id']) if chat else None
        self.assist.setText('替我处理 · 1' if suggestion else '替我处理')
        self.assist.setToolTip('查看上下文并拟回复' if suggestion else
                               '与个人助手对话，结合微信消息和你的回复习惯拟稿')
        key = (chat['id'],chat['name']) if chat and chat['cat']!='不监控' else None
        if key != self.current:
            self.current = key
            self.edit.setText(self.drafts.get(key,''))
        self.edit.setEnabled(bool(key) and not self.pending)
        self.edit.setPlaceholderText(f'回复「{key[1]}」 · 回车确认发送' if key else '请选择允许监控的会话')
        self.submit.setEnabled(bool(key and self.edit.text().strip()) and not self.pending)

    def observe(self,i):
        import task_boards as boards
        d=self.desk
        if not d.running or not d.twin.allowed(i): return
        state=boards.settings(d.store,i)
        rules=state.get('routes',[])
        examples=state.get('reply_examples',[])
        if not rules and not examples: return
        rows=boards.history(d.store,i,images=True)
        self.suggestions.pop(i,None)
        self.waiting.pop(i,None)
        if not rows or rows[-1]['author']=='我': return
        if examples:
            self.suggestions[i]=(rows[-1]['id'],rows[-1]['body'],None)
            if d.current==i: self.select(d.store.chat(i))
            return
        if not rules: return
        self.waiting[i]=(d.generation,rows[-6:],rules)
        if not self.planning: self.plan_next()

    def plan_next(self):
        import assistant_actions as actions
        import task_boards as boards
        d=self.desk
        if self.planning:
            if self.results.empty():
                QTimer.singleShot(250,d.root,self.plan_next)
                return
            i,gen,row,rules,result=self.results.get_nowait()
            self.planning=False
            if (result and d.running and gen==d.generation and i not in self.waiting
                    and d.twin.allowed(i) and rules==boards.settings(d.store,i).get('routes',[])
                    and boards.history(d.store,i,images=True)[-1:]==[row]):
                self.suggestions[i]=(row['id'],row['body'],result)
                if d.current==i: self.select(d.store.chat(i))
        if not self.waiting: return
        i,(gen,rows,rules)=self.waiting.popitem()
        self.planning=True
        def run():
            try:
                import cloud_key
                token=d.boards.token or cloud_key.load(d.store.home)
                batch=actions.bundle(rows,rules)
                result=actions.plan(batch,rows[:-len(batch)],rules,boards.deepseek(token) if token else None)
            except Exception: result=None
            self.results.put((i,gen,rows[-1],rules,result))
        threading.Thread(target=run,daemon=True).start()
        QTimer.singleShot(250,d.root,self.plan_next)

    def handle(self):
        from context_reply_ui import open_reply
        if not self.pending: return open_reply(self.desk)

    @staticmethod
    def company_project(chat):
        return bool(chat and chat['cat']=='内部项目群' and chat['domain']=='公司')

    def show_revisions(self):
        from teaching_ui import show_context
        d=self.desk
        if not self.pending and self.company_project(d.store.chat(d.current)):
            return show_context(d,self.send_reviewed)

    def send_reviewed(self,key,text):
        d=self.desk
        if self.pending or not text: return
        gen,lease=d.generation,d.lease
        self.pending=True
        self.edit.setEnabled(False)
        self.submit.setEnabled(False)
        self.organize.setEnabled(False)
        def finish():
            self.pending=False
            self.organize.setEnabled(True)
            self.select(d.store.chat(d.current))
        def start():
            chat=d.store.chat(d.current)
            if (not d.running or not lease or d.lease is not lease or d.generation!=gen
                    or not self.company_project(chat) or (chat['id'],chat['name'])!=key):
                finish()
                d.status('未发送修改意见，请核对目标群及微信接管状态')
            elif d.busy:
                QTimer.singleShot(100,d.root,start)
            else:
                d.boards.dispatch(key[0],text,finish)
        d.status('正在等待微信空闲并核对目标群…')
        start()

    def send(self):
        d = self.desk
        if self.pending or not self.current:
            return
        key, text = self.current, self.edit.text()
        if text.strip():
            text = reply.ai_draft(text)
            if key in self.ai_drafts:
                self.edit.setText(text)
        chats = [tuple(r) for r in d.store.db.execute('SELECT id,name,cat FROM chats')]
        try:
            reply.validate(key[0],text,chats)
        except RuntimeError as exc:
            d.status(str(exc))
            return
        gen,lease,session = d.generation,d.lease,d.capture
        dialog = QMessageBox(d.root)
        dialog.setWindowTitle('发送到微信')
        dialog.setTextFormat(Qt.PlainText)
        hint='' if lease else '无需接管，可能切换微信会话。确认后请暂时不要操作鼠标和键盘。\n'
        dialog.setText(f'{hint}确认发送给「{key[1]}」？\n\n{text}')
        send = dialog.addButton('确认发送',QMessageBox.AcceptRole)
        cancel = dialog.addButton('取消',QMessageBox.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        if dialog.clickedButton()!=send:
            return
        self.pending = True
        if lease is None:
            d.link.reset()
        self.edit.setEnabled(False)
        self.submit.setEnabled(False)
        d.status('正在等待微信窗口并核对收件人…')

        def valid():
            return d.generation==gen and self.current==key and d.lease is lease and d.capture is session

        def run():
            try:
                driver = history.Driver(valid)
                driver.lease,driver.capture = lease,session
                driver.operation='回复'
                reply.send_reply(key[0],text,chats,driver)
            except RuntimeError as exc:
                return str(exc)
            except Exception:
                return '微信操作中断，请核对输入框和发送记录'

        def finish(error):
            self.pending = False
            if not error:
                d.twin.sent(key[0],text)
                if hasattr(d,'record_sent'): d.record_sent(key[0],text)
                self.drafts.pop(key,None)
                self.ai_drafts.discard(key)
                if self.current==key:
                    self.edit.clear()
                d.next = 0
            self.select(d.store.chat(d.current))
            d.status(error or '已点击发送，微信输入框已清空 · 未确认送达')
            if error:
                QMessageBox.warning(d.root,'微信回复',error)

        def start():
            nonlocal chats
            if not valid():
                finish('监控或会话已变化，已取消回复')
            elif d.busy:
                QTimer.singleShot(100,d.root,start)
            else:
                chats = [tuple(r) for r in d.store.db.execute('SELECT id,name,cat FROM chats')]
                if not any((i,name)==key for i,name,_ in chats):
                    finish('会话名称已变化，请重新确认收件人')
                    return
                d.work(run,finish)
                d.status('正在核对微信标题和输入内容…')
        start()
