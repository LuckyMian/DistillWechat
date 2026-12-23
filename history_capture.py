"""Bounded, opt-in history capture. Never move the system pointer or type."""
import ctypes
from ctypes import wintypes
import time

import autochat
import vision
from chat_time import merge_page

SYSTEM={'微信团队','公众号','服务号','订阅号','订阅号消息','折叠的群聊','新的朋友','视频号','微信支付'}

def visible(frame,*,capture=False):
    info=autochat.layout(frame)
    if not info: raise RuntimeError('未识别到微信会话列表')
    gray,left,right,scale,_=info
    rows=autochat.capture_rows(frame,info,True) if capture else autochat.labels(*info,positions=True)
    title,box=autochat.active(frame,gray,right,scale)
    return rows,title,box,left,scale


def point(layout,name):
    rows,_,_,left,s=layout
    key=vision.normalize(name)
    if not key or key.endswith('…') or key in SYSTEM or autochat.folded(key): return None
    found=[(n,y) for n,y in rows if autochat.matches(n,key)]
    if len(found)!=1 or vision.normalize(found[0][0])!=key: return None
    return left+round(74*s),found[0][1]+round(15*s)


def choose(names,current,chats,attempted):
    # A title may be visible even after the user scrolls the conversation list.
    keys=[vision.normalize(n) for n in names]
    for i,name,cat in sorted(chats,key=lambda c:(vision.normalize(c[1])!=current,c[2]!='重要私聊')):
        key=vision.normalize(name)
        if (i in attempted or cat=='不监控' or key in SYSTEM or key.endswith('…')
                or key not in keys or autochat.resolve(names,key,chats) is None):
            continue
        return i,name
    return None


def idle():
    import win32api,win32gui
    if ((win32api.GetTickCount()-win32api.GetLastInputInfo()) & 0xffffffff)<8000: return False
    try: return vision.find()[0]==win32gui.GetForegroundWindow()
    except Exception: return False


class Driver:
    def __init__(self,valid,automatic=False):
        import win32api
        self.target=vision.find()
        self.input=win32api.GetLastInputInfo()
        self.valid=valid
        self.automatic=automatic
        self.operation='补采'
        self.capture=None
        self.lease=None
        self.ignore_other_input=False

    def check(self):
        import win32api,win32gui
        if self.lease is not None:
            if (not self.valid() or not self.lease.active() or self.lease.target!=self.target
                    or vision.find()!=self.target):
                raise RuntimeError('微信接管已停止')
            return
        user_acted=self.input!=win32api.GetLastInputInfo()
        if not self.valid() or (user_acted and (not self.ignore_other_input or win32gui.GetForegroundWindow()==self.target[0])):
            raise RuntimeError('已检测到操作或暂停，停止'+self.operation)
        if self.automatic and win32gui.GetForegroundWindow()!=self.target[0]:
            raise RuntimeError('微信不在前台，停止自动补采')
        if vision.find()!=self.target or not win32gui.IsWindowEnabled(self.target[0]):
            raise RuntimeError('微信窗口状态变化，停止'+self.operation)

    def grab(self):
        self.check()
        frame=vision.grab(self.capture)
        self.check()
        return frame

    def screen_point(self,frame,point):
        self.check()
        rect=wintypes.RECT()
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(self.target[0],9,ctypes.byref(rect),ctypes.sizeof(rect)):
            raise RuntimeError('无法定位微信窗口')
        h,w=frame.shape[:2]
        if abs(rect.right-rect.left-w)>2 or abs(rect.bottom-rect.top-h)>2:
            raise RuntimeError('窗口大小变化，停止补采')
        return rect.left+int(point[0]),rect.top+int(point[1])

    def send(self,frame,point,delta=0,*,double=False):
        import win32gui as gui,win32con as con
        hwnd=self.target[0]
        screen=self.screen_point(frame,point)
        x,y=gui.ScreenToClient(hwnd,screen)
        _,_,cw,ch=gui.GetClientRect(hwnd)
        if not (0<x<cw and 0<y<ch): raise RuntimeError('位置在窗口外')
        def pack(a,b): return (a&65535)|((b&65535)<<16)
        self.check()
        if delta:
            # Let Qt route the wheel to the chat viewport without moving the cursor.
            gui.PostMessage(hwnd,con.WM_MOUSEMOVE,0,pack(x,y))
            gui.PostMessage(hwnd,con.WM_MOUSEWHEEL,(delta&65535)<<16,pack(*screen))
        else:
            gui.PostMessage(hwnd,con.WM_MOUSEMOVE,0,pack(x,y))
            gui.PostMessage(hwnd,con.WM_LBUTTONDOWN,con.MK_LBUTTON,pack(x,y))
            gui.PostMessage(hwnd,con.WM_LBUTTONUP,0,pack(x,y))
            if double:
                gui.PostMessage(hwnd,con.WM_LBUTTONDBLCLK,con.MK_LBUTTON,pack(x,y))
                gui.PostMessage(hwnd,con.WM_LBUTTONUP,0,pack(x,y))
        time.sleep(.42)
        if self.lease is not None and gui.GetForegroundWindow()==hwnd:
            raise RuntimeError('微信成为前台，停止切换')


