import multiprocessing as mp
if __name__=='__main__':
    mp.freeze_support()

import sys, os, json, time, queue, threading, traceback, tempfile
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtGui import QCursor, QIcon, QPixmap, QPainter, QColor
from PySide6.QtWidgets import (QWidget, QMenu, QLineEdit, QPlainTextEdit, QAbstractItemView,
                               QInputDialog, QFileDialog, QMessageBox)
from desktop import (application, build_ui, confirm, save_file, button, combo,
                     dialog, label, panel, Regions)
from ledger import Store, CATS, EXT, IMAGE_TYPES, now
from chat_media import marker_key
import vision
import autochat
import history_capture as history
from window_lease import Lease
import localai
from categories import PROJECTS, matches as matches_category


class Desk:
    def __init__(self,root,home,lease_factory=Lease):
        self.root=root
        self.store=Store(home)
        self.current=None
        self.running=self.busy=False
        self.brief_pending=False
        self.capture=None
        self.lease_factory=lease_factory
        self.lease=None
        self.incoming=autochat.NewMessages()
        self.latest_notice=None
        self.unread=set()
        self.visited=set()
        self.requested=None
        self.pending_image=None
        self.last_monitor_status=None
        self.history_progress=queue.Queue()
        self.generation=0
        self.events=queue.Queue()
        self.scanned={}
        self.reviewed={}
        self.retry_images={}
        self.large_images={}
        build_ui(self)
        from session_link import Link
        self.link=Link(self)
        self.entry_chat=None
        dot=QPixmap(16,16)
        dot.fill(Qt.transparent)
        painter=QPainter(dot)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor('#ff474f'))
        painter.drawEllipse(3,3,10,10)
        painter.end()
        self.unread_icon=QIcon(dot)
        from reply_ui import Composer
        self.composer=Composer(self)
        from board_ui import Boards
        self.boards=Boards(self)
        from memory_ui import Twin
        self.twin=Twin(self)
        self.thumbnails={}
        self._nudged=False
        self.tick_timer=QTimer(root)
        self.tick_timer.setInterval(600)
        self.tick_timer.timeout.connect(self.tick)
        self.refresh()
        self.status('监控时可双向联动会话。选择聊天可能标为已读。')
        QTimer.singleShot(100,root,self.pump)
        QTimer.singleShot(500,root,self._start_ticks)

    def scan_duplicates(self):
        self.dedup.setEnabled(False)
        self.dedup.setText('扫描中…')
        home=self.store.home
        def scan():
            store=Store(home)
            try:
                chats,added,total=store.scan_duplicates()
                failures=0
                for chat in chats:
                    try: store.report(chat)
                    except OSError: failures+=1
                return f'扫描完成 · 本次新增折叠 {added} 条，累计折叠 {total} 条，涉及 {len(chats)} 个会话。'+(
                    f' {failures} 份整理文档更新失败。' if failures else '')
            finally: store.db.close()
        def run():
            try: return scan()
            except Exception as exc: return '去重扫描失败 · '+str(exc)
        def finish(message):
            self.dedup.setEnabled(True)
            self.dedup.setText('一键去重')
            self.dedup.setToolTip(message)
            self.details()
            self.status(message)
        def start():
            if self.busy:
                QTimer.singleShot(150,self.root,start)
                return
            self.work(run,finish,quiet=True)
        start()

    def check_frame(self):
        self.work(lambda:frame_stats(self.capture),self.status)

    def check_offline(self):
        self.work(selftest,self.status)

    def guide(self):
        QMessageBox.information(self.root,'DistillWechat · 使用说明',
            '① 启动时恢复上次档案和布局，自动联动微信。请确认登录账号一致。折叠和不监控的会话会跳过。\n\n'
            '② 粘贴文字或导入 TXT。支持“2026-12-20 15:20 小林：明天开会”。双击记录可修正。\n\n'
            '③ 自动识别时，两侧会话列表可同步滚动和选择，切换可能标为已读。记录到顶继续上滚可读取更早消息。「恢复接管」会锁定微信并开启自动切换，「解锁微信」返回双向联动。\n\n'
            '④ 双击图片查看尺寸或另存。保持微信当前会话和图片完整可见，在快照预览点「采集大图」。项目群接管或补采时还会自动尝试采集大图。\n\n'
            '⑤ 整理文档为自动生成的 Markdown，手工编辑前请另存。打印预览在浏览器打开，可打印成 PDF。\n\n'
            '⑥ 本地 AI 需另配 Ollama 模型。离线要点和 OCR 无需该服务。退出软件会停止监控。')

    def backup(self):
        import zipfile
        if self.running or self.busy: raise ValueError('请先暂停监控并等待当前任务结束')
        name=save_file(initialfile='DistillWechat备份-'+now()[:10]+'.zip',defaultextension='.zip')
        if not name: return
        dst=Path(name).resolve()
        home=self.store.home
        if dst.is_relative_to(home.resolve()): raise ValueError('请选择数据目录之外的位置')
        if dst.exists(): raise ValueError('请使用新文件名，避免覆盖旧备份')
        if not confirm('明文备份','将包含所有会话、设置和归档附件。请保存在可信位置。继续？'): return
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
        if not confirm('移除会话',f"删除「{c['name']}」的本地记录、设置、报告和归档副本？不会改动微信和原文件。此操作不能撤销。"): return
        self.store.forget(i)
        self.twin.invalidate(i)
        self.composer.drafts.pop((i,c['name']),None)
        self.composer.ai_drafts.discard((i,c['name']))
        self.refresh()
        self.status('已移除本地会话。若启用自动发现，同一标题可能重新登记。')

    def status(self,msg):
        self.note.setText(str(msg)[:86])
        self.note.setToolTip(str(msg))
        self.console.appendPlainText(now()+'   '+str(msg))

    def layout_fields(self):
        return [self.root,self.split,self.list.header(),self.entries.header(),
                self.tasks.header(),self.assets.header()]

    def save_layout(self):
        fields=self.layout_fields()
        geometry=getattr(self,'floating_geometry',None) or self.root.saveGeometry()
        states=[bytes((geometry if w is self.root else w.saveState()).toBase64()).decode()
                for w in fields]
        self.store.set('workspace',json.dumps(dict(states=states,tab=self.tabs.currentIndex(),
            categories=self.cat_filter.selected,domains=self.domain_filter.selected,
            current=self.current,scroll=self.list.verticalScrollBar().value())))

    def restore_layout(self):
        from PySide6.QtCore import QByteArray
        try:
            data=json.loads(self.store.pref('workspace','{}'))
            if not data: return
            for w,state in zip(self.layout_fields(),data['states']):
                raw=QByteArray.fromBase64(state.encode())
                if w is self.root: w.restoreGeometry(raw)
                else: w.restoreState(raw)
            for field,key in [(self.cat_filter,'categories'),(self.domain_filter,'domains')]:
                field._select([n for n in data[key] if n in field.boxes and n!=field.title])
            self.current=data['current']
            self.refresh()
            self.tabs.setCurrentIndex(data['tab'])
            QTimer.singleShot(0,self.root,lambda:self.list.verticalScrollBar().setValue(data['scroll']))
        except (AttributeError,KeyError,TypeError,ValueError):
            self.status('上次布局无法完整恢复，已使用可用设置')

    def error(self,e):
        self.status('操作失败 · '+type(e).__name__)
        QMessageBox.critical(self.root,'未完成',str(e)[:300])

    def matches_filters(self,c):
        cats, domains = self.cat_filter.selected, self.domain_filter.selected
        return ((not cats or any(matches_category(c['cat'],cat) for cat in cats))
                and (not domains or c['domain'] in domains))

    def refresh(self, *, preserve=False,list_only=False):
        bar=self.list.verticalScrollBar()
        position=bar.value()
        previous=self.list.rows.get(str(self.current))
        index=self.list.indexOfTopLevelItem(previous) if previous else 0
        blocker=QSignalBlocker(self.list)
        self.list.clear()
        linked=self.link.mirroring()
        self.list.linked=linked
        self.cat_filter.setEnabled(not linked)
        self.domain_filter.setEnabled(not linked)
        self.follow.setEnabled(self.link.enabled())
        chats=self.store.db.execute('SELECT * FROM chats ORDER BY name')
        if linked:
            by_name={vision.normalize(c['name']):c for c in chats}
            chats=[by_name[k] for k in self.link.order if k in by_name]
        for c in chats:
            if linked or (self.matches_filters(c) and self.search.text().lower() in (c['name']+c['cat']+c['domain']).lower()):
                item=self.list.append((c['name'],c['cat'],c['domain']),str(c['id']))
                if c['id'] in self.unread and c['cat']!=CATS[-1]:
                    item.setIcon(0,self.unread_icon)
        ids=list(self.list.rows)
        if str(self.current) not in ids and not (linked and self.store.chat(self.current)):
            list_only=False
            nearest=min(index,len(ids)-1) if preserve else 0
            self.current=int(ids[nearest]) if ids else None
        if str(self.current) in ids:
            self.list.reveal(str(self.current))
        if preserve or linked:
            self.list.doItemsLayout()
            if linked: self.link.align()
            else: bar.setValue(position)
        if not list_only: self.details()

    def select(self):
        key=self.list.selected_id()
        if key and self.current!=int(key):
            self.current=int(key)
            with QSignalBlocker(self.query):
                self.query.clear()
            self.details()

    def details(self):
        c=self.store.chat(self.current)
        self.composer.select(c)
        self.boards.refresh()
        self.twin.refresh()
        self.ai_text.clear()
        if c and c['cat']!=CATS[-1]:
            from digest_report import key_points,line
            points=key_points(self.store.rows(self.current),c['cat'] in PROJECTS)
            text=self.store.pref('summary'+str(self.current)) or '尚未生成模型摘要'
            if points: text+='\n\n离线要点（原文摘录）\n\n'+'\n\n'.join(line(r) for r in points)
            self.ai_text.setPlainText(text)
        self.title.setText(c['name'] if c else '等待识别微信')
        self.cat.setCurrentIndex(self.cat.findText(c['cat']) if c else -1)
        self.cat.setEnabled(bool(c))
        self.domain.setCurrentIndex(self.domain.findText(c['domain']) if c else -1)
        self.domain.setEnabled(bool(c))
        self.title.setToolTip(self.title.text())
        selected=[item.data(0,Qt.UserRole) for item in self.entries.selectedItems()]
        scroll=self.entries.verticalScrollBar()
        same=self.entry_chat==self.current
        self.entry_chat=self.current
        first=self.entries.itemAt(1,1)
        anchor=first.data(0,Qt.UserRole) if same and first and scroll.value()<scroll.maximum() else None
        for t in [self.entries,self.tasks,self.assets]: t.clear()
        self.bound.setText('自动识别已启用 · 无需框选' if self.discover.isChecked() else
                          ('已手动绑定' if c and c['config'] else '手动模式 · 未绑定'))
        self.watchnote.setText('双击图片或表情预览并另存。项目群可额外绑定专用目录，自动复制已有及新增文件。\n'+(c['folder'] if c and c['folder'] else '未绑定目录'))
        if c and c['cat']!=CATS[-1]:
            for r in self.store.rows(self.current):
                if self.query.text().lower() in (r['body']+r['tags']+r['author']).lower():
                    state='摘要' if r['source'].startswith('列表摘要') else '分组' if '微信分组时间' in r['source'] else '·'
                    if marker_key(r['body']): state=r['body'][1:3]
                    stamp=('采 ' if '采集时间' in r['source'] else '')+r['stamp']
                    self.entries.append(('完成' if r['done'] else state,stamp,r['author'],r['tags'],r['due'],r['body']),str(r['id']))
            remaining=[key for key in selected if key in self.entries.rows]
            if remaining:
                self.entries.setCurrentItem(self.entries.rows[remaining[0]])
                for key in remaining[1:]: self.entries.rows[key].setSelected(True)
            if anchor in self.entries.rows:
                self.entries.scrollToItem(self.entries.rows[anchor],QAbstractItemView.PositionAtTop)
            else:
                self.entries.scrollToBottom()
            files=self.store.files(self.current)
            recent={f['key'][:12] for f in files[:150]}
            self.thumbnails={key:pic for key,pic in self.thumbnails.items() if key in recent}
            for f in files:
                key=f['key'][:12]
                if key in recent and ('快照' in f['source'] or '大图' in f['source']) and key not in self.thumbnails:
                    path=self.store.directory(self.current)/f['path']
                    self.thumbnails[key]=QIcon(str(path))
                row=self.assets.append((f['stamp'],f['source'],Path(f['path']).name[13:]),str(f['id']))
                if key in self.thumbnails: row.setIcon(0,self.thumbnails[key])
            for item in self.entries.rows.values():
                key=marker_key(item.text(5))
                if key:
                    large=self.store.has_large(self.current,item.text(5))
                    if large:
                        key=large['key'][:12]
                        if item.text(0)=='图片': item.setText(0,'大图')
                    item.setText(5,'大图 · 双击查看' if large else '快照 · 双击查看或采集大图')
                if key in self.thumbnails: item.setIcon(5,self.thumbnails[key])
        else: self.thumbnails.clear()
        self.refresh_tasks()

    def refresh_tasks(self):
        self.tasks.clear()
        self.task_review.pending.clear()
        from task_filter import candidates
        for r in candidates(self.store.db):
            if self.matches_filters(r) and self.task_review.visible(r):
                self.tasks.append((r['name'],r['author'],r['tags'],r['due'],r['body']),str(r['id']))

    def need(self,project=False):
        c=self.store.chat(self.current)
        if not c or c['cat']==CATS[-1]: raise ValueError('请先选择允许监控的会话')
        if project and c['cat'] not in PROJECTS: raise ValueError('请先选择项目群')
        return self.current

    def add(self):
        name,ok=QInputDialog.getText(self.root,'添加会话','会话名称（建议与微信标题一致）')
        if not ok: return
        if name and name.strip():
            i=self.store.add(name)
            self.follow.setChecked(False)
            self.cat_filter.setCurrentIndex(0)
            self.domain_filter.setCurrentIndex(0)
            self.search.setText('')
            self.current=i
            self.refresh()

    def category_menu(self,item,column):
        if column not in (1,2): return
        target=self.cat if column==1 else self.domain
        key=item.data(0,Qt.UserRole)
        menu=QMenu(self.root)
        for index in range(target.count()): menu.addAction(target.itemText(index))
        action=menu.exec(QCursor.pos())
        if action and key==str(self.current):
            target.setCurrentText(action.text())
            if column==1: self.change(None)
            else: self.change_domain(None)
        menu.deleteLater()

    def change_domain(self,_):
        if self.current:
            self.store.set_domain(self.current,self.domain.currentText())
            self.refresh(preserve=True)

    def change(self,_):
        i=self.current
        cat=self.cat.currentText()
        self.generation+=1
        self.store.category(i,cat)
        self.boards.recategorized(i)
        self.twin.invalidate(i)
        self.store.set('summary'+str(i),'')
        if cat==CATS[-1]:
            self.bind_conf('')
            self.status('已停止该会话采集，历史数据仍保留在本地')
        else: self.store.report(i)
        self.refresh(preserve=True)

    def paste(self):
        i=self.need()
        w,layout=dialog(self.root,'录入到 '+self.store.chat(i)['name'])
        label(layout,'每行一条，例如  2026-12-20 14:30 小林：明天下午三点开会')
        t=QPlainTextEdit()
        t.setMinimumSize(530,260)
        layout.addWidget(t)
        def save():
            self.ingest(i,t.toPlainText())
            w.accept()
        button(layout,'保存并整理',save,True)
        w.open()
        t.setFocus()

    def load(self):
        i=self.need()
        p=QFileDialog.getOpenFileName(self.root,'导入聊天文本','','聊天文本 (*.txt *.md)')[0]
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
        t=self.tasks if self.tabs.currentIndex()==1 else self.entries
        if not t.selected_id(): raise ValueError('请先选择一条记录')
        return self.store.db.execute('SELECT * FROM entries WHERE id=?',(t.selected_id(),)).fetchone()

    def view(self,_):
        r=self.selected()
        media=self.store.linked_media(r['chat'],r['body'])
        if media: return self.preview_image(media)
        w,layout=dialog(self.root,'记录 #'+str(r['id'])+' · '+self.store.chat(r['chat'])['name'])
        w.setMinimumWidth(550)
        label(layout,'来源  '+r['source']+'    /    '+r['tags'])
        fields=[]
        for title,key in [('发言人','author'),('记录时间','stamp'),('时间线索或确认的截止日期','due'),('正文','body')]:
            label(layout,title)
            field=QLineEdit(r[key])
            layout.addWidget(field)
            fields.append(field)
        label(layout,'事项分类（保存后以人工标记为准）')
        tags=['通知','修改','进度','风险','约定','催办','待办','记录']
        if r['tags'] not in tags: tags.append(r['tags'])
        tag=combo(layout,tags,r['tags'])
        def save():
            vals=[f.text().strip() for f in fields]
            if not vals[-1]: raise ValueError('正文不能为空')
            with self.store.db:
                self.store.db.execute("UPDATE entries SET author=?,stamp=?,due=?,body=?,tags=?,source='人工核对',display_order=NULL WHERE id=?",(*vals,tag.currentText(),r['id']))
            self.generation+=1
            self.twin.invalidate(r['chat'])
            self.store.set('summary'+str(r['chat']),'')
            self.store.report(r['chat'])
            self.details()
            w.accept()
        actions=panel(layout,True)
        button(actions,'保存修正',save,True)
        button(actions,'关闭',w.reject)
        w.open()

    def done(self):
        r=self.selected()
        with self.store.db: self.store.db.execute('UPDATE entries SET done=1-done WHERE id=?',(r['id'],))
        self.store.report(r['chat'])
        self.details()

    def remove(self):
        r=self.selected()
        if confirm('确认删除','从本地记录和自动整理文档中删除所选内容？'):
            with self.store.db: self.store.db.execute('DELETE FROM entries WHERE id=?',(r['id'],))
            self.twin.invalidate(r['chat'])
            self.store.set('summary'+str(r['chat']),'')
            self.generation+=1
            self.store.report(r['chat'])
            self.details()

    def export(self):
        dest=save_file(initialfile='待办汇总.txt',defaultextension='.txt')
        if dest:
            lines=[]
            for k,item in self.tasks.rows.items():
                r=self.store.db.execute('SELECT * FROM entries WHERE id=?',(k,)).fetchone()
                lines.append(' · '.join([r['stamp'],r['source']]+[item.text(j) for j in range(item.columnCount())]))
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
        if self.store.chat(i)['cat'] in PROJECTS: types.insert(0,('全部文件','*.*'))
        paths=QFileDialog.getOpenFileNames(self.root,'归档','',';;'.join(f'{k} ({v})' for k,v in types))[0]
        if paths: self.copy_files(i,paths,'手动原件')

    def view_asset(self,_=None):
        i=self.need()
        selection=self.assets.selected_id()
        if not selection: raise ValueError('请先选择一张图片或表情')
        item=self.store.db.execute('SELECT * FROM assets WHERE chat=? AND id=?',(i,selection)).fetchone()
        if item: self.preview_image(item)

    def preview_image(self,item,parent=None):
        import shutil
        folder=self.store.directory(item['chat']).resolve()
        path=(folder/item['path']).resolve()
        if not path.is_relative_to(folder) or path.suffix.lower() not in IMAGE_TYPES:
            raise ValueError('仅支持图片预览，其他文件请在归档目录中查看')
        photo=QPixmap(str(path))
        if photo.isNull(): raise ValueError('无法读取图片')
        w,layout=dialog(parent or self.root,item['source']+' · '+item['stamp'])
        label(layout,f'{item["source"]}    {photo.width()} × {photo.height()}    {item["stamp"]}')
        viewer=label(layout,'')
        viewer.setPixmap(photo.scaled(photo.size().boundedTo(self.root.screen().availableSize()*.68),Qt.KeepAspectRatio,Qt.SmoothTransformation))
        def save():
            dest=save_file(parent=w,initialfile=path.name[13:],defaultextension=path.suffix)
            if dest and Path(dest).resolve()!=path: shutil.copyfile(path,dest)
        a=panel(layout,True)
        if item['source'].endswith('图片快照') and item['chat']==self.current:
            marker='[图片] '+item['key'][:12]
            def collect():
                i=item['chat']
                if self.current!=i or self.need()!=i: raise ValueError('请先选中对应会话')
                w.close()
                large=self.store.has_large(i,marker)
                if large: return self.preview_image(large)
                self.pending_image=(self.generation,i,marker)
                self.status('已排队采集大图，请保持微信会话和图片完整可见，暂时不要操作键鼠')
            button(a,'查看大图' if self.store.has_large(self.current,marker) else '采集大图',collect,True)
        button(a,'另存为',save,True)
        button(a,'打开所在目录',lambda:os.startfile(path.parent))
        button(a,'关闭',w.reject)
        w.show()

    def collect_image(self,gen,i,marker):
        import project_images
        def valid(): return self.generation==gen and self.current==i
        chat=self.store.chat(i)
        if not valid() or not chat or chat['cat']==CATS[-1]:
            self.status('会话或监控状态已变化，取消采集大图')
            return
        key=vision.normalize(chat['name'])
        session,lease=self.capture,self.lease
        def run():
            driver=history.Driver(valid)
            driver.lease=lease
            driver.capture=session
            return project_images.capture_visible(driver,key,marker)
        def finish(clip):
            if not valid(): return
            if not clip or clip.marker!=marker or not clip.large:
                self.status('未核实大图，已保留快照。请在微信显示完整会话行和图片，关闭查看器后重试')
                return
            self.store.store_capture(i,[],[clip])
            self.large_images.pop(i,None)
            self.store.report(i)
            self.details()
            self.status('已采集大图，双击原记录可查看')
            self.preview_image(self.store.has_large(i,marker))
        self.status('正在核对微信图片，请暂时不要操作键鼠…')
        self.work(run,finish,quiet=True)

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
        p=QFileDialog.getExistingDirectory(self.root,'绑定专用目录')
        if not p: return
        path=Path(p).resolve()
        if path.is_relative_to(self.store.home) or str(path).startswith('\\\\'):
            raise ValueError('请选择数据目录以外的本地专用目录')
        if confirm('自动归档','开始监控后将复制此目录第一层的所有支持文件，包括已有文件。确认目录只含此项目资料？'):
            self.folder(str(path))

    def folder(self,path):
        i=self.need(True)
        with self.store.db:
            self.store.db.execute('UPDATE chats SET folder=? WHERE id=?',(path,i))
        self.scanned.clear()
        self.details()

    def picture_setting(self):
        self.store.set('preview',str(int(self.pics.isChecked())))
        self.generation+=1

    def discovery_setting(self):
        self.generation+=1
        self.link.reset()
        self.store.set('auto_list',str(int(self.discover.isChecked())))
        self.refresh()

    def scan_list(self, startup=False):
        if startup and (self.busy or self.running or not self.discover.isChecked()): return
        if self.busy:
            self.status('正在识别，请稍候')
            return
        def scan():
            try: return autochat.scan(vision.grab(self.capture),live=True)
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
        model=self.model.text().strip()
        if self.filter.isChecked() and not model: raise ValueError('请填写已安装的视觉模型名称')
        self.generation+=1
        self.store.set('model',model)
        self.store.set('filter',str(int(self.filter.isChecked())))
        self.status('本地模型设置已保存')

    def summary(self):
        i=self.need()
        rows=self.store.rows(i)
        if not rows: raise ValueError('请先录入聊天内容')
        cat=self.store.chat(i)['cat']
        model=self.model.text()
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
        if self.discover.isChecked():
            self.status('自动模式无需框选。若要使用手动模式，请先关闭自动识别。')
            return
        i=self.need()
        if self.running: self.switch()
        self.work(vision.grab,lambda img:self.boxes(i,img) if self.current==i else None)

    def boxes(self,i,img):
        h,w=img.shape[:2]
        win,layout=dialog(self.root,'本机临时预览 · 不保存截图')
        cv=Regions(img,label(layout,''))
        layout.addWidget(cv)
        def save():
            boxes=cv.boxes
            if len(boxes)!=2: return
            head,body=boxes
            win.accept()
            def finish(token):
                if self.current!=i or self.need()!=i: return
                if not token: raise ValueError('标题识别不清，请重新框选')
                for c in self.store.db.execute("SELECT * FROM chats WHERE config!=''"):
                    if c['id']!=i and json.loads(c['config'])['token']==token: raise ValueError('该标题已绑定其他会话')
                if confirm('核对标题',f"识别标题为「{token}」\n绑定到「{self.store.chat(i)['name']}」？请确认完整且唯一。"):
                    self.bind_conf(json.dumps(dict(head=head,body=body,size=[w,h],token=token)))
                    self.status('已绑定窗口区域，可以开始监控')
            self.work(lambda:vision.title(img,head),finish)
        a=panel(layout,True)
        button(a,'识别并确认',save,True)
        button(a,'重选',cv.reset)
        button(a,'取消',win.reject)
        win.open()

    def work(self,fn,callback,*,quiet=False):
        if self.busy: raise ValueError('后台正在处理，请稍后重试')
        self.busy=True
        if not quiet: self.status('正在本机处理…')
        def run():
            try: self.events.put((callback,fn(),None))
            except Exception as e: self.events.put((callback,None,e))
        threading.Thread(target=run,daemon=True).start()

    def pump(self):
        QTimer.singleShot(120,self.root,self.pump)
        while not self.history_progress.empty():
            gen,text=self.history_progress.get_nowait()
            if gen==self.generation: self.note.setText(text)
        try: callback,result,err=self.events.get_nowait()
        except queue.Empty: return
        self.busy=False
        if err:
            if self.running: self.status('本轮跳过 · '+(str(err) if isinstance(err,RuntimeError) else type(err).__name__))
            else: self.error(err)
        else: callback(result)

    def control_state(self):
        self.follow.setEnabled(self.link.enabled())
        if self.list.linked and not self.link.enabled(): self.refresh()
        self.view_wx.setEnabled(bool(self.lease))
        self.unlock.setEnabled(self.running)
        self.unlock.setText('恢复接管' if self.running and not self.lease else '解锁微信')
        self.toggle.setText('暂停监控' if self.running else '开始监控')
        self.state.setText('●  已暂停' if not self.running else
                           '●  微信只读 · 监控中' if self.lease else '●  微信联动 · 监控中')

    def toggle_control(self):
        if not self.running: return
        self.link.reset()
        self.generation+=1
        self.requested=None
        self.incoming=autochat.NewMessages()
        self.latest_notice=None
        self.visited.clear()
        if self.lease:
            lease,self.lease=self.lease,None
            try: lease.close()
            finally: self.control_state()
            self.status('微信已解锁，双向联动已恢复，已停止自动切换。')
        else:
            self.lease=self.lease_factory()
            self.control_state()
            self.status('已恢复接管，自动切换会话可能标为已读')
        self.next=0

    def switch(self,*,linked=False):
        if not self.running and not self.discover.isChecked() and not self.store.db.execute("SELECT 1 FROM chats WHERE cat!='不监控' AND (config!='' OR folder!='')").fetchone():
            self.tabs.setCurrentIndex(3)
            raise ValueError('请先绑定窗口区域或项目专用目录')
        self.generation+=1
        if not self.running:
            self.lease=None if linked and self.discover.isChecked() else self.lease_factory()
            self.boards.begin()
            self.last_monitor_status=None
            self.incoming=autochat.NewMessages()
            self.latest_notice=None
            self.visited.clear()
            self.capture=vision.PersistentCapture()
            self.running=True
        else:
            self.running=False
            self.link.reset()
            lease,self.lease=self.lease,None
            if lease: lease.close()
            session,self.capture=self.capture,None
            if session: threading.Thread(target=session.close,daemon=True).start()
        if not self.running:
            self.requested=None
            self.unread.clear()
            self.refresh()
        self.control_state()
        self.next=0
        self.status('监控已启动' if self.running else '监控已暂停，已启动的文件复制可能继续完成')

    def patrol_changed(self):
        self.generation+=1
        self.visited.clear()
        self.status('已开启额外历史补采' if self.patrol.isChecked() else '仅自动处理新消息')

    def request_history(self):
        if self.running and not self.lease:
            self.status('微信已解锁。请先恢复接管再补采历史。')
            return
        i=self.need()
        if not confirm('补采所选聊天','可能将微信带到前台。将在微信中打开所选会话并向上翻页，可能改变已读状态。请暂时不要操作键鼠。继续？'):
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

    def image_driver(self,driver,known):
        driver.known_images=known
        driver.retry_images=self.retry_images
        driver.missed_images=0
        return driver

    def backfill(self,i,automatic,newest=False,*,browse=False):
        if self.running and not self.lease and not browse: return
        chat=self.store.chat(i)
        if not chat or chat['cat']==CATS[-1]: return
        name=chat['name']
        gen=self.generation
        steps=2 if browse else max(0,min(24,int(self.depth.currentText())))
        session=self.capture
        lease=self.lease
        media={} if self.pics.isChecked() else None
        known=self.store.large_markers(i) if media is not None and chat['cat'] in PROJECTS else None
        model=self.store.pref('model') if chat['cat'] in PROJECTS and self.store.pref('filter')=='1' else ''
        self.visited.add(i)
        def update(text):
            self.history_progress.put((gen,text))
        def run():
            if automatic and not lease: raise RuntimeError('未接管微信，跳过自动补采')
            stream=session or vision.PersistentCapture()
            try:
                driver=history.Driver(lambda:self.generation==gen and (not browse or self.current==i),automatic)
                driver.lease=lease
                driver.capture=stream
                if known is not None and not browse: self.image_driver(driver,known)
                data=history.collect(name,driver,steps,update,newest,media,browse=browse)
                clips,failed=self.review_clips(list((media or {}).values()),model,gen)
                return (*data,clips,failed,getattr(driver,'is_group',None))
            finally:
                if session is None: stream.close()
        def finish(data):
            if gen!=self.generation: return
            text,pages,state,clips,failed,group=data
            count,saved=self.store.store_capture(i,text,clips,bool(model))
            if saved: self.large_images.pop(i,None)
            self.boards.observe(i,newest,group,bool(count))
            if count: self.twin.observe(i)
            if count or saved:
                self.store.report(i)
                self.details()
            if failed: state+=' · 视觉筛选失败，已跳过未审核图片'
            self.status(f'历史补采 · {pages} 帧 · 新增或更新 {count} 条 · 图片 {saved} 个 · {state}')
            self.next=time.monotonic()+2
        self.status('正在读取更早消息…' if browse else '正在切换并读取新消息' if newest else f'正在补采「{name}」历史消息')
        self.work(run,finish,quiet=True)

    def _start_ticks(self):
        self.tick_timer.start()
        self.tick()

    def nudge(self):
        self.next=0
        if self.running and self.capture is not None and not self.busy and not self._nudged:
            self._nudged=True
            QTimer.singleShot(60,self.root,self._run_nudge)

    def _run_nudge(self):
        self._nudged=False
        self.tick()

    def record_sent(self,chat_id,text):
        text=text.strip()
        if not text or not self.store.chat(chat_id): return 0
        count=self.store.ingest(chat_id,[('我',text)],'窗口 OCR')
        if count:
            self.store.report(chat_id)
            if chat_id==self.current: self.details()
            self.twin.observe(chat_id)
        return count

    def tick(self):
        if self.running and self.lease and not self.lease.pulse():
            self.switch()
            self.status('微信窗口已变化或接管失效，监控已暂停')
            return
        if self.composer.pending or self.brief_pending: return
        if self.pending_image and not self.busy:
            request,self.pending_image=self.pending_image,None
            self.collect_image(*request)
            return
        if self.requested and not self.busy:
            target=self.requested
            self.requested=None
            self.backfill(target,False)
            return
        self.twin.tick()
        if self.boards.tick(): return
        if not self.running or self.busy or time.monotonic()<self.next: return
        self.next=time.monotonic()+int(self.delay.currentText())
        gen=self.generation
        configs=[]
        folders=[]
        discover=self.discover.isChecked()
        session=self.capture
        lease=self.lease
        default=self.default.currentText()
        notices=[]
        chats=[tuple(r) for r in self.store.db.execute('SELECT id,name,cat FROM chats')]
        allow_pics=self.pics.isChecked()
        image_warnings=[]
        model=self.store.pref('model') if self.store.pref('filter')=='1' else ''
        for c in self.store.db.execute("SELECT * FROM chats WHERE cat!='不监控'"):
            if c['config']: configs.append((c['id'],json.loads(c['config']),allow_pics))
            if c['folder'] and c['cat'] in PROJECTS: folders.append((c['id'],c['folder']))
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
            group=None
            names=[]
            previews,unread=[],[]
            title=''
            msg='目录扫描完成'
            if (configs or discover) and gen==self.generation:
                try:
                    from session_link import confirmed_chat
                    linked=discover and not lease
                    before=confirmed_chat() if linked else None
                    frame=vision.grab(session)
                    if linked and before!=confirmed_chat():
                        raise RuntimeError('微信正在切换会话，稍后重新采集')
                    if discover:
                        names,title,box,previews,unread=autochat.monitor(frame,chats,default,live=True,
                                                                       confirmed=before[1] if before else '')
                        target=autochat.resolve(names,title,chats)
                        if not title: msg='未确认普通列表中的会话，跳过折叠或不可见聊天'
                        elif any(autochat.matches(name,title) and cat==CATS[-1] for _,name,cat in chats):
                            msg='当前聊天已设为不监控，跳过正文'
                        else: msg='聊天标题未唯一匹配，请检查名称或重名会话'
                        if target and box and gen==self.generation:
                            group=autochat.is_group_frame(frame)
                            result=vision.messages(frame,target[0],box,allow_pics,
                                                   scale=autochat.layout(frame)[3],notices=notices)
                            import wx_access
                            wx_access.restore_quotes(result[1],wx_access.messages(title))
                        elif target: msg='已匹配标题，未定位输入区边界，跳过正文'
                    else:
                        names_in_view,_,_=autochat.scan(frame,live=True)
                        allowed={i for i,name,_ in chats if autochat.listed(names_in_view,name)}
                        result=vision.analyze(frame,[c for c in configs if c[0] in allowed
                            and autochat.listed(names_in_view,autochat.MEMBER_COUNT.sub('',c[1]['token']))])
                        msg='尺寸或标题未匹配，已跳过'
                    if result and result[2] and any(cid==result[0] and cat in PROJECTS for cid,_,cat in chats):
                        i,text,pics=result
                        pics,ai_failed=self.review_clips(pics,model,gen)
                        result=(i,text,pics)
                        if pics and lease and discover and gen==self.generation:
                            import project_images
                            if i not in self.large_images:
                                reader=Store(home)
                                try: self.large_images[i]=reader.large_markers(i)
                                finally: reader.db.close()
                            known=self.large_images[i].copy()
                            driver=self.image_driver(history.Driver(lambda:self.generation==gen,True),known)
                            driver.capture=session
                            driver.lease=lease
                            project_images.upgrade(driver,title,box,pics)
                            if driver.missed_images: image_warnings.append('大图未核实，保留快照')
                except Exception as e: msg=str(e) if isinstance(e,RuntimeError) else type(e).__name__
            return result,copied,warnings,msg,names,title,ai_failed,previews,unread,group
        def finish(data):
            result,copied,warnings,msg,names,title,ai_failed,previews,unread,group=data
            if gen!=self.generation: return
            added=autochat.sync(self.store,names,title)
            index={vision.normalize(r['name']):r['id'] for r in self.store.db.execute("SELECT id,name FROM chats WHERE cat!='不监控'")}
            marked={i or index.get(vision.normalize(name)) for i,name in unread}
            marked.discard(None)
            if not lease:
                visible={index.get(vision.normalize(n)) for n in names}
                marked.update(self.unread-visible)
            if added or marked!=self.unread:
                self.unread=marked
                self.refresh(preserve=True)
            if added:
                msg=f'新增或补全 {added} 个会话 · 下一轮自动匹配'
            summaries=0
            fresh=set()
            for i,name,badge,body in previews:
                i=i or index.get(vision.normalize(name))
                if not i or vision.is_counter(body): continue
                source='列表摘要 · 未读标记' if badge else '列表摘要'
                before=self.store.db.execute('SELECT count(*) FROM visible_entries WHERE chat=?',(i,)).fetchone()[0]
                if self.store.ingest(i,body,source):
                    summaries+=1
                    copied.add(i)
                    after=self.store.db.execute('SELECT count(*) FROM visible_entries WHERE chat=?',(i,)).fetchone()[0]
                    if after>before: fresh.add(i)
            if self.generation==gen and result:
                i,text,pics=result
                count,n=self.store.store_capture(i,text,pics,bool(model and self.store.chat(i)['cat'] in PROJECTS))
                if n: self.large_images.pop(i,None)
                self.boards.observe(i,True,group,bool(count))
                if count: self.twin.observe(i)
                if n or count: copied.add(i)
                total=len(text) if isinstance(text,list) else len(text.splitlines())
                where='已选会话' if i==self.current else '其他会话'
                images=len({clip.marker for clip in pics if clip.kind=='图片'})
                msg=f'{where} · 识别 {total} 条 · 新增或更新 {count} 条'
                if images: msg+=f' · 图片 {images} 张（新增 {n}，已有 {images-n}）'
            for i in copied: self.store.report(i)
            if copied: self.details()
            if ai_failed: msg+=' · 视觉模型失败，已跳过未审核图片'
            if image_warnings: msg+=' · '+image_warnings[0]
            summary=f'疑似未读 {len(marked)} · 新摘要 {summaries} · {msg} · 目录异常 {warnings}'
            if summary!=self.last_monitor_status or copied or added:
                self.status(summary)
                self.last_monitor_status=summary
            if discover and self.lease and names and not self.requested:
                known=[tuple(r) for r in self.store.db.execute('SELECT id,name,cat FROM chats')]
                incoming=self.incoming.update(names,title,known,previews,unread,fresh=fresh)
                notice=(result[0],notices[-1]) if notices and result else None
                if incoming: self.backfill(incoming[0],True,newest=True)
                elif notice and notice!=self.latest_notice:
                    self.latest_notice=notice
                    self.backfill(notice[0],True,newest=True)
                elif self.patrol.isChecked():
                    target=history.choose(names,title,known,self.visited)
                    if target: self.backfill(target[0],True)
                if not notice: self.latest_notice=None
        self.work(run,finish,quiet=True)

    def demo(self):
        for name,cat,text in DEMO:
            i=self.store.add(name,cat)
            self.store.ingest(i,text,'模拟数据')
            self.store.report(i)
        self.search.setText('')
        self.current=self.store.add(DEMO[0][0])
        self.refresh()
        self.tabs.setCurrentIndex(0)
        self.status('已加入标有「示例」的模拟会话')

