import sys,ctypes as ct,ctypes.wintypes as wt,time
import win32gui as g,win32process as wp,win32ui as ui,numpy as np
u=ct.windll.user32
u.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
h,pid=map(int,sys.argv[1:3])
def valid():
 return wp.GetWindowThreadProcessId(h)[1]==pid and g.GetClassName(h)=='Qt51514QWindowIcon' and g.GetWindowText(h) in ('微信','Weixin') and g.IsWindowVisible(h)
def bounds(x):
 r=wt.RECT()
 if ct.windll.dwmapi.DwmGetWindowAttribute(x,9,ct.byref(r),16):return g.GetWindowRect(x)
 return r.left,r.top,r.right,r.bottom
def state():
 assert valid()
 if g.IsIconic(h):return 'minimized'
 a,b,c,d=bounds(h)
 for i in (1,3,5,7,9):
  for j in (1,3,5,7,9):
   hit=g.WindowFromPoint((a+(c-a)*i//10,b+(d-b)*j//10))
   if hit and u.GetAncestor(hit,2)==h:return 'exposed'
 above=[]
 g.EnumWindows(lambda x,_: above.append(x),None)
 for x in above[:above.index(h)]:
  if not g.IsWindowVisible(x) or g.IsIconic(x) or g.GetWindowLong(x,-20)&0x80020:continue
  cloak=wt.DWORD()
  if ct.windll.dwmapi.DwmGetWindowAttribute(x,14,ct.byref(cloak),4) or cloak.value:continue
  l,t,r,z=bounds(x)
  if l<=a and t<=b and r>=c and z>=d and (u.IsZoomed(x) or min(a-l,b-t,r-c,z-d)>=10):return 'covered'
 return 'normal_coverage_unconfirmed'
def stats(arr):
 y,x=arr.shape[:2]
 v=arr[y//5:4*y//5:3,x//5:4*x//5:3,:3].mean(2)
 print('probe size',x,y,'inner_sd',round(float(v.std()),2),'levels',np.unique(v.astype('uint8')).size,'edges_pct',round(float((abs(np.diff(v))>16).mean()*100),3))
s=state()
print('probe state',s)
def stream(seconds):
    from windows_capture import WindowsCapture
    cap = WindowsCapture(window_hwnd=h, cursor_capture=False)
    start = time.monotonic()
    previous = None
    frames = samples = changes = 0
    next_sample = start
    interrupted = False

    @cap.event
    def on_frame_arrived(frame, control):
        nonlocal frames, samples, changes, previous, next_sample, interrupted
        now = time.monotonic()
        if interrupted or state() != 'covered':
            interrupted = True
            control.stop()
            return
        frames += 1
        if now < next_sample:
            return
        next_sample = now + .25
        samples += 1
        if previous is None:
            stats(frame.frame_buffer)
        current = frame.frame_buffer[12:-12:2, 12:-12:2, :3].astype(np.int16)
        if previous is not None and previous.shape == current.shape:
            diff = (np.abs(current - previous) > 24).any(axis=2)
            if diff.sum() > 12:
                changes += 1
                cut = int(diff.shape[1] * .36)
                print('probe change', time.strftime('%H:%M:%S'),
                      int(diff[:, :cut].sum()), int(diff[:, cut:].sum()))
        previous = current

    @cap.event
    def on_closed():
        pass

    consume = on_frame_arrived
    if sys.argv[4] == 'True':
        while time.monotonic() - start < seconds:
            tick = time.monotonic()
            if state() != 'covered':
                interrupted = True
                break
            single = WindowsCapture(window_hwnd=h, cursor_capture=False)

            @single.event
            def on_frame_arrived(frame, control, handle=consume):
                handle(frame, control)
                control.stop()

            single.event(on_closed)
            before = frames
            single.start()
            if interrupted or frames == before:
                interrupted = True
                break
            while time.monotonic() < min(tick + 1, start + seconds):
                if state() != 'covered':
                    interrupted = True
                    break
                time.sleep(.05)
            if interrupted:
                break
    else:
        session = cap.start_free_threaded()
        try:
            while time.monotonic() - start < seconds and not session.is_finished():
                if state() != 'covered':
                    interrupted = True
                    break
                time.sleep(.1)
        finally:
            if session.is_finished():
                session.wait()
            else:
                session.stop()
    print('probe frames', frames, 'samples', samples, 'changes', changes,
          'elapsed', round(time.monotonic()-start, 2), 'interrupted', interrupted)
    if not frames or interrupted or time.monotonic()-start < seconds:
        sys.exit(2)

seconds=int(sys.argv[3])
if seconds:
 if s!='covered':sys.exit('continuous requires coverage')
 stream(seconds)
elif s!='minimized':
 from windows_capture import WindowsCapture
 cap=WindowsCapture(window_hwnd=h,cursor_capture=False)
 times=[]
 @cap.event
 def on_frame_arrived(frame,control):
  if not times:
   print('probe during',state())
   stats(frame.frame_buffer)
  times.append(frame.timespan)
  control.stop()
 @cap.event
 def on_closed():pass
 cap.start()
 print('probe frames',len(times))
else:
 a,b,c,d=g.GetWindowPlacement(h)[4]
 w,y=c-a,d-b
 print('probe normal_bounds',w,y)
 assert 0<w<=8192 and 0<y<=8192 and state()==s
 dc=g.GetWindowDC(h)
 src=ui.CreateDCFromHandle(dc)
 tmp=src.CreateCompatibleDC()
 bmp=ui.CreateBitmap()
 bmp.CreateCompatibleBitmap(src,w,y)
 old=tmp.SelectObject(bmp)
 try:
  tmp.FillSolidRect((0,0,w,y),0)
  print('probe PrintWindow',u.PrintWindow(h,tmp.GetSafeHdc(),2))
  stats(np.frombuffer(bmp.GetBitmapBits(True),np.uint8).reshape(y,w,4))
 finally:
  tmp.SelectObject(old)
  g.DeleteObject(bmp.GetHandle())
  tmp.DeleteDC()
  src.Detach() if hasattr(src,"Detach") else None
  g.ReleaseDC(h,dc)
print('probe after',state())
