import ctypes, re, time, multiprocessing as mp
import threading
from functools import lru_cache
from ocr_path import drive_text, is_drive_line, repairs_path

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

def grab_child(pipe,viewer=None):
    try:
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        from windows_capture import WindowsCapture
        import numpy as np
        target=find()
        if viewer is not None:
            import win32process
            if win32process.GetWindowThreadProcessId(viewer)[1]!=target[1]:
                raise RuntimeError('查看器不属于当前微信')
        cap=WindowsCapture(window_hwnd=viewer or target[0],cursor_capture=False)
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


def grab(session=None,*,viewer=None):
    if session is not None: return session.read()
    rx,tx=mp.Pipe(False)
    child=mp.Process(target=grab_child,args=(tx,viewer),daemon=True)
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
    from chat_media import extract
    for clip in extract(img):
        yield clip.data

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


def bubble_boxes(area,scale):
    """Find flat chat bubbles and cards against the local gutter, in physical pixels."""
    import cv2, numpy as np
    height,width=area.shape[:2]
    if width<160*scale or height<15*scale: return []
    pixels=np.ascontiguousarray(area[:,:,:3],dtype=np.uint8)
    bg=int(np.median(pixels[:,round(50*scale):round(54*scale)]))
    hsv=cv2.cvtColor(pixels,cv2.COLOR_BGR2HSV)
    own=cv2.inRange(hsv,(35,60,80),(85,255,255))
    neutral=cv2.inRange(hsv,(0,0,0),(180,32,255))
    neutral[cv2.absdiff(hsv[:,:,2],bg)<9]=0
    boxes=[]
    def avatar_std(y,left_side):
        y1,y2=max(0,y),min(height,y+round(36*scale))
        if left_side:
            patch=pixels[y1:y2,round(12*scale):round(48*scale)]
        else:
            patch=pixels[y1:y2,max(0,width-round(48*scale)):max(0,width-round(12*scale))]
        return float(np.std(patch)) if patch.size else 0.0
    for mask,green in ((own,True),(neutral,False)):
        contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x,y,w,h=cv2.boundingRect(contour)
            if min(w,h)<18*scale or w>width*.85: continue
            area_ratio=cv2.contourArea(contour)/(w*h)
            if area_ratio<.72: continue
            fill_ratio=cv2.countNonZero(mask[y:y+h,x:x+w])/(w*h)
            card=not green and w>=120*scale and h>=50*scale and area_ratio>=.85
            if fill_ratio<(.38 if card else .52): continue
            left_gap,right_gap=x,width-x-w
            if green:
                if not 45*scale<=right_gap<=85*scale: continue
                mine=True
            else:
                left_ok=45*scale<=left_gap<=85*scale
                right_ok=45*scale<=right_gap<=85*scale
                if left_ok and not right_ok: mine=False
                elif right_ok and not left_ok: mine=True
                elif left_ok and right_ok:
                    mine=avatar_std(y,False)>avatar_std(y,True)+5
                else: continue
                if any(bx[4] and max(0,min(x+w,bx[2])-max(x,bx[0]))*max(0,min(y+h,bx[3])-max(y,bx[1]))>.5*w*h
                       for bx in boxes):
                    continue
            boxes.append((x,y,x+w,y+h,mine))
    return boxes


def debug_frame(frame):
    """Return an annotated BGR copy of the conversation region, never saved."""
    import autochat, cv2
    layout=autochat.layout(frame)
    if not layout: raise RuntimeError('未识别到微信会话列表')
    gray,_,right,scale,_=layout
    _,box=autochat.active(frame,gray,right,scale)
    if not box: raise RuntimeError('未识别到聊天区域')
    x,y,r,b=box
    area=frame[y:b,x:r,:3]
    output=area.copy()
    for l,t,r,b,mine in bubble_boxes(area,scale):
        cv2.rectangle(output,(l,t),(r,b),(65,220,65) if mine else (255,145,10),2)
    for text,score,points in recognize(area):
        color=(0,220,255) if score>=.70 else (0,0,255)
        l,t=map(int,map(min,zip(*points)))
        r,b=map(int,map(max,zip(*points)))
        cv2.rectangle(output,(l,t),(r,b),color,1)
        cv2.putText(output,f'{score:.2f}',(l,max(10,t-1)),cv2.FONT_HERSHEY_SIMPLEX,.36,color,1)
    return output


def read_path(area,box,scale,text):
    left,top,right,bottom,_=box
    if bottom-top>44*scale or not is_drive_line(text): return text
    pad=max(1,round(2*scale))
    crop=area[top+pad:bottom-pad,left+round(9*scale):right-pad]
    if not crop.size: return text
    results,_=engine()(crop,use_det=False,use_cls=False)
    for candidate,score in results or []:
        if score>=.85 and repairs_path(candidate,text):
            path=drive_text(candidate)
            return f'"{path}"' if text.startswith(('"','“')) else path
    return text


