import ctypes, re, time, multiprocessing as mp
import threading
from functools import lru_cache

def find(allow_minimized=False):
    import win32gui as g, win32process as wp, win32api, win32con, os
    windows=[]
    def visit(h,_):
        if not (g.IsWindowVisible(h) and g.GetClassName(h)=='Qt51514QWindowIcon'
                and g.GetWindowText(h) in ('微信','Weixin')): return
        pid=wp.GetWindowThreadProcessId(h)[1]
        handle=win32api.OpenProcess(0x410,False,pid)
        try:
            if os.path.basename(wp.GetModuleFileNameEx(handle,0)).lower()=='weixin.exe':
                windows.append((h,pid))
        finally: handle.Close()
    g.EnumWindows(visit,None)
    if len(windows)!=1: raise RuntimeError('未找到唯一微信主窗口，请检查登录及窗口版本')
    if not allow_minimized and g.IsIconic(windows[0][0]): raise RuntimeError('微信已最小化，请手动还原')
    return windows[0]

def grab_child(pipe):
    try:
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        from windows_capture import WindowsCapture
        import numpy as np
        target=find()
        cap=WindowsCapture(window_hwnd=target[0],cursor_capture=False)
        frames=[]
        @cap.event
        def on_frame_arrived(frame,control):
            if not frames: frames.append(np.ascontiguousarray(frame.frame_buffer[:,:,:3]))
            control.stop()
        @cap.event
        def on_closed(): pass
        cap.start()
        if not frames or find()!=target: raise RuntimeError('未取得稳定画面')
        pipe.send(frames[0])
    except Exception as e:
        pipe.send(str(e) if type(e)==RuntimeError else type(e).__name__)
    finally: pipe.close()

def stream_child(pipe):
    """Hold one WGC session. Keep only the most recent owned frame."""
    session=None
    try:
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        from windows_capture import WindowsCapture
        target=find()
        cap=WindowsCapture(window_hwnd=target[0],cursor_capture=False)
        ready=threading.Event()
        latest=None
        serial=0
        @cap.event
        def on_frame_arrived(frame,control):
            nonlocal latest,serial
            serial+=1
            latest=(serial,frame.frame_buffer[:,:,:3].copy())
            ready.set()
        @cap.event
        def on_closed():
            ready.set()
        session=cap.start_free_threaded()
        while not session.is_finished():
            if not pipe.poll(.4):
                if find()!=target: break
                continue
            if pipe.recv()!='read': break
            if not ready.wait(5) or latest is None or session.is_finished() or find()!=target:
                raise RuntimeError('微信捕获中断')
            pipe.send(latest)
    except (EOFError,BrokenPipeError):
        pass
    except Exception as e:
        try: pipe.send(str(e) if type(e)==RuntimeError else type(e).__name__)
        except OSError: pass
    finally:
        pipe.close()
        if session is not None and not session.is_finished(): session.stop()


class PersistentCapture:
    def __init__(self):
        self.child=self.pipe=None
        self.closed=False
        self.serial=0
        self.lock=threading.Lock()

    def _stop(self):
        if self.child is None: return
        try:
            if self.child.is_alive():
                try: self.pipe.send('stop')
                except OSError: pass
            self.child.join(.8)
            if self.child.is_alive():
                self.child.kill()
                self.child.join()
        finally:
            self.pipe.close()
            self.child=self.pipe=None

    def read(self):
        with self.lock:
            if self.closed: raise RuntimeError('已停止采集')
            if self.child is None or not self.child.is_alive():
                self._stop()
                find()
                parent,worker=mp.Pipe()
                child=mp.Process(target=stream_child,args=(worker,),daemon=True)
                try: child.start()
                finally: worker.close()
                self.pipe,self.child=parent,child
            try:
                self.pipe.send('read')
                if not self.pipe.poll(9): raise RuntimeError('等待微信画面超时')
                data=self.pipe.recv()
                if isinstance(data,str): raise RuntimeError(data)
                self.serial,frame=data
            except (EOFError,OSError,RuntimeError) as e:
                self._stop()
                if isinstance(e,RuntimeError): raise
                raise RuntimeError('微信窗口已变化，下轮重新连接') from e
            if frame.std()<2: raise RuntimeError('空白画面')
            return frame

    def close(self):
        self.closed=True
        with self.lock: self._stop()


def grab(session=None):
    if session is not None: return session.read()
    rx,tx=mp.Pipe(False)
    child=mp.Process(target=grab_child,args=(tx,),daemon=True)
    child.start()
    tx.close()
    try:
        if not rx.poll(10): raise RuntimeError('采集超时，请检查微信窗口')
        frame=rx.recv()
        if isinstance(frame,str): raise RuntimeError(frame)
        if frame.std()<2: raise RuntimeError('空白画面')
        return frame
    finally:
        rx.close()
        child.join(.5)
        if child.is_alive(): child.kill();child.join()

@lru_cache(1)
def engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1)

def recognize(img):
    import cv2
    if min(img.shape[:2])<12: return []
    scale=min(2,1600/max(img.shape[:2]))
    result,_=engine()(cv2.resize(img,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC),use_cls=False)
    return [(text.strip(),score,[(x/scale,y/scale) for x,y in box]) for box,text,score in result or []]

def read(img):
    return [(text,score) for text,score,_ in recognize(img) if score>=.65]

