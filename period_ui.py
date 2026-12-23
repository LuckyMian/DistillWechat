"""Review a local time range without occupying the capture worker."""
import queue
import threading
import time
from pathlib import Path
from PySide6.QtCore import QDateTime, QTime, QTimer, Qt
from PySide6.QtWidgets import QDateEdit, QDateTimeEdit, QPlainTextEdit, QComboBox, QMessageBox
from desktop import dialog, panel, label, button, combo, save_file
from ledger import DOMAINS
from categories import PROJECTS, FILTERS, ALL_PROJECTS, matches
import period_report as report
import brief_names
import learning
import learning_ui
import cloud_key
import task_boards
import history_capture
import wx_access


def confirm_brief(win,name,body):
    box=QMessageBox(win)
    box.setWindowTitle('确认发送当日简报')
    box.setTextFormat(Qt.PlainText)
    box.setText(f'发送给「{name}」？请核对内容和收件人，发送时请勿操作微信。\n\n{body}')
    send=box.addButton('确认发送',QMessageBox.AcceptRole)
    box.setDefaultButton(box.addButton('取消',QMessageBox.RejectRole))
    box.exec()
    return box.clickedButton()==send


def morning(now):
    start = QDateTime(now)
    start.setTime(QTime(6 if now.time().hour()>=6 else 0,0))
    return start


