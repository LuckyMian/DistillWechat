import multiprocessing as mp
if __name__=='__main__':
    mp.freeze_support()

import sys, os, json, ctypes, time, queue, threading, traceback, tempfile
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog as fd, messagebox as mb, simpledialog
from ledger import Store, CATS, EXT, IMAGE_TYPES, now
from chat_media import marker_key
import vision
import autochat
import history_capture as history
from window_lease import Lease
import localai

BG='#F2F5F8'
INK='#162D43'
GREEN='#087B66'
MUTED='#50677A'
WHITE='#FFFFFF'

def label(p,s,size=10,color=INK,bold=False,**opts):
    return tk.Label(p,text=s,font=('Microsoft YaHei UI',size,'bold' if bold else 'normal'),bg=p['bg'],fg=color,**opts)

def row(p,bg=None,**pack):
    f=tk.Frame(p,bg=bg or p['bg'])
    f.pack(fill='x',**pack)
    return f

def button(p,s,fn,primary=False,side='left'):
    b=tk.Button(p,text=s,command=fn,bg=GREEN if primary else '#E5EDF3',fg=WHITE if primary else INK,
                activebackground='#BDDAD6',relief='flat',bd=0,padx=11,pady=6,cursor='hand2')
    b.pack(side=side,padx=(0,6))
    return b

def table(p,cols):
    f=tk.Frame(p,bg=WHITE)
    f.pack(fill='both',expand=True)
    t=ttk.Treeview(f,show='headings',columns=[a for a,b in cols],selectmode='browse')
    for a,b in cols:
        t.heading(a,text=a,anchor='w')
        t.column(a,width=b,minwidth=40,stretch=b>=180)
    scroll=ttk.Scrollbar(f,command=t.yview)
    t.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y')
    t.pack(fill='both',expand=True)
    return t

