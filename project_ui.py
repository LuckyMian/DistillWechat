"""Project selection, reviewable model results and transient OCR preview."""
import queue
import threading
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QScrollArea, QLabel)
from desktop import dialog, label, button, combo, panel, Table, confirm
from ledger import CATS
import project_ai as ai
import vision


def preview(d):
    def show(frame):
        win, layout = dialog(d.root,'聊天区域 · 识别预览')
        label(layout,'绿色为我方，蓝色为对方。黄色为文字框，红色为低置信度文字。仅在内存中显示。')
        h,w = frame.shape[:2]
        image = QImage(frame.data,w,h,frame.strides[0],QImage.Format_BGR888).copy()
        view = QScrollArea()
        canvas = QLabel()
        canvas.setPixmap(QPixmap.fromImage(image))
        canvas.adjustSize()
        view.setWidget(canvas)
        layout.addWidget(view)
        win.resize(960,680)
        win.open()
    d.work(lambda:vision.debug_frame(vision.grab(d.capture)),show)


def review(d,mode,data,items):
    win, layout = dialog(d.root,mode+' · 本地草稿')
    win.resize(960,650)
    label(layout,f'分析了 {len(data)} 条记录，生成 {len(items)} 项。选择一项核对原文，结果不会自动改写任务。')
    table = Table(layout, [('内容',310),('负责人',105),('期限',125),('状态',110),('依据',110)],0)
    evidence = QPlainTextEdit()
    evidence.setReadOnly(True)
    layout.addWidget(evidence,1)
    by_id = {r['id']:r for r in data}
    for n,item in enumerate(items):
        table.append([item[k] for k in ai.FIELDS]+[', '.join(map(str,item['依据']))],str(n))
    def reveal():
        if table.selected_id() is None: return
        lines = []
        for i in items[int(table.selected_id())]['依据']:
            r = by_id[i]
            lines.append(f"#{i}  {r['会话']}  ·  {r['时间']}  ·  {r['来源']}  ·  {r['发言人']}\n{r['正文']}")
        evidence.setPlainText('\n\n'.join(lines))
    table.itemSelectionChanged.connect(reveal)
    if items: table.reveal('0')
    else: evidence.setPlainText('本次未提取到有依据的结果。可以调整关键词或扩大范围。')
    win.open()


def analyze(d,model,mode,question,data):
    # Only detached records enter this worker. Monitoring keeps its own event queue.
    win,layout = dialog(d.root,'本地项目分析')
    note = label(layout,'准备分析…')
    label(layout,'取消后将丢弃结果，并在当前模型请求结束后停止。')
    button(layout,'取消分析',win.reject)
    events = queue.Queue()
    stop = threading.Event()
    win.finished.connect(lambda _:stop.set())
    win.destroyed.connect(lambda:stop.set())
    def progress(n,total):
        events.put(('progress',f'正在分析 {len(data)} 条记录 · 第 {n} / {total} 批'))
        return not stop.is_set()
    def run():
        try:
            events.put(('result',ai.extract(model,mode,question,data,progress)))
        except Exception as e:
            events.put(('error',e))
    def poll():
        try: kind,value = events.get_nowait()
        except queue.Empty: return
        if stop.is_set(): return
        if kind=='progress':
            note.setText(value)
            return
        timer.stop()
        win.accept()
        if kind=='error': d.error(value)
        else: review(d,mode,data,value)
    timer = QTimer(win)
    timer.timeout.connect(poll)
    timer.start(150)
    win.open()
    threading.Thread(target=run,daemon=True).start()


def choose(d):
    win, layout = dialog(d.root,'项目分析与历史问答')
    win.resize(700,590)
    groups = ai.scopes(d.store)
    row = panel(layout,True)
    names = QComboBox()
    names.setEditable(True)
    names.setInsertPolicy(QComboBox.NoInsert)
    names.addItems(['',*groups])
    names.lineEdit().setPlaceholderText('输入项目名称或选择已保存的组合')
    row.addWidget(names,1)
    chats = QListWidget()
    layout.addWidget(chats,1)
    choices = {}
    for chat in d.store.db.execute('SELECT * FROM chats WHERE cat!=? ORDER BY name',(CATS[-1],)):
        item = QListWidgetItem(chat['name']+'  ·  '+chat['cat'],chats)
        item.setCheckState(Qt.Checked if chat['id']==d.current else Qt.Unchecked)
        choices[chat['id']] = item
    def selected():
        return [i for i,item in choices.items() if item.checkState()==Qt.Checked]
    def load(name):
        for i,item in choices.items():
            item.setCheckState(Qt.Checked if i in groups.get(name,[d.current]) else Qt.Unchecked)
    names.textActivated.connect(load)
    notice = label(layout,'仅使用勾选会话的本地文字记录。每条最多分析前 800 字，分批更新，最多返回 10 项。')
    def save(remove=False):
        name = names.currentText().strip()
        ids = selected()
        if not name or (not remove and not ids):
            notice.setText('请填写项目名称并勾选会话')
            return
        if remove:
            if name not in groups or not confirm('移除组合','仅移除会话组合，保留聊天记录。'): return
            groups.pop(name)
            names.removeItem(names.findText(name))
            names.setCurrentIndex(0)
        else:
            groups[name] = ids
            if names.findText(name)<0: names.addItem(name)
            names.setCurrentText(name)
        ai.save_scope(d.store,name,[] if remove else ids)
        notice.setText('已移除组合' if remove else '已保存会话组合')
    button(row,'保存组合',save)
    button(row,'移除组合',lambda:save(True))
    row = panel(layout,True)
    mode = combo(row,list(ai.MODES),'项目概览')
    label(row,'每个会话最近')
    count = combo(row,['10','30','60','120'],'30')
    keyword = QLineEdit()
    keyword.setPlaceholderText('可选，查找全部历史中含此词的原文')
    row.addWidget(keyword,1)
    question = QLineEdit()
    question.setPlaceholderText('例如，甲方最后确认的尺寸是多少？')
    question.setMaxLength(300)
    layout.addWidget(question)
    question.hide()
    mode.currentTextChanged.connect(lambda m:question.setVisible(m=='历史问答'))
    def start():
        m,q = mode.currentText(),question.text().strip()
        model = d.model.text().strip() or 'qwen3:4b'
        if m=='历史问答' and not q:
            notice.setText('请输入问题')
            return
        data = ai.records(d.store,selected(),keyword.text(),int(count.currentText()))
        if not data:
            notice.setText('所选会话没有匹配记录')
            return
        win.accept()
        analyze(d,model,m,q,data)
    button(layout,'用本地模型分析  ·  '+(d.model.text().strip() or 'qwen3:4b'),start,True)
    win.open()