def choose(d,changes=False):
    win,layout = dialog(d.root,'本地汇总 · 千问 4B' if changes else '聊天文档 · DeepSeek')
    win.resize(860,660)
    form = panel(layout)
    if changes:
        row = panel(form,True)
        mode = combo(row,[report.GENERAL,report.CHANGES],report.CHANGES)
        cat = combo(row,['全部分类',*FILTERS[:-1]],d.cat_filter.currentText())
        domain = combo(row,['全部归属',*DOMAINS],d.domain_filter.currentText())
        chat = QComboBox()
        chat.setMinimumWidth(140)
        chat.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(chat,1)
    else:
        row = panel(form,True)
        label(row,'归属')
        domain = combo(row,['全部归属',*DOMAINS],'全部归属')
        domain.setAccessibleName('归属')
        label(row,'分类')
        cat = combo(row,['全部分类',*FILTERS[:-1]],'全部分类')
        cat.setAccessibleName('分类')
        row.addStretch()
    row = panel(form,True)
    clocks = {}
    def stamp(name):
        if changes:
            field = QDateTimeEdit()
            field.setDisplayFormat('yyyy-MM-dd HH:mm:ss')
            row.addWidget(field,1)
        else:
            label(row,name)
            field = QDateEdit()
            field.setDisplayFormat('yyyy-MM-dd')
            field.setMinimumWidth(115)
            row.addWidget(field,1)
            clocks[field] = []
            for unit,limit in zip('时分秒',(24,60,60)):
                box = combo(row,[f'{n:02d}' for n in range(limit)],'00')
                box.setAccessibleName(name+unit)
                box.setMaxVisibleItems(12)
                clocks[field].append(box)
                label(row,unit)
        field.setCalendarPopup(True)
        return field

    start = stamp('开始')
    if changes: label(row,'至')
    else: row = panel(form,True)
    end = stamp('结束')
    if not changes:
        row = panel(form,True)
        row.addStretch()

    def set_stamp(field,value):
        if changes:
            field.setDateTime(value)
            return
        field.setDate(value.date())
        t=value.time()
        for box,n in zip(clocks[field],(t.hour(),t.minute(),t.second())):
            box.setCurrentIndex(n)

    def value_of(field):
        if changes: return field.dateTime()
        return QDateTime(field.date(),QTime(*(box.currentIndex() for box in clocks[field])))
    def day(delta):
        now = QDateTime.currentDateTime()
        if not changes and delta==0:
            set_stamp(start,morning(now))
            set_stamp(end,now)
            return
        t = now.addDays(delta)
        t.setTime(QTime(0,0))
        set_stamp(start,t)
        set_stamp(end,t.addDays(1).addSecs(-1))
    day(0)
    if not changes:
        def today():
            now = QDateTime.currentDateTime()
            set_stamp(start,QDateTime(now.date(),QTime(0,0)))
            set_stamp(end,now)
        button(row,'今天',today)
    button(row,'今天' if changes else '今早至今',lambda:day(0))
    button(row,'昨天',lambda:day(-1))
    if not changes:
        def noon():
            now = QDateTime.currentDateTime()
            t = QDateTime(now.date(),QTime(12,0))
            set_stamp(start,t)
            set_stamp(end,now)
        button(row,'中午至今',noon).setEnabled(QTime.currentTime().hour()>=12)
        button(row,'更新至现在',lambda:set_stamp(end,QDateTime.currentDateTime()))
    hint = label(form,'','sub',1)
    hint.setWordWrap(True)
    actions = panel(layout,True)
    status = label(actions,'','sub',1)
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setPlaceholderText('选好范围后生成汇总。公司项目群可先预览自动收集的修改线索及相邻原文。' if changes else '选择起止时间后生成聊天纪要，可导出为 Markdown 文档。')
    layout.addWidget(text,1)
    events = queue.Queue()
    stop = threading.Event()
    win.finished.connect(lambda _:stop.set())
    win.destroyed.connect(lambda:stop.set())
    brief=False
    memory_snapshot={}
    name_count=0

    def inspect_memory():
        view,box=dialog(win,'本次简报 · 已读取的知识库')
        view.resize(620,460)
        lines=[f'本地加载 {name_count} 条称呼规则，匹配时自动转换。以下记忆已作为背景提供给 DeepSeek。']
        def section(title,values):
            lines.extend(['',f'【{title}】'])
            lines.extend(f'{key} · {value}' for key,value in values.items())
        if not memory_snapshot: lines.append('本次没有可用的已确认记忆。')
        if '通用' in memory_snapshot: section('通用',memory_snapshot['通用'])
        for name,values in memory_snapshot.get('限对应会话',{}).items():
            section(name,values)
        details=QPlainTextEdit()
        details.setReadOnly(True)
        details.setPlainText('\n'.join(lines))
        box.addWidget(details,1)
        button(box,'关闭',view.accept)
        view.open()

    def send_brief():
        body=text.toPlainText().strip()
        key=target.currentData()
        name=target.currentText()
        if not brief or not key or not body or len(body)>1800:
            status.setText('请选择收件会话，简报限 1–1800 字')
            return
        gen,lease,session=d.generation,d.lease,d.capture
        def valid():
            return not stop.is_set() and gen==d.generation and lease is d.lease and session is d.capture
        if not confirm_brief(win,name,body): return
        if d.brief_pending:
            delivery_status.setText('已有简报等待发送，请勿重复操作')
            return
        def deliver(chats):
            try:
                driver=history_capture.Driver(valid)
                driver.lease,driver.capture,driver.operation=lease,session,'发送简报'
                wx_access.send_brief(driver,key,chats,body)
            except RuntimeError as exc: return str(exc)
            except Exception: return '微信操作中断，请核对草稿和发送记录'
        def finish(error):
            d.brief_pending=False
            if not error and hasattr(d,'record_sent'): d.record_sent(key,body)
            message=error or f'已点击发送给「{name}」，未确认送达'
            d.status(message)
            if stop.is_set(): return
            win.setEnabled(True)
            delivery_status.setText(message)
            if not error: send.setEnabled(False)
        def start():
            if not valid():
                finish('窗口已关闭或监控状态已变化，简报未发送')
                return
            if time.monotonic()>=deadline:
                finish('等待微信空闲超时，简报未发送，请稍后重试')
                return
            if d.busy or d.composer.pending:
                QTimer.singleShot(100,d.root,start)
                return
            chats=[tuple(r) for r in d.store.db.execute('SELECT id,name,cat FROM chats')]
            if not any(i==key and n==name and c!='不监控' for i,n,c in chats):
                finish('目标会话已变化，简报未发送，请重新打开窗口')
                return
            if lease is None: d.link.reset()
            delivery_status.setText('正在核对微信会话和简报内容…')
            d.work(lambda:deliver(chats),finish)
        deadline=time.monotonic()+30
        d.brief_pending=True
        win.setEnabled(False)
        delivery_status.setText('正在等待微信空闲，随后将发送简报，请勿重复操作…')
        start()

    def changes_mode():
        return changes and mode.currentText()==report.CHANGES

    def scope():
        return (cat.currentText() if cat.currentText()!='全部分类' else '',
                domain.currentText() if domain.currentIndex()>0 else '')

    def reset(*_):
        text.clear()
        text.setReadOnly(True)
        if not changes:
            delivery.container.hide()
            delivery_status.hide()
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
        times = [value_of(v).toString('yyyy-MM-dd HH:mm:ss') for v in (start,end)]
        if not changes:
            data = report.records(d.store,*times,*scope())
            if not data: raise ValueError('范围内暂无记录，请检查时间、分类和归属。')
            return ' · '.join([domain.currentText(),cat.currentText(),' 至 '.join(times)]),data
        data = report.records(d.store,*times,*scope(),changes_mode(),chat.currentData())
        if not data: raise ValueError('范围内暂无记录，请检查时间、分类和归属。')
        title = ' · '.join([mode.currentText(),domain.currentText(),cat.currentText(),chat.currentText(),
                            ' 至 '.join(times)])
        return title,data

    def output(content):
        text.setPlainText(content)
        save.setEnabled(True)

    def run(only_preview=False,daily=False):
        nonlocal brief,memory_snapshot,name_count
        brief=daily
        if daily: today()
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
            events.put(('progress',f'{len(data)} 条 · 第 {n}/{total} 批' if n else '正在合并摘要…'))
            return not stop.is_set()
        fixed = changes_mode()
        names=brief_names.load(d.store) if daily else None
        memories=learning.report_notes(d.store,data) if daily else None
        if daily:
            memory_snapshot=memories
            name_count=len(names)
        if not changes:
            try:
                token = d.boards.token or cloud_key.load(d.store.home)
                if not token:
                    status.setText('请在「我的分身 → DeepSeek 设置」配置密钥。')
                    return
                ask = task_boards.deepseek(token)
            except RuntimeError as exc:
                status.setText(str(exc))
                return
        def worker():
            try:
                if not changes:
                    result = report.document(title,data,ask,progress,brief=daily,names=names,memories=memories)
                    if not stop.is_set(): events.put(('done',result))
                    return
                sections = report.summarize(data,fixed,progress)
                if not stop.is_set():
                    events.put(('done',report.render(title,data,sections,fixed)))
            except Exception as e:
                events.put(('error',str(e)))
        status.setText('正在本机整理…' if changes else '正在请求 DeepSeek…')
        form.container.setEnabled(False)
        execute.setEnabled(False)
        if not changes: generate.setEnabled(False)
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
            if not changes: generate.setEnabled(True)
            preview.setEnabled(True)
            cancel.hide()
            if kind=='error':
                status.setText('汇总未完成')
                text.setPlainText(value)
            else:
                output(value)
                status.setText('部分完成 · 可导出已有内容' if '> **未完成**' in value else '已完成 · 请核对引用')
                if brief:
                    text.setReadOnly(False)
                    common=len(memory_snapshot.get('通用',{}))
                    specific=sum(len(v) for v in memory_snapshot.get('限对应会话',{}).values())
                    status.setText(f'已读取 · 通用 {common} · 会话 {specific} · 称呼 {name_count}')
                    delivery.container.show()
                    delivery_status.setText('请核对简报，并确保目标在微信会话列表中可见。')
                    delivery_status.show()
                    send.setEnabled(target.currentIndex()>0)
            break

    def export():
        ext = '.txt' if changes else '.md'
        name = mode.currentText() if changes else ('当日简报-' if brief else '聊天纪要-')+value_of(start).toString('yyyyMMdd-HHmm')
        path = save_file(name+ext,ext,win)
        if path:
            try:
                Path(path).write_text(text.toPlainText(),encoding='utf-8-sig')
                status.setText('已导出文档')
            except OSError:
                status.setText('保存失败，请检查路径和写入权限。')
    timer = QTimer(win)
    timer.timeout.connect(poll)
    preview = button(actions,'预览修改线索',lambda:run(True))
    execute = button(actions,'千问 4B 汇总' if changes else '发送至 DeepSeek 并生成',run,True)
    if not changes:
        button(actions,'学习窗口',lambda:learning_ui.open_chat(d,win,text.toPlainText() if brief and not text.isReadOnly() else ''))
        generate=button(actions,'生成当日简报',lambda:run(daily=True))
        generate.setToolTip('使用 DeepSeek 汇总所选归属和分类今天零点至今的记录，预览后可发送到微信')
        delivery=panel(layout,True)
        button(delivery,'本次记忆',inspect_memory)
        label(delivery,'发送到微信')
        target=QComboBox()
        target.setAccessibleName('收件会话')
        target.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        target.addItem('请选择收件会话',None)
        saved=d.store.pref('brief_target')
        for c in d.store.db.execute("SELECT id,name FROM chats WHERE cat!='不监控' ORDER BY name"):
            target.addItem(c['name'],c['id'])
            if saved==str(c['id']): target.setCurrentIndex(target.count()-1)
        delivery.addWidget(target,1)
        send=button(delivery,'发送简报',send_brief,True)
        delivery_status=label(layout,'')
        delivery_status.setWordWrap(True)
        def select_target(index):
            d.store.set('brief_target',str(target.currentData() or ''))
            send.setEnabled(index>0)
            delivery_status.clear()
        target.currentIndexChanged.connect(select_target)
    cancel = button(actions,'取消并关闭',win.reject)
    cancel.hide()
    save = button(actions,'导出文本' if changes else '导出 Markdown',export)
    if changes:
        mode.currentIndexChanged.connect(rebuild)
        cat.activated.connect(rebuild)
        domain.activated.connect(rebuild)
        chat.currentIndexChanged.connect(reset)
        rebuild()
    else:
        preview.hide()
        cat.currentIndexChanged.connect(reset)
        domain.currentIndexChanged.connect(reset)
        hint.setText('生成时将筛选范围内的会话名称、发言人、时间和已采集文字发至 api.deepseek.com，可能产生费用。当日简报还会使用确认的称呼、通用记忆和对应会话记忆。')
        reset()
    start.dateTimeChanged.connect(reset)
    end.dateTimeChanged.connect(reset)
    for boxes in clocks.values():
        for box in boxes: box.currentIndexChanged.connect(reset)
    win.open()
    return win
