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
        self.last_frame=None
        self.target=None
        self.next_find=0
        self.foreground=None
        self.hook=None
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
        self.root.winId()  # Allow run.ps1 to find the panel even while waiting for WeChat.
        self.sync()
        self.timer.start(60)

    def controls(self):
        self.handle.setVisible(self.collapsed)
        self.area.setVisible(not self.collapsed)
        self.root.layout().activate()

    def fold(self,closed):
        self.collapsed=closed
        self.d.store.set('dock_closed',str(int(closed)))
        self.controls()
        self.sync()

    def watch(self,target):
        if target==self.target: return
        if self.hook:
            user32.UnhookWinEvent(self.hook)
            self.hook=None
        self.target=target
        self.moving=False
        self.last_frame=None
        self.foreground=None
        if target:
            # Out-of-context events arrive on the Qt thread. Keep polling for
            # non-interactive moves and systems where the hook is unavailable.
            self.hook=user32.SetWinEventHook(MOVE_START,MOVE_END,None,self.callback,target[1],0,0)

    def move_event(self,hook,event,hwnd,obj,child,thread,timestamp):
        if not self.target or hwnd!=self.target[0]: return
        self.moving=event==MOVE_START
        QTimer.singleShot(0,self,self.sync)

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
            if self.moving or gui.IsIconic(h):
                self.root.hide()
                return
            frame,work,scale=window_info(h)
            # Custom title bars can move without a system move/size event.
            if (self.last_frame and frame!=self.last_frame and
                    win32api.GetAsyncKeyState(c.VK_LBUTTON)&0x8000):
                self.root.hide()
                return
            self.last_frame=frame
            box,right=placement(frame,work,scale,self.width,self.collapsed)
            if self.collapsed:
                self.handle.setText(('›' if right else '‹')+'\n微\n信\n副\n窗')
            hwnd=int(self.root.winId())
            foreground=gui.GetForegroundWindow()
            raise_panel=foreground==h and self.foreground!=h
            self.foreground=foreground
            x,y,r,b=gui.GetWindowRect(hwnd)
            if (x,y,r-x,b-y)!=box or raise_panel:
                flags=c.SWP_NOACTIVATE|c.SWP_NOOWNERZORDER
                if not raise_panel: flags|=c.SWP_NOZORDER
                if (r-x,b-y)==box[2:]: flags|=c.SWP_NOSIZE
                gui.SetWindowPos(hwnd,c.HWND_TOP,*box,flags)
            if not self.root.isVisible(): self.root.show()
        except (RuntimeError,win32api.error,OSError):
            self.watch(None)
            self.root.hide()

    def stop(self):
        self.timer.stop()
        self.watch(None)
