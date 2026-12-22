"""Review, teach and run a bounded action on selected WeChat messages."""
import queue
import threading
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLineEdit,QPlainTextEdit,QFileDialog
import assistant_actions as actions
import task_boards as boards
import cloud_key
import context_knowledge
import revisions
from desktop import button,combo,dialog,label,panel,confirm


def open_action(d,selected=None,parent=None):
    from memory_ui import lesson
    i=d.need()
    if not d.twin.allowed(i): return
    history=boards.history(d.store,i,images=True)
    if selected is None:
        rid=d.entries.selected_id()
        selected=[r for r in history if str(r['id'])==str(rid)] if rid else history[-1:]
    if not selected:
        d.status('请先选中一条已采集的正文或附件消息')
        return
    name=d.store.chat(i)['name']
    ids=[r['id'] for r in selected]
    start=next((n for n,r in enumerate(history) if r['id']==ids[0]),0)
    previous=history[max(0,start-5):start]
    state=boards.settings(d.store,i)
    rules=state.get('routes',[])
    suggested=d.composer.suggestions.get(i)
    win,layout=dialog(parent or d.root,'千问 8B · 替我处理')
    win.resize(820,630)
    label(layout,name,'heading')
    text='\n'.join(r['author']+'：'+r['body'] for r in selected)
    source=label(layout,f'所选 {len(ids)} 条  ·  '+text[:240])
    source.setWordWrap(True)
    row=panel(layout,True)
    tool=combo(row,actions.TOOLS,actions.REVIEW)
    goal=QLineEdit()
    goal.setMaxLength(240)
    goal.setPlaceholderText('要做什么，例如从文件中列出修改意见、负责人和期限')
    row.addWidget(goal,1)
    why=QLineEdit()
    why.setMaxLength(300)
    why.setPlaceholderText('遇到什么情况应这样处理？可以改写千问的判断依据')
    layout.addWidget(why)
    explain=label(layout,'')
    explain.setWordWrap(True)
    output=QPlainTextEdit()
    output.setReadOnly(True)
    output.setPlainText(text)
    layout.addWidget(output,1)
    draft=QLineEdit()
    draft.setPlaceholderText('可编辑回复草稿')
    draft.hide()
    layout.addWidget(draft)
    note=label(layout,'千问正在本机判断任务…')
    note.setWordWrap(True)
    bar=panel(layout,True)
    docs=actions.documents(selected)
    results=queue.Queue()
    timer=QTimer(win)
    def current():
        return d.current==i and d.twin.allowed(i) and d.store.chat(i)['name']==name
    def worker(fn,done):
        if timer.isActive(): return
        bar.parentWidget().setEnabled(False)
        for widget in (goal,why,tool): widget.setEnabled(False)
        def run():
            try: results.put((done,fn(),None))
            except Exception as e: results.put((done,None,str(e)[:160]))
        timer.start(100)
        threading.Thread(target=run,daemon=True).start()
    def poll():
        if results.empty(): return
        timer.stop()
        bar.parentWidget().setEnabled(True)
        for widget in (goal,why,tool): widget.setEnabled(True)
        done,value,error=results.get_nowait()
        if not current(): note.setText('会话已变化，请重新打开')
        elif error: note.setText('未完成 · '+error)
        else: done(value)
    timer.timeout.connect(poll)
    preview=[]
    def update():
        draft.hide()
        follow.hide()
        preview.clear()
        execute_button.setText('执行任务')
        mode=tool.currentText()
        scope='本会话后续 Word 附件' if docs and mode in (actions.LOCAL,actions.CLI) else '本会话相似消息'
        explain.setText('保存后用于'+scope+'。'+('DeepSeek CLI 可能把内容发送到云端，调用前会展示材料并确认。'
            if mode==actions.CLI else '本机处理，结果不会自动发送。'))
        use.setEnabled(False)
    def ready(result):
        tool.setCurrentText(result['tool'])
        goal.setText(result['goal'])
        why.setText(result['why'])
        update()
        note.setText('已匹配你教过的处理方式' if 'ids' in result else '可修改建议后保存，或直接执行本次任务')
    def save():
        if not current(): return
        state=boards.settings(d.store,i)
        try: actions.teach(state,selected,tool.currentText(),goal.text(),why.text())
        except ValueError as e:
            note.setText(str(e))
            return
        boards.save(d.store,i,state)
        d.composer.suggestions.pop(i,None)
        d.composer.select(d.store.chat(i))
        note.setText('已记住处理方式，仅本会话使用。不会自动外发。')
    def forget():
        if not current(): return
        state=boards.settings(d.store,i)
        rules=state.get('routes',[])
        kept=[r for r in rules if r['ids']!=ids]
        if len(kept)==len(rules):
            note.setText('此处没有直接保存的示范，请选中原教学消息再移除')
            return
        state['routes']=kept
        boards.save(d.store,i,state)
        d.composer.suggestions.pop(i,None)
        d.composer.select(d.store.chat(i))
        note.setText('已移除这条处理示范')
    def show(value):
        output.setPlainText(value)
        follow.setVisible(bool(value.strip()))
        use.setEnabled(bool(value.strip()))
        note.setText('结果仅供核对。放入回复框后仍需手动确认发送。')
    def material_ready(material,reviewed=False):
        output.setPlainText(material)
        if not material.strip():
            note.setText('没有可分析的文字，请查看原文件')
            return
        mode=tool.currentText()
        token=''
        if mode==actions.CLI:
            if not actions.cli():
                note.setText('未找到 dsh，请安装 DeepSeek Harness 或改选千问')
                return
            token=d.boards.token or cloud_key.load(d.store.home)
            if not token:
                note.setText('未配置 DeepSeek API 密钥。可在「我的分身 → DeepSeek 设置」配置，或改选千问 8B 分析材料。')
                return
            if not reviewed:
                preview.append(material)
                execute_button.setText('确认调用…')
                note.setText('请滚动核对材料，点击确认调用后再次确认是否交给 DeepSeek。')
                return
            if not confirm('调用 DeepSeek CLI',f'将任务和预览中的 {len(material)} 字材料交给 DeepSeek CLI，可能发送至云端并产生费用。继续？'):
                note.setText('已取消，材料未外发')
                return
        task=goal.text()
        note.setText('正在分析材料…')
        worker(lambda:actions.analyze(task,material,mode,token),show)
    def compose(result=''):
        try: job=lesson(d.store,i,ids[-1])
        except ValueError as e:
            note.setText(str(e))
            return
        task,reason=goal.text(),why.text()
        note.setText('参考本会话记忆拟稿…')
        def drafted(value):
            draft.setText(' '.join(value['text'].splitlines()))
            draft.show()
            use.setEnabled(bool(draft.text()))
            note.setText(value['reason'])
        worker(lambda:actions.compose(job,task,reason,text,result),drafted)
    def execute():
        if not current(): return
        draft.hide()
        follow.hide()
        mode=tool.currentText()
        use.setEnabled(False)
        if mode in (actions.PASS,actions.REVIEW):
            note.setText('已跳过，无需回复' if mode==actions.PASS else '请人工核对，未调用外部工具')
            return
        if not goal.text().strip():
            note.setText('请先填写要做的事')
            return
        if preview:
            execute_button.setText('执行任务')
            material_ready(preview.pop(),True)
        elif mode==actions.REPLY:
            compose()
        elif mode==actions.BOARD:
            job=boards.plan(d.store,i,True)
            if not job or not job['project']:
                note.setText('项目清单仅支持内部项目群，可改用千问分析材料')
                return
            batch=selected if len(ids)>1 else previous+selected
            job['images']=boards.image_paths(d.store,i,batch)
            note.setText('整理需求和完成依据…')
            def organize():
                items=[]
                for n in range(0,len(batch),12):
                    items=context_knowledge.analyze(items,batch[n:n+12],job,batch[max(0,n-3):n])
                return revisions.render(items)
            worker(organize,show)
        elif not docs: material_ready(text)
        else:
            files=[]
            for doc in docs:
                path=actions.attachment(d.store,i,doc)
                if not path:
                    chosen,_=QFileDialog.getOpenFileName(win,'选择本群附件 · '+doc,'','Word 文档 (*.docx)')
                    if not chosen: return
                    path=Path(chosen)
                    if path.name.casefold()!=doc.casefold():
                        note.setText('文件名与消息不一致，请核对附件')
                        return
                files.append((doc,path))
            note.setText('本机读取 Word 正文和内嵌图片文字…')
            worker(lambda:text+'\n'+'\n'.join(doc+'\n'+actions.doc_text(path) for doc,path in files),material_ready)
    def transfer():
        if not current() or d.composer.pending: return
        if d.composer.edit.text() and not confirm('已有草稿','替换回复框中的内容？'): return
        value=draft.text().strip() if not draft.isHidden() else output.toPlainText()
        if not value: return
        if '\n' in value:
            note.setText('多行结果请先选取需要回复的文字，再放入回复框')
            value=output.textCursor().selectedText()
            if not value or '\u2029' in value: return
        if not draft.isHidden():
            d.twin.transferred[i]=(ids[-1],selected[-1]['body'],value)
        d.composer.edit.setText(value)
        win.accept()
    button(bar,'记住处理方式',save)
    button(bar,'移除示范',forget)
    bar.addStretch()
    follow=button(bar,'根据结果拟回复',lambda:compose(output.toPlainText()))
    use=button(bar,'放入回复框',transfer)
    execute_button=button(bar,'执行任务',execute,True)
    button(bar,'关闭',win.reject)
    tool.currentTextChanged.connect(update)
    update()
    win.open()
    if suggested and ids==[suggested[0]] and selected[0]['body']==suggested[1]:
        ready(suggested[2])
        d.composer.suggestions.pop(i,None)
        d.composer.select(d.store.chat(i))
    else:
        worker(lambda:actions.plan(selected,previous,rules),ready)
    return win
