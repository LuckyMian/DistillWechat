"""Attach only our own top-level window to the verified WeChat main window."""
import ctypes
from ctypes import wintypes
import time

from PySide6.QtCore import Qt, QObject, QTimer
from PySide6.QtWidgets import QWidget, QPushButton, QVBoxLayout, QScrollArea, QFrame, QSizePolicy
import win32api
import win32con as c
import win32gui as gui

import vision
from window_lease import same


def placement(frame,work,scale,width,collapsed):
    """Compute physical screen coordinates, including monitors left of primary."""
    x,y,r,b=frame
    l,t,right,bottom=work
    px=lambda n:round(n*scale)
    gap=px(4)
    left_space=x-l-gap
    right_space=right-r-gap
    # Keep the handle on the same side as the expanded panel.
    on_right=right_space>=px(1100) or right_space>=left_space
    room=right_space if on_right else left_space
    if collapsed:
        w,h=px(36),px(118)
    else:
        w=min(px(width),max(px(480),room))
        h=max(px(360),b-y)
    w,h=min(w,right-l),min(h,bottom-t)
    a=r+gap if on_right else x-gap-w
    z=(y+b-h)//2 if collapsed else y
    return (max(l,min(a,right-w)),max(t,min(z,bottom-h)),w,h),on_right


def window_info(hwnd):
    rect=wintypes.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd,9,ctypes.byref(rect),ctypes.sizeof(rect)):
        frame=gui.GetWindowRect(hwnd)
    else:
        frame=(rect.left,rect.top,rect.right,rect.bottom)
    monitor=win32api.MonitorFromWindow(hwnd,c.MONITOR_DEFAULTTONEAREST)
    work=win32api.GetMonitorInfo(monitor)['Work']
    return frame,work,(ctypes.windll.user32.GetDpiForWindow(hwnd) or 96)/96


MOVE_START, MOVE_END = 0x000A, 0x000B  # EVENT_SYSTEM_MOVESIZESTART / END
LOCATION_CHANGE = 0x800B  # EVENT_OBJECT_LOCATIONCHANGE


def stack_after(host,panel):
    """Keep the panel immediately above WeChat, within the same topmost band."""
    def pinned(h):
        return bool(gui.GetWindowLong(h,c.GWL_EXSTYLE)&c.WS_EX_TOPMOST)
    top=pinned(host)
    if top!=pinned(panel):
        return c.HWND_TOPMOST if top else c.HWND_NOTOPMOST
    if gui.GetForegroundWindow()==panel:
        return None
    above=gui.GetWindow(host,c.GW_HWNDPREV)
    if above==panel:
        return None
    if not above or pinned(above)!=top:
        return c.HWND_TOP
    return above


WinEventProc=ctypes.WINFUNCTYPE(None,wintypes.HANDLE,wintypes.DWORD,wintypes.HWND,
                              wintypes.LONG,wintypes.LONG,wintypes.DWORD,wintypes.DWORD)
user32=ctypes.windll.user32
user32.SetWinEventHook.restype=wintypes.HANDLE
user32.SetWinEventHook.argtypes=(wintypes.DWORD,wintypes.DWORD,wintypes.HMODULE,
                                 WinEventProc,wintypes.DWORD,wintypes.DWORD,wintypes.DWORD)
user32.UnhookWinEvent.argtypes=(wintypes.HANDLE,)


