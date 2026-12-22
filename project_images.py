"""Open only verified WeChat image bubbles and match the enlarged content."""
from dataclasses import replace
import time
import vision
import wx_access


def enlarged(data,frame):
    import cv2
    import numpy as np
    small=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR)
    if small is None: return
    return feature_match(small,frame) or document_match(small,frame)


def document_match(small,frame):
    """White tables often have too few unique SIFT points. Verify the text
    and layout at thumbnail scale before accepting a page-sized region."""
    import cv2
    import numpy as np
    h,w=small.shape[:2]
    if min(h,w)<40 or (small.min(axis=2)>190).mean()<.55: return
    white=(frame[:,:,:3].min(axis=2)>190).astype('uint8')
    page=cv2.morphologyEx(np.pad(white,5),cv2.MORPH_CLOSE,np.ones((9,9),'uint8'))[5:-5,5:-5]
    _,_,stats,_=cv2.connectedComponentsWithStats(page)
    matches=[]
    for x,y,width,height,area in stats[1:]:
        if width<w*1.2 or height<h*1.2 or area<width*height*.6: continue
        if abs(width*h/(height*w)-1)>.035: continue
        crop=frame[max(0,y-2):y+height+2,max(0,x-2):x+width+2,:3]
        check=cv2.resize(crop,(w,h),interpolation=cv2.INTER_AREA)
        a,b=small[4:-4,4:-4],check[4:-4,4:-4]
        if cv2.absdiff(a,b).mean()>16: continue
        def detail(image):
            gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
            blurred=cv2.GaussianBlur(gray,(5,5),1).astype('float32')
            # Suppress repeating grid lines and the white background.
            return blurred-np.median(blurred,axis=1,keepdims=True)
        ref,actual=detail(a),detail(b)
        if min(ref.std(),actual.std())<8: continue
        def similarity(p,q):
            return cv2.matchTemplate(p,q,cv2.TM_CCOEFF_NORMED)[0,0]
        if similarity(ref,actual)<.94: continue
        if any(similarity(p,q)<.85 for p,q in zip(np.array_split(ref,4),np.array_split(actual,4))
               if max(p.std(),q.std())>6): continue
        matches.append(crop)
    if len(matches)==1:
        ok,png=cv2.imencode('.png',matches[0])
        if ok: return png.tobytes()


def feature_match(small,frame):
    import cv2
    import numpy as np
    h,w=small.shape[:2]
    H,W=frame.shape[:2]
    # Estimate position and scale from content, not from viewer chrome or DPI.
    sift=cv2.SIFT_create(nfeatures=3000)
    a,x=sift.detectAndCompute(cv2.cvtColor(small,cv2.COLOR_BGR2GRAY),None)
    b,y=sift.detectAndCompute(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY),None)
    if x is None or y is None or len(y)<2: return
    pairs=[p for p,q in cv2.BFMatcher().knnMatch(x,y,k=2) if p.distance<.76*q.distance]
    if len(pairs)<6: return
    src=np.float32([a[p.queryIdx].pt for p in pairs])
    dst=np.float32([b[p.trainIdx].pt for p in pairs])
    matrix,mask=cv2.estimateAffinePartial2D(src,dst,ransacReprojThreshold=4)
    if matrix is None or mask.sum()<6 or abs(matrix[1,0])>.03: return
    scale=matrix[0,0]
    if scale<1.2: return
    l,t=matrix[:,2]
    r,b=l+w*scale,t+h*scale
    if min(l,t,W-r,H-b)<-max(6,scale*3): return
    crop=frame[max(0,round(t)):round(b),max(0,round(l)):round(r),:3]
    check=cv2.resize(crop,(w,h),interpolation=cv2.INTER_AREA)
    # Ignore the thumbnail border, but require agreement across the image.
    diff=cv2.absdiff(check,small)[4:-4,4:-4]
    if diff.mean()>24 or (diff>55).mean()>.14: return
    ok,png=cv2.imencode('.png',crop)
    if ok: return png.tobytes()


def windows(pid):
    import win32gui as gui,win32process
    found=set()
    def visit(hwnd,_):
        if (gui.IsWindowVisible(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1]==pid
                and gui.GetClassName(hwnd).startswith('Qt')):
            l,t,r,b=gui.GetWindowRect(hwnd)
            if r-l>240 and b-t>180: found.add(hwnd)
    gui.EnumWindows(visit,None)
    return found


def image_at(key,point):
    with wx_access.controls() as root:
        if wx_access.title(root)!=key: return False
        x,y=point
        for item in wx_access.find(root,'chat_message_list').GetChildren():
            if not item.AutomationId.endswith('chat_bubble_item_view'): continue
            rect=item.BoundingRectangle
            if rect.left<=x<rect.right and rect.top<=y<rect.bottom:
                return item.Name.strip() in ('[图片]','图片','[Image]','Image') and wx_access.title(root)==key
    return False


def open_large(driver,key,box,clip):
    captured=capture_visible(driver,key,clip.marker,box,clip.box)
    if captured: return captured.large


def capture_visible(driver,key,marker,expected_body=None,expected_rect=None):
    """Only open a matching image in the already visible chat."""
    import win32gui as gui,win32con as con
    import autochat
    from chat_media import extract
    driver.check()
    hwnd,pid=driver.target
    frame=driver.grab()
    _,active,body=autochat.scan(frame,live=True)
    if not body or active!=key or (expected_body and body!=expected_body): return
    x,y,r,b=body
    matches=[c for c in extract(frame[y:b,x:r],autochat.layout(frame)[3])
             if c.marker==marker and (not expected_rect or c.box==expected_rect)]
    if len(matches)!=1: return
    clip=matches[0]
    l,t,right,bottom=clip.box
    point=(x+(l+right)//2,y+(t+bottom)//2)
    screen=driver.screen_point(frame,point)
    if not image_at(key,screen): return
    before=windows(pid)
    driver.send(frame,point,double=True)
    for _ in range(10):
        driver.check()
        opened=windows(pid)-before
        if opened: break
        time.sleep(.15)
    if len(opened)!=1: return
    viewer=opened.pop()
    for delay in (.35,.8):
        time.sleep(delay)
        driver.check()
        if viewer not in windows(pid): return
        data=enlarged(clip.data,vision.grab(viewer=viewer))
        if data:
            driver.check()
            if viewer in windows(pid):
                gui.PostMessage(viewer,con.WM_CLOSE,0,0)
                time.sleep(.2)
            return replace(clip,large=data)


def upgrade(driver,key,box,clips):
    for j,clip in enumerate(clips):
        if clip.kind!='图片' or clip.marker in driver.known_images: continue
        if driver.automatic and time.monotonic()<driver.retry_images.get((key,clip.marker),0): continue
        driver.retry_images[key,clip.marker]=time.monotonic()+300
        try:
            data=open_large(driver,key,box,clip)
        except Exception:
            driver.check()
            data=None
        if data:
            clips[j]=replace(clip,large=data)
            driver.known_images.add(clip.marker)
        else:
            driver.missed_images+=1
            break
