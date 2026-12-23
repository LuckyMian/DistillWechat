"""Local task boards and a single, debounced model queue per open profile."""
import os
import queue
import threading
import time

from PySide6.QtWidgets import QLineEdit, QInputDialog, QPlainTextEdit
import cloud_key
import wx_memory
from desktop import Table, panel, label, combo, check, button, confirm, dialog
import task_boards as boards
import history_capture
import reply
import revisions
import wx_access


class Boards:
    def __init__(self,d):
        self.d=d
        self.pending={}
        self.outbox={}
        self.seen=set()
        self.results=queue.Queue()
        self.active=None
        self.epoch=0
        self.cloud_enabled=False
        page=panel()
        d.tabs.addTab(page.container,'修改清单与个人任务')
        options=panel(page,True)
        self.auto=check(options,'监控时自动整理',d.store.pref('board_auto','1')=='1',self.configure)
        self.model=combo(options,['本机千问 8B','DeepSeek 云端'],'本机千问 8B',self.cloud)
        self.token=os.getenv('DEEPSEEK_API_KEY','')
        self.names=QLineEdit(d.store.pref('my_names'))
        self.names.setPlaceholderText('我的微信昵称、群名片（逗号分隔）')
        options.addWidget(self.names,1)
        button(options,'保存昵称',self.configure)
        actions=panel(page,True)
        label(actions,'当前内部项目群','heading')
        self.publish=check(actions,'清单变化时自动发回本群',False,self.authorize)
        actions.addStretch()
        button(actions,'登记记录',self.timeline)
        button(actions,'清单教学',self.teach)
        button(actions,'整理最近 60 条',self.manual,True)
        button(actions,'发送当前清单',self.send)
        self.group=Table(page,[('编号',62),('状态',75),('修改要求',240),('提出人',100),
                               ('完成人',100),('最近依据',180)],2)
        self.group.itemDoubleClicked.connect(self.correct)
        bar=panel(page,True)
        self.inbox_label=label(bar,'个人任务','heading')
        label(bar,'私聊直接交办和群里单独 @ 我 · 仅自己可见',stretch=1)
        button(bar,'完成 / 恢复',self.toggle)
        self.inbox=Table(page,[('状态',72),('会话',138),('发言人',105),('时间',150),('任务',220)])
        self.inbox.itemDoubleClicked.connect(self.toggle)
        self.note=label(page,'设置昵称后可识别群内 @。双击修改清单可更正状态。历史整理只更新本地。')
        self.note.setWordWrap(True)

    def configure(self):
        self.epoch+=1
        self.d.store.set('my_names',self.names.text().strip())
        self.d.store.set('board_auto','1' if self.auto.isChecked() else '0')
        self.outbox.clear()
        self.note.setText('设置已保存。已有记录可点「整理最近 60 条」重新识别。')

    def credentials(self):
        d=self.d
        home=d.store.home
        win,layout=dialog(d.root,'DeepSeek 官方接口')
        win.setMinimumWidth(520)
        label(layout,'只向 api.deepseek.com 检测可用模型，不发送对话。')
        field=QLineEdit()
        field.setEchoMode(QLineEdit.Password)
        field.setPlaceholderText('输入官方 API 密钥，留空可检测已存的密钥')
        layout.addWidget(field)
        note=label(layout,'保存后仅本机当前 Windows 用户可读取，随账号切换。')
        bar=panel(layout,True)
        def test():
            token=field.text().strip() or cloud_key.load(home) or self.token
            if not token:
                note.setText('请先输入密钥。')
                return
            if d.busy:
                note.setText('正在采集，请稍后再试。')
                return
            def run():
                try: return cloud_key.test(token)
                except RuntimeError as exc: return str(exc)
            def finish(msg):
                d.status(msg)
                from shiboken6 import isValid
                if isValid(note): note.setText(msg)
            d.work(run,finish)
            note.setText('正在检测…')
        def save():
            token=field.text().strip()
            cloud_key.save(home,token)
            self.token=token
            self.epoch+=1
            field.clear()
            note.setText('已加密保存。可在「修改清单与个人任务」选择 DeepSeek。')
        def clear():
            cloud_key.clear(home)
            self.epoch+=1
            self.token=''
            field.clear()
            self.cloud_enabled=False
            self.model.setCurrentIndex(0)
            note.setText('已清除本账号加密文件，已切回本地。环境变量未改动。')
        button(bar,'检测连接',test)
        button(bar,'加密保存',save,True)
        button(bar,'清除已存密钥',clear)
        win.open()

    def cloud(self,_):
        self.epoch+=1
        self.outbox.clear()
        self.cloud_enabled=False
        if not self.model.currentIndex(): return
        if not confirm('启用 DeepSeek','本次运行将向 DeepSeek 官方接口发送需分析的群消息、发言人、清单、私聊任务候选，以及拟稿使用的上下文、风格和相关记忆。确定可以外发并启用？'):
            self.model.setCurrentIndex(0)
            return
        self.token=cloud_key.load(self.d.store.home) or self.token
        if not self.token:
            key,ok=QInputDialog.getText(self.d.root,'DeepSeek','API 密钥（仅本次运行使用）',QLineEdit.Password)
            if not ok or not key.strip():
                self.model.setCurrentIndex(0)
                return
            self.token=key.strip()
        self.cloud_enabled=True
        self.epoch+=1

    def begin(self):
        self.pending.clear()
        self.seen.clear()
        self.outbox.clear()

    def recategorized(self,i):
        state=boards.settings(self.d.store,i)
        state.pop('publish',None)
        state.pop('cursor',None)
        boards.save(self.d.store,i,state)
        self.pending.pop(i,None)
        self.outbox.pop(i,None)
        self.epoch+=1
        if self.auto.isChecked() and self.d.running and self.d.store.chat(i)['cat']==boards.INTERNAL:
            self.pending[i]=(time.monotonic()+6,False)

    def observe(self,i,live,group=None,changed=True):
        if group is True:
            state=boards.settings(self.d.store,i)
            if not state.get('group'):
                state['group']=True
                boards.save(self.d.store,i,state)
        if not self.auto.isChecked() or not self.d.running: return
        if group is None and self.d.store.chat(i)['cat'] in boards.PRIVATE:
            return
        if not changed:
            self.seen.add(i)
            return
        # Initial snapshots and history scans are context, not broadcasts.
        now=time.monotonic()
        due,may_send=self.pending.get(i,(now+6,True))
        self.pending[i]=(due,may_send and live and i in self.seen)
        self.seen.add(i)
        if not live:
            self.outbox.pop(i,None)
            if self.active and self.active[0]['chat']==i:
                self.active=(*self.active[:3],False)

    def authorize(self):
        d=self.d
        c=d.store.chat(d.current)
        if not c or c['cat']!=boards.INTERNAL: return
        i=c['id']
        self.outbox.pop(i,None)
        self.epoch+=1
        enable=self.publish.isChecked() and confirm('自动回发',
            f"监控期间，将自动把更新后的完整修改清单发到「{c['name']}」。模型可能误判。确认开启？")
        state=boards.settings(d.store,i)
        state.pop('publish',None)
        if enable:
            state['publish']=c['name']
        boards.save(d.store,i,state)
        self.refresh()

    def refresh(self):
        d=self.d
        c=d.store.chat(d.current)
        group=bool(c and c['cat']==boards.INTERNAL)
        state=boards.settings(d.store,d.current) if group else {}
        self.publish.setEnabled(group and not c['name'].endswith(('…','..')))
        self.publish.setChecked(group and state.get('publish')==c['name'])
        self.group.clear()
        for k,(desc,status,creator,closer,body) in enumerate(state.get('items',[]),1):
            self.group.append((k,'✅ 完成' if status=='完成' else '❌ 待改',desc,creator,closer,body),k)
        selected=self.inbox.selected_id()
        self.inbox.clear()
        count=0
        for r in boards.personal_rows(d.store):
            if not r['done']: count+=1
            item=self.inbox.append(('完成' if r['done'] else '待办',r['name'],r['author'],
                                    r['stamp'][:16],r['description']),r['id'])
            item.setToolTip(4,r['body'])
        if selected in self.inbox.rows: self.inbox.reveal(selected)
        self.inbox_label.setText(f'个人任务 · {count} 件待办')
        d.tabs.setTabText(d.tabs.indexOf(self.group.parentWidget()),f'修改清单与个人任务 ({count})')

    def toggle(self,*_):
        rid=self.inbox.selected_id()
        if not rid: return
        with self.d.store.db:
            self.d.store.db.execute('UPDATE entries SET done=1-done WHERE id=?',(rid,))
        self.d.details()

    def timeline(self):
        i=self.d.need()
        if self.d.store.chat(i)['cat']!=boards.INTERNAL:
            self.note.setText('请选择内部项目群查看登记记录。')
            return
        win,layout=dialog(self.d.root,'修改登记记录 · 仅本地')
        win.resize(680,480)
        view=QPlainTextEdit()
        view.setReadOnly(True)
        entries=boards.settings(self.d.store,i).get('events',[])
        view.setPlainText('\n\n'.join(reversed(entries)) or '暂无修改记录')
        layout.addWidget(view)
        win.open()

    def correct(self,*_):
        k=self.group.selected_id()
        if not k: return
        d=self.d
        i=d.current
        state=boards.settings(d.store,i)
        original=state['items'][k-1].copy()
        row=state['items'][k-1]
        choice,ok=QInputDialog.getItem(d.root,'人工核对',row[0],['待改','完成','修改文字','移除误判'],0,False)
        if not ok: return
        if choice=='移除误判':
            state['items'].pop(k-1)
        elif choice=='修改文字':
            text,ok=QInputDialog.getText(d.root,'修改文字','修改要求',text=row[0])
            if not ok or not text.strip(): return
            row[0]=text.strip()
        else:
            row[1]=choice
            row[3]='人工核对' if choice=='完成' else ''
        self.outbox.pop(i,None)
        self.epoch+=1
        boards.record(state,k,original,None if choice=='移除误判' else row,'人工核对')
        boards.save(d.store,i,state)
        self.refresh()
        self.note.setText('已在本地更正。可点击「发送当前清单」同步到群。')
        if d.twin.learn.isChecked() and choice in ('修改文字','移除误判'):
            try:
                answer=row[0] if choice=='修改文字' else '忽略'
                wx_memory.remember(d.store,i,'清单纠正',original[4],answer)
            except ValueError:
                self.note.setText('清单已更正。本条未写入记忆，请检查是否含敏感内容。')

    def teach(self):
        from teaching_ui import open_lessons
        open_lessons(self)

    def manual(self):
        if self.active:
            self.note.setText('正在分析，请稍后再试')
            return
        i=self.d.need()
        state=boards.settings(self.d.store,i)
        if state.get('items') and not confirm('重新整理','将用最近 60 条正文重建本群清单，可能覆盖人工更正。继续？'): return
        self.pending.pop(i,None)
        self.outbox.pop(i,None)
        self.start(i,True,False)

    def start(self,i,manual,may_send):
        d=self.d
        job=boards.plan(d.store,i,manual)
        if not job:
            self.note.setText('没有可整理的正文。请核对会话分类、昵称或先补采历史。')
            return
        ask=boards.deepseek(self.token) if self.cloud_enabled else None
        self.active=(job,d.generation,self.epoch,may_send)
        self.note.setText('正在整理修改意见与个人任务…')
        def run():
            try:
                result=boards.run(job,ask)
                self.results.put((result,None))
            except Exception as exc:
                self.results.put((None,str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__))
        threading.Thread(target=run,daemon=True).start()

    def tick(self):
        d=self.d
        if self.active and not self.results.empty():
            job,gen,epoch,allowed=self.active
            self.active=None
            result,error=self.results.get()
            i=job['chat']
            if gen!=d.generation or epoch!=self.epoch:
                self.note.setText('监控或配置已变化，本轮未保存')
            elif error:
                self.note.setText('整理失败，已保留原清单 · '+error[:90])
                if not job['manual']: self.pending[i]=(time.monotonic()+90,False)
            else:
                publish=boards.commit(d.store,job,result)
                if not job['manual'] and allowed and d.running and result[1]:
                    d.twin.queue_task(i,result[1][-1][0])
                if publish and allowed:
                    self.outbox[i]=time.monotonic()+3
                self.refresh()
                if job['older'] and job['project']:
                    self.note.setText('发现前序历史消息，未用于改变当前清单。可点「整理最近 60 条」按时间重建。')
                else:
                    self.note.setText(f'本轮整理完成 · 修改清单 {len(result[0])} 项，识别个人任务 {len(result[1])} 项')
        if not d.running or not self.auto.isChecked(): return False
        now=time.monotonic()
        if not self.active:
            for i,(due,allowed) in list(self.pending.items()):
                if due<=now:
                    del self.pending[i]
                    self.start(i,False,allowed)
                    break
        if not d.busy and d.lease and not d.requested:
            for i,due in list(self.outbox.items()):
                if due<=now and i not in self.pending and not (self.active and self.active[0]['chat']==i):
                    del self.outbox[i]
                    return self.send(i)
        return False

    def send(self,i=None):
        d=self.d
        manual=i is None
        if manual: i=d.current
        c=d.store.chat(i)
        if not c or c['cat']!=boards.INTERNAL or not d.running or not d.lease or d.busy:
            self.note.setText('请选择内部项目群，开启监控并等待微信空闲。')
            return False
        state=boards.settings(d.store,i)
        text=revisions.render(state.get('items',[]))
        if not text: return False
        if manual:
            if not confirm('发送修改清单',f"发送到「{c['name']}」？\n\n{text}"): return False
        elif state.get('publish')!=c['name'] or state.get('attempt')==boards.signature(text):
            return False
        if d.busy or not d.lease or d.composer.pending: return False
        return self.dispatch(i,text)

    def dispatch(self,i,text,finished=None):
        """Send exactly the reviewed text, independent of later board edits."""
        d=self.d
        if text.strip() and not text.rstrip().endswith(reply.AI_SUFFIX):
            text=(text.rstrip()+'\n'+reply.AI_SUFFIX) if '\n' in text else reply.ai_draft(text)
        self.outbox.pop(i,None)
        state=boards.settings(d.store,i)
        state['attempt']=boards.signature(text)
        boards.save(d.store,i,state)
        gen,epoch,lease,session=d.generation,self.epoch,d.lease,d.capture
        chats=[tuple(r) for r in d.store.db.execute('SELECT id,name,cat FROM chats')]
        def run():
            try:
                driver=history_capture.Driver(lambda:d.generation==gen and self.epoch==epoch and d.lease is lease)
                driver.lease,driver.capture=lease,session
                wx_access.publish(driver,i,chats,text)
                return None,'已点击发送并核对输入框，未确认对方收到'
            except RuntimeError as exc: return str(exc),str(exc)
            except Exception: return '微信操作中断','微信操作中断，请检查草稿和发送记录'
        def finish(result):
            error,msg=result
            if not error and hasattr(d,'record_sent'): d.record_sent(i,text)
            if finished: finished()
            self.note.setText(msg)
            d.status(msg)
        d.work(run,finish)
        return True
