"""Review a conversation in order and teach a local project-specific example."""
import queue
import threading
from PySide6.QtCore import QTimer,Qt,QSignalBlocker
from PySide6.QtWidgets import QComboBox,QLineEdit,QPlainTextEdit,QAbstractItemView

import cloud_key
from chat_media import marker_key
import context_knowledge as knowledge
from desktop import Table,button,combo,dialog,label,panel
import task_boards as boards
import revisions


def show_context(d,send):
    i=d.current
    chat=d.store.chat(i)
    key=(i,chat['name'])
    job=boards.plan(d.store,i,True)
    win,layout=dialog(d.root,'整理上下文 · 修改意见')
    win.resize(720,480)
    label(layout,key[1],'heading')
    output=QPlainTextEdit()
    output.setReadOnly(True)
    layout.addWidget(output,1)
    note=label(layout,'')
    note.setWordWrap(True)
    bar=panel(layout,True)
    bar.addStretch()
    reviewed=''
    def approve():
        nonlocal reviewed
        if not reviewed: return
        text,reviewed=reviewed,''
        win.accept()
        send(key,text)
    no=button(bar,'否',win.reject)
    yes=button(bar,'是',approve,True)
    yes.setAutoDefault(False)
    yes.setEnabled(False)
    no.setDefault(True)
    win.open()
    if not job:
        note.setText('没有可整理的正文或图片，请先补采历史。')
        return win
    rows=job['selected']
    note.setText(f'DeepSeek 正在整理最近 {len(rows)} 条正文和图片…')
    result=queue.Queue()
    def run():
        try:
            token=d.boards.token or cloud_key.load(d.store.home)
            if not token:
                raise RuntimeError('请先在「我的分身 → DeepSeek 设置」配置 DeepSeek API 密钥')
            ask=boards.deepseek(token)
            items=[]
            for n in range(0,len(rows),12):
                items=knowledge.analyze(items,rows[n:n+12],job,rows[max(0,n-3):n],ask=ask)
            result.put((revisions.render(items),None))
        except Exception as exc:
            result.put(('',str(exc)[:150]))
    timer=QTimer(win)
    def poll():
        nonlocal reviewed
        if result.empty(): return
        timer.stop()
        text,error=result.get_nowait()
        output.setPlainText(text)
        if error: note.setText('整理失败，未发送 · '+error)
        elif not text: note.setText('未识别到修改意见，没有发送。')
        elif len(text)>1800: note.setText('清单超过 1800 字，未发送。可复制后分段处理。')
        elif not d.running or not d.lease: note.setText('微信未接管，当前仅预览。恢复接管后可重新整理发送。')
        else:
            reviewed=text
            note.setText(f'是否将以上修改意见发送到「{key[1]}」？')
            yes.setEnabled(True)
    timer.timeout.connect(poll)
    timer.start(120)
    threading.Thread(target=run,daemon=True).start()
    return win


