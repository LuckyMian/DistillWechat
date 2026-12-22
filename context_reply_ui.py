"""Select conversation context, teach by example and review the reply."""
import queue
import threading
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QLineEdit,QPlainTextEdit
from desktop import Table,button,confirm,dialog,label,panel
import reply_lessons as lessons
import reply_library
from reply_library_ui import open_library
import task_boards as boards


def open_reply(d):
    i=d.need()
    if not d.twin.allowed(i): return
    store=d.store
    name=store.chat(i)['name']
    history=boards.history(store,i,images=True)
    if not history:
        d.status('请先采集消息')
        return
    def rules():
        return boards.settings(store,i).get('reply_examples',[])
    has_public=bool(reply_library.public_records())
    keys={str(item.data(0,Qt.UserRole)) for item in d.entries.selectedItems()}
    pending=d.composer.suggestions.get(i)
    if pending and pending[2] is None:
        if pending[:2]==(history[-1]['id'],history[-1]['body']) and len(keys)<2: keys.clear()
        d.composer.suggestions.pop(i,None)
        d.composer.select(store.chat(i))
    chosen=lessons.initial(history,keys)
    ids={r['id'] for r in chosen}
    win,layout=dialog(d.root,'替我处理 · '+name)
    win.resize(880,min(740,win.screen().availableGeometry().height()-60))
    header=panel(layout,True)
    label(header,'勾选聊天上下文','heading')
    count=label(header,'',stretch=1)
    table=Table(layout,[('选择',64),('时间',160),('发言人',116),('消息',400)])
    for row in history:
        item=table.append(('',row['stamp'][:16],row['author'],row['body']),row['id'])
        item.setCheckState(0,Qt.Checked if row['id'] in ids else Qt.Unchecked)
    table.itemClicked.connect(lambda item,col: item.setCheckState(0,
        Qt.Unchecked if item.checkState(0)==Qt.Checked else Qt.Checked) if col else None)
    label(layout,'教千问 · 这种情况我会怎么回？','heading')
    conversation=QPlainTextEdit()
    conversation.setReadOnly(True)
    conversation.setMaximumHeight(105)
    layout.addWidget(conversation)
    line=panel(layout,True)
    edit=QPlainTextEdit()
    edit.setFixedHeight(76)
    edit.setPlaceholderText('告诉千问你是怎样判断的、希望怎么回，或者什么情况下不需要回复。可以继续纠正。')
    line.addWidget(edit,1)
    note=label(layout,'')
    note.setWordWrap(True)
    label(layout,'回复草稿 · 确认后再发送','heading')
    draft=QLineEdit()
    draft.setPlaceholderText('回复草稿 · 可以直接修改')
    layout.addWidget(draft)
    bar=panel(layout,True)
    results=queue.Queue()
    timer=QTimer(win)
    debounce=QTimer(win)
    debounce.setSingleShot(True)
    turns=[]
    revision=0
    referenced=None
    def current():
        return d.store is store and d.current==i and d.twin.allowed(i) and store.chat(i)['name']==name
    checked=set(ids)
    def selected():
        return [r for r in history if r['id'] in checked]
    def show(rule,ocr=()):
        nonlocal referenced
        referenced=rule.get('source')
        turns[:]=rule['turns']
        evidence=referenced['turns'] if referenced else turns
        if rule.get('public'):
            item=rule['public']
            evidence=[item['source']+' · '+item['intent']+' → '+item['strategy']]
        prefix='参考示范：' if referenced else '我：'
        if rule.get('public'): prefix='公开参考：'
        conversation.setPlainText('\n'.join([*ocr,*[prefix+t for t in evidence],'千问：'+rule['reason']]))
        forget.setEnabled(bool(referenced or turns))
        conversation.verticalScrollBar().setValue(conversation.verticalScrollBar().maximum())
        conversation.show()
        draft.setText(rule['reply'])
        draft.setCursorPosition(0)
    def refresh(item=None,*_):
        nonlocal revision,referenced
        revision+=1
        timer.stop()
        referenced=None
        debounce.stop()
        if item is not None:
            key=item.data(0,Qt.UserRole)
            if item.checkState(0)==Qt.Checked: checked.add(key)
            else: checked.discard(key)
        rows=selected()
        count.setText(f'已选 {len(rows)} 条 · 点击消息可切换')
        turns.clear()
        conversation.hide()
        draft.clear()
        examples=rules()
        rule=lessons.original(rows,examples) if rows else None
        forget.setEnabled(bool(rule))
        if rule and not any(map(lessons.is_picture,rows)) and 'receipt' not in rule and not lessons.quoted(rule['turns']) and lessons.clean_reply(rule['reply'],rule['turns'])==rule['reply']:
            show(rule)
            note.setText('已按本会话的示范拟好回复，请核对后放入回复框。')
        else:
            note.setText('勾选相关消息，告诉千问怎么回。只在本会话学习，不会自动发送。')
            if rows and (examples or has_public) and not edit.toPlainText().strip():
                debounce.start(500)
    def busy(on):
        for widget in (table,edit,line.container,bar.container,header.container,draft):
            widget.setEnabled(not on)
    def teach(reuse=False):
        nonlocal revision
        debounce.stop()
        rows=selected()
        if not rows or not current():
            note.setText('请勾选要一起理解的消息')
            return
        message=edit.toPlainText().strip()
        if reuse and message:
            note.setText('有未保存的教学内容，请点「教千问并拟回复」或先清空输入。')
            return
        if not reuse and not message:
            note.setText('请先告诉千问，遇到这些消息你会怎么回。')
            return
        examples=rules()
        if not message and not examples and not has_public:
            note.setText('还没有匹配的示范，请先告诉我你会怎么回复')
            return
        revision+=1
        version=revision
        prior=referenced['turns'] if referenced else turns
        request=prior+[message] if message else []
        pictures=[r for r in rows if lessons.is_picture(r)]
        paths=boards.image_paths(store,i,pictures) if pictures else {}
        def run():
            try:
                context=lessons.read_pictures(rows,paths) if pictures else rows
                if message:
                    result=lessons.learn(context,request)
                else:
                    result=lessons.infer(context,examples,public=has_public)
                ocr=[r['author']+'：'+r['body'] for r in context if 'marker' in r.keys()]
                results.put((version,result,ocr,None))
            except Exception as e: results.put((version,None,[],str(e)[:160]))
        if message: busy(True)
        note.setText('正在本机识别图片文字并交给千问判断…' if pictures else '千问正在本机阅读勾选的消息…')
        timer.start(100)
        threading.Thread(target=run,daemon=True).start()
    def finish():
        if results.empty(): return
        version,rule,ocr,error=results.get_nowait()
        if version!=revision: return
        timer.stop()
        busy(False)
        if not current():
            note.setText('会话已变化，请重新打开')
            return
        if error:
            note.setText('未保存 · '+error)
            return
        show(rule,ocr)
        edit.clear()
        if rule['turns']:
            state=boards.settings(store,i)
            saved=state.setdefault('reply_examples',[])
            saved[:]=[r for r in saved if r['ids']!=rule['ids']]
            saved.append(rule)
            boards.save(store,i,state)
            forget.setEnabled(True)
            note.setText('已保存到本会话。下次千问会对照新上下文判断是否适用，可继续纠正。')
        elif rule.get('public'): note.setText('来自公开对话参考，不代表你的个人习惯。请核对。')
        elif rule['reply']: note.setText('千问已参考上面的教学拟好草稿，请核对。')
        else: note.setText('千问没有建议回复。可以继续教它如何判断。')
    def remove():
        if not current(): return
        state=boards.settings(store,i)
        saved=state.get('reply_examples',[])
        rule=referenced or lessons.original(selected(),saved)
        if rule and rule in saved and confirm('忘记示范','移除本会话中的这条回复示范？'):
            saved.remove(rule)
            boards.save(store,i,state)
            refresh()
    def transfer():
        if not current() or d.composer.pending or not draft.text().strip(): return
        if edit.toPlainText().strip():
            note.setText('还有未处理的教学内容，请先教千问或清空输入。')
            return
        if d.composer.edit.text() and not confirm('已有草稿','替换回复框中的内容？'): return
        d.composer.edit.setText(draft.text().strip())
        win.accept()
    def latest():
        clear_selection()
        for r in lessons.initial(history,set()):
            table.rows[r['id']].setCheckState(0,Qt.Checked)
        table.scrollToBottom()
    def clear_selection():
        table.blockSignals(True)
        for item in table.rows.values():
            if item.checkState(0)==Qt.Checked: item.setCheckState(0,Qt.Unchecked)
        table.blockSignals(False)
        checked.clear()
        refresh()
    def advanced():
        from action_ui import open_action
        if selected() and current():
            child=open_action(d,selected(),win)
            if child: child.accepted.connect(win.accept)
        else: note.setText('请先勾选消息')
    def library_changed():
        nonlocal has_public
        has_public=bool(reply_library.public_records())
        refresh()
    button(header,'知识库',lambda:open_library(win,store,i,library_changed))
    button(header,'最新消息',latest)
    button(header,'清空勾选',clear_selection)
    button(line,'教千问并拟回复',teach,True)
    forget=button(bar,'忘记这条示范',remove)
    button(bar,'更多工具',advanced)
    bar.addStretch()
    button(bar,'参考示范拟回复',lambda:teach(True))
    use=button(bar,'放入回复框',transfer,True)
    use.setEnabled(False)
    draft.textChanged.connect(lambda s:use.setEnabled(bool(s.strip())))
    def typing():
        nonlocal revision
        if timer.isActive(): note.setText('已停止更新草稿，保留你的输入。')
        revision+=1
        debounce.stop()
        timer.stop()
    edit.textChanged.connect(typing)
    draft.textEdited.connect(typing)
    debounce.timeout.connect(lambda:teach(True))
    timer.timeout.connect(finish)
    table.itemChanged.connect(refresh)
    refresh()
    win.open()
    if chosen: table.scrollToItem(table.rows[chosen[-1]['id']],Table.ScrollHint.PositionAtCenter)
    else: table.scrollToBottom()
    return win