class WeChatDock(QObject):
    def __init__(self,desk):
        super().__init__(desk.root)
        self.d=desk
        self.root=root=desk.root
        self.collapsed=desk.store.pref('dock_closed','0')=='1'
        self.moving=False
        self.anchor=None
        self.target=None
        self.next_find=0
        self.hooks=[]
        self.update_timer=QTimer(self)
        self.update_timer.setSingleShot(True)
        self.update_timer.timeout.connect(self.sync)
        self.callback=WinEventProc(self.move_event)
        desk.floating_geometry=root.saveGeometry()
        self.width=max(1100,min(1440,root.normalGeometry().width() if root.isMaximized() else root.width()))
        root.setWindowState(Qt.WindowNoState)
        root.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
        root.setAttribute(Qt.WA_ShowWithoutActivating,True)
        root.setAttribute(Qt.WA_QuitOnClose,True)
        content=QWidget()
        content.setObjectName('desk')
        content.setLayout(root.layout())
        outer=QVBoxLayout(root)
        outer.setContentsMargins(0,0,0,0)
        self.area=QScrollArea()
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setWidgetResizable(True)
        self.area.setWidget(content)
        outer.addWidget(self.area)
        self.handle=QPushButton()
        self.handle.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self.handle.setToolTip('展开微信副窗')
        self.handle.setAccessibleName('展开微信副窗')
        self.handle.setStyleSheet(
            'QPushButton {background:#183b3b;color:#63ebce;border:1px solid #359687;'
            'padding:0;font-size:15px;font-weight:600;border-radius:8px} QPushButton:hover {background:#225651}')
        self.handle.clicked.connect(lambda:self.fold(False))
        outer.addWidget(self.handle)
        self.handle.hide()
        self.fold_button=QPushButton('收起')
        self.fold_button.setToolTip('收起到微信边缘，监控继续运行')
        self.fold_button.clicked.connect(lambda:self.fold(True))
        self.close_button=QPushButton('×')
        self.close_button.setToolTip('退出 DistillWechat')
        self.close_button.clicked.connect(root.close)
        desk.toolbar.insertWidget(1,self.fold_button)
        desk.toolbar.addWidget(self.close_button)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.sync)

    def show(self):
        self.controls()
        self.sync()
        self.timer.start(60)

    def controls(self):
        self.handle.setVisible(self.collapsed)
        self.area.setVisible(not self.collapsed)
        self.root.layout().activate()

    def fold(self,closed):
        self.anchor=None
        self.collapsed=closed
        self.d.store.set('dock_closed',str(int(closed)))
        self.controls()
        self.sync()

    def watch(self,target):
        if target==self.target: return
        self.update_timer.stop()
        for hook in self.hooks:
            user32.UnhookWinEvent(hook)
        self.hooks.clear()
        self.target=target
        self.moving=False
        self.anchor=None
        if target:
            # Out-of-context events arrive on the Qt thread. Keep polling for
            # non-interactive moves and systems where the hook is unavailable.
            for start,end in ((MOVE_START,MOVE_END),(LOCATION_CHANGE,LOCATION_CHANGE)):
                hook=user32.SetWinEventHook(start,end,None,self.callback,target[1],0,0)
                if hook: self.hooks.append(hook)

    def move_event(self,hook,event,hwnd,obj,child,thread,timestamp):
        if not self.target or hwnd!=self.target[0] or obj or child: return
        if event!=LOCATION_CHANGE:
            self.moving=event==MOVE_START
        # Coalesce queued positions and only paint the latest one.
        if not self.update_timer.isActive(): self.update_timer.start(0)

    def position(self,frame,work,scale):
        # Translate the existing surface during a drag. Reflowing the entire
        # workspace or swapping sides every few pixels causes visible trails.
        if self.anchor and (self.moving or win32api.GetAsyncKeyState(c.VK_LBUTTON)&0x8000):
            old,box,right,dpi=self.anchor
            dx,dy=frame[0]-old[0],frame[1]-old[1]
            if scale==dpi and (dx,dy)==(frame[2]-old[2],frame[3]-old[3]):
                x,y,w,h=box
                return (x+dx,y+dy,w,h),right
        box,right=placement(frame,work,scale,self.width,self.collapsed)
        self.anchor=frame,box,right,scale
        return box,right

    def sync(self):
        try:
            now=time.monotonic()
            if now>=self.next_find:
                self.next_find=now+1
                self.watch(vision.find(allow_minimized=True))
            if not self.target or not same(self.target) or not gui.IsWindowVisible(self.target[0]):
                self.watch(None)
                self.root.hide()
                return
            h=self.target[0]
            if gui.IsIconic(h):
                self.anchor=None
                self.root.hide()
                return
            box,right=self.position(*window_info(h))
            if self.collapsed:
                self.handle.setText(('›' if right else '‹')+'\n微\n信\n副\n窗')
            hwnd=int(self.root.winId())
            after=stack_after(h,hwnd)
            x,y,r,b=gui.GetWindowRect(hwnd)
            if (x,y,r-x,b-y)!=box or after is not None:
                flags=c.SWP_NOACTIVATE|c.SWP_NOOWNERZORDER
                if after is None: flags|=c.SWP_NOZORDER
                if (x,y)==box[:2]: flags|=c.SWP_NOMOVE
                if (r-x,b-y)==box[2:]: flags|=c.SWP_NOSIZE
                gui.SetWindowPos(hwnd,after or c.HWND_TOP,*box,flags)
            if not self.root.isVisible(): self.root.show()
        except (RuntimeError,win32api.error,OSError):
            self.watch(None)
            self.root.hide()

    def stop(self):
        self.timer.stop()
        self.watch(None)