def open_lessons(board):
    from action_ui import open_action
    d=board.d
    store=d.store
    i=d.current
    chat=store.chat(i)
    if not chat or not d.twin.allowed(i):
        d.status('请选择允许监控的会话')
        return
    if chat['cat']!=boards.INTERNAL:
        return open_action(d)
    win,layout=dialog(d.root,'清单教学 · '+chat['name'])
    win.resize(940,650)
    title=panel(layout,True)
    label(title,'本群上下文知识库','heading',1)
    def handle():
        batch=[rows[rid] for rid in selection()]
        if batch: open_action(d,batch,win)
        else: note.setText('请先选择要处理的消息')
    button(title,'教处理方式 / 调用工具',handle,True)
    bar=panel(layout,True)
    label(bar,'勾选多条消息可合并为一条教学。未勾选时可用 Ctrl 或 Shift 多选。',stretch=1)
    rows={r['id']:r for r in boards.history(store,i,images=True)}
    table=Table(layout,[('时间',140),('发言人',110),('原消息',250),('已教类型',95),('清单内容',220)],2)
    table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    table.setColumnWidth(0,165)
    count=label(bar,'')
    def checked():
        return [rid for rid,item in table.rows.items() if item.checkState(0)==Qt.Checked]
    def selection():
        ids=checked()
        if ids: return ids
        selected={item.data(0,Qt.UserRole) for item in table.selectedItems()}
        return [rid for rid in rows if rid in selected]
    def mark_all(on):
        with QSignalBlocker(table):
            table.clearSelection()
            for item in table.rows.values():
                item.setCheckState(0,Qt.Checked if on else Qt.Unchecked)
        select()
    button(bar,'全选',lambda:mark_all(True))
    button(bar,'清空选择',lambda:mark_all(False))
    source=label(layout,'')
    source.setWordWrap(True)
    line=panel(layout,True)
    kind=combo(line,knowledge.KINDS,'需求')
    target=QComboBox()
    line.addWidget(target,1)
    answer=QLineEdit()
    answer.setPlaceholderText('要登记的具体要求，例如「今天下班前交付新版建筑模型」')
    answer.setMaxLength(60)
    line.addWidget(answer,1)
    reason=QLineEdit()
    reason.setMaxLength(300)
    reason.setPlaceholderText('教它判断依据，例如「问能否按时交付是提出需求，处理完了只回应前一项」')
    layout.addWidget(reason)
    note=label(layout,'')
    note.setWordWrap(True)
    actions=panel(layout,True)
    def fields():
        target.setVisible(kind.currentText()=='完成回复')
        answer.setVisible(kind.currentText() in ('需求','图片修改'))
    kind.currentTextChanged.connect(fields)
    last_selection=None
    def select(*_):
        nonlocal last_selection
        ids=selection()
        if ids==last_selection: return
        last_selection=ids
        count.setText(f'已选 {len(ids)} 条')
        if not ids:
            source.setText('请选择消息')
            return
        r=rows[ids[0]]
        lessons=boards.settings(store,i).get('lessons',{})
        owner=knowledge.source_index(lessons).get(str(ids[0]))
        saved=lessons.get(owner,{})
        summary='  /  '.join(f"{rows[k]['author']}：{rows[k]['body']}" for k in ids)
        source.setText('原消息  '+summary[:200]+('…' if len(summary)>200 else ''))
        target.clear()
        target.addItem('请选择这条回复完成了哪项需求',None)
        for rid,other in rows.items():
            if rid==r['id']: break
            l=lessons.get(str(rid))
            if l and l['kind'] in ('需求','图片修改'):
                target.addItem(other['stamp'][:16]+'  '+l['answer'],str(rid))
        target.setCurrentIndex(max(0,target.findData(saved.get('target',''))))
        kind.setCurrentText(saved.get('kind','图片修改' if all(marker_key(rows[k]['body']) for k in ids) else '需求'))
        answer.setText(saved.get('answer',''))
        reason.setText(saved.get('reason',''))
        fields()
    def reload(rid,ids=()):
        nonlocal last_selection
        last_selection=None
        lessons=boards.settings(store,i).get('lessons',{})
        owners=knowledge.source_index(lessons)
        with QSignalBlocker(table):
            table.clear()
            for key,r in rows.items():
                saved=lessons.get(owners.get(str(key)),{})
                title=saved.get('kind','')
                n=len(saved.get('sources',{}))
                if n>1: title+=f' ({n})'
                item=table.append((r['stamp'][:16],r['author'],r['body'],title,saved.get('answer','')),key)
                item.setCheckState(0,Qt.Checked if key in ids else Qt.Unchecked)
            if rows: table.reveal(rid if rid in rows else next(reversed(rows)))
        select()
        note.setText(f'已保存 {len(lessons)} 条教学。仅在本机、本群使用，保存时同步更新本地清单，不发送消息。')
    def save(remove=False):
        ids=selection()
        if not ids:
            note.setText('请先选择消息')
            return
        rid=ids[0]
        batch=[rows[k] for k in ids]
        state=boards.settings(store,i)
        before=[it.copy() for it in state.get('items',[])]
        try:
            if remove:
                if str(rid) not in state.get('lessons',{}):
                    note.setText('请选中该教学的全部原消息')
                    return
                knowledge.teach(state,rows[rid],'忽略',batch=batch)
                state['lessons'].pop(str(rid))
            else:
                knowledge.teach(state,rows[rid],kind.currentText(),answer.text(),reason.text(),target.currentData(),batch=batch)
        except ValueError as exc:
            note.setText(str(exc))
            return
        after=state['items']
        for n in range(max(len(before),len(after))):
            boards.record(state,n+1,before[n] if n<len(before) else None,
                          after[n] if n<len(after) else None,'上下文教学')
        board.epoch+=1
        board.outbox.pop(i,None)
        boards.save(store,i,state)
        board.refresh()
        reload(rid,ids if len(ids)>1 else ())
    def preview():
        current=table.currentItem()
        r=rows.get(current.data(0,Qt.UserRole)) if current else None
        media=store.linked_media(i,r['body']) if r else None
        if media: d.preview_image(media,win)
        else: note.setText('请选中已归档的图片消息')
    def try_read():
        ids=selection()
        if not ids: return
        explicit=bool(checked()) or len(ids)>1
        batch=[rows[k] for k in ids] if explicit else list(rows.values())[:list(rows).index(ids[0])+1][-12:]
        job=boards.plan(store,i,True)
        if not job: return
        if explicit:
            selected={str(k) for k in ids}
            job['lessons']={k:l for k,l in job['lessons'].items()
                            if set(l.get('sources',{k:l['text']}))<=selected}
        job['images']=boards.image_paths(store,i,batch)
        reply=queue.Queue()
        result,body=dialog(win,'DeepSeek · 上下文试读')
        result.resize(670,460)
        scope='仅试读已选' if explicit else '截至所选消息的最近'
        label(body,f'{scope} {len(batch)} 条消息 · 已教内容按你的标注处理，其他消息由 DeepSeek 判断。')
        output=QPlainTextEdit()
        output.setReadOnly(True)
        output.setPlainText('正在读取标注和上下文…')
        body.addWidget(output,1)
        label(body,'试读不修改清单，也不会发到群里。')
        def run():
            try:
                token=d.boards.token or cloud_key.load(store.home)
                if not token:
                    raise RuntimeError('请先在「我的分身 → DeepSeek 设置」配置 DeepSeek API 密钥')
                ask=boards.deepseek(token)
                items=[]
                for n in range(0,len(batch),12):
                    items=knowledge.analyze(items,batch[n:n+12],job,batch[max(0,n-3):n],ask=ask)
                reply.put(revisions.render(items) or '未识别出可登记的需求。')
            except Exception as exc:
                reply.put('试读失败 · '+str(exc)[:150])
        timer=QTimer(result)
        def poll():
            if not reply.empty():
                timer.stop()
                output.setPlainText(reply.get_nowait())
        timer.timeout.connect(poll)
        timer.start(150)
        result.open()
        threading.Thread(target=run,daemon=True).start()
    table.itemSelectionChanged.connect(select)
    table.itemChanged.connect(select)
    button(actions,'查看图片',preview)
    button(actions,'试读上下文',try_read)
    button(actions,'移除教学和对应登记',lambda:save(True))
    actions.addStretch()
    button(actions,'保存教学并更新清单',save,True)
    button(actions,'关闭',win.accept)
    selected=d.entries.selected_id()
    reload(int(selected) if selected else None)
    win.open()
    return win
