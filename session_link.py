"""Live normal-session list. Only explicit user gestures send window messages."""
import queue
import threading
import time

from PySide6.QtCore import QObject, QEvent, QTimer, QSignalBlocker, Qt
from PySide6.QtWidgets import QAbstractSlider, QAbstractItemView

import autochat
import vision
import wx_access


def snapshot(root):
    listing=wx_access.find(root,'session_list')
    bounds=listing.BoundingRectangle
    rows=[]
    selected=''
    for item in listing.GetChildren():
        aid=item.AutomationId
        if not aid.startswith('session_item_'): continue
        name=aid[len('session_item_'):].strip()
        rect=item.BoundingRectangle
        if not name or autochat.folded(name) or rect.bottom<=bounds.top or rect.top>=bounds.bottom:
            continue
        rows.append((name,rect))
        pattern=item.GetSelectionItemPattern()
        if pattern and pattern.IsSelected: selected=vision.normalize(name)
    rows.sort(key=lambda row:row[1].top)
    return bounds,rows,selected


def post(target,bounds,rect,delta,valid):
    import win32gui as gui, win32con as con
    hwnd=target[0]
    left,right=max(bounds.left,rect.left),min(bounds.right,rect.right)
    top,bottom=max(bounds.top,rect.top),min(bounds.bottom,rect.bottom)
    if right-left<40 or bottom-top<6: raise RuntimeError('会话未完整显示')
    screen=((left+right)//2,(top+bottom)//2)
    x,y=gui.ScreenToClient(hwnd,screen)
    _,_,w,h=gui.GetClientRect(hwnd)
    if not (0<x<w and 0<y<h and vision.find()==target and gui.IsWindowEnabled(hwnd) and valid()):
        raise RuntimeError('微信窗口已变化')
    def pack(a,b): return (a&65535)|((b&65535)<<16)
    if delta:
        gui.PostMessage(hwnd,con.WM_MOUSEMOVE,0,pack(x,y))
        gui.PostMessage(hwnd,con.WM_MOUSEWHEEL,(delta&65535)<<16,pack(*screen))
    else:
        gui.PostMessage(hwnd,con.WM_LBUTTONDOWN,con.MK_LBUTTON,pack(x,y))
        gui.PostMessage(hwnd,con.WM_LBUTTONUP,0,pack(x,y))


def read_live(key,delta,valid):
    target=vision.find()
    with wx_access.controls() as root:
        if root.NativeWindowHandle!=target[0]: raise RuntimeError('微信窗口已变化')
        bounds,rows,selected=snapshot(root)
        if not rows: raise RuntimeError('未找到可见会话')
        if delta:
            post(target,bounds,bounds,delta,valid)
            time.sleep(.16)
        elif key and key!=selected:
            if key.endswith('…') or autochat.folded(key):
                raise RuntimeError('会话名称不完整')
            # Virtualized lists expose only the visible page. Scan overlapping
            # pages and stop if a newer gesture or a different chat intervenes.
            original=selected
            if not original:
                try: original=wx_access.title(root)
                except RuntimeError: pass
            for direction,limit in ((1,12),(-1,36)):
                for step in range(limit+1):
                    matches=[rect for name,rect in rows if vision.normalize(name)==key]
                    if len(matches)>1: raise RuntimeError('存在同名会话')
                    if matches:
                        # Recheck the row after any scroll animation or list reorder.
                        bounds,rows,current=snapshot(root)
                        verified=[r for n,r in rows if vision.normalize(n)==key]
                        if (len(verified)!=1 or verified[0].top!=matches[0].top
                                or (current and current!=original)):
                            raise RuntimeError('微信列表已变化，请重新选择')
                        post(target,bounds,verified[0],0,valid)
                        time.sleep(.18)
                        break
                    if step==limit: break
                    before=[name for name,_ in rows]
                    post(target,bounds,bounds,direction*240,valid)
                    time.sleep(.2)
                    bounds,rows,current=snapshot(root)
                    if not rows or (current and current!=original):
                        raise RuntimeError('微信会话已变化')
                    if before==[name for name,_ in rows]: break
                if matches: break
            else: raise RuntimeError('普通列表中未找到该会话')
        if key or delta: bounds,rows,selected=snapshot(root)
        if key and selected!=key:
            if wx_access.title(root)!=key: raise RuntimeError('未确认微信选中会话')
            selected=key
        return [name for name,_ in rows],selected


class Link(QObject):
    def __init__(self,desk):
        super().__init__(desk.root)
        self.d=desk
        self.order=[]
        self.page=[]
        self.active=''
        self.results=queue.Queue()
        self.reading=False
        self.serial=0
        self.key=''
        self.delta=0
        self.older=None
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(160)
        for table in (desk.list,desk.entries):
            table.viewport().installEventFilter(self)
        bar=desk.list.verticalScrollBar()
        bar.actionTriggered.connect(self.scroll_action)
        desk.list.itemClicked.connect(self.clicked)
        desk.list.installEventFilter(self)

    def enabled(self):
        return self.d.running and not self.d.lease and self.d.discover.isChecked()

    def reset(self):
        self.serial+=1
        self.order=[]
        self.page=[]
        self.active=self.key=''
        self.delta=0
        self.older=None

    def clicked(self,item,column):
        if column==0: self.choose(item.text(0))

    def choose(self,name):
        if not self.enabled(): return
        key=vision.normalize(name)
        if key==self.key: return
        self.serial+=1
        self.key=key
        self.delta=0
        self.older=None

    def wheel(self,delta):
        self.serial+=1
        self.delta=max(-1200,min(1200,self.delta+delta))
        self.key=''

    def scroll_action(self,action):
        if (not self.enabled() or not self.page or self.d.search.text()
                or self.d.list.signalsBlocked()): return
        bar=self.d.list.verticalScrollBar()
        diff=bar.sliderPosition()-bar.value()
        if diff and (action!=QAbstractSlider.SliderMove.value or bar.isSliderDown()):
            self.wheel(-120*diff)

    def eventFilter(self,obj,event):
        if obj is self.d.list and event.type()==QEvent.KeyRelease and event.key() in (
                Qt.Key_Up,Qt.Key_Down,Qt.Key_Return,Qt.Key_Home,Qt.Key_End,Qt.Key_PageUp,Qt.Key_PageDown):
            item=self.d.list.currentItem()
            if item: self.choose(item.text(0))
        if event.type()==QEvent.Wheel and self.enabled():
            delta=event.angleDelta().y()
            if obj is self.d.list.viewport() and delta and self.page and not self.d.search.text():
                self.wheel(delta)
                return True
            if (obj is self.d.entries.viewport() and delta>0 and self.d.current
                    and not self.d.entries.verticalScrollBar().value() and not self.d.query.text()):
                self.older=self.d.current
                return True
        return False

    def poll(self):
        d=self.d
        if self.reading:
            try: serial,data,error=self.results.get_nowait()
            except queue.Empty: return
            self.reading=False
            if serial==self.serial and self.enabled():
                if error:
                    self.active=''
                    d.status(error)
                if data: self.apply(*data)
        if not self.enabled():
            if self.page or self.key or self.delta: self.reset()
            return
        if self.older and not d.busy and not self.key:
            target,self.older=self.older,None
            if d.current==target: d.backfill(target,False,browse=True)
        serial,gen,key,delta=self.serial,d.generation,self.key,self.delta
        self.key=''
        self.delta=0
        self.reading=True
        def run():
            def valid(): return serial==self.serial and gen==d.generation
            try: result=read_live(key,delta,valid),''
            except Exception as exc:
                reason=str(exc) if isinstance(exc,RuntimeError) else '无法读取会话控件'
                result=None,'微信联动失败 · '+reason if key or delta else ''
            self.results.put((serial,*result))
        threading.Thread(target=run,daemon=True).start()

    def apply(self,names,selected):
        d=self.d
        keys=list(map(vision.normalize,names))
        page=list(dict.fromkeys(keys))
        if keys.count(selected)!=1: selected=''
        moved=page!=self.page
        changed=selected and selected!=self.active
        if not moved and not changed: return
        if selected: self.active=selected
        if moved:
            autochat.sync(d.store,names,selected)
            # Keep previously seen neighbours on both sides of the viewport.
            old=self.order
            anchor=next((k for k in page if k in old),None)
            pos=max(0,old.index(anchor)-page.index(anchor)) if anchor else len(old)
            rest=[k for k in old if k not in page]
            self.order=rest[:pos]+page+rest[pos:]
            self.page=page
            d.refresh(preserve=True,list_only=True)
        by_name={vision.normalize(item.text(0)):item for item in d.list.rows.values()}
        with QSignalBlocker(d.list):
            if changed and selected in by_name:
                d.list.setCurrentItem(by_name[selected])
                d.select()
            if moved and not d.search.text():
                first=next((by_name[n] for n in page if n in by_name),None)
                if first: d.list.scrollToItem(first,QAbstractItemView.PositionAtTop)
