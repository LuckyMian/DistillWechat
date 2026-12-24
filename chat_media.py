"""Extract rendered chat media and retain a stable thumbnail identity."""
from dataclasses import dataclass
from hashlib import sha256
import re


@dataclass(frozen=True)
class Clip:
    kind: str
    box: tuple
    data: bytes
    large: bytes = b''

    @property
    def marker(self):
        return f'[{self.kind}] {sha256(self.data).hexdigest()[:12]}'


_CARD_WORDS = re.compile(
    r'微信转账|已收款|已被接收|请收款|已退还|已过期|待收款|已收钱|转账给|转账|微信红包|已领取|已领完|红包'
)


def _is_transfer_card(crop, hsv_crop, scale):
    """Detect WeChat transfer/red-packet cards so they are OCR'd as text, not saved as images."""
    h, w = hsv_crop.shape[:2]
    px = lambda n: max(1, round(n * scale))
    if not (px(160) <= w <= px(380) and px(60) <= h <= px(165) and 1.7 <= w / h <= 3.8):
        return False
    top = hsv_crop[:max(1, round(h * 0.75))]
    orange = (top[:, :, 0] >= 5) & (top[:, :, 0] <= 28) & (top[:, :, 1] >= 28) & (top[:, :, 2] >= 160)
    if orange.mean() < 0.42:
        return False
    bot = hsv_crop[round(h * 0.72):]
    if bot.size and ((bot[:, :, 1] < 50) & (bot[:, :, 2] > 180)).mean() < 0.45:
        return False
    try:
        import vision
        text = ''.join(t for t, score, _ in vision.recognize(crop) if score >= 0.6)
    except Exception:
        return False
    return bool(_CARD_WORDS.search(text))


def marker_key(body):
    match=re.fullmatch(r'\[(?:图片|表情)\] ([0-9a-f]{12})',body)
    return match[1] if match else None


def extract(area,scale=1):
    """Extract picture snapshots, skipping stickers and inline emoji."""
    import numpy as np
    import cv2
    height,width=area.shape[:2]
    px=lambda n:max(1,round(n*scale))
    if width<px(156) or height<px(45): return []
    pixels=area[:,:,:3]
    # Avatars occupy the outer rails. Sample the gap between avatar and bubble.
    bg=np.median(pixels[:,px(51):px(55)],axis=(0,1))
    delta=np.max(np.abs(pixels.astype('int16')-bg.astype('int16')),axis=2)
    hsv=cv2.cvtColor(pixels,cv2.COLOR_BGR2HSV)
    colorful=(hsv[:,:,1]>75)&(hsv[:,:,2]>80)
    gray=cv2.cvtColor(pixels,cv2.COLOR_BGR2GRAY)
    edge=cv2.Canny(gray,35,100)
    clips=[]

    def components(mask,k):
        mask=mask.astype('uint8')
        mask[:,:px(54)]=0
        mask[:,width-px(48):]=0
        merged=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((px(k),px(k)),np.uint8))
        contours,_=cv2.findContours(merged,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x,y,w,h=cv2.boundingRect(contour)
            if y<=1 or y+h>=height-1 or x<px(55) or x+w>width-px(49): continue
            yield x,y,w,h

    def add(kind,x,y,w,h):
        ok,image=cv2.imencode('.png',pixels[y:y+h,x:x+w])
        if ok: clips.append(Clip(kind,(x,y,x+w,y+h),image.tobytes()))

    # Do not archive the entire message area or flat text/voice bubbles.
    for x,y,w,h in components((delta>10)|(edge>0),5):
        if min(w,h)<px(42) or w>width*.83 or h>height*.96: continue
        part=gray[y:y+h,x:x+w]
        coverage=(delta[y:y+h,x:x+w]>10).mean()
        dominant=np.bincount(part.ravel()).max()/(w*h)
        colour=colorful[y:y+h,x:x+w].mean()
        edge_ratio=(edge[y:y+h,x:x+w]>0).mean()
        if coverage<.15 or part.std()<15 or edge_ratio<.009: continue
        # White screenshots can be mostly blank. Require a graphic or dense detail.
        if dominant>.48 and coverage>.91 and colour<.035 and edge_ratio<.125: continue
        if dominant>.42 and coverage>.91 and colour>.80: continue
        if dominant>.82 or (w/h>2.8 and h<px(85)): continue
        if coverage<.65 and colour<.02 and edge_ratio>.20: continue
        if max(w,h)<=px(95): continue
        if max(w,h)<=px(195) and .58<w/h<1.65 and coverage<.9: continue
        if _is_transfer_card(pixels[y:y+h,x:x+w],hsv[y:y+h,x:x+w],scale): continue
        add('图片',x,y,w,h)
    return sorted(clips,key=lambda c:(c.box[1],c.box[0]))