class Desk:
    def __init__(self,root,home,lease_factory=Lease):
        self.root=root
        self.store=Store(home)
        self.current=None
        self.running=self.busy=False
        self.capture=None
        self.lease_factory=lease_factory
        self.lease=None
        self.incoming=autochat.NewMessages()
        self.latest_notice=None
        self.unread=set()
        self.visited=set()
        self.requested=None
        self.history_progress=queue.Queue()
        self.generation=0
        self.events=queue.Queue()
        self.scanned={}
        self.reviewed={}
        root.title('DistillWechat   /   微信会话整理')
        root.geometry(f'{min(1180,root.winfo_screenwidth()-40)}x{min(760,root.winfo_screenheight()-95)}')
        root.minsize(960,620)
        root.configure(bg=BG)
        root.option_add('*Font',('Microsoft YaHei UI',10))
        style=ttk.Style()
        style.theme_use('clam')
        style.configure('Treeview',rowheight=34,background=WHITE,fieldbackground=WHITE,foreground=INK,borderwidth=0,font=('Microsoft YaHei UI',10))
        style.configure('Treeview.Heading',background='#EAF0F5',foreground=MUTED,relief='flat',padding=7)
        style.map('Treeview',background=[('selected','#CDECE4')],foreground=[('selected',INK)])
        style.configure('TNotebook',borderwidth=0,background=BG)
        style.configure('TNotebook.Tab',padding=(15,9),font=('Microsoft YaHei UI',10))
        style.map('TNotebook.Tab',background=[('selected',WHITE)],foreground=[('selected',GREEN)])
        bar=row(root,INK)
        label(bar,'DistillWechat',19,WHITE,True).pack(side='left',padx=(22,12),pady=14)
        label(bar,'微信会话整理    /    本机工作区',10,'#C4D4DF').pack(side='left')
        self.toggle=button(bar,'开始监控',self.switch,True,'right')
        self.view_wx=button(bar,'查看微信',lambda:self.lease and self.lease.show(),False,'right')
        self.view_wx.config(state='disabled')
        self.state=label(bar,'●  已暂停',10,'#A8E5D3')
        self.state.pack(side='right',padx=16)
        bottom=tk.Frame(root,bg=BG)
        bottom.pack(side='bottom',fill='x',padx=18,pady=8)
        self.note=label(bottom,'',9,MUTED)
        self.note.pack(side='left')
        label(bottom,'本地存储  ·  离线 OCR',9,GREEN).pack(side='right')
        side=tk.Frame(root,bg=WHITE,width=252)
        side.pack(side='left',fill='y',padx=(16,12),pady=(16,0))
        side.pack_propagate(False)
        top=row(side,padx=12,pady=14)
        label(top,'会话',14,INK,True).pack(side='left')
        button(top,'添加',self.add,False,'right')
        button(top,'识别微信',self.scan_list,True,'right')
        self.search=tk.StringVar()
        search=ttk.Entry(side,textvariable=self.search)
        search.pack(fill='x',padx=12,ipady=4)
        self.search.trace_add('write',lambda *_:self.refresh())
        label(side,'按名称搜索 · 点击分类可修改',9,MUTED).pack(anchor='w',padx=12,pady=(2,8))
        self.default=ttk.Combobox(side,values=CATS,state='readonly')
        self.default.set(self.store.pref('default',CATS[1]))
        self.default.pack(side='bottom',fill='x',padx=12,pady=(0,18))
        self.default.bind('<<ComboboxSelected>>',lambda _:self.store.set('default',self.default.get()))
        label(side,'新增会话默认分类',9,MUTED).pack(side='bottom',anchor='w',padx=12,pady=6)
        self.list=table(side,[('名称',138),('分类',86)])
        self.list.bind('<<TreeviewSelect>>',self.select)
        self.list.bind('<Button-1>',self.category_menu)
        main=tk.Frame(root,bg=BG)
        main.pack(fill='both',expand=True,padx=(0,16),pady=(16,0))
        heading=row(main,pady=(0,14))
        self.title=label(heading,'',16,INK,True)
        self.title.pack(side='left')
        self.cat=ttk.Combobox(heading,values=CATS,state='readonly',width=11)
        self.cat.pack(side='right',padx=4)
        self.cat.bind('<<ComboboxSelected>>',self.change)
        button(heading,'打印预览',lambda:os.startfile(self.store.printable(self.need())),False,'right')
        button(heading,'整理文档',self.report,False,'right')
        self.tabs=ttk.Notebook(main)
        self.tabs.pack(fill='both',expand=True)
        self.pages=[]
        for title in ['会话记录','全部待办','图片与附件','窗口采集','本地 AI','诊断']:
            f=tk.Frame(self.tabs,bg=WHITE,padx=16,pady=14)
            self.tabs.add(f,text=title)
            self.pages.append(f)
        log,tasks,assets,capture,ai,debug=self.pages
        actions=row(log,pady=(0,12))
        button(actions,'录入 / 粘贴',self.paste,True)
        button(actions,'导入 TXT',self.load)
        button(actions,'补采历史',self.request_history,True)
        button(actions,'标记完成 / 恢复',self.done)
        button(actions,'删除记录',self.remove)
        self.query=tk.StringVar()
        ttk.Entry(actions,textvariable=self.query,width=17).pack(side='right',ipady=4)
        label(actions,'搜索 ',9,MUTED).pack(side='right')
        self.query.trace_add('write',lambda *_:self.details())
        label(log,'从上到下按聊天顺序显示。「分组」为微信时间线索，「采」为采集时间。双击可核对。',9,MUTED).pack(anchor='w',pady=(0,8))
        self.entries=table(log,[('状态',58),('时间',166),('发言人',94),('分类',100),('时间线索',104),('内容',220)])
        self.entries.bind('<Double-1>',self.view)
        actions=row(tasks,pady=(0,12))
        button(actions,'完成所选',self.done,True)
        button(actions,'导出汇总',self.export)
        label(actions,'重要私聊优先  ·  双击查看原文',9,MUTED).pack(side='right')
        self.tasks=table(tasks,[('会话',130),('发言人',100),('事项',100),('时间线索',116),('内容',250)])
        self.tasks.bind('<Double-1>',self.view)
        actions=row(assets)
        button(actions,'归档图片 / 文件',self.attach,True)
        button(actions,'绑定专用目录',self.watch)
        button(actions,'解除绑定',lambda:self.folder(''))
        button(actions,'打开目录',self.open_folder)
        button(actions,'预览',self.view_asset)
        self.watchnote=label(assets,'',9,MUTED,wraplength=640,justify='left')
        self.watchnote.pack(anchor='w',pady=12)
        self.assets=table(assets,[('归档时间',154),('来源',135),('文件',320)])
        self.assets.bind('<Double-1>',self.view_asset)
        for tree in (self.entries,self.assets):
            tree.configure(show='tree headings')
            tree.column('#0',width=43,minwidth=40,stretch=False,anchor='center')
            tree.heading('#0',text='图')
        self.thumbnails={}
        label(capture,'自动识别微信会话',15,INK,True).pack(anchor='w')
        for line in ['监控中固定微信主窗口大小并禁止手动操作。「查看微信」可调到前面只读查看。',
                     '发现可见会话有新消息时自动切换，可能标为已读。暂停监控可恢复窗口和操作。']:
            label(capture,line,10,MUTED).pack(anchor='w',pady=5)
        self.patrol=tk.BooleanVar(value=False)
        tk.Checkbutton(capture,text='没有新消息时也逐个补采可见会话（每个会话一次）',
            variable=self.patrol,command=self.patrol_changed,bg=WHITE,fg=INK).pack(anchor='w',pady=5)
        a=row(capture,pady=16)
        button(a,'识别微信',self.scan_list,True)
        button(a,'高级：手动框选',self.calibrate)
        button(a,'清除手动设置',lambda:self.bind_conf(''))
        self.bound=label(capture,'',10,GREEN)
        self.bound.pack(anchor='w')
        self.pics=tk.BooleanVar(value=self.store.pref('preview','1')=='1')
        tk.Checkbutton(capture,text='提取图片和表情（所有监控会话，保存可见画面，动图仅截取静帧）',variable=self.pics,
                       command=self.picture_setting,bg=WHITE,fg=INK).pack(anchor='w',pady=12)
        a=row(capture)
        label(a,'采集间隔（秒）  ').pack(side='left')
        self.delay=ttk.Combobox(a,values=['2','3','5','10','20','30','60'],state='readonly',width=7)
        self.delay.set(self.store.pref('seconds','2'))
        self.delay.pack(side='left')
        self.delay.bind('<<ComboboxSelected>>',lambda _:self.store.set('seconds',self.delay.get()))
        label(a,'    补采上翻次数  ').pack(side='left')
        self.depth=ttk.Combobox(a,values=['0','3','6','12','24'],state='readonly',width=5)
        self.depth.set(self.store.pref('depth','6'))
        self.depth.pack(side='left')
        self.depth.bind('<<ComboboxSelected>>',lambda _:self.store.set('depth',self.depth.get()))
        self.discover=tk.BooleanVar(value=self.store.pref('auto_list','1')=='1')
        tk.Checkbutton(capture,text='启动时自动识别，监控时自动添加新会话（关闭后仅使用手动框选）',
            variable=self.discover,command=self.discovery_setting,bg=WHITE,fg=INK).pack(anchor='w',pady=8)
        label(capture,'文字识别可能误读、拆行或漏读，约定与截止时间请核对。',9,MUTED,wraplength=660,justify='left').pack(anchor='w')
        label(ai,'本地模型整理',15,INK,True).pack(anchor='w')
        label(ai,'可选功能。仅连接本机 127.0.0.1 的 Ollama 服务。请使用已下载的离线模型。\n摘要读取所选会话最近 60 条，视觉筛选仅处理已启用预览归档的项目群。',10,MUTED,justify='left').pack(anchor='w',pady=10)
        a=row(ai,pady=6)
        label(a,'模型名称   ').pack(side='left')
        self.model=ttk.Entry(a,width=26)
        self.model.insert(0,self.store.pref('model'))
        self.model.pack(side='left',padx=6,ipady=4)
        button(a,'保存设置',self.save_model)
        button(a,'生成当前摘要',self.summary,True)
        self.filter=tk.BooleanVar(value=self.store.pref('filter')=='1')
        tk.Checkbutton(ai,text='自动用视觉模型筛选项目预览图（需保存设置，模型失败时不保存该图）',
            variable=self.filter,bg=WHITE,fg=INK).pack(anchor='w',pady=6)
        label(ai,'AI 草稿需核对。生成后会写入当前会话的整理文档，新增记录后请重新生成。',9,MUTED).pack(anchor='w')
        self.ai_text=tk.Text(ai,wrap='word',relief='flat',bg=BG,fg=INK,padx=12,pady=12,state='disabled')
        self.ai_text.pack(fill='both',expand=True,pady=8)
        a=row(debug,pady=(0,10))
        button(a,'检测微信窗口',lambda:self.work(vision.find,lambda _:self.status('已核验微信进程、窗口类和句柄')),True)
        button(a,'单帧统计',lambda:self.work(lambda:frame_stats(self.capture),self.status))
        button(a,'离线自检',lambda:self.work(selftest,self.status))
        button(a,'打开数据目录',lambda:os.startfile(self.store.home))
        button(a,'载入示例',self.demo)
        label(debug,'诊断日志仅在本次运行中保留，不记录聊天正文。数据目录包含明文记录和附件。',9,MUTED,wraplength=680).pack(anchor='w',pady=6)
        tools=row(debug,pady=(0,10))
        button(tools,'使用说明',self.guide)
        button(tools,'备份到 ZIP',self.backup)
        button(tools,'移除所选会话',self.forget)
        self.console=tk.Text(debug,bg=INK,fg='#CEE9E6',padx=14,pady=14,relief='flat',state='disabled')
        self.console.pack(fill='both',expand=True)
        root.report_callback_exception=lambda t,e,b:self.error(e)
        self.refresh()
        self.status('开始监控将锁定微信主窗口并自动切换新消息，可能标为已读。暂停监控可解锁。')
        root.after(100,self.pump)
        root.after(500,self.tick)

    def guide(self):
        mb.showinfo('DistillWechat · 使用说明',
            '① 启动时自动识别微信可见会话。点击左侧分类即可修改。不监控会话不会整理正文。\n\n'
            '② 粘贴文字或导入 TXT。支持“2026-12-20 15:20 小林：明天开会”。双击记录可修正。\n\n'
            '③ 开始监控后自动匹配当前标题和消息区，微信主窗口会被锁定并调整尺寸，自动切换可能标为已读。「查看微信」只读查看，暂停即可恢复操作。\n\n'
            '④ 图片、表情快照可在「图片与附件」中双击查看并另存。动图仅捕获静帧，已下载原件可单独导入。\n\n'
            '⑤ 整理文档为自动生成的 Markdown，手工编辑前请另存。打印预览在浏览器打开，可打印成 PDF。\n\n'
            '⑥ 本地 AI 需另配 Ollama 模型。离线要点和 OCR 无需该服务。退出软件会停止监控。')

    def backup(self):
        import zipfile
        if self.running or self.busy: raise ValueError('请先暂停监控并等待当前任务结束')
        name=fd.asksaveasfilename(initialfile='DistillWechat备份-'+now()[:10]+'.zip',defaultextension='.zip')
        if not name: return
        dst=Path(name).resolve()
        home=self.store.home
        if dst.is_relative_to(home.resolve()): raise ValueError('请选择数据目录之外的位置')
        if dst.exists(): raise ValueError('请使用新文件名，避免覆盖旧备份')
        if not mb.askyesno('明文备份','将包含所有会话、设置和归档附件。请保存在可信位置。继续？'): return
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            db=sqlite3.connect(Path(tmp)/'local.db')
            try: self.store.db.backup(db)
            finally: db.close()
            with zipfile.ZipFile(dst,'x',zipfile.ZIP_DEFLATED) as z:
                z.write(Path(tmp)/'local.db','local.db')
                for p in home.rglob('*'):
                    if p.is_file() and not p.is_symlink() and p.relative_to(home).parts[0].isdigit() and p.suffix not in ('.tmp','.part'):
                        z.write(p,p.relative_to(home))
        self.status('已完成本机备份，包含明文记录和归档文件')

    def forget(self):
        if self.running or self.busy: raise ValueError('请先暂停监控并等待当前任务结束')
        i=self.current
        if not i: raise ValueError('请选择会话')
        c=self.store.chat(i)
        if not mb.askyesno('移除会话',f"删除「{c['name']}」的本地记录、设置、报告和归档副本？不会改动微信和原文件。此操作不能撤销。",default='no'): return
        self.store.forget(i)
        self.refresh()
        self.status('已移除本地会话。若启用自动发现，同一标题可能重新登记。')

    def status(self,msg):
        self.note.config(text=str(msg)[:86])
        self.console.config(state='normal')
        self.console.insert('end',now()+'   '+str(msg)+'\n')
        if int(self.console.index('end').split('.')[0])>300: self.console.delete('1.0','50.0')
        self.console.see('end')
        self.console.config(state='disabled')

    def error(self,e):
        self.status('操作失败 · '+type(e).__name__)
        mb.showerror('未完成',str(e)[:300])

    def refresh(self):
        self.list.delete(*self.list.get_children())
        for c in self.store.db.execute('SELECT * FROM chats ORDER BY name'):
            if self.search.get().lower() in (c['name']+c['cat']).lower():
                mark='● ' if c['id'] in self.unread and c['cat']!=CATS[-1] else ''
                self.list.insert('','end',iid=str(c['id']),values=(mark+c['name'],c['cat']))
        ids=self.list.get_children()
        if str(self.current) not in ids: self.current=int(ids[0]) if ids else None
        if self.current:
            self.list.selection_set(str(self.current))
            self.list.see(str(self.current))
        self.details()

    def select(self,_):
        if self.list.selection():
            i=int(self.list.selection()[0])
            if self.current!=i:
                self.current=i
                self.query.set('')

    def details(self):
        c=self.store.chat(self.current)
        self.ai_text.config(state='normal')
        self.ai_text.delete('1.0','end')
        if c and c['cat']!=CATS[-1]:
            from digest_report import key_points,line
            points=key_points(self.store.rows(self.current),c['cat']==CATS[0])
            text=self.store.pref('summary'+str(self.current)) or '尚未生成模型摘要'
            if points: text+='\n\n离线要点（原文摘录）\n\n'+'\n\n'.join(line(r) for r in points)
            self.ai_text.insert('1.0',text)
        self.ai_text.config(state='disabled')
        self.title.config(text=c['name'][:13] if c else '等待识别微信')
        self.cat.set(c['cat'] if c else '')
        self.cat.config(state='readonly' if c else 'disabled')
        selected=self.entries.selection()
        view=self.entries.yview()
        for t in [self.entries,self.tasks,self.assets]: t.delete(*t.get_children())
        self.bound.config(text='自动识别已启用 · 无需框选' if self.discover.get() else
                          ('已手动绑定' if c and c['config'] else '手动模式 · 未绑定'))
        self.watchnote.config(text='双击图片或表情预览并另存。项目群可额外绑定专用目录，自动复制已有及新增文件。\n'+(c['folder'] if c and c['folder'] else '未绑定目录'))
        if c and c['cat']!=CATS[-1]:
            for r in self.store.rows(self.current):
                if self.query.get().lower() in (r['body']+r['tags']+r['author']).lower():
                    state='摘要' if r['source'].startswith('列表摘要') else '分组' if '微信分组时间' in r['source'] else '·'
                    if marker_key(r['body']): state=r['body'][1:3]
                    stamp=('采 ' if '采集时间' in r['source'] else '')+r['stamp']
                    self.entries.insert('','end',iid=str(r['id']),values=('完成' if r['done'] else state,stamp,r['author'],r['tags'],r['due'],r['body']))
            if selected and self.entries.exists(selected[0]):
                self.entries.selection_set(selected[0])
                self.entries.see(selected[0])
            elif view and view[-1]<.999:
                self.entries.yview_moveto(view[0])
            elif self.entries.get_children():
                self.entries.see(self.entries.get_children()[-1])
            files=self.store.files(self.current)
            recent={f['key'][:12] for f in files[:150]}
            self.thumbnails={key:pic for key,pic in self.thumbnails.items() if key in recent}
            for f in files:
                key=f['key'][:12]
                if key in recent and '快照' in f['source'] and key not in self.thumbnails:
                    from PIL import Image,ImageTk
                    try:
                        with Image.open(self.store.directory(self.current)/f['path']) as img:
                            img.thumbnail((30,30))
                            self.thumbnails[key]=ImageTk.PhotoImage(img)
                    except OSError: pass
                self.assets.insert('','end',iid=str(f['id']),image=self.thumbnails.get(key,''),
                                   values=(f['stamp'],f['source'],Path(f['path']).name[13:]))
            for item in self.entries.get_children():
                key=marker_key(self.entries.set(item,'内容'))
                if key in self.thumbnails: self.entries.item(item,image=self.thumbnails[key])
        else: self.thumbnails.clear()
        for r in self.store.db.execute("""SELECT e.*,c.name FROM entries e JOIN chats c ON e.chat=c.id
            WHERE c.cat!='不监控' AND done=0 AND (tags LIKE '%催办%' OR tags LIKE '%约定%' OR tags LIKE '%待办%' OR tags LIKE '%修改%' OR tags LIKE '%风险%')
            ORDER BY c.cat='重要私聊' DESC,stamp DESC"""):
            self.tasks.insert('','end',iid=str(r['id']),values=(r['name'],r['author'],r['tags'],r['due'],r['body']))

    def need(self,project=False):
        c=self.store.chat(self.current)
        if not c or c['cat']==CATS[-1]: raise ValueError('请先选择允许监控的会话')
        if project and c['cat']!=CATS[0]: raise ValueError('请先选择项目群')
        return self.current

    def add(self):
        name=simpledialog.askstring('添加会话','会话名称（建议与微信标题一致）')
        if name and name.strip():
            i=self.store.add(name)
            self.search.set('')
            self.current=i
            self.refresh()

    def category_menu(self,event):
        item=self.list.identify_row(event.y)
        if not item or self.list.identify_column(event.x)!='#2': return
        self.list.selection_set(item)
        self.select(None)
        menu=tk.Menu(self.root,tearoff=False)
        def choose(cat):
            self.current=int(item)
            self.cat.set(cat)
            self.change(None)
        for cat in CATS:
            menu.add_command(label=cat,command=lambda cat=cat:choose(cat))
        try: menu.tk_popup(event.x_root,event.y_root)
        finally: menu.grab_release()
        return 'break'

    def change(self,_):
        i=self.current
        cat=self.cat.get()
        self.generation+=1
        self.store.category(i,cat)
        self.store.set('summary'+str(i),'')
        if cat==CATS[-1]:
            self.bind_conf('')
            self.status('已停止该会话采集，历史数据仍保留在本地')
        else: self.store.report(i)
        self.refresh()

    def paste(self):
        i=self.need()
        w=tk.Toplevel(self.root)
        w.title('录入到 '+self.store.chat(i)['name'])
        w.config(bg=WHITE,padx=18,pady=18)
        label(w,'每行一条，例如  2026-12-20 14:30 小林：明天下午三点开会').pack(anchor='w')
        t=tk.Text(w,width=65,height=14,undo=True)
        t.pack(pady=14)
        def save():
            self.ingest(i,t.get('1.0','end'))
            w.destroy()
        button(w,'保存并整理',save,True)
        w.grab_set()
        t.focus_set()

    def load(self):
        i=self.need()
        p=fd.askopenfilename(filetypes=[('聊天文本','*.txt *.md')])
        if p:
            try: text=Path(p).read_text(encoding='utf-8-sig')
            except UnicodeDecodeError: text=Path(p).read_text(encoding='gb18030')
            self.ingest(i,text,'导入')

    def ingest(self,i,text,src='手动'):
        n=self.store.ingest(i,text,src)
        self.store.report(i)
        self.details()
        self.status(f'新增 {n} 条，已跳过重复或空白内容')

    def selected(self):
        t=self.tasks if self.tabs.index('current')==1 else self.entries
        if not t.selection(): raise ValueError('请先选择一条记录')
        return self.store.db.execute('SELECT * FROM entries WHERE id=?',(t.selection()[0],)).fetchone()

    def view(self,_):
        r=self.selected()
        media=self.store.linked_media(r['chat'],r['body'])
        if media: return self.preview_image(media)
        w=tk.Toplevel(self.root)
        w.title('记录 #'+str(r['id'])+' · '+self.store.chat(r['chat'])['name'])
        w.config(bg=WHITE,padx=18,pady=18)
        label(w,'来源  '+r['source']+'    /    '+r['tags'],10,MUTED).pack(anchor='w')
        fields=[]
        for labeltext,key in [('发言人','author'),('记录时间','stamp'),('时间线索或确认的截止日期','due'),('正文','body')]:
            label(w,labeltext).pack(anchor='w',pady=(8,3))
            field=ttk.Entry(w,width=62)
            field.insert(0,r[key])
            field.pack(ipady=4)
            fields.append(field)
        label(w,'事项分类（保存后以人工标记为准）').pack(anchor='w',pady=(8,3))
        tag=ttk.Combobox(w,values=['修改','进度','风险','约定','催办','待办','记录'],state='readonly')
        tag.set(r['tags'])
        tag.pack(anchor='w',pady=(0,14))
        def save():
            vals=[f.get().strip() for f in fields]
            if not vals[-1]: raise ValueError('正文不能为空')
            with self.store.db:
                self.store.db.execute("UPDATE entries SET author=?,stamp=?,due=?,body=?,tags=?,source='人工核对',display_order=NULL WHERE id=?",(*vals,tag.get(),r['id']))
            self.generation+=1
            self.store.set('summary'+str(r['chat']),'')
            self.store.report(r['chat'])
            self.details()
            w.destroy()
        button(w,'保存修正',save,True)
        button(w,'关闭',w.destroy)
        w.grab_set()

    def done(self):
        r=self.selected()
        with self.store.db: self.store.db.execute('UPDATE entries SET done=1-done WHERE id=?',(r['id'],))
        self.store.report(r['chat'])
        self.details()

    def remove(self):
        r=self.selected()
        if mb.askyesno('确认删除','从本地记录和自动整理文档中删除所选内容？'):
            with self.store.db: self.store.db.execute('DELETE FROM entries WHERE id=?',(r['id'],))
            self.store.set('summary'+str(r['chat']),'')
            self.generation+=1
            self.store.report(r['chat'])
            self.details()

    def export(self):
        dest=fd.asksaveasfilename(initialfile='待办汇总.txt',defaultextension='.txt')
        if dest:
            lines=[]
            for k in self.tasks.get_children():
                r=self.store.db.execute('SELECT * FROM entries WHERE id=?',(k,)).fetchone()
                lines.append(' · '.join([r['stamp'],r['source']]+list(map(str,self.tasks.item(k,'values')))))
            Path(dest).write_text('\n'.join(lines),encoding='utf-8-sig')
            self.status('已导出待办汇总')

    def report(self):
        path=self.store.report(self.need())
        import subprocess
        subprocess.Popen(['notepad.exe',str(path)])

    def open_folder(self):
        i=self.need()
        self.store.report(i)
        os.startfile(self.store.directory(i))

    def attach(self):
        i=self.need()
        types=[('图片与表情','*.gif *.png *.jpg *.jpeg *.webp *.bmp')]
        if self.store.chat(i)['cat']==CATS[0]: types.insert(0,('全部文件','*.*'))
        paths=fd.askopenfilenames(filetypes=types)
        if paths: self.copy_files(i,paths,'手动原件')

    def view_asset(self,_=None):
        i=self.need()
        selection=self.assets.selection()
        if not selection: raise ValueError('请先选择一张图片或表情')
        item=self.store.db.execute('SELECT * FROM assets WHERE chat=? AND id=?',(i,selection[0])).fetchone()
        if item: self.preview_image(item)

    def preview_image(self,item):
        from PIL import Image,ImageTk
        import shutil
        folder=self.store.directory(item['chat']).resolve()
        path=(folder/item['path']).resolve()
        if not path.is_relative_to(folder) or path.suffix.lower() not in IMAGE_TYPES:
            raise ValueError('仅支持图片预览，其他文件请在归档目录中查看')
        with Image.open(path) as image:
            size=image.size
            image.thumbnail((int(self.root.winfo_screenwidth()*.75),int(self.root.winfo_screenheight()*.68)))
            photo=ImageTk.PhotoImage(image.convert('RGBA'))
        w=tk.Toplevel(self.root)
        w.title(item['source']+' · '+item['stamp'])
        w.config(bg=WHITE,padx=18,pady=16)
        label(w,f'{item["source"]}    {size[0]} × {size[1]}    {item["stamp"]}',10,MUTED).pack(pady=(0,12))
        viewer=tk.Label(w,image=photo,bg=BG)
        viewer.photo=photo
        viewer.pack()
        def save():
            dest=fd.asksaveasfilename(parent=w,initialfile=path.name[13:],defaultextension=path.suffix,
                                      filetypes=[('图片','*'+path.suffix)])
            if dest and Path(dest).resolve()!=path: shutil.copyfile(path,dest)
        a=row(w,pady=(14,0))
        button(a,'另存为',save,True)
        button(a,'打开所在目录',lambda:os.startfile(path.parent))
        button(a,'关闭',w.destroy)
        w.bind('<Escape>',lambda _:w.destroy())

    def copy_files(self,i,paths,src):
        home=self.store.home
        def copy():
            store=Store(home)
            try: return sum(store.archive(i,p,src) for p in paths)
            finally: store.db.close()
        def finish(n):
            self.store.report(i)
            self.details()
            self.status(f'归档 {n} 个文件，跳过重复或不支持的格式')
        self.work(copy,finish)

    def watch(self):
        self.need(True)
        p=fd.askdirectory()
        if not p: return
        path=Path(p).resolve()
        if path.is_relative_to(self.store.home) or str(path).startswith('\\\\'):
            raise ValueError('请选择数据目录以外的本地专用目录')
        if mb.askyesno('自动归档','开始监控后将复制此目录第一层的所有支持文件，包括已有文件。确认目录只含此项目资料？'):
            self.folder(str(path))

    def folder(self,path):
        i=self.need(True)
        with self.store.db:
            self.store.db.execute('UPDATE chats SET folder=? WHERE id=?',(path,i))
        self.scanned.clear()
        self.details()

    def picture_setting(self):
        self.store.set('preview',str(int(self.pics.get())))
        self.generation+=1

    def discovery_setting(self):
        self.generation+=1
        self.store.set('auto_list',str(int(self.discover.get())))
        self.details()

    def scan_list(self, startup=False):
        if startup and (self.busy or self.running or not self.discover.get()): return
        if self.busy:
            self.status('正在识别，请稍候')
            return
        def scan():
            try: return autochat.scan(vision.grab(self.capture))
            except Exception as e: return str(e) if isinstance(e,RuntimeError) else type(e).__name__
        def finish(data):
            if isinstance(data,str):
                self.status(data+' · 可点击「识别微信」重试')
                return
            names,title,_=data
            if not names:
                self.status('未识别到会话，请在微信中显示聊天列表后重试')
                return
            n=autochat.sync(self.store,names,title)
            self.refresh()
            self.status(f'识别到 {len(names)} 个可见会话，新增或补全 {n} 个 · 点击左侧分类即可修改')
        self.work(scan,finish)
        self.status('正在识别微信会话名称…')

    def save_model(self):
        model=self.model.get().strip()
        if self.filter.get() and not model: raise ValueError('请填写已安装的视觉模型名称')
        self.generation+=1
        self.store.set('model',model)
        self.store.set('filter',str(int(self.filter.get())))
        self.status('本地模型设置已保存')

    def summary(self):
        i=self.need()
        rows=self.store.rows(i)
        if not rows: raise ValueError('请先录入聊天内容')
        cat=self.store.chat(i)['cat']
        model=self.model.get()
        gen=self.generation
        def finish(text):
            if gen!=self.generation: return
            self.store.set('summary'+str(i),now()+'  ·  '+model+'\n\n'+text)
            self.store.report(i)
            self.details()
            self.status('已生成 AI 草稿，请核对原文')
        self.work(lambda:localai.summarize(model,cat,rows),finish)

    def bind_conf(self,val):
        self.generation+=1
        with self.store.db:
            self.store.db.execute('UPDATE chats SET config=? WHERE id=?',(val,self.current))
        self.details()

    def calibrate(self):
        if self.discover.get():
            self.status('自动模式无需框选。若要使用手动模式，请先关闭自动识别。')
            return
        i=self.need()
        if self.running: self.switch()
        self.work(vision.grab,lambda img:self.boxes(i,img) if self.current==i else None)

    def boxes(self,i,img):
        from PIL import Image,ImageTk
        h,w=img.shape[:2]
        win=tk.Toplevel(self.root)
        win.title('本机临时预览 · 不保存截图')
        win.configure(bg=WHITE)
        win.grab_set()
        ratio=min(1,(win.winfo_screenwidth()-100)/w,(win.winfo_screenheight()-220)/h)
        photo=ImageTk.PhotoImage(Image.fromarray(img[:,:,::-1]).resize((int(w*ratio),int(h*ratio))))
        msg=label(win,'第 1 步   拖框选中完整聊天标题，避开图标。',11,GREEN,True)
        msg.pack(pady=10)
        cv=tk.Canvas(win,width=photo.width(),height=photo.height(),highlightthickness=0)
        cv.pack()
        cv.photo=photo
        cv.create_image(0,0,image=photo,anchor='nw')
        boxes=[]
        def start(e):
            if len(boxes)==2: return
            cv.start=(e.x,e.y)
            cv.rect=cv.create_rectangle(e.x,e.y,e.x,e.y,outline='#0ABC91' if not boxes else '#FB6336',width=3,tags='rect')
        def drag(e):
            if getattr(cv,'start',None): cv.coords(cv.rect,*cv.start,e.x,e.y)
        def end(e):
            if not getattr(cv,'start',None): return
            x,y=cv.start
            cv.start=None
            l,r=sorted([x,e.x]); t,b=sorted([y,e.y])
            box=[max(0,int(l/ratio)),max(0,int(t/ratio)),min(w,int(r/ratio)),min(h,int(b/ratio))]
            if box[2]-box[0]<25 or box[3]-box[1]<14: cv.delete(cv.rect);return
            boxes.append(box)
            msg.config(text='第 2 步   拖框选中消息区，避开输入框。' if len(boxes)==1 else '请检查两个区域并确认绑定。')
        cv.bind('<Button-1>',start)
        cv.bind('<B1-Motion>',drag)
        cv.bind('<ButtonRelease-1>',end)
        def reset():
            boxes.clear()
            cv.delete('rect')
            msg.config(text='第 1 步   拖框选中完整聊天标题')
        def save():
            if len(boxes)!=2: return
            head,body=boxes
            win.destroy()
            def finish(token):
                if self.current!=i or self.need()!=i: return
                if not token: raise ValueError('标题识别不清，请重新框选')
                for c in self.store.db.execute("SELECT * FROM chats WHERE config!=''"):
                    if c['id']!=i and json.loads(c['config'])['token']==token: raise ValueError('该标题已绑定其他会话')
                if mb.askyesno('核对标题',f"识别标题为「{token}」\n绑定到「{self.store.chat(i)['name']}」？请确认完整且唯一。"):
                    self.bind_conf(json.dumps(dict(head=head,body=body,size=[w,h],token=token)))
                    self.status('已绑定窗口区域，可以开始监控')
            self.work(lambda:vision.title(img,head),finish)
        a=row(win,pady=10)
        button(a,'识别并确认',save,True)
        button(a,'重选',reset)
        button(a,'取消',win.destroy)

    def work(self,fn,callback):
        if self.busy: raise ValueError('后台正在处理，请稍后重试')
        self.busy=True
        self.status('正在本机处理…')
        def run():
            try: self.events.put((callback,fn(),None))
            except Exception as e: self.events.put((callback,None,e))
        threading.Thread(target=run,daemon=True).start()

    def pump(self):
        self.root.after(120,self.pump)
        while not self.history_progress.empty():
            gen,text=self.history_progress.get_nowait()
            if gen==self.generation: self.note.config(text=text)
        try: callback,result,err=self.events.get_nowait()
        except queue.Empty: return
        self.busy=False
        if err:
            if self.running: self.status('本轮跳过 · '+(str(err) if isinstance(err,RuntimeError) else type(err).__name__))
            else: self.error(err)
        else: callback(result)

    def switch(self):
        if not self.running and not self.discover.get() and not self.store.db.execute("SELECT 1 FROM chats WHERE cat!='不监控' AND (config!='' OR folder!='')").fetchone():
            self.tabs.select(3)
            raise ValueError('请先绑定窗口区域或项目专用目录')
        self.generation+=1
        if not self.running:
            self.lease=self.lease_factory()
            self.incoming=autochat.NewMessages()
            self.latest_notice=None
            self.visited.clear()
            self.capture=vision.PersistentCapture()
            self.running=True
        else:
            self.running=False
            lease,self.lease=self.lease,None
            if lease: lease.close()
            session,self.capture=self.capture,None
            if session: threading.Thread(target=session.close,daemon=True).start()
        if not self.running:
            self.requested=None
            self.unread.clear()
            self.refresh()
        self.view_wx.config(state='normal' if self.lease else 'disabled')
        self.toggle.config(text='暂停监控' if self.running else '开始监控')
        self.state.config(text='●  微信只读 · 监控中' if self.running else '●  已暂停')
        self.next=0
        self.status('监控已启动' if self.running else '监控已暂停，已启动的文件复制可能继续完成')

    def patrol_changed(self):
        self.generation+=1
        self.visited.clear()
        self.status('已开启额外历史补采' if self.patrol.get() else '仅自动处理新消息')

    def request_history(self):
        i=self.need()
        if not mb.askokcancel('补采所选聊天','可能将微信带到前台。将在微信中打开所选会话并向上翻页，可能改变已读状态。请暂时不要操作键鼠。继续？'):
            return
        self.requested=i
        self.status('已排队，当前任务结束后自动补采')

    def review_clips(self,clips,model,gen):
        if not model: return clips,False
        kept=[]
        failed=False
        requests=0
        for clip in clips:
            if self.generation!=gen: break
            if clip.kind=='表情':
                kept.append(clip)
                continue
            key=(model,clip.marker)
            if key not in self.reviewed:
                if failed or requests>=5:
                    failed=True
                    continue
                requests+=1
                try: self.reviewed[key]=localai.relevant(model,clip.data)
                except Exception:
                    failed=True
                    continue
            if self.reviewed[key]: kept.append(clip)
        return kept,failed

    def backfill(self,i,automatic,newest=False):
        chat=self.store.chat(i)
        if not chat or chat['cat']==CATS[-1]: return
        name=chat['name']
        gen=self.generation
        steps=max(0,min(24,int(self.depth.get())))
        session=self.capture
        lease=self.lease
        media={} if self.pics.get() else None
        model=self.store.pref('model') if chat['cat']==CATS[0] and self.store.pref('filter')=='1' else ''
        self.visited.add(i)
        def update(text):
            self.history_progress.put((gen,text))
        def run():
            if automatic and not lease: raise RuntimeError('未接管微信，跳过自动补采')
            stream=session or vision.PersistentCapture()
            try:
                driver=history.Driver(lambda:self.generation==gen,automatic)
                driver.lease=lease
                driver.capture=stream
                data=history.collect(name,driver,steps,update,newest,media)
                clips,failed=self.review_clips(list((media or {}).values()),model,gen)
                return (*data,clips,failed)
            finally:
                if session is None: stream.close()
        def finish(data):
            if gen!=self.generation: return
            text,pages,state,clips,failed=data
            count,saved=self.store.store_capture(i,text,clips,bool(model))
            if count or saved:
                self.store.report(i)
                self.details()
            if failed: state+=' · 视觉筛选失败，已跳过未审核图片'
            self.status(f'历史补采 · {pages} 帧 · 新增或更新 {count} 条 · 图片表情 {saved} 个 · {state}')
            self.next=time.monotonic()+2
        self.work(run,finish)
        self.status('正在切换并读取新消息' if newest else '正在补采微信历史消息')

    def tick(self):
        self.root.after(600,self.tick)
        if self.running and self.lease and not self.lease.pulse():
            self.switch()
            self.status('微信窗口已变化或接管失效，监控已暂停')
            return
        if self.requested and not self.busy:
            target=self.requested
            self.requested=None
            self.backfill(target,False)
            return
        if not self.running or self.busy or time.monotonic()<self.next: return
        self.next=time.monotonic()+int(self.delay.get())
        gen=self.generation
        configs=[]
        folders=[]
        discover=self.discover.get()
        session=self.capture
        default=self.default.get()
        notices=[]
        chats=[tuple(r) for r in self.store.db.execute('SELECT id,name,cat FROM chats')]
        allow_pics=self.pics.get()
        model=self.store.pref('model') if self.store.pref('filter')=='1' else ''
        for c in self.store.db.execute("SELECT * FROM chats WHERE cat!='不监控'"):
            if c['config']: configs.append((c['id'],json.loads(c['config']),allow_pics))
            if c['folder'] and c['cat']==CATS[0]: folders.append((c['id'],c['folder']))
        home=self.store.home
        def run():
            copied=set()
            warnings=0
            ai_failed=False
            db=Store(home)
            try:
                for i,folder in folders:
                    try:
                        for p in Path(folder).iterdir():
                            if self.generation!=gen: break
                            if not p.is_file() or p.is_symlink() or p.suffix.lower() not in EXT or p.name.startswith('~'): continue
                            stat=p.stat()
                            key=(i,p,stat.st_mtime_ns,stat.st_size)
                            if time.time()-stat.st_mtime<5 or key in self.scanned: continue
                            if db.archive(i,p,'专用目录'): copied.add(i)
                            self.scanned[key]=True
                    except OSError: warnings+=1
            finally: db.db.close()
            result=None
            names=[]
            previews,unread=[],[]
            title=''
            msg='目录扫描完成'
            if (configs or discover) and gen==self.generation:
                try:
                    frame=vision.grab(session)
                    if discover:
                        names,title,box,previews,unread=autochat.monitor(frame,chats,default)
                        target=autochat.resolve(names,title,chats)
                        if not title: msg='未识别到完整聊天标题，请检查微信是否打开聊天'
                        elif any(autochat.matches(name,title) and cat==CATS[-1] for _,name,cat in chats):
                            msg='当前聊天已设为不监控，跳过正文'
                        else: msg='聊天标题未唯一匹配，请检查名称或重名会话'
                        if target and box and gen==self.generation:
                            result=vision.messages(frame,target[0],box,allow_pics,
                                                   scale=autochat.layout(frame)[3],notices=notices)
                        elif target: msg='已匹配标题，未定位输入区边界，跳过正文'
                    else:
                        result=vision.analyze(frame,configs)
                        msg='尺寸或标题未匹配，已跳过'
                    if result and model and any(cid==result[0] and cat==CATS[0] for cid,_,cat in chats):
                        i,text,pics=result
                        pics,ai_failed=self.review_clips(pics,model,gen)
                        result=(i,text,pics)
                except Exception as e: msg=str(e) if isinstance(e,RuntimeError) else type(e).__name__
            return result,copied,warnings,msg,names,title,ai_failed,previews,unread
        def finish(data):
            result,copied,warnings,msg,names,title,ai_failed,previews,unread=data
            if gen!=self.generation: return
            added=autochat.sync(self.store,names,title)
            index={vision.normalize(r['name']):r['id'] for r in self.store.db.execute("SELECT id,name FROM chats WHERE cat!='不监控'")}
            marked={i or index.get(vision.normalize(name)) for i,name in unread}
            marked.discard(None)
            if added or marked!=self.unread:
                self.unread=marked
                self.refresh()
            if added:
                msg=f'新增或补全 {added} 个会话 · 下一轮自动匹配'
            summaries=0
            for i,name,badge,body in previews:
                i=i or index.get(vision.normalize(name))
                if not i or vision.is_counter(body): continue
                source='列表摘要 · 未读标记' if badge else '列表摘要'
                if self.store.ingest(i,body,source):
                    summaries+=1
                    copied.add(i)
            if self.generation==gen and result:
                i,text,pics=result
                count,n=self.store.store_capture(i,text,pics,bool(model and self.store.chat(i)['cat']==CATS[0]))
                if n or count: copied.add(i)
                total=len(text) if isinstance(text,list) else len(text.splitlines())
                where='已选会话' if i==self.current else '其他会话'
                msg=f'{where} · 识别 {total} 条 · 新增或更新 {count} 条 · 图片表情 {n} 个'
            for i in copied: self.store.report(i)
            if copied: self.details()
            if ai_failed: msg+=' · 视觉模型失败，已跳过未审核图片'
            self.status(f'疑似未读 {len(marked)} · 新摘要 {summaries} · {msg} · 目录异常 {warnings}')
            if discover and self.lease and names and not self.requested:
                known=[tuple(r) for r in self.store.db.execute('SELECT id,name,cat FROM chats')]
                incoming=self.incoming.update(names,title,known,previews,unread)
                notice=(result[0],notices[-1]) if notices and result else None
                if incoming: self.backfill(incoming[0],True,newest=True)
                elif notice and notice!=self.latest_notice:
                    self.latest_notice=notice
                    self.backfill(notice[0],True,newest=True)
                elif self.patrol.get():
                    target=history.choose(names,title,known,self.visited)
                    if target: self.backfill(target[0],True)
                if not notice: self.latest_notice=None
        self.work(run,finish)

    def demo(self):
        for name,cat,text in DEMO:
            i=self.store.add(name,cat)
            self.store.ingest(i,text,'模拟数据')
            self.store.report(i)
        self.search.set('')
        self.current=self.store.add(DEMO[0][0])
        self.refresh()
        self.tabs.select(0)
        self.status('已加入标有「示例」的模拟会话')

