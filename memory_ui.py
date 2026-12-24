"""Personal drafting and feedback. This module never sends WeChat messages."""
import queue
import threading
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog,QLineEdit
from desktop import Table,button,check,confirm,label,panel
import task_boards as boards
import wx_memory as memory
import shadow_reply
import habits
from reply import ai_body,ai_draft


def lesson(store,i,rid=None):
    rows=boards.history(store,i)
    if rid is None:
        focus=next((k for k in reversed(range(len(rows))) if rows[k]['author']!='我'),None)
    else:
        focus=next((k for k,r in enumerate(rows) if r['id']==rid),None)
    if focus is None or rows[focus]['author']=='我':
        raise ValueError('请选中对方发来的文字消息')
    target=rows[focus]
    context=rows[max(0,focus-5):focus+1]
    # Withhold the real reply and later examples during a historical replay.
    later={r['id'] for r in rows[focus+1:]}
    records=[m for m in memory.entries(store,i) if m['source_id'] not in later]
    habit,examples=habits.preference(records,target['body'])
    refs=[dict(m) for m in memory.recall(store,i,target['body'],limit=60)
          if m['kind']!='清单纠正' and m['source_id'] not in later][:10]
    actual=rows[focus+1]['body'] if focus+1<len(rows) and rows[focus+1]['author']=='我' else ''
    return dict(chat=i,rid=target['id'],target=target['body'],actual=actual,
                rows=[(r['author'],r['body']) for r in context],memories=refs,
                profile=memory.profile(store)+habit,habit=habit,examples=examples)


