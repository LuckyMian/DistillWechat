"""View and migrate reply examples without copying the account database."""
from PySide6.QtWidgets import QFileDialog,QListWidget,QPlainTextEdit,QLineEdit,QComboBox
from desktop import button,confirm,dialog,label,panel
import reply_library as library
import task_boards as boards


def open_library(parent,store,i,changed):
    name=store.chat(i)['name']
    win,layout=dialog(parent,'回复知识库 · '+name)
    win.resize(780,540)
    status=label(layout,'')
    status.setWordWrap(True)
    controls=panel(layout,True)
    scope=QComboBox()
    scope.addItems(['本会话教学','本机公开参考'])
    controls.addWidget(scope)
    search=QLineEdit()
    search.setPlaceholderText('搜索上下文、意图或回复')
    search.setClearButtonEnabled(True)
    controls.addWidget(search,1)
    items=QListWidget()
    layout.addWidget(items,1)
    detail=QPlainTextEdit()
    detail.setReadOnly(True)
    layout.addWidget(detail,1)
    saved=[]
    records=[]
    visible=[]
    def filter_items(*_):
        public=scope.currentIndex()==1
        remove_button.setEnabled(not public)
        key=search.text().strip().casefold()
        items.clear()
        visible[:]=[r for r in (records if public else saved) if key in str(r).casefold()]
        items.addItems([r['intent'] if public else r.get('condition') or r['reason'] for r in visible])
        items.setCurrentRow(len(visible)-1)
    def reload():
        saved[:]=boards.settings(store,i).get('reply_examples',[])
        records[:]=library.public_records()
        filter_items()
        status.setText(f'本会话教学 {len(saved)} 条 · 本机公开参考 {len(records)} 条。'
                       '优先使用你的教学。个人导出含勾选的原文，请妥善保管。')
    def view(n):
        if n<0:
            detail.clear()
            return
        r=visible[n]
        if scope.currentIndex()==1:
            detail.setPlainText(f"公开来源 · {r['source']} / {r['ref']}\n示例：{r['context']}\n"
                                f"意图：{r['intent']}\n建议：{r['strategy']}\n不适用：{r['avoid']}")
            return
        detail.setPlainText('\n'.join(a+'：'+b for a,b in r['sample'])+'\n\n教学：'+'\n'.join(r['turns'])
                           +'\n判断：'+r['reason']+'\n当时回复：'+(r['reply'] or '不回复'))
    def export(public=False):
        path,_=QFileDialog.getSaveFileName(win,'导出回复知识库',
            '公开对话参考.json' if public else '本会话教学.json','知识库 (*.json)')
        if not path: return
        try:
            count=library.export_file(path,None if public else saved,name)
            status.setText(f'已导出 {count} 条到 '+path)
        except (ValueError,OSError) as e: status.setText(str(e))
    def load():
        path,_=QFileDialog.getOpenFileName(win,'导入回复知识库','','知识库 (*.json)')
        if not path: return
        try:
            data=library.read_file(path)
            public=data['kind']=='public'
            target='本机公开参考（所有账号可用）' if public else f'当前会话「{name}」'
            if not confirm('合并知识库',f'将 {len(data["items"])} 条资料导入{target}？请只导入可信文件。'): return
            if public:
                count=library.merge_public(data['items'])
            else:
                state=boards.settings(store,i)
                count=library.merge_personal(state.setdefault('reply_examples',[]),data['items'])
                boards.save(store,i,state)
            reload()
            changed()
            status.setText(f'新增 {count} 条，已有内容已保留。')
        except (ValueError,OSError,RecursionError) as e: status.setText(str(e))
    def remove():
        n=items.currentRow()
        if n<0 or not confirm('移除教学','从本会话删除这条教学？'): return
        state=boards.settings(store,i)
        if visible[n] in state.get('reply_examples',[]):
            state['reply_examples'].remove(visible[n])
            boards.save(store,i,state)
            changed()
        reload()
    items.currentRowChanged.connect(view)
    bar=panel(layout,True)
    remove_button=button(bar,'移除所选',remove)
    scope.currentIndexChanged.connect(filter_items)
    search.textChanged.connect(filter_items)
    bar.addStretch()
    button(bar,'导出本会话教学',export)
    button(bar,'导出公开参考',lambda:export(True))
    button(bar,'导入知识库',load,True)
    reload()
    win.open()
    return win
