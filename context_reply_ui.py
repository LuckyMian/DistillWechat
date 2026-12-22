"""Select conversation context, teach by example and review the reply."""
import queue
import threading
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QLineEdit,QPlainTextEdit
from desktop import Table,button,confirm,dialog,label,panel
import reply_lessons as lessons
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
    keys={str(item.data(0,Qt.UserRole)) for item in d.entries.selectedItems()}
    pending=d.composer.suggestions.get(i)
    if pending and pending[2] is None:
        if pending[:2]==(history[-1]['id'],history[-1]['body']) and len(keys)<2: keys.clear()
        d.composer.suggestions.pop(i,None)
        d.composer.select(store.chat(i))
    chosen=lessons.initial(history,keys,rules())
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
    edit.setPlaceholderText('例如：@云天明就是找我，旁边的文件是给我的。下次回复「已收到文件xxx，稍后会查看」。')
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
    turns=[]
    def current():
        return d.store is store and d.current==i and d.twin.allowed(i) and store.chat(i)['name']==name
    checked=set(ids)
    def selected():
        return [r for r in history if r['id'] in checked]
    def show(rule):
        turns[:]=rule['turns']
        conversation.setPlainText('\n'.join('我：'+t for t in turns)+'\n千问：'+rule['reason'])
        conversation.verticalScrollBar().setValue(conversation.verticalScrollBar().maximum())
        conversation.show()
        draft.setText(lessons.render(selected(),rule))
        draft.setCursorPosition(0)
    def refresh(item=None,*_):
        if item is not None:
            key=item.data(0,Qt.UserRole)
            if item.checkState(0)==Qt.Checked: checked.add(key)
            else: checked.discard(key)
        rows=selected()
        count.setText(f'已选 {len(rows)} 条 · 点击消息可切换')
        turns.clear()
        conversation.hide()
        draft.clear()
        rule=lessons.match(rows,rules()) if rows else None
        forget.setEnabled(bool(rule))
        if rule:
            show(rule)
            note.setText('已按本会话的示范拟好回复，请核对后放入回复框。')
        else:
            note.setText('勾选相关消息，告诉千问怎么回。只在本会话学习，不会自动发送。')
    def busy(on):
        for widget in (table,edit,line.container,bar.container,header.container,draft):
            widget.setEnabled(not on)
    def teach(reuse=False):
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
        examples=[r for r in rules() if not r['receipt']]
        if not message and not examples:
            note.setText('还没有匹配的示范，请先告诉我你会怎么回复')
            return
        request=turns+[message] if message else []
        def run():
            try: results.put((lessons.understand(rows,request,examples if not message else []),None))
            except Exception as e: results.put((None,str(e)[:160]))
        busy(True)
        note.setText('千问正在本机阅读勾选的消息…')
        timer.start(100)
        threading.Thread(target=run,daemon=True).start()
    def finish():
        if results.empty(): return
        timer.stop()
        busy(False)
        rule,error=results.get_nowait()
        if not current():
            note.setText('会话已变化，请重新打开')
            return
        if error:
            note.setText('未保存 · '+error)
            return
        show(rule)
        edit.clear()
        if not rule['reply']:
            note.setText('还没有拟出回复，请继续描述你的回复方式。')
            return
        if rule['turns']:
            state=boards.settings(store,i)
            saved=state.setdefault('reply_examples',[])
            saved[:]=[r for r in saved if r['ids']!=rule['ids']]
            saved.append(rule)
            boards.save(store,i,state)
            forget.setEnabled(True)
            scope='同一人点名 '+' / '.join(rule['names'])+' 并发文件时自动拟回复' if rule['receipt'] else '相似消息可参考这条示范'
            note.setText('已记住 · '+scope+'。可继续输入纠正。')
        else: note.setText('根据本会话示范拟稿，请核对。')
    def remove():
        if not current(): return
        state=boards.settings(store,i)
        saved=state.get('reply_examples',[])
        rule=lessons.match(selected(),saved)
        if rule and confirm('忘记示范','移除本会话中的这条回复示范？'):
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
        for r in lessons.initial(history,set(),rules()):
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
    timer.timeout.connect(finish)
    table.itemChanged.connect(refresh)
    refresh()
    win.open()
    if chosen: table.scrollToItem(table.rows[chosen[-1]['id']],Table.ScrollHint.PositionAtCenter)
    else: table.scrollToBottom()
    return win