DEMO=[
    ('示例 · 展厅设计',CATS[0],'2026-12-20 09:30 小陈：请把入口标牌改成深绿色\n2026-12-20 11:40 李工：施工图已完成 80%\n2026-12-20 14:00 王工：材料延期，明天确认到货'),
    ('示例 · 小林',CATS[2],'2026-12-20 15:20 小林：明天下午3点开会讨论预算\n2026-12-20 16:40 小林：请在周五18:00前发我报价单'),
    ('示例 · 读书群',CATS[-1],'')]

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
    import uiautomation as ui
    assert ui.GetRootControl() is not None
    with tempfile.TemporaryDirectory() as tmp:
        db=Store(tmp)
        try:
            for name,cat,text in DEMO:
                i=db.add(name,cat)
                n=db.ingest(i,text)
                assert n==len(text.splitlines())
                assert not db.ingest(i,text)
                if cat in PROJECTS:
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
            import task_boards as boards
            project=db.add('模拟内部测试',boards.INTERNAL)
            db.ingest(project,[('甲','按钮改成蓝色'),('乙','已改 引用 甲 的消息 : 按钮改成蓝色')],'窗口 OCR')
            job=boards.plan(db,project)
            output=boards.run(job,lambda *_:'{"修改":[{"消息":1,"要求":"按钮改成蓝色","替换编号":0}]}')
            assert not boards.commit(db,job,output)
            assert boards.settings(db,project)['items'][0][1:4]==['完成','甲','乙']
            import wx_memory, shadow_reply
            db.ingest(project,[('甲','帮我看一下'),('我','发张图我看看')],'窗口 OCR')
            assert wx_memory.learn(db,project)==1
            wx_memory.remember(db,project,'回复纠正','帮我看一下','图发我瞅瞅')
            answer=shadow_reply.draft([('甲','帮我看一下')],wx_memory.entries(db,project),ask=lambda *_:'{}')
            assert answer['text']=='图发我瞅瞅'
            clips=extract(media_sample(True))
            assert [p.kind for p in clips]==['图片']
            chat=db.add('图片测试',CATS[1])
            assert db.store_capture(chat,[('',p.marker) for p in clips],clips)==(1,1)
        finally: db.db.close()
    return '自检通过 · 自动识别会话 / 中文 OCR / 标题校验 / 分类 / 去重 / 忽略 / 图片 / 归档 / 文档 / 修改清单 / 个人记忆 / 拟稿 / UIA'

def main():
    qt=application()
    if '--test' in sys.argv:
        dest=Path(sys.argv[-1])
        try:
            result=selftest()
            with tempfile.TemporaryDirectory() as tmp:
                root=QWidget()
                app=Desk(root,tmp)
                app.demo()
                qt.processEvents()
                assert app.tasks.topLevelItemCount()>=3
                app.store.db.close()
                root.close()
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
    from accounts import run_profiles
    run_profiles(qt, Path(os.environ['LOCALAPPDATA']), Desk)

if __name__=='__main__': main()