def normalize(s):
    return re.sub(r'\s','',s).replace('（','(').replace('）',')')

def title(frame,box):
    x,y,r,b=box
    tokens=recognize(frame[y:b,x:r])
    if not tokens or min(v for _,v,_ in tokens)<.82: return ''
    if any(min(p[0] for p in box)<1 or max(p[0] for p in box)>r-x-1 for _,_,box in tokens): return ''
    return normalize(''.join(t for t,_,_ in tokens))

def previews(img):
    import cv2, numpy as np
    gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    edges=cv2.Canny(gray,45,125)
    mask=cv2.morphologyEx(edges,cv2.MORPH_CLOSE,np.ones((9,9),np.uint8))
    boxes,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    for c in boxes:
        x,y,w,h=cv2.boundingRect(c)
        if w<92 or h<76 or w>img.shape[1]*.83 or h>img.shape[0]*.9: continue
        roi=img[y:y+h,x:x+w]
        sub=gray[y:y+h,x:x+w]
        if sub.std()<22 or np.bincount(sub.ravel()).max()>.72*w*h: continue
        if cv2.contourArea(c)<.55*w*h: continue
        # Reject likely chat bubbles using text regions located by the bundled OCR network.
        text_area=0
        labels=[]
        for text,score,box in recognize(roi):
            if score<.60: continue
            labels.append(text)
            text_area+=cv2.contourArea(np.asarray(box,dtype=np.float32))
        drawing=re.search('图纸|平面图|立面图|节点图|效果图|尺寸|设计|施工|比例|标注|版次|变更', ''.join(labels))
        if not drawing and (text_area>.26*w*h or np.bincount(sub.ravel()).max()>.45*w*h): continue
        yield cv2.imencode('.png',roi)[1].tobytes()

def analyze(frame,configs):
    height,width=frame.shape[:2]
    cache={}
    found=[]
    for i,conf,allow in configs:
        if [width,height]!=conf['size']: continue
        box=tuple(conf['head'])
        if box not in cache: cache[box]=title(frame,box)
        if cache[box] and cache[box]==conf['token']: found.append((i,conf,allow))
    if len(found)!=1: return None
    i,conf,allow=found[0]
    return messages(frame,i,conf['body'],allow)

def is_counter(text):
    return bool(re.fullmatch(r'[›»↓>﹀]*\d+\+?条(?:新|未读)消息[›»↓>﹀]*',re.sub(r'\s','',text)))


def bubble_rows(area,scale,reference=None,notices=None):
    """Combine adjacent OCR lines only when aligned within one message bubble."""
    import numpy as np
    from chat_time import separator, LABEL
    rows=[]
    for text,score,points in recognize(area):
        if not text or score<.70: continue
        if is_counter(text):
            if notices is not None: notices.append(text)
            continue
        x,y=map(min,zip(*points))
        r,b=map(max,zip(*points))
        if r<52*scale or x>area.shape[1]-48*scale: continue
        rows.append((y/scale,x/scale,r/scale,b/scale,text))
    lines=[]
    for y,x,r,b,text in sorted(rows):
        if lines and abs(y-lines[-1][0])<5:
            lines[-1][4].append((x,text))
            lines[-1][1]=min(x,lines[-1][1])
            lines[-1][2]=max(r,lines[-1][2])
            lines[-1][3]=max(b,lines[-1][3])
        else:
            lines.append([y,x,r,b,[(x,text)]])
    result=[]
    stamped=[]
    stamp=None
    speaker=''
    last_bottom=last_left=-100
    for y,x,r,b,parts in lines:
        text=''.join(t for _,t in sorted(parts))
        center=abs((x+r)/2-area.shape[1]/(2*scale))<30
        compact=re.sub(r'\s','',text).replace('：',':')
        if center and (LABEL.fullmatch(compact) or compact in ('昨天','今天','以下为新消息','前天')):
            stamp=separator(text,reference)
            speaker=''
            last_bottom=-100
            continue
        # A left-aligned name sits beside an avatar, above the indented text.
        avatar=area[max(0,int(y*scale)):int((y+18)*scale),int(15*scale):int(49*scale)]
        if 55<=x<=68 and b-y<=21 and avatar.size and np.std(avatar)>9:
            speaker=text
            last_bottom=b
            last_left=x
            continue
        before=len(result)
        if speaker:
            if 68<=x<=86 and 0<=y-last_bottom<=25:
                result.append((speaker,text))
            elif x>=70:
                result.append(('',text))
            speaker=''
        elif result and 0<=y-last_bottom<9 and abs(x-last_left)<6:
            who,previous=result[-1]
            result[-1]=(who,previous+text)
        else:
            result.append(('',text))
        if len(result)>before: stamped.append(stamp)
        last_bottom,last_left=b,x
    return [(*item,t) if t else item for item,t in zip(result,stamped)]


def messages(frame,i,box,allow,scale=None,notices=None):
    x,y,r,b=box
    area=frame[y:b,x:r]
    if scale:
        text=bubble_rows(area,scale,notices=notices)
    else:
        text='\n'.join(t for t,_ in read(area) if len(t)>1 and not is_counter(t) and not re.fullmatch(r'\d+:\d+|昨天|今天|以下为新消息',t))
    return i,text,list(previews(area)) if allow else []
