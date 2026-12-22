"""Per-account names for daily briefs. Only normalized records go to DeepSeek."""
import json
import re


def load(store):
    return json.loads(store.pref('brief_names','{}'))


def parse(text):
    names={}
    for number,line in enumerate(text.splitlines(),1):
        if not line.strip(): continue
        parts=re.split(r'[=＝]|→',line,maxsplit=1)
        if len(parts)==1:
            parts=re.split('就是|是',line,maxsplit=1)
        if len(parts)!=2 or not all(p.strip() for p in parts):
            raise ValueError(f'第 {number} 行请写成「微信备注或 ID = 简报称呼」')
        alias,name=(p.strip() for p in parts)
        if alias in ('我','待核对','未知','对方','系统') or alias==name:
            raise ValueError(f'第 {number} 行请填写具体且不同的原名和称呼')
        if alias in names and names[alias]!=name:
            raise ValueError(f'第 {number} 行的原名已有其他称呼，请核对')
        names[alias]=name
    if names.keys() & set(names.values()):
        raise ValueError('简报称呼不能同时作为原名，请直接填写最终称呼')
    return names


class BriefNames:
    def __init__(self,names):
        self.names=names
        # Protect longer aliases and already normalized names from partial matches.
        patterns=[]
        for word in sorted(names.keys() | set(names.values()),key=len,reverse=True):
            pattern=re.escape(word)
            if re.match(r'[a-zA-Z0-9_-]',word[0]): pattern=r'(?<![a-zA-Z0-9_-])'+pattern
            if re.match(r'[a-zA-Z0-9_-]',word[-1]): pattern+=r'(?![a-zA-Z0-9_-])'
            if word.isdecimal():
                # Bare numbers can be dates, amounts or measurements.
                pattern=r'(?<=[@＠])'+pattern
            elif len(word)==1:
                pattern=r'(?<!\w)'+pattern+r'(?!\w)'
            patterns.append(pattern)
        self.pattern=re.compile('|'.join(patterns)) if patterns else None

    def replace(self,text):
        if not self.pattern: return text
        return self.pattern.sub(lambda m:self.names.get(m[0],m[0]),text)

    def records(self,data):
        for row in data:
            chat=row['会话']
            if row.get('分类') in ('普通私聊','重要私聊'):
                chat=self.names.get(chat,chat)
            yield dict(row,会话=chat,发言人=self.names.get(row['发言人'],row['发言人']),
                       正文=self.replace(row['正文']))


def learn(parent,store):
    from PySide6.QtWidgets import QPlainTextEdit,QLineEdit,QTreeWidget,QTreeWidgetItem
    from desktop import dialog,panel,label,button
    win,layout=dialog(parent,'学习窗口 · DeepSeek 当日简报')
    win.resize(800,510)
    label(layout,'简报里怎么称呼他们？','heading')
    label(layout,'仅当前账号生效。生成当日简报时先在本地转换，再将转换后的材料发给 DeepSeek。')
    columns=panel(layout,True,stretch=1)
    left=panel(columns,stretch=2)
    search=QLineEdit()
    search.setPlaceholderText('搜索私聊备注或发言人')
    search.setClearButtonEnabled(True)
    left.addWidget(search)
    tree=QTreeWidget()
    tree.setHeaderLabels(['双击添加原名'])
    tree.setRootIsDecorated(False)
    tree.setAlternatingRowColors(True)
    left.addWidget(tree,1)
    rows=store.db.execute("""SELECT name FROM chats WHERE cat IN ('普通私聊','重要私聊')
        UNION SELECT DISTINCT author FROM visible_entries e JOIN chats c ON c.id=e.chat
        WHERE c.cat!='不监控' AND author NOT IN ('','我','待核对','未知','对方','系统')
        ORDER BY 1""")
    for name, in rows:
        QTreeWidgetItem(tree,[name])

    def filter_names(query):
        for i in range(tree.topLevelItemCount()):
            item=tree.topLevelItem(i)
            item.setHidden(query.casefold() not in item.text(0).casefold())
    search.textChanged.connect(filter_names)
    right=panel(columns,stretch=3)
    label(right,'微信备注或 ID = 简报称呼  ·  每行一条')
    editor=QPlainTextEdit()
    editor.setPlaceholderText('例如，同一个人可以有多个名字\n小王-设计 = 王明\nwxid_abc123 是 王明')
    editor.setPlainText('\n'.join(f'{a} = {n}' for a,n in load(store).items()))
    right.addWidget(editor,1)
    label(right,'直接改行可更正，删行可忘记。正文也会替换，请避免使用常用词。')

    def add(item):
        editor.appendPlainText(item.text(0)+' = ')
        editor.setFocus()
        editor.moveCursor(editor.textCursor().MoveOperation.End)
    tree.itemDoubleClicked.connect(add)
    actions=panel(layout,True)
    status=label(actions,'保存后重新生成简报即可生效。','sub',1)
    status.setWordWrap(True)

    def save():
        try: names=parse(editor.toPlainText())
        except ValueError as exc:
            status.setText(str(exc))
            return
        store.set('brief_names',json.dumps(names,ensure_ascii=False))
        win.accept()
    button(actions,'取消',win.reject)
    button(actions,'保存学习',save,True)
    win.open()
    return win
