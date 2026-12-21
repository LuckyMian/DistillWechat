"""Temporary input lock and placement for the verified WeChat main HWND only."""
import ctypes
import multiprocessing as mp
import time

import win32api
import win32con as c
import win32gui as g
import win32process

import vision

USER=ctypes.windll.user32
NO_FOCUS=c.SWP_NOACTIVATE | c.SWP_NOOWNERZORDER
KEEP_SIZE=c.SWP_NOMOVE | c.SWP_NOSIZE
TIMEOUT=20


def same(target):
    h,pid=target
    return (g.IsWindow(h) and win32process.GetWindowThreadProcessId(h)[1]==pid
            and g.GetClassName(h)=='Qt51514QWindowIcon')


def saved_state(target):
    h,_=target
    if not same(target) or not g.IsWindowEnabled(h):
        raise RuntimeError('微信窗口已锁定或有弹窗，请检查是否重复打开监控')
    placement=g.GetWindowPlacement(h)
    topmost=bool(g.GetWindowLong(h,c.GWL_EXSTYLE)&c.WS_EX_TOPMOST)
    work=win32api.GetMonitorInfo(win32api.MonitorFromWindow(h,c.MONITOR_DEFAULTTONEAREST))['Work']
    left,top,right,bottom=work
    scale=(USER.GetDpiForWindow(h) or 96)/96
    w,hgt=min(right-left,round(896*scale)),min(bottom-top,round(648*scale))
    x,y,_,_=g.GetWindowRect(h)
    xywh=(max(left,min(x,right-w)),max(top,min(y,bottom-hgt)),w,hgt)
    return placement,topmost,xywh


def fix_size(target,snapshot):
    h,_=target
    x,y,w,height=snapshot[2]
    if USER.IsZoomed(h) or g.IsIconic(h):
        g.ShowWindow(h,c.SW_SHOWNOACTIVATE)
    l,t,r,b=g.GetWindowRect(h)
    if (l,t,r-l,b-t)!=(x,y,w,height):
        g.SetWindowPos(h,0,x,y,w,height,NO_FOCUS | c.SWP_NOZORDER)


def restore(target,snapshot):
    if not same(target): return
    h,_=target
    placement,topmost,_=snapshot
    try:
        flags,show,mini,maxi,rect=placement
        if show==c.SW_SHOWNORMAL: show=c.SW_SHOWNOACTIVATE
        if show==c.SW_SHOWMINIMIZED: show=c.SW_SHOWMINNOACTIVE
        g.SetWindowPlacement(h,(flags,show,mini,maxi,rect))
        if topmost: g.SetWindowPos(h,c.HWND_TOPMOST,0,0,0,0,NO_FOCUS|KEEP_SIZE)
    finally:
        if same(target): USER.EnableWindow(h,True)


def keeper(pipe,target):
    # A separate process can unlock the original HWND if the GUI crashes.
    USER.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    h,_=target
    locked=False
    try:
        if vision.find(allow_minimized=True)!=target: raise RuntimeError('微信窗口已变更')
        state=saved_state(target)
        pipe.send(state)
        if not pipe.poll(5) or pipe.recv()!='lock': return
        if not same(target) or not g.IsWindowEnabled(h): return
        USER.EnableWindow(h,False)
        locked=not g.IsWindowEnabled(h)
        if not locked: raise RuntimeError('无法锁定微信窗口')
        if state[1]: g.SetWindowPos(h,c.HWND_NOTOPMOST,0,0,0,0,NO_FOCUS|KEEP_SIZE)
        fix_size(target,state)
        pipe.send('ready')
        deadline=time.monotonic()+TIMEOUT
        while time.monotonic()<deadline and same(target):
            if pipe.poll(.5):
                command=pipe.recv()
                if command=='release': break
                deadline=time.monotonic()+TIMEOUT
            if not g.IsWindowVisible(h) or g.IsWindowEnabled(h): break
            fix_size(target,state)
    except (OSError,EOFError): pass
    except Exception as exc:
        try: pipe.send(str(exc) if type(exc)==RuntimeError else '窗口接管失败')
        except OSError: pass
    finally:
        if locked: restore(target,state)
        pipe.close()


class Lease:
    def __init__(self):
        self.target=vision.find(allow_minimized=True)
        self.snapshot=None
        self.pipe,other=mp.Pipe()
        self.proc=mp.Process(target=keeper,args=(other,self.target))
        self.proc.start()
        other.close()
        try:
            if not self.pipe.poll(6): raise RuntimeError('接管启动超时')
            reply=self.pipe.recv()
            if not isinstance(reply,tuple): raise RuntimeError(str(reply))
            self.snapshot=reply
            self.pipe.send('lock')
            if not self.pipe.poll(6) or self.pipe.recv()!='ready':
                raise RuntimeError('微信窗口锁定失败')
        except Exception:
            self.close()
            raise

    def active(self):
        return self.proc.is_alive() and same(self.target) and not g.IsWindowEnabled(self.target[0])

    def pulse(self):
        try:
            if not self.active(): return False
            self.pipe.send('heartbeat')
            return True
        except (EOFError,OSError): return False

    def show(self):
        if self.active():
            g.SetWindowPos(self.target[0],c.HWND_TOP,0,0,0,0,NO_FOCUS|KEEP_SIZE)

    def close(self):
        if self.pipe.closed: return
        try:
            self.pipe.send('release')
        except OSError: pass
        self.pipe.close()
        self.proc.join(2)
        if self.snapshot and same(self.target) and not g.IsWindowEnabled(self.target[0]):
            restore(self.target,self.snapshot)
