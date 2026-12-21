"""WeChat 4 desktop layout. Coordinates are relative to a validated WGC frame."""
import re
import vision


def spans(mask):
    import numpy as np
    ends=np.flatnonzero(np.diff(np.r_[0,mask,0]))
    return list(zip(ends[::2],ends[1::2]))


def layout(frame):
    import cv2, numpy as np
    g=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY).astype(np.int16)
    h,w=g.shape
    borders=np.flatnonzero((abs(np.diff(g,axis=1))>=3).mean(0)>.56)+1
    for left in borders:
        if not 43<=left<=155: continue
        s=left/61
        for right in borders:
            if not left+145*s<right<min(left+540*s,w-205*s): continue
            # Rows are anchored to the contiguous avatar band, not a fixed scroll offset.
            patch=g[:,left+round(15*s):left+round(45*s)]
            base=g[:,left+round(7*s),None]
            hit=((abs(patch-base)>10).mean(1)>.22).astype('uint8')
            hit=cv2.morphologyEx(hit[:,None],cv2.MORPH_CLOSE,np.ones((max(3,round(4*s)),1),'uint8'))
            starts=[int(a) for a,b in spans(hit[:,0]) if a>=68*s and 23*s<=b-a<=44*s]
            if not starts: continue
            if len(starts)>1 and not any(56*s<=v<=75*s for v in np.diff(starts)): continue
            return g,int(left),int(right),s,starts
    return None


def labels(gray,left,right,s,starts):
    import numpy as np, cv2
    crops=[]
    for y in starts:
        # Only the upper name line. Drop muted timestamps, lower previews and badges.
        p=gray[y-physical(2,s):y+physical(20,s),left+physical(54,s):right-physical(8,s)]
        if p.size==0: continue
        bg=int(np.median(p))
        ink=(p-bg if bg<128 else bg-p)
        mask=ink>max(58,(255-bg if bg<128 else bg)*.46)
        cols=np.flatnonzero(mask.any(0))
        if len(cols)<3 or cols[0]>12*s: continue
        gaps=np.flatnonzero(np.diff(cols)>13*s)
        end=cols[gaps[0]] if len(gaps) else cols[-1]
        rows=np.flatnonzero(mask[:,:end+1].any(1))
        if len(rows)<6*s: continue
        glyph=ink[max(0,rows[0]-physical(3,s)):rows[-1]+physical(4,s),
                  max(0,cols[0]-physical(3,s)):end+physical(4,s)]
        crops.append(cv2.cvtColor(np.clip(255-glyph*1.45,0,255).astype('uint8'),cv2.COLOR_GRAY2BGR))
    if not crops: return []
    result,_=vision.engine().text_rec(crops,False)
    names=[]
    for text,score,*_ in result:
        name=re.sub(r'[.。…]{2,}$','…',text.strip())
        if score>=.78 and name and not re.fullmatch(r'搜索|聊天|通讯录|\d{1,2}[:：]\d{2}|[.。…]+',name):
            names.append(name)
    return names


def physical(points,s):
    return int(round(points*s))


def scan(frame):
    info=layout(frame)
    if not info: return [],'',None
    g,left,right,s,starts=info
    names=labels(*info)
    return names,*active(frame,g,right,s)


def active(frame,g,right,s):
    import numpy as np
    h,w=g.shape
    # Require a separator below the header AND a separator above the editor.
    pane=g[:,right+physical(8,s):w-physical(18,s)]
    lines=np.flatnonzero((abs(np.diff(pane,axis=0))>=3).mean(1)>.79)+1
    heads=[int(y) for y in lines if 65*s<=y<=108*s]
    if not heads: return '',None
    top=max(heads)
    editors=[int(y) for y in lines if max(top+75*s,h*.40)<y<h-82*s]
    tokens=vision.recognize(frame[max(0,top-physical(45,s)):top-physical(2,s),
                                   right+physical(8,s):w-physical(49,s)])
    tokens.sort(key=lambda t:min(p[0] for p in t[2]))
    if not tokens or min(p[0] for p in tokens[0][2])>36*s: return '',None
    parts=[]
    last=None
    for text,score,box in tokens:
        x=min(p[0] for p in box)
        if last is not None and x-last>20*s: break
        if score<.82: return '',None
        parts.append(text)
        last=max(p[0] for p in box)
    title=re.sub(r'\(\d+\)$','',vision.normalize(''.join(parts)))
    if not title or title.endswith(('…','..')): return '',None
    return title, (right+physical(6,s),top+2,w-physical(12,s),min(editors)-2) if editors else None


def matches(name,title):
    name=vision.normalize(name)
    if name.endswith('…'): return len(name)>=4 and title.startswith(name[:-1])
    return name==title


def resolve(names,title,chats):
    if not title or sum(matches(n,title) for n in names)!=1: return None
    found=[(i,cat) for i,name,cat in chats if matches(name,title)]
    if len(found)!=1 or found[0][1]=='不监控': return None
    if not any(i==found[0][0] and vision.normalize(name)==title for i,name,cat in chats): return None
    return found[0]


def sync(store,names,title=''):
    seen={vision.normalize(r['name']):r['id'] for r in store.db.execute('SELECT id,name FROM chats')}
    added=0
    if title and title not in seen and sum(matches(n,title) for n in names)==1:
        prefixes=[key for key in seen if matches(key,title)]
        if len(prefixes)==1:
            old=prefixes[0]
            with store.db:
                store.db.execute('UPDATE chats SET name=? WHERE id=?',(title,seen[old]))
            seen[title]=seen.pop(old)
            added+=1
    for name in names:
        key=vision.normalize(name)
        if key.endswith('…'):
            if title and matches(key,title) and sum(matches(n,title) for n in names)==1:
                key=name=title
            elif any(matches(key,full) for full in seen): continue
        if key in seen or not key: continue
        seen[key]=store.add(name)
        added+=1
    return added