DEMO=[
    ('示例 · 展厅设计',CATS[0],'2026-12-20 09:30 小陈：请把入口标牌改成深绿色\n2026-12-20 11:40 李工：施工图已完成 80%\n2026-12-20 14:00 王工：材料延期，明天确认到货'),
    ('示例 · 小林',CATS[2],'2026-12-20 15:20 小林：明天下午3点开会讨论预算\n2026-12-20 16:40 小林：请在周五18:00前发我报价单'),
    ('示例 · 读书群',CATS[3],'')]

def frame_stats(session=None):
    frame=vision.grab(session)
    h,w=frame.shape[:2]
    return f'有效帧 {w} × {h} · 标准差 {frame.std():.2f}'

def selftest():
    from sample_ui import synthetic,media_sample
    from chat_media import extract
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    from windows_capture import WindowsCapture
    from win32process import GetModuleFileNameEx
    with tempfile.TemporaryDirectory() as tmp:
        db=Store(tmp)
        try:
            for name,cat,text in DEMO:
                i=db.add(name,cat)
                n=db.ingest(i,text)
                assert n==len(text.splitlines())
                assert not db.ingest(i,text)
                if cat==CATS[0]:
                    assert db.archive(i,'测试.txt',data=b'abc')
                    assert not db.archive(i,'测试.txt',data=b'abc')
                    assert '修改' in db.report(i).read_text(encoding='utf-8-sig')
                if cat==CATS[-1]: assert db.ingest(i,'拒绝入库')==0
            img=Image.new('RGB',(640,300),'white')
            draw=ImageDraw.Draw(img)
            font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',28)
            draw.text((20,15),'设计项目群',font=font,fill='black')
            draw.text((20,115),'请明天提交修改方案',font=font,fill='black')
            arr=np.array(img)[:,:,::-1].copy()
            conf=dict(head=[0,0,260,76],body=[0,80,640,300],size=[640,300],token='设计项目群')
            result=vision.analyze(arr,[(1,conf,True)])
            if not result or '修改' not in result[1]: raise RuntimeError('中文 OCR 自检失败')
            conf['token']='其他群'
            assert not vision.analyze(arr,[(1,conf,True)])
            names,active,area=autochat.scan(synthetic('模拟项目','修改方案',True))
            assert names==['模拟项目','模拟忽略','其他会话'] and active=='模拟项目'
            assert area and area[3]<496
            clips=extract(media_sample(True))
            assert [p.kind for p in clips]==['图片','表情','表情']
            chat=db.add('图片与表情测试',CATS[1])
            assert db.store_capture(chat,[('',p.marker) for p in clips],clips)==(3,3)
        finally: db.db.close()
    return '自检通过 · 自动识别会话 / 中文 OCR / 标题校验 / 分类 / 去重 / 忽略 / 图片与表情 / 归档 / 文档'

