"""Chat with an assistant alongside a live, independently selectable WeChat timeline."""
import json
import re
import queue
import threading
from html import escape

from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QKeySequence,QShortcut
from PySide6.QtWidgets import QInputDialog,QLineEdit,QPlainTextEdit,QSplitter
from desktop import Table,button,check,combo,confirm,dialog,label,panel
import cloud_key
from reply import ai_draft
import reply_lessons as lessons
import reply_library
import reply_coach as coach
from reply_library_ui import open_library
import task_boards as boards
import wx_memory as memory


def open_reply(d):
    i=d.need()
    if not d.twin.allowed(i): return
    store=d.store
    name=store.chat(i)['name']
    def current():
        return d.store is store and d.current==i and d.twin.allowed(i) and store.chat(i)['name']==name
    def rules():
        return boards.settings(store,i).get('reply_examples',[])
    history=boards.history(store,i,images=True)
    keys={str(item.data(0,Qt.UserRole)) for item in d.entries.selectedItems()}
    pending=d.composer.suggestions.get(i)
    if pending and pending[2] is None:
        if history and pending[:2]==(history[-1]['id'],history[-1]['body']) and len(keys)<2: keys.clear()
        d.composer.suggestions.pop(i,None)
        d.composer.select(store.chat(i))
    checked={r['id'] for r in lessons.initial(history,keys)}
    win,layout=dialog(d.root,'个人助手 · '+name)
    screen=win.screen().availableGeometry()
    win.resize(min(1160,screen.width()-48),min(780,screen.height()-64))
    header=panel(layout,True)
    label(header,'个人助手','heading')
    stats=label(header,'',stretch=1)
    modes=['千问 · 本机','千问 + DeepSeek 复核','DeepSeek · 云端']
    try: configured=bool(d.boards.token or cloud_key.load(store.home))
    except RuntimeError: configured=False
    model=combo(header,modes,store.pref('assistant_model',modes[1] if configured else modes[0]))
    model.activated.connect(lambda _:store.set('assistant_model',model.currentText()))
    split=QSplitter()
    split.setChildrenCollapsible(False)
    layout.addWidget(split,1)
    left=panel(margin=10,card=True)
    right=panel(margin=10,card=True)
    for pane in (left,right): split.addWidget(pane.container)
    split.setSizes([405,690])
    top=panel(left,True)
    label(top,'微信上下文','heading',1)
    follow=check(top,'跟随最新',not keys or bool(history and str(history[-1]['id']) in keys and len(keys)==1))
    count=label(left,'')
    table=Table(left,[('勾选',62),('时间',68),('发言人',86),('消息',220)])
    tools=panel(left,True)
    learning=check(tools,'从我的回复学习',d.twin.learn.isChecked())
    tools.addStretch()
    title=panel(right,True)
    label(title,'和助手对话','heading',1)
    conversation=QPlainTextEdit()
    conversation.setReadOnly(True)
    conversation.setStyleSheet('QPlainTextEdit {padding:10px; font-size:15px;}')
    right.addWidget(conversation,1)
    shortcuts=panel(right,True)
    line=panel(right,True)
    edit=QPlainTextEdit()
    edit.setFixedHeight(80)
    edit.setPlaceholderText('跟我聊，或告诉我哪里理解错了…\nCtrl + Enter 发送给助手，不会发到微信')
    line.addWidget(edit,1)
    note=label(right,'')
    note.setWordWrap(True)
    lower=panel(right,True)
    label(lower,'微信草稿','heading',1)
    draft=QLineEdit()
    def show_draft(text):
        draft.setText(ai_draft(text))
        draft.setProperty('generated',bool(draft.text()))

    def draft_changed(text):
        if not text.strip(): draft.setProperty('generated',False)
        use.setEnabled(bool(text.strip()))
    draft.setPlaceholderText('仅供核对，可编辑。放入回复框后仍需确认发送')
    right.addWidget(draft)
    bar=panel(right,True)
    results=queue.Queue()
    timer=QTimer(win)
    debounce=QTimer(win)
    debounce.setSingleShot(True)
    live=QTimer(win)
    version=0
    referenced=None
    idea=''
    turns=[]
    dialogue=coach.thread(store,i)
    has_public=bool(reply_library.public_records())

    def selected():
        return [r for r in history if r['id'] in checked]

    def add_line(who,text):
        if not text: return
        color='#44d4b5' if who=='我' else '#84bcff'
        conversation.appendHtml(f'<p><b style="color:{color}">{escape(who)}</b><br>'+
                                escape(text).replace('\n','<br>')+'</p>')
        conversation.appendPlainText('')
        conversation.verticalScrollBar().setValue(conversation.verticalScrollBar().maximum())

    def render():
        conversation.clear()
        if not dialogue:
            add_line('助手','你可以直接跟我聊，也可以让我读左边勾选的微信消息。\n试试问“这件事我需要跟进什么？”或“按我平时的口吻怎么回？”')
        for turn in dialogue:
            add_line('我',turn['我'])
            add_line(turn['助手'],turn['回答'])
            if turn.get('草稿'): add_line('当时的建议草稿',ai_draft(turn['草稿']))

    def update_stats():
        n=store.db.execute("SELECT count(*) FROM wx_memory WHERE chat=? AND kind='回复示范'",(i,)).fetchone()[0]
        prefs=store.db.execute("SELECT count(*) FROM wx_memory WHERE chat=? AND kind='偏好'",(i,)).fetchone()[0]
        stats.setText(f'本会话 · {n} 条示范 · {prefs} 条偏好 · {len(rules())} 条教学')
        count.setText(f'已选 {len(checked)} / {len(history)} 条 · '+('监控中' if d.running else '已暂停监控'))

    def populate():
        table.blockSignals(True)
        table.clear()
        for r in history:
            item=table.append(('',r['stamp'][11:16],r['author'],r['body']),r['id'])
            item.setToolTip(1,r['stamp'])
            item.setCheckState(0,Qt.Checked if r['id'] in checked else Qt.Unchecked)
        table.blockSignals(False)
        if selected(): table.scrollToItem(table.rows[selected()[-1]['id']])
        else: table.scrollToBottom()
        update_stats()

    def invalidate():
        nonlocal version
        version+=1
        timer.stop()
        debounce.stop()

    def refresh(item=None,*_):
        nonlocal referenced
        invalidate()
        if item is not None:
            follow.setChecked(False)
            key=item.data(0,Qt.UserRole)
            if item.checkState(0)==Qt.Checked: checked.add(key)
            else: checked.discard(key)
        rows=selected()
        update_stats()
        turns.clear()
        referenced=None
        draft.clear()
        remember.setEnabled(bool(dialogue))
        examples=rules()
        rule=lessons.original(rows,examples) if rows else None
        forget.setEnabled(bool(rule))
        note.setText('对话仅存本机，按会话隔离。云端分析前可核对外发内容。')
        if rule and not any(map(lessons.is_picture,rows)) and 'receipt' not in rule and not lessons.quoted(rule['turns']):
            turns[:]=rule['turns']
            show_draft(lessons.clean_reply(rule['reply'],turns))
            note.setText('已载入本会话示范。可继续追问或修改草稿。' if draft.text() else '上次没有草稿，可让助手重新分析。')
        elif rows and (examples or has_public) and not edit.toPlainText().strip() and not dialogue:
            debounce.start(500)

    def choose_latest():
        checked.clear()
        checked.update(r['id'] for r in history[-8:])
        follow.setChecked(True)
        populate()
        refresh()

    def clear_selection():
        follow.setChecked(False)
        checked.clear()
        populate()
        refresh()

    def sync():
        if not current() or timer.isActive() or not line.container.isEnabled(): return
        recent=boards.history(store,i,images=True)
        if recent==history: return
        history[:]=recent
        checked.intersection_update(r['id'] for r in history)
        if follow.isChecked() and not edit.toPlainText().strip() and not draft.text():
            choose_latest()
        else:
            populate()
            note.setText('微信记录已更新，保留当前选择和输入。点「最新消息」切换上下文。')

    def learn_changed():
        d.twin.learn.setChecked(learning.isChecked())
        d.twin.options()
        if learning.isChecked() and current(): memory.learn(store,i)
        update_stats()

    def busy(on):
        for widget in (left.container,title.container,line.container,shortcuts.container,
                       bar.container,lower.container,header.container,draft):
            widget.setEnabled(not on)

    def submit(fn,status,lock=True):
        invalidate()
        serial=version
        if lock: busy(True)
        note.setText(status)
        def run():
            try: results.put((serial,fn(),None))
            except Exception as exc:
                error=str(exc)[:140] if isinstance(exc,(ValueError,RuntimeError)) else '分析失败，请稍后重试。'
                results.put((serial,None,error))
        timer.start(100)
        threading.Thread(target=run,daemon=True).start()

    def preview(data,local):
        preview_win,box=dialog(win,'DeepSeek · 核对本次外发内容')
        live.stop()
        preview_win.finished.connect(lambda _:live.start(1500))
        preview_win.resize(700,550)
        warning='千问未返回结果，将由 DeepSeek 单独分析。' if model.currentIndex()==1 and not local else ''
        info=label(box,warning+'仅本次将下方文字发至 api.deepseek.com，可能产生费用。可删改，图片只含识别文字。')
        info.setWordWrap(True)
        material=QPlainTextEdit()
        material.setPlainText(re.sub(r'(?i)sk-[a-z0-9_-]{12,}','[已遮蔽密钥]',json.dumps(data,ensure_ascii=False,indent=2)))
        box.addWidget(material,1)
        buttons=panel(box,True)
        def send():
            if not current(): return
            text=material.toPlainText().strip()
            if not text or len(text)>10000:
                info.setText('请保留 1 到 10000 字材料。')
                return
            try: token=d.boards.token or cloud_key.load(store.home)
            except RuntimeError as exc:
                info.setText(str(exc))
                return
            if not token:
                info.setText('请在「我的分身 → DeepSeek 设置」配置密钥。')
                return
            preview_win.accept()
            def run():
                try: result=coach.respond(data,boards.deepseek(token),text)
                except Exception as exc:
                    if local: return dict(local,warning='DeepSeek 复核失败，已保留千问结果。')
                    raise RuntimeError('DeepSeek 未返回有效结果，原有输入和草稿已保留。') from exc
                if local: result['first']=local['reason']
                return result
            submit(run,'DeepSeek 正在分析已确认的材料…')
        button(buttons,'取消',preview_win.reject)
        buttons.addStretch()
        button(buttons,'确认发给 DeepSeek',send,True)
        def cancel():
            render()
            note.setText('已取消，未外发。')
        preview_win.rejected.connect(cancel)
        preview_win.open()

    def start(mode='chat',question=None):
        if not current():
            note.setText('微信已切换会话，请回到原会话或重新打开助手。')
            return
        if not line.container.isEnabled(): return
        rows=selected()
        message=edit.toPlainText().strip() if question is None else question
        chat=mode=='chat'
        if not rows and not (chat and message):
            note.setText('可以输入问题，或勾选想让我读的微信消息。')
            return
        if (question is not None or mode in ('infer','auto')) and edit.toPlainText().strip():
            note.setText('请先发送输入框里的内容。')
            return
        if mode=='teach' and not message:
            note.setText('请描述遇到这类消息时你会怎么回复。')
            return
        state=boards.settings(store,i)
        examples=state.get('reply_examples',[])
        names=boards.aliases(store.pref('my_names')+','+state.get('alias',''))
        prior=referenced['turns'] if referenced else turns
        request=list(prior)+[message]
        previous=list(dialogue)
        current_draft=draft.text()
        style=coach.voice(store,i,rows,message) if chat else {}
        engine=model.currentIndex()
        pictures=[r for r in rows if lessons.is_picture(r)]
        paths=boards.image_paths(store,i,pictures) if pictures else {}
        if chat: add_line('我',message or '请分析勾选的微信消息。')
        def run():
            context=lessons.read_pictures(rows,paths) if pictures else rows
            if chat:
                data=coach.context(context,message,previous,examples,names,current_draft,style)
                if engine:
                    local=None
                    if engine==1:
                        try: local=coach.respond(data)
                        except Exception: pass
                        if local: data['千问初稿，需复核']=[local['reason'],local['reply']]
                    return dict(preview=data,local=local)
                return coach.respond(data)
            if mode=='teach': result=lessons.learn(context,request)
            else: result=lessons.infer(context,examples,public=has_public)
            result['ocr']=[r['author']+'：'+r['body'] for r in context if 'marker' in r.keys()]
            return result
        submit(run,'正在本机读取上下文…' if not chat or engine!=2 else '正在整理外发预览…',mode!='auto')

    def finish():
        nonlocal referenced,idea
        if results.empty(): return
        serial,rule,error=results.get_nowait()
        if serial!=version: return
        timer.stop()
        busy(False)
        if not current():
            note.setText('会话已变化，已丢弃本轮结果。')
            return
        if error:
            render()
            note.setText(error)
            return
        if 'preview' in rule:
            note.setText('核对材料后再调用 DeepSeek。')
            preview(rule['preview'],rule['local'])
            return
        edit.clear()
        if rule.get('discussion'):
            rule['reply']=ai_draft(rule['reply'])
            idea=rule['idea']
            who=rule['assistant']
            turn={'我':rule['question'],'助手':who,'回答':rule['reason'],'草稿':rule['reply']}
            dialogue.append(turn)
            del dialogue[:-32]
            saved=coach.save_turn(store,i,turn)
            if rule.get('first'): add_line('千问 · 初步分析',rule['first'])
            add_line(who,rule['reason'])
            if idea: add_line('习惯建议 · 尚未保存',idea)
            if rule['reply']:
                show_draft(rule['reply'])
                add_line('微信草稿 · 未发送',rule['reply'])
            remember.setEnabled(True)
            note.setText(rule.get('warning') or ('本机最多保留 32 轮对话。点「记住习惯」可核对并保存偏好。' if saved
                         else '本轮可能含敏感信息，仅在窗口中显示。'))
            return
        referenced=rule.get('source')
        turns[:]=rule['turns']
        if rule.get('ocr'): add_line('本地图片识别','\n'.join(rule['ocr']))
        if turns:
            state=boards.settings(store,i)
            saved=state.setdefault('reply_examples',[])
            saved[:]=[r for r in saved if r['ids']!=rule['ids']]
            saved.append(rule)
            boards.save(store,i,state)
            add_line('我 · 教学',turns[-1])
            update_stats()
        if referenced: add_line('参考本会话教学',referenced['turns'][-1])
        add_line('千问',rule['reason'])
        show_draft(rule['reply'])
        draft.setCursorPosition(0)
        forget.setEnabled(bool(referenced or turns))
        note.setText('已保存本会话教学。' if turns else ('草稿已更新，请核对。' if rule['reply'] else '没有匹配的草稿，可以直接问助手。'))

    def save_idea():
        if not current() or not dialogue: return
        text,ok=QInputDialog.getMultiLineText(win,'记住习惯 · '+name,
            '只在本会话使用，确认后可在「我的分身」修改或忘记。',idea)
        if not ok or not text.strip() or not current(): return
        try: memory.remember(store,i,'偏好','助手对话',text)
        except ValueError as exc:
            note.setText(str(exc))
            return
        d.twin.invalidate(i)
        update_stats()
        remember.setEnabled(False)
        note.setText('偏好已保存，后续对话会参考。')

    def clear_chat():
        if not current() or not confirm('清空助手对话','只清空本会话的助手对话，保留微信记录、回复示范和偏好。继续？'): return
        invalidate()
        store.set('assistant:'+str(i),'[]')
        dialogue.clear()
        draft.clear()
        remember.setEnabled(False)
        render()
        note.setText('已清空助手对话。')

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
            note.setText('还有未发送给助手的内容，请先处理。')
            return
        if d.composer.edit.text() and not confirm('已有草稿','替换回复框中的内容？'): return
        if draft.property('generated'):
            if not d.composer.put_ai_draft(draft.text()): return
        else:
            d.composer.ai_drafts.discard(d.composer.current)
            d.composer.edit.setText(draft.text().strip())
        win.accept()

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

    def typing():
        if timer.isActive(): note.setText('已停止自动更新，保留你的输入。')
        invalidate()

    button(header,'知识库',lambda:open_library(win,store,i,library_changed))
    button(header,'更多工具',advanced)
    button(tools,'最新消息',choose_latest)
    button(tools,'清空勾选',clear_selection)
    button(title,'清空对话',clear_chat)
    button(shortcuts,'分析消息',lambda:start(question='请分析勾选的消息，告诉我有哪些事需要跟进。只分析，不拟稿。'))
    button(shortcuts,'像我这样回',lambda:start(question='按我在这个会话里的回复习惯拟一句微信草稿，说明判断依据。'))
    button(shortcuts,'我的习惯',lambda:start(question='从我的回复示范和偏好看，我通常怎么回复？请区分推测和已确认的偏好。只分析。'))
    shortcuts.addStretch()
    remember=button(shortcuts,'记住习惯',save_idea)
    button(line,'发送给助手',start,True)
    key=QShortcut(QKeySequence('Ctrl+Return'),edit)
    key.activated.connect(start)
    button(lower,'参考示范拟回复',lambda:start('infer'))
    button(bar,'教千问并拟回复',lambda:start('teach'))
    forget=button(bar,'忘记这条示范',remove)
    bar.addStretch()
    use=button(bar,'放入回复框',transfer,True)
    use.setEnabled(False)
    draft.textChanged.connect(draft_changed)
    edit.textChanged.connect(typing)
    draft.textEdited.connect(typing)
    learning.clicked.connect(learn_changed)
    follow.clicked.connect(lambda on:choose_latest() if on else None)
    debounce.timeout.connect(lambda:start('auto'))
    timer.timeout.connect(finish)
    live.timeout.connect(sync)
    table.itemClicked.connect(lambda item,col: item.setCheckState(0,
        Qt.Unchecked if item.checkState(0)==Qt.Checked else Qt.Checked) if col else None)
    table.itemChanged.connect(refresh)
    if learning.isChecked(): memory.learn(store,i)
    populate()
    render()
    refresh()
    live.start(1500)
    win.open()
    edit.setFocus()
    return win
