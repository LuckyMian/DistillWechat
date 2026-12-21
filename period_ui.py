"""Review a local time range without occupying the capture worker."""
import queue
import threading
from pathlib import Path
from PySide6.QtCore import QDateTime, QTime, QTimer
from PySide6.QtWidgets import QDateTimeEdit, QPlainTextEdit, QComboBox
from desktop import dialog, panel, label, button, combo, save_file
from ledger import DOMAINS
from categories import PROJECTS, FILTERS, ALL_PROJECTS, matches
import period_report as report


def choose(d,changes=False):
    win,layout = dialog(d.root,'按时段汇总 · 千问 4B')
    win.resize(860,660)
    form = panel(layout)
    row = panel(form,True)
    mode = combo(row,[report.GENERAL,report.CHANGES],report.CHANGES if changes else report.GENERAL)
    cat = combo(row,['全部分类',*FILTERS[:-1]],d.cat_filter.currentText())
    domain = combo(row,['全部归属',*DOMAINS],d.domain_filter.currentText())
    chat = QComboBox()
    chat.setMinimumWidth(140)
    chat.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    row.addWidget(chat,1)
    row = panel(form,True)
    def stamp():
        field = QDateTimeEdit()
        field.setCalendarPopup(True)
        field.setDisplayFormat('yyyy-MM-dd HH:mm:ss')
        row.addWidget(field,1)
        return field
    start = stamp()
    label(row,'至')
    end = stamp()
    def day(delta):
        t = QDateTime.currentDateTime().addDays(delta)
        t.setTime(QTime(0,0))
        start.setDateTime(t)
        end.setDateTime(t.addDays(1).addSecs(-1))
    day(0)
    button(row,'今天',lambda:day(0))
    button(row,'昨天',lambda:day(-1))
    hint = label(form,'','sub',1)
    hint.setWordWrap(True)
    actions = panel(layout,True)
    status = label(actions,'','sub',1)
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setPlaceholderText('选好范围后生成汇总。公司项目群可先预览自动收集的修改线索及相邻原文。')
    layout.addWidget(text,1)
    events = queue.Queue()
    stop = threading.Event()
    win.finished.connect(lambda _:stop.set())
    win.destroyed.connect(lambda:stop.set())

    def changes_mode():
        return mode.currentText()==report.CHANGES

    def scope():
        return (cat.currentText() if cat.currentText()!='全部分类' else '',
                domain.currentText() if domain.currentIndex()>0 else '')

    def reset(*_):
        text.clear()
        status.setText('按记录时间，含起止时刻')
        save.setEnabled(False)

    def rebuild(*_):
        fixed = changes_mode()
        options = [ALL_PROJECTS,*PROJECTS] if fixed else ['全部分类',*FILTERS[:-1]]
        if cat.itemText(0)!=options[0]:
            selected=cat.currentText()
            cat.clear()
            cat.addItems(options)
            if selected in options: cat.setCurrentText(selected)
        domain.setEnabled(not fixed)
        if fixed:
            domain.setCurrentText('公司')
        category,owner = scope()
        chat.clear()
        chat.addItem('全部匹配会话',None)
        for c in d.store.db.execute("SELECT * FROM chats WHERE cat!='不监控' ORDER BY name"):
            if matches(c['cat'],category) and (not owner or c['domain']==owner):
                chat.addItem(c['name'],c['id'])
        preview.setVisible(fixed)
        hint.setText('按会话分开分析全部已采集文字。仅分析公司项目群，结合上下文追踪原要求、补充、撤销和最新意见。'
                     if fixed else '按会话分开分析全部已采集文字，排除不监控会话。选择修改意见汇总可限定为公司项目群。')
        reset()

    def snapshot():
        times = [v.dateTime().toString('yyyy-MM-dd HH:mm:ss') for v in (start,end)]
        data = report.records(d.store,*times,*scope(),changes_mode(),chat.currentData())
        if not data: raise ValueError('范围内暂无记录，请检查时间、分类和归属。')
        title = ' · '.join([mode.currentText(),domain.currentText(),cat.currentText(),chat.currentText(),
                            ' 至 '.join(times)])
        return title,data

    def output(content):
        text.setPlainText(content)
        save.setEnabled(True)

    def run(only_preview=False):
        reset()
        try: title,data = snapshot()
        except ValueError as e:
            status.setText(str(e))
            return
        if only_preview:
            from itertools import groupby
            lines = [title,'规则线索 · 非模型结论']
            for name,records in groupby(data,key=lambda r:r['会话']):
                lines.append('【'+name+'】')
                rows = [dict(id=r['id'],stamp=r['时间'],author=r['发言人'],source=r['来源'],
                             body=r['正文'],tags=r['标签']) for r in records]
                lines.extend(report.change_log(rows))
            output('\n'.join(lines))
            status.setText(f'已检查 {len(data)} 条')
            return
        def progress(n,total):
            events.put(('progress',f'{len(data)} 条 · 第 {n}/{total} 批'))
            return not stop.is_set()
        fixed = changes_mode()
        def worker():
            try:
                sections = report.summarize(data,fixed,progress)
                if not stop.is_set():
                    events.put(('done',report.render(title,data,sections,fixed)))
            except Exception as e:
                events.put(('error',str(e)))
        status.setText('正在本机整理…')
        form.container.setEnabled(False)
        execute.setEnabled(False)
        preview.setEnabled(False)
        cancel.show()
        timer.start(150)
        threading.Thread(target=worker,daemon=True).start()

    def poll():
        while not events.empty() and not stop.is_set():
            kind,value = events.get_nowait()
            if kind=='progress':
                status.setText(value)
                continue
            timer.stop()
            form.container.setEnabled(True)
            execute.setEnabled(True)
            preview.setEnabled(True)
            cancel.hide()
            if kind=='error':
                status.setText('汇总未完成')
                text.setPlainText(value)
            else:
                output(value)
                status.setText('已完成 · 请核对引用')
            break

    def export():
        path = save_file(mode.currentText()+'.txt','.txt',win)
        if path:
            Path(path).write_text(text.toPlainText(),encoding='utf-8-sig')
            status.setText('已导出文本')

    timer = QTimer(win)
    timer.timeout.connect(poll)
    preview = button(actions,'预览修改线索',lambda:run(True))
    execute = button(actions,'千问 4B 汇总',run,True)
    cancel = button(actions,'取消并关闭',win.reject)
    cancel.hide()
    save = button(actions,'导出文本',export)
    mode.currentIndexChanged.connect(rebuild)
    cat.activated.connect(rebuild)
    domain.activated.connect(rebuild)
    chat.currentIndexChanged.connect(reset)
    start.dateTimeChanged.connect(reset)
    end.dateTimeChanged.connect(reset)
    rebuild()
    win.open()
    return win