def vertical_overlap(before, after):
    """After scrolling up, the top of the old viewport moves down. None = ambiguous."""
    import cv2
    import numpy as np
    h,w=before.shape[:2]
    if before.shape!=after.shape or min(h,w)<64: return None
    def edges(img):
        # Ignore the scrollbar, reduce horizontal cost but retain pixel-precise y.
        gray=cv2.cvtColor(img[:,4:-12,:3],cv2.COLOR_BGR2GRAY)
        gray=cv2.resize(gray,(min(256,w-16),h),interpolation=cv2.INTER_AREA)
        return cv2.convertScaleAbs(cv2.Sobel(gray,cv2.CV_16S,1,0))
    old,new=edges(before),edges(after)
    # Choose the first textured band. Never treat empty wallpaper as an anchor.
    band=max(12,h//10)
    for y in range(0,h//2,band):
        template=old[y:y+band]
        if np.count_nonzero(template>32)<template.size*.01: continue
        scores=cv2.matchTemplate(new[y:],template,cv2.TM_CCORR_NORMED).ravel()
        shift=int(scores.argmax())
        if shift<2 or scores[shift]<.84: return None
        scores[max(0,shift-3):shift+4]=0
        if scores.max()>.80: return None
        agreement=cv2.matchTemplate(new[shift:],old[:-shift],cv2.TM_CCORR_NORMED)
        return (h-shift)/h if agreement.item()>=.78 else None
    return None


def locate_session(driver,key,frame,layout,progress):
    """Locate a session for manual backfill or a confirmed reply."""
    import wx_access
    original=layout[1]
    def verified():
        if not layout[0]:
            raise RuntimeError('未识别到普通会话列表，已跳过折叠或不可见聊天')
        if layout[1] and layout[1]!=original:
            raise RuntimeError('查找时当前聊天已变化，请核对后重试')
        if sum(autochat.matches(n,key) for n,_ in layout[0])>1:
            raise RuntimeError('存在同名或相似会话，无法唯一定位')
        return point(layout,key)

    if verified(): return frame,layout
    progress('正在微信普通会话列表中定位目标…')
    state=wx_access.reveal_session(driver,key)
    if state=='duplicate': raise RuntimeError('微信列表中有同名会话，无法唯一定位')
    if state=='scrolled':
        frame=driver.grab()
        layout=visible(frame,capture=True)
        if verified(): return frame,layout

    # WeChat may expose only the visible UIA children. Scan overlapping pages
    # above the starting position, then down from the upper boundary.
    for direction,limit in ((1,12),(-1,36)):
        stationary=0
        for step in range(limit):
            rows,_,_,left,scale=layout
            progress(f'查找普通会话 · 向{"上" if direction>0 else "下"}翻页 {step+1}/{limit}')
            y=rows[len(rows)//2][1]+round(12*scale)
            driver.send(frame,(left+round(75*scale),y),direction*120*min(3,max(1,len(rows)//2)))
            frame=driver.grab()
            layout=visible(frame,capture=True)
            if verified(): return frame,layout
            stationary=stationary+1 if rows==layout[0] else 0
            if stationary>=2: break
    raise RuntimeError('普通列表翻页后仍未找到目标，请核对会话全名并确认聊天未折叠')


def collect(name,driver,steps=3,progress=lambda _:None,newest=False,media=None,*,browse=False):
    """Check the full title on every page before reading any message text."""
    import numpy as np
    import wx_access
    live=type(driver) is Driver
    def checked(frame):
        layout=visible(frame,capture=True)
        if layout[1]==key and not autochat.listed([n for n,_ in layout[0]],key):
            raise RuntimeError('目标不在普通会话列表，已跳过折叠或不可见聊天')
        return layout
    def destination(layout,target):
        if live and any(n.endswith('…') for n,_ in layout[0]):
            layout=(wx_access.expand(layout[0],wx_access.sessions()),*layout[1:])
        return point(layout,target)
    def unchanged(a,b):
        # A transient scrollbar alone is not a new page.
        diff=np.abs(a[::3,:-12:3].astype('int16')-b[::3,:-12:3])
        return (diff>24).mean()<.001
    key=vision.normalize(name)
    frame=driver.grab()
    if not key or key.endswith('…') or key in SYSTEM or autochat.folded(key):
        raise RuntimeError('会话名称不完整或属于系统入口')
    if browse:
        layout=checked(frame)
        if layout[1]!=key or not layout[2]:
            raise RuntimeError('请先在微信中选中该聊天并保持会话可见')
    elif live and not getattr(driver,'automatic',True) and not newest:
        layout=visible(frame,capture=True)
        frame,layout=locate_session(driver,key,frame,layout,progress)
    else:
        layout=checked(frame)
    original=layout[1]
    if original!=key:
        target=destination(layout,key)
        if not target: raise RuntimeError('未能在普通列表唯一定位目标，已跳过')
        driver.send(frame,target)
        for attempt in range(3):
            if attempt:
                progress('等待微信加载目标会话…')
                time.sleep(.35)
            frame=driver.grab()
            layout=checked(frame)
            if layout[1]==key and layout[2]: break
            if layout[1] and layout[1] not in (original,key): break
    if layout[1]!=key or not layout[2]:
        raise RuntimeError('未能确认目标标题与输入区，已跳过')
    if sum(autochat.matches(n,key) for n,_ in layout[0])>1:
        raise RuntimeError('存在同名聊天，已跳过')
    if live:
        driver.is_group=autochat.is_group_frame(frame)
    if newest:
        box=layout[2]
        x,y,r,b=box
        for _ in range(12):
            previous=frame[y:b,x:r]
            driver.send(frame,((x+r)//2,(y+b)//2),-120*12)
            frame=driver.grab()
            layout=checked(frame)
            if layout[1]!=key or layout[2]!=box:
                raise RuntimeError('新消息定位后标题或布局变化，跳过正文')
            if unchanged(previous,frame[y:b,x:r]): break
        else:
            raise RuntimeError('仍未到达最新消息，稍后重试')
    pages=[]
    steps=min(max(int(steps),0),24)
    scale=layout[4]
    offset=0
    ticks=1
    corrections=0
    uncertain=0
    status='已完成'
    try:
        for step in range(steps+1):
            box=layout[2]
            x,y,r,b=box
            area=frame[y:b,x:r]
            pages.append((area.copy(),wx_access.messages(key) if live else []))
            if live and media is not None and hasattr(driver,'known_images'):
                from chat_media import extract
                import project_images
                clips=[c for c in extract(area,scale) if c.marker not in media]
                if clips:
                    progress('正在核验项目图片并尝试保存大图…')
                    project_images.upgrade(driver,key,box,clips)
                    for clip in clips: media[clip.marker]=clip
            progress(f'采集正文 · 已核验 {len(pages)} / {steps+1} 帧')
            if step==steps: break
            if (len(pages)+1)*area.nbytes>192*1024**2:
                status='达到本轮画面缓存上限'
                break
            center=((x+r)//2,(y+b)//2)
            driver.send(frame,center,120*ticks)
            frame=driver.grab()
            layout=checked(frame)
            if layout[1]!=key or layout[2]!=box:
                status='标题或布局改变，已停止'
                break
            candidate=frame[y:b,x:r]
            if step==0 and unchanged(candidate,area):
                # A cached frame or a delayed history load can look like the top.
                progress('首屏未变化，等待历史消息加载…')
                time.sleep(.45)
                frame=driver.grab()
                layout=checked(frame)
                if layout[1]!=key or layout[2]!=box:
                    status='等待加载时标题或布局改变，已停止'
                    break
                candidate=frame[y:b,x:r]
                if unchanged(candidate,area):
                    progress('首屏仍未变化，换位置重试上翻…')
                    driver.send(frame,(x+(r-x)*3//4,y+(b-y)//3),120)
                    time.sleep(.35)
                    frame=driver.grab()
                    layout=checked(frame)
                    if layout[1]!=key or layout[2]!=box:
                        status='重试时标题或布局改变，已停止'
                        break
                    candidate=frame[y:b,x:r]
            if unchanged(candidate,area):
                if step==0: status='重试后画面未变化，可能已到顶部或微信未响应滚动'
                break
            offset+=ticks
            ratio=vertical_overlap(area,candidate)
            if ticks==2 and (ratio is None or ratio<.25):
                if corrections>=2:
                    status='无法确认翻页衔接，停止补采'
                    break
                corrections+=1
                progress('重叠不足，回退一格复核…')
                driver.send(frame,center,-120)
                offset-=1
                ticks=1
                frame=driver.grab()
                layout=checked(frame)
                if layout[1]!=key or layout[2]!=box:
                    status='纠偏时标题或布局改变，已停止'
                    break
                candidate=frame[y:b,x:r]
                if unchanged(candidate,area):
                    offset-=1
                    break
                ratio=vertical_overlap(area,candidate)
            if ratio is None:
                uncertain+=1
                ticks=1
                progress('未找到可靠重叠，按单格继续，可能存在缺口')
            elif ratio<.25:
                status=f'单格重叠仅 {ratio:.0%}，停止补采'
                break
            else:
                progress(f'相邻画面重叠 {ratio:.0%}')
                ticks=2 if (1-ratio)/ticks<.27 and corrections<2 else 1
        if not browse and layout[1]==key and layout[2]==box:
            progress('正在尝试返回原阅读位置…')
            for _ in range(offset):
                driver.send(frame,((x+r)//2,(y+b)//2),-120)
                frame=driver.grab()
                layout=checked(frame)
                if layout[1]!=key or layout[2]!=box:
                    raise RuntimeError('恢复时标题或布局改变')
            if not newest and original and original!=key:
                if not offset:
                    frame=driver.grab()
                    layout=checked(frame)
                previous=destination(layout,original)
                if (not previous and live and not driver.automatic and layout[1]==key
                        and layout[0] and not autochat.folded(original)
                        and wx_access.reveal_session(driver,original)=='scrolled'):
                    frame=driver.grab()
                    layout=visible(frame,capture=True)
                    previous=destination(layout,original)
                if layout[1]==key and previous:
                    driver.send(frame,previous)
                else: status='原会话不在可见列表，停留在目标聊天'
    except RuntimeError:
        if not pages: raise
        status='操作中断，保留已核验画面'
    lines=[]
    for j,(area,texts) in enumerate(reversed(pages),1):
        progress(f'正在识别历史消息 · {j} / {len(pages)} 帧')
        clips=[]
        if media is not None:
            from chat_media import extract
            clips=extract(area,scale)
            for clip in clips: media.setdefault(clip.marker,clip)
        rows=vision.bubble_rows(area,scale,media=clips)
        merge_page(lines,wx_access.restore_quotes(rows,texts) if texts else rows)
    if uncertain: status+=f' · {uncertain} 处重叠待核对'
    if corrections: status+=f' · 纠偏 {corrections} 次'
    if not lines: status+=' · 未识别到正文'
    if live and getattr(driver,'missed_images',0): status+=' · 部分大图未核实，保留快照'
    return lines,len(pages),status