def main():
    ctypes.windll.user32.SetProcessDPIAware()
    if '--test' in sys.argv:
        dest=Path(sys.argv[-1])
        try:
            result=selftest()
            with tempfile.TemporaryDirectory() as tmp:
                root=tk.Tk()
                root.withdraw()
                app=Desk(root,tmp)
                app.demo()
                root.update()
                assert len(app.tasks.get_children())>=3
                app.store.db.close()
                root.destroy()
            if '--frame' in sys.argv:
                stream=vision.PersistentCapture()
                try:
                    result+=' / '+frame_stats(stream)
                    proc=stream.child
                    time.sleep(1)
                    stream.read()
                    assert proc is stream.child
                finally: stream.close()
                assert not proc.is_alive()
                result+=' / 常驻复用与释放 OK'
            dest.write_text(result+' / GUI OK',encoding='utf8')
        except Exception: dest.write_text(traceback.format_exc(),encoding='utf8')
        return
    root=tk.Tk()
    base=Path(os.environ['LOCALAPPDATA'])
    home=base/'DistillWechat'
    legacy=base/'WeixinDesk'
    if not (home/'local.db').exists() and (legacy/'local.db').is_file():
        home=legacy
    desk=Desk(root,home)
    root.after(600,lambda:desk.scan_list(startup=True))
    try: root.mainloop()
    finally:
        desk.generation+=1
        if desk.lease: desk.lease.close()
        if desk.capture: desk.capture.close()

if __name__=='__main__': main()