class Twin:
    def __init__(self,d):
        self.d=d
        memory.ensure(d.store)
        self.results=queue.Queue()
        self.running=False
        self.version=0
        self.previews={}
        self.waiting={}
        self.transferred={}
        self.current=None
        self.candidate=None
        self.records={}
        page=panel()
        self.tab=d.tabs.addTab(page.container,'我的分身')
        top=panel(page,True)
        self.learn=check(top,'从我的回复学习',d.store.pref('twin_learn','1')=='1',self.options)
        self.auto=check(top,'新个人任务自动拟稿',d.store.pref('twin_auto')=='1',self.options)
        top.addStretch()
        button(top,'习惯分析',self.patterns)
        button(top,'学习历史',self.history)
        button(top,'DeepSeek 设置',d.boards.credentials)
        self.stats=label(page,'')
        self.stats.setWordWrap(True)
        card=panel(page,margin=10,card=True)
        self.target=label(card,'','heading')
        self.target.setTextFormat(Qt.PlainText)
        self.target.setWordWrap(True)
        self.reply=QLineEdit()
        self.reply.setPlaceholderText('生成草稿后可直接修改，点「记住这版」保存你的选择')
        card.addWidget(self.reply)
        actions=panel(card,True)
        button(actions,'按我的习惯拟稿',self.generate,True)
        button(actions,'记住这版',self.teach)
        button(actions,'放入回复框',self.use)
        self.compare=button(actions,'对照实际回复',self.reveal)
        self.note=label(card,'草稿只在本地显示，放入回复框后仍需确认发送。')
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.PlainText)
        bar=panel(page,True)
        self.count=label(bar,'本会话记忆','heading',1)
        button(bar,'添加偏好',self.add)
        button(bar,'修改',self.edit)
        button(bar,'忘记',self.remove)
        button(bar,'清空本会话',self.clear)
        self.table=Table(page,[('编号',62),('类型',92),('情境',180),('我的表达或判断',220),('登记时间',136)],3)
        self.table.itemDoubleClicked.connect(self.edit)
        self.table.itemSelectionChanged.connect(self.source)
        self.origin=label(page,'只学习标为「我」的回复，其他人发言只作上下文。')
        self.origin.setTextFormat(Qt.PlainText)
        self.origin.setWordWrap(True)
        d.tabs.currentChanged.connect(self.on_tab)

    def options(self):
        self.version+=1
        self.waiting.clear()
        for key,opt in [('twin_learn',self.learn),('twin_auto',self.auto)]:
            self.d.store.set(key,'1' if opt.isChecked() else '0')

    def allowed(self,i):
        c=self.d.store.chat(i)
        return bool(c and c['cat']!='不监控' and c['name'] not in boards.EXCLUDED)

    def observe(self,i):
        if self.learn.isChecked() and self.allowed(i):
            memory.learn(self.d.store,i)
        self.d.composer.observe(i)

    def history(self):
        d=self.d
        scope,ok=QInputDialog.getItem(d.root,'学习历史','只在本机学习，不向模型或微信发送数据。',
                                     ['当前会话','本账号全部允许监控的会话'],0,False)
        if not ok: return
        ids=([d.need()] if scope=='当前会话' else
             [r[0] for r in d.store.db.execute("SELECT id FROM chats WHERE cat!='不监控'")])
        n=sum(memory.learn(d.store,i) for i in ids if self.allowed(i))
        self.refresh()
        self.note.setText(f'已学习 {n} 组新对话，重复、敏感和无法确认的示范已跳过。')

    def on_tab(self,n):
        if n==self.tab: self.refresh()

    def refresh(self):
        d=self.d
        i=d.current
        if self.current!=i or not self.allowed(i):
            self.current=i
            self.candidate=None
            self.reply.clear()
            self.target.setText('在会话记录里选中消息点「像我回复」，或为最近一条来信拟稿')
            self.note.setText('仅生成草稿，发送需要本人确认。')
            self.compare.setEnabled(False)
            if self.allowed(i) and i in self.previews:
                self.show(*self.previews[i])
        if d.tabs.currentIndex()!=self.tab: return
        self.table.clear()
        self.records={}
        if self.allowed(i):
            for row in memory.entries(d.store,i):
                self.records[row['id']]=row
                self.table.append((row['id'],row['kind'],row['context'],row['answer'],
                                   row['created'][:16]),row['id'])
        self.count.setText(f'本会话记忆 · {len(self.records)}')
        self.stats.setText(d.boards.model.currentText()+'  ·  '+(memory.profile(d.store) or
                          '尚无回复示范。学习历史或手动添加偏好后可用于拟稿。'))

    def source(self):
        row=self.records.get(self.table.selected_id())
        self.origin.setText(('来源消息 #'+str(row['source_id']) if row['source_id'] else '人工记忆')
                            if row else '当前会话只引用本会话记忆，跨会话仅共享写作风格统计。')

    def patterns(self):
        from desktop import dialog
        from PySide6.QtWidgets import QPlainTextEdit
        d=self.d
        i=d.need()
        if not self.allowed(i): return
        win,layout=dialog(d.root,'我的处理习惯 · 当前会话')
        win.resize(600,410)
        label(layout,'只统计至少两种不同问法、且做法占多数的场景。历史进度不会当成当前事实。').setWordWrap(True)
        box=QPlainTextEdit()
        box.setReadOnly(True)
        lines=[]
        for when,what,n,total,refs in habits.habits(memory.entries(d.store,i)):
            source='、'.join('#'+str(k) for k in refs[:6])
            lines.append(f'{when}时，{total} 次里有 {n} 次{what}。\n参考记忆 {source}')
        box.setPlainText('\n\n'.join(lines) or '还没看到重复的做法。可以先学习本会话历史。')
        layout.addWidget(box)
        win.open()

    def invalidate(self,i):
        self.version+=1
        self.previews.pop(i,None)
        self.waiting.pop(i,None)
        self.transferred.pop(i,None)
        if i==self.current: self.current=None
        self.refresh()

    def add(self):
        i=self.d.need()
        if not self.allowed(i): return
        text,ok=QInputDialog.getText(self.d.root,'本会话偏好','这里通常怎么回复？例如「简短，口语，不用句号」')
        if ok and text.strip():
            memory.remember(self.d.store,i,'偏好','回复习惯',text)
            self.invalidate(i)

    def edit(self,*_):
        row=self.records.get(self.table.selected_id())
        if not row: return
        text,ok=QInputDialog.getText(self.d.root,'修改记忆','保留修正后的内容',text=row['answer'])
        if not ok or not text.strip() or text.strip()==row['answer']: return
        i=row['chat']
        kind='回复纠正' if row['kind']=='回复示范' else row['kind']
        memory.remember(self.d.store,i,kind,row['context'],text,row['source_id'])
        memory.forget(self.d.store,row['id'])
        self.invalidate(i)

    def remove(self):
        row=self.records.get(self.table.selected_id())
        if row and confirm('忘记这条记忆','保留原始聊天，不再从该示范自动学习。继续？'):
            memory.forget(self.d.store,row['id'])
            self.invalidate(row['chat'])

    def clear(self):
        i=self.d.need()
        if confirm('清空本会话记忆','保留原始聊天和项目清单。清空记忆后，已有示范不会自动重新学习。继续？'):
            memory.forget_chat(self.d.store,i)
            self.invalidate(i)

    def queue_task(self,i,rid):
        if self.auto.isChecked() and self.allowed(i):
            self.waiting[i]=rid

    def generate(self,selected=False):
        i=self.d.need()
        if not self.allowed(i): return
        rid=self.d.entries.selected_id() if selected else None
        self.d.tabs.setCurrentIndex(self.tab)
        if self.running:
            self.note.setText('正在拟稿，请稍候')
            return
        self.start(i,int(rid) if rid else None,False)

    def start(self,i,rid,auto):
        d=self.d
        job=lesson(d.store,i,rid)
        if auto and job['actual']: return
        token=d.boards.token or cloud_key.load(d.store.home)
        ask=boards.deepseek(token) if token else None
        stamp=(self.version,d.generation,d.boards.epoch)
        self.running=True
        if not auto:
            self.candidate=None
            self.reply.clear()
            self.target.setText(job['target'][:90])
            self.note.setText('正在参考本会话的记忆…')
        def work():
            try:
                result=shadow_reply.draft(job['rows'],job['memories'],ask=ask,profile=job['profile'])
            except Exception as e:
                result={'text':'','reason':str(e) if isinstance(e,RuntimeError) else '拟稿失败，请检查模型连接','refs':[]}
            self.results.put((stamp,job,result,auto))
        threading.Thread(target=work,daemon=True).start()

    def tick(self):
        d=self.d
        if self.running and not self.results.empty():
            self.running=False
            stamp,job,result,auto=self.results.get()
            i=job['chat']
            if stamp==(self.version,d.generation,d.boards.epoch) and self.allowed(i):
                self.previews[i]=(job,result)
                if d.current==i and (not auto or not self.reply.isModified()):
                    self.show(job,result)
        if d.running and not self.running and self.waiting and not d.boards.active:
            i=next(iter(self.waiting))
            rid=self.waiting.pop(i)
            if self.allowed(i):
                try: self.start(i,rid,True)
                except ValueError: pass

    def show(self,job,result):
        self.candidate=job
        self.target.setText(job['target'][:90])
        self.reply.setText(ai_draft(result['text']))
        self.compare.setEnabled(bool(job['actual']))
        self.note.setText(result['reason']+(' · 参考记忆 '+', '.join('#'+str(x) for x in result['refs']) if result['refs'] else '')+
                          (' · '+job['habit'] if job['habit'] else ''))

    def reveal(self):
        if self.candidate:
            self.note.setText('当时的真实回复 · '+self.candidate['actual'][:180])

    def teach(self):
        job=self.candidate
        body=ai_body(self.reply.text())
        if not job or job['chat']!=self.d.current or not body: return
        memory.remember(self.d.store,job['chat'],'回复纠正',job['target'],body,job['rid'])
        self.refresh()
        self.note.setText('已记住你确认的版本，后续相似消息会优先参考。')

    def sent(self,i,text):
        source=self.transferred.pop(i,None)
        if not source or not self.allowed(i) or not self.learn.isChecked(): return
        rid,question,draft=source
        text=ai_body(text)
        if ai_body(draft)==text: return
        try:
            memory.remember(self.d.store,i,'回复纠正',question,text,rid)
        except ValueError:
            self.note.setText('此条回复可能含敏感内容或来源已变化，未写入记忆。')

    def use(self):
        job=self.candidate
        d=self.d
        text=self.reply.text().strip()
        if not job or job['chat']!=d.current or not text: return
        if d.composer.edit.text() and not confirm('已有草稿','替换当前会话的回复草稿？'): return
        if not d.composer.current or d.composer.current[0]!=job['chat']: return
        if not d.composer.put_ai_draft(text): return
        self.transferred[job['chat']]=(job['rid'],job['target'],text)
        d.tabs.setCurrentIndex(0)
        d.composer.edit.setFocus()