def bubble_rows(area,scale,reference=None,notices=None,media=()):
    """Combine adjacent OCR lines only when aligned within one message bubble."""
    import numpy as np
    from chat_time import separator, LABEL
    boxes=bubble_boxes(area,scale)
    rows=[]
    for text,score,points in recognize(area):
        if not text or score<.70: continue
        x,y=map(min,zip(*points))
        r,b=map(max,zip(*points))
        if any(l<=(x+r)/2<=right and top<=(y+b)/2<=bottom
               for l,top,right,bottom in (clip.box for clip in media)): continue
        if is_counter(text):
            if notices is not None: notices.append(text)
            continue
        if r<52*scale or x>area.shape[1]-48*scale: continue
        bubble=next((box for box in boxes if box[0]<=(x+r)/2<=box[2]
                     and box[1]<=(y+b)/2<=box[3]),None)
        rows.append((y/scale,x/scale,r/scale,b/scale,text,bubble))
    # The page detector often misses a single digit. Read only complete, small
    # text bubbles that have no detected line, never an avatar or the editor.
    seen={row[-1] for row in rows}
    small=[box for box in boxes if box not in seen and box[1]>0 and box[3]<len(area)
           and 30*scale<=box[2]-box[0]<=55*scale and 28*scale<=box[3]-box[1]<=45*scale]
    if small:
        pad=round(6*scale)
        crops=[area[y+pad:b-pad,x+pad:r-pad] for x,y,r,b,_ in small]
        words,_=engine().text_rec(crops,False)
        for box,(text,score,*_) in zip(small,words):
            x,y,r,b,_=box
            if score>=.88 and re.fullmatch(r'[0-9A-Za-z一-龥]{1,2}',text.strip()):
                rows.append((y/scale,x/scale,r/scale,b/scale,text.strip(),box))
    lines=[]
    for y,x,r,b,text,bubble in sorted(rows):
        if lines and abs(y-lines[-1][0])<5 and bubble==lines[-1][5]:
            lines[-1][4].append((x,text))
            lines[-1][1]=min(x,lines[-1][1])
            lines[-1][2]=max(r,lines[-1][2])
            lines[-1][3]=max(b,lines[-1][3])
        else:
            lines.append([y,x,r,b,[(x,text)],bubble])
    for clip in media:
        x,y,r,b=clip.box
        lines.append([y/scale,x/scale,r/scale,b/scale,clip.marker,None])
    lines.sort(key=lambda row:row[0])
    result=[]
    stamped=[]
    stamp=None
    speaker=''
    last_bottom=last_left=-100
    last_box=None
    width_l=area.shape[1]/scale
    for y,x,r,b,parts,box in lines:
        if isinstance(parts,str):
            right_gap=width_l-r
            if 45<=right_gap<=95 and x>85 and x>right_gap+15:
                who='我'
            elif x<width_l/2 and 0<=y-last_bottom<=30:
                who=speaker
            else:
                who=''
            result.append((who,parts))
            stamped.append(stamp)
            speaker=''
            last_bottom=-100
            last_box=None
            continue
        text=''.join(t for _,t in sorted(parts))
        if box:
            text=read_path(area,box,scale,text)
            if last_box==box:
                who,previous=result[-1]
                result[-1]=(who,previous+text)
            else:
                who='我' if box[4] else (speaker if 0<=y-last_bottom<=30 else '')
                result.append((who,text))
                stamped.append(stamp)
            speaker=''
            last_box=box
            last_bottom=last_left=-100
            continue
        last_box=None
        center=abs((x+r)/2-area.shape[1]/(2*scale))<30
        compact=re.sub(r'\s','',text).replace('：',':')
        if center and (LABEL.fullmatch(compact) or compact in ('昨天','今天','以下为新消息','前天')):
            stamp=separator(text,reference)
            speaker=''
            last_bottom=-100
            continue
        # A left-aligned name sits beside an avatar, above the indented text.
        avatar=area[max(0,int(y*scale)):int((y+18)*scale),int(15*scale):int(49*scale)]
        if 52<=x<=68 and b-y<=21 and avatar.size and np.std(avatar)>9:
            speaker=text
            last_bottom=b
            last_left=x
            continue
        right_aligned=x>=95 and 48<=width_l-r<=95 and (x+r)/2>width_l/2+20
        before=len(result)
        if speaker:
            if 68<=x<=86 and 0<=y-last_bottom<=25:
                result.append((speaker,text))
            elif right_aligned:
                result.append(('我',text))
            elif x>=70:
                result.append(('',text))
            speaker=''
        elif result and 0<=y-last_bottom<9 and abs(x-last_left)<6:
            who,previous=result[-1]
            result[-1]=(who,previous+text)
        elif right_aligned:
            result.append(('我',text))
        else:
            result.append(('',text))
        if len(result)>before: stamped.append(stamp)
        last_bottom,last_left=b,x
    return [(*item,t) if t else item for item,t in zip(result,stamped)]


def messages(frame,i,box,allow,scale=None,notices=None):
    from chat_media import extract
    x,y,r,b=box
    area=frame[y:b,x:r]
    clips=extract(area,scale or 1) if allow else []
    if scale:
        text=bubble_rows(area,scale,notices=notices,media=clips)
    elif clips:
        text=bubble_rows(area,1,notices=notices,media=clips)
    else:
        text='\n'.join(t for t,_ in read(area) if len(t)>1 and not is_counter(t) and not re.fullmatch(r'\d+:\d+|昨天|今天|以下为新消息',t))
    return i,text,clips
