"""DeepSeek conversation and review of durable corrections."""
from html import escape
import queue
import threading

from PySide6.QtCore import QTimer,Qt
from PySide6.QtGui import QShortcut,QKeySequence
from PySide6.QtWidgets import QComboBox,QPlainTextEdit,QTextBrowser,QTreeWidget,QTreeWidgetItem

import brief_names
import cloud_key
import learning
import task_boards
from desktop import button,confirm,dialog,label,panel


def open_chat(d,parent=None,brief=''):
    store=d.store
    win,layout=dialog(parent or d.root,'学习窗口 · DeepSeek 助手')
    win.resize(980,680)
    top=panel(layout,True)
    label(top,'和助手聊聊','heading')
    scope=QComboBox()
    scope.setAccessibleName('学习范围')
    scope.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    scope.addItem('通用对话 · 不读取微信记录',0)
    for key,name in store.db.execute("SELECT id,name FROM chats WHERE cat!='不监控' ORDER BY name"):
        scope.addItem(name,key)
        if not parent and key==getattr(d,'current',None): scope.setCurrentIndex(scope.count()-1)
    top.addWidget(scope,1)
    def manage_names():
        names=brief_names.learn(win,store)
        names.accepted.connect(refresh)
    button(top,'管理称呼',manage_names)
    info=label(layout,'')
    info.setWordWrap(True)
    columns=panel(layout,True,stretch=1)
    left=panel(columns,stretch=5)
    log=QTextBrowser()
    log.setStyleSheet('QTextBrowser {background:#121b27;border:1px solid #344359;border-radius:8px;padding:10px}')
    left.addWidget(log,1)
    editor=QPlainTextEdit()
    editor.setPlaceholderText('直接说你的想法，例如“刚才你理解反了，他只负责审核，出图的是小陈。”')
    editor.setMaximumHeight(90)
    left.addWidget(editor)
    actions=panel(left,True)
    right=panel(columns,stretch=3)
    label(right,'长期记忆','heading')
    label(right,'通用记忆用于所有简报，会话记忆仅用于对应会话。').setWordWrap(True)
    tree=QTreeWidget()
    tree.setRootIsDecorated(False)
    tree.setHeaderHidden(True)
    tree.setWordWrap(True)
    tree.setAlternatingRowColors(True)
    right.addWidget(tree,1)
    status=label(layout,'')
    status.setWordWrap(True)
    events=queue.Queue()
    timer=QTimer(win)
    drafts={}

    def refresh():
        chat=scope.currentData()
        info.setText('发送给 DeepSeek 的内容包括本次输入、最近 8 轮对话、相关称呼和记忆'
                     +('、所选会话最近 500 条中的最多 16 条摘录' if chat else '')
                     +('、当前简报' if brief else '')+'。可能产生费用，不会发送微信。')
        thread=learning.read(store,chat,'thread')
        html=[]
        for turn in thread:
            for who,color in [('我','#58e2c1'),('助手','#a5caff')]:
                body=escape(turn[who]).replace('\n','<br>')
                html.append(f'<p><b style="color:{color}">{who}</b><br>{body}</p>')
            if turn.get('已确认'): html.append('<p style="color:#58e2c1">已记入长期记忆</p>')
        log.setHtml(''.join(html) or '<h3>想从哪件事开始？</h3><p>可以问我这段对话里谁负责什么，也可以直接纠正我对项目、人物或简报的理解。</p><p>我会结合上下文回答。你可以继续补充，等我理解对了再点「记住这些」。</p>')
        log.verticalScrollBar().setValue(log.verticalScrollBar().maximum())
        tree.clear()
        values=learning.notes(store,chat)
        for key,value in reversed(values.items()):
            item=QTreeWidgetItem(tree,[key+' · '+value])
            item.setData(0,Qt.UserRole,key)
            item.setToolTip(0,key+'\n'+value)
        forget.setEnabled(bool(values))
        pending=thread[-1]['待确认'] if thread else []
        lines=[]
        names=brief_names.load(store)
        for proposal in pending:
            kind,key,value=(proposal[k] for k in ('类型','主题','内容'))
            old=(names if kind=='称呼' else values).get(key)
            area='全账号称呼' if kind=='称呼' else ('本会话' if chat else '通用')
            lines.append(f'【{area}】{key}  '+(old+' → ' if old else '')+value)
        preview.setPlainText('\n\n'.join(lines))
        remember.setEnabled(bool(lines))
        status.setText('请核对建议，或继续聊天纠正。' if pending else '对话保留最近 32 轮。只有确认的记忆会用于新简报。')

    def commit():
        chat=scope.currentData()
        try: learning.confirm(store,chat,learning.read(store,chat,'thread'))
        except ValueError as exc:
            status.setText(str(exc))
            return
        refresh()
        status.setText('已记住。下次对话和重新生成的简报会参考这些内容。')

    def remove():
        item=tree.currentItem()
        if not item:
            status.setText('先选择一条长期记忆。')
            return
        if not confirm('忘记记忆','删除选中的长期记忆？对话记录仍会保留。'): return
        chat=scope.currentData()
        values=learning.notes(store,chat)
        values.pop(item.data(0,Qt.UserRole))
        learning.save(store,chat,'notes',values)
        refresh()

    def clear():
        if confirm('清空对话','删除当前范围的助手对话和待确认建议？已确认的长期记忆会保留。'):
            learning.save(store,scope.currentData(),'thread',[])
            refresh()

    def inspect():
        try:
            data=learning.context(store,scope.currentData(),editor.toPlainText().strip(),brief)
        except ValueError as exc:
            status.setText(str(exc))
            return
        view,box=dialog(win,'本轮参考资料 · 仅在发送时提交')
        view.resize(700,540)
        contents=QPlainTextEdit()
        contents.setReadOnly(True)
        lines=[]
        for field,value in data.items():
            if not value: continue
            lines.append('【'+field+'】')
            if field=='微信摘录':
                lines.extend(f"#{r['编号']}  {r['时间']}  {r['发言人']}  {r['正文']}" for r in value)
            elif field=='最近对话':
                for turn in value:
                    lines.extend(['我  '+turn['我'],'助手  '+turn['助手']])
                    lines.extend('待确认  '+p['主题']+' · '+p['内容'] for p in turn['待确认'])
            elif isinstance(value,dict):
                lines.extend(k+' · '+v for k,v in value.items())
            else: lines.append(value)
            lines.append('')
        contents.setPlainText('\n'.join(lines))
        box.addWidget(contents,1)
        button(box,'返回对话',view.accept)
        view.open()

    def busy(active):
        for part in (top,actions,right): part.container.setEnabled(not active)
        editor.setReadOnly(active)

    def poll():
        if events.empty(): return
        timer.stop()
        busy(False)
        turn,error=events.get()
        if error:
            status.setText(error)
            return
        chat=scope.currentData()
        thread=learning.read(store,chat,'thread')
        if thread: thread[-1]['待确认']=[]
        learning.save(store,chat,'thread',(thread+[turn])[-32:])
        editor.clear()
        refresh()
        editor.setFocus()

    def send():
        if timer.isActive(): return
        question=editor.toPlainText().strip()
        if not 1<=len(question)<=3000:
            status.setText('请输入 1 至 3000 字。')
            return
        try:
            token=d.boards.token or cloud_key.load(store.home)
            if not token: raise ValueError('请先在「我的分身 → DeepSeek 设置」配置密钥。')
            ask=task_boards.deepseek(token)
            data=learning.context(store,scope.currentData(),question,brief)
        except (RuntimeError,ValueError) as exc:
            status.setText(str(exc))
            return
        def work():
            try: events.put((learning.respond(ask,data),''))
            except (RuntimeError,ValueError) as exc: events.put((None,str(exc)))
            except Exception: events.put((None,'连接 DeepSeek 失败，输入已保留，请重试。'))
        busy(True)
        status.setText('DeepSeek 正在阅读上下文…')
        timer.start(100)
        threading.Thread(target=work,daemon=True).start()

    def switch():
        editor.setPlainText(drafts.get(scope.currentData(),''))
        refresh()

    forget=button(right,'忘记选中记忆',remove)
    label(right,'这次建议记住','heading')
    preview=QPlainTextEdit()
    preview.setReadOnly(True)
    preview.setPlaceholderText('你教我的内容会先显示在这里。')
    right.addWidget(preview,1)
    remember=button(right,'记住这些',commit,True)
    button(actions,'清空对话',clear)
    button(actions,'查看参考资料',inspect)
    actions.addStretch()
    button(actions,'发送给 DeepSeek · Ctrl+Enter',send,True)
    QShortcut(QKeySequence('Ctrl+Return'),editor,activated=send)
    timer.timeout.connect(poll)
    win.finished.connect(lambda _:timer.stop())
    editor.textChanged.connect(lambda:drafts.update({scope.currentData():editor.toPlainText()}))
    scope.currentIndexChanged.connect(switch)
    refresh()
    editor.setFocus()
    win.open()
    return win
