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


class WeChatDock(QObject):
    def __init__(self,desk):
        super().__init__(desk.root)
        self.d=desk
        self.root=root=desk.root
        self.enabled=desk.store.pref('dock_wechat','1')=='1'
        self.collapsed=desk.store.pref('dock_closed','0')=='1'
        self.attached=False
        self.minimized=False
        self.target=None
        self.next_find=0
        self.foreground=None
        self.flags=root.windowFlags()

        # Use a single top-level window for taskbar, shutdown and profile
        # switching. Small work areas can scroll the full workspace.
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
        self.toggle=QPushButton()
        self.toggle.clicked.connect(self.toggle_mode)
        self.fold_button=QPushButton('收起')
        self.fold_button.setToolTip('收起到微信边缘，监控继续运行')
        self.fold_button.clicked.connect(lambda:self.fold(True))
        self.close_button=QPushButton('×')
        self.close_button.setToolTip('退出 DistillWechat')
        self.close_button.clicked.connect(root.close)
        desk.toolbar.insertWidget(1,self.fold_button)
        desk.toolbar.insertWidget(2,self.toggle)
        desk.toolbar.addWidget(self.close_button)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.sync)

    def show(self):
        self.controls()
        self.sync()
        if not self.root.isVisible(): self.root.show()
        self.timer.start(60)

    def controls(self):
        self.toggle.setText('独立窗口' if self.attached else '取消吸附' if self.enabled else '吸附微信')
        self.fold_button.setVisible(self.attached)
        self.close_button.setVisible(self.attached)
        folded=self.attached and self.collapsed
        self.handle.setVisible(folded)
        self.area.setVisible(not folded)
        self.root.layout().activate()

    def toggle_mode(self):
        self.enabled=not self.enabled
        self.d.store.set('dock_wechat',str(int(self.enabled)))
        self.next_find=0
        if not self.enabled:
            self.detach()
            return
        self.sync()
        if not self.attached:
            self.d.status('等待微信主窗口，登录并打开微信后将自动吸附')

    def fold(self,closed):
        self.collapsed=closed
        self.d.store.set('dock_closed',str(int(closed)))
        self.controls()
        self.sync()

    def attach(self):
        root=self.root
        self.d.floating_geometry=root.saveGeometry()
        self.width=max(1100,min(1440,root.normalGeometry().width() if root.isMaximized() else root.width()))
        self.attached=True
        root.setAttribute(Qt.WA_ShowWithoutActivating,True)
        root.setWindowState(Qt.WindowNoState)
        root.setWindowFlags(self.flags | Qt.FramelessWindowHint)
        self.controls()
        root.show()

    def detach(self):
        if self.attached:
            self.attached=False
            self.minimized=False
            self.root.setWindowFlags(self.flags)
            self.controls()
            self.root.restoreGeometry(self.d.floating_geometry)
            del self.d.floating_geometry
            self.root.show()
            self.root.setAttribute(Qt.WA_ShowWithoutActivating,False)
        else:
            self.controls()

    def sync(self):
        if not self.enabled: return
        try:
            now=time.monotonic()
            if now>=self.next_find:
                self.next_find=now+1
                self.target=None
                self.target=vision.find(allow_minimized=True)
            if not self.target: return
            if not same(self.target) or not gui.IsWindowVisible(self.target[0]):
                self.target=None
                self.detach()
                return
            h=self.target[0]
            if not self.attached: self.attach()
            if gui.IsIconic(h):
                if not self.minimized:
                    self.minimized=True
                    self.root.showMinimized()
                return
            if self.minimized:
                self.minimized=False
                self.root.showNormal()
            box,right=placement(*window_info(h),self.width,self.collapsed)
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
                gui.SetWindowPos(hwnd,c.HWND_TOP,*box,flags)
        except (RuntimeError,win32api.error,OSError):
            self.target=None
            self.detach()

    def stop(self):
        self.timer.stop()
