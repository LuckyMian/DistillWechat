"""Desktop reply composer. Drafts live only for this process."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLineEdit, QMessageBox

from desktop import panel, button
import history_capture as history
import reply


class Composer:
    def __init__(self, desk):
        self.desk = desk
        self.drafts = {}
        self.current = None
        self.pending = False
        bar = panel(desk.entries.parentWidget().layout(),True)
        self.edit = QLineEdit()
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self.changed)
        bar.addWidget(self.edit,1)
        button(bar,'像我回复',lambda:desk.twin.generate(selected=True))
        self.submit = button(bar,'发送到微信',self.send,True)
        self.edit.returnPressed.connect(self.send)

    def changed(self, text):
        if self.current:
            self.drafts[self.current] = text
        self.submit.setEnabled(bool(text.strip()) and not self.pending)

    def select(self, chat):
        key = (chat['id'],chat['name']) if chat and chat['cat']!='不监控' else None
        if key != self.current:
            self.current = key
            self.edit.setText(self.drafts.get(key,''))
        self.edit.setEnabled(bool(key) and not self.pending)
        self.edit.setPlaceholderText(f'回复「{key[1]}」 · 回车确认发送' if key else '请选择允许监控的会话')
        self.submit.setEnabled(bool(key and self.edit.text().strip()) and not self.pending)

    def send(self):
        d = self.desk
        if self.pending or not self.current:
            return
        key, text = self.current, self.edit.text()
        if not d.running or not d.lease:
            d.status('请先开始监控或恢复接管，再发送微信回复')
            return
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
        dialog.setText(f'确认发送给「{key[1]}」？\n\n{text}')
        send = dialog.addButton('确认发送',QMessageBox.AcceptRole)
        cancel = dialog.addButton('取消',QMessageBox.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        if dialog.clickedButton()!=send:
            return
        self.pending = True
        self.edit.setEnabled(False)
        self.submit.setEnabled(False)
        d.status('正在等待微信窗口并核对收件人…')

        def valid():
            return d.running and d.generation==gen and self.current==key and d.lease is lease

        def run():
            try:
                driver = history.Driver(valid)
                driver.lease,driver.capture = lease,session
                reply.send_reply(key[0],text,chats,driver)
            except RuntimeError as exc:
                return str(exc)
            except Exception:
                return '微信操作中断，请核对输入框和发送记录'

        def finish(error):
            self.pending = False
            if not error:
                d.twin.sent(key[0],text)
                self.drafts.pop(key,None)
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
                d.work(run,finish)
                d.status('正在核对微信标题和输入内容…')
        start()
