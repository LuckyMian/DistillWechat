"""WeChat 4 desktop layout. Coordinates are relative to a validated WGC frame."""
import re
import vision


def folded(name):
    key=vision.normalize(name)
    return bool(re.fullmatch(
        r'(?:[\[【(]?\d+\+?(?:条)?[\]】)]?)?(?:折叠的?群聊|折叠的?聊天|折叠的?会话|折叠置顶聊天|展开置顶聊天|收起置顶聊天|折叠的…|折叠的群…)'
        r'(?:[\[【(]?\d+\+?(?:条|个)?[\]】)]?)?[›>∨∧]?',key))


def listed(names,title):
    key=vision.normalize(title)
    return bool(key and not folded(key) and not key.endswith('…')
                and sum(vision.normalize(n)==key for n in names)==1)


def folded_view(frame,info):
    # In the folded list, individual rows look just like ordinary chats.
    gray,left,right,s,_=info
    bottom=physical(68,s)
    if gray[:bottom,left+4:right-4].std()<2: return False
    tokens=vision.recognize(frame[:bottom,left:right])
    return any(folded(text) for text,_,_ in tokens) or folded(''.join(t for t,_,_ in tokens))


def spans(mask):
    import numpy as np
    ends=np.flatnonzero(np.diff(np.r_[0,mask,0]))
    return list(zip(ends[::2],ends[1::2]))


def layout(frame):
    import cv2, numpy as np
    g=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY).astype(np.int16)
    h,w=g.shape
    borders=np.flatnonzero((abs(np.diff(g,axis=1))>=3).mean(0)>.56)+1
    if not any(43<=x<=155 for x in borders):
        # A scaled screenshot may spread the rail boundary across adjacent pixels.
        edges=(abs(g[:,4:]-g[:,:-4])>=5).mean(0)>.25
        rails=[int((a+b)//2+2) for a,b in spans(edges[:156]) if b-a<=7]
        borders=np.r_[np.asarray(rails,dtype=int),borders]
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


def labels(gray,left,right,s,starts,positions=False):
    import numpy as np, cv2
    crops=[]
    anchors=[]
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
        anchors.append(y)
    if not crops: return []
    result,_=vision.engine().text_rec(crops,False)
    names=[]
    for y,(text,score,*_) in zip(anchors,result):
        name=re.sub(r'[.。…]{2,}$','…',text.strip())
        if score>=.78 and name and not re.fullmatch(r'搜索|聊天|通讯录|\d{1,2}[:：]\d{2}|[.。…]+',name):
            names.append((name,y) if positions else name)
    return names


def physical(points,s):
    return int(round(points*s))


def session_rows(info,live):
    rows=labels(*info,positions=True)
    if live and any(n.endswith('…') for n,_ in rows):
        import wx_access
        return wx_access.expand(rows,wx_access.sessions())
    return rows


def capture_rows(frame,info,live):
    if folded_view(frame,info): return []
    return [(n,y) for n,y in session_rows(info,live) if not folded(n)]


def scan(frame,*,live=False):
    info=layout(frame)
    if not info: return [],'',None
    g,left,right,s,starts=info
    names=[name for name,_ in capture_rows(frame,info,live)]
    title,box=active(frame,g,right,s)
    if not listed(names,title): title,box='',None
    return names,title,box


def monitor(frame,chats,default,*,live=False,confirmed=''):
    info=layout(frame)
    if not info: return [],'',None,[],[]
    g,left,right,s,_=info
    if folded_view(frame,info): return [],'',None,[],[]
    rows=[(n,y) for n,y in session_rows(info,live) if not folded(n)]
    names=[name for name,_ in rows]
    title,box=active(frame,g,right,s)
    if confirmed and not folded(confirmed):
        # WGC can still hold the previous frame just after a chat switch.
        if title!=confirmed and listed(names,title): return names,'',None,[],[]
        # Short names and white-on-green selected labels can fail OCR.
        title=confirmed
        if title not in map(vision.normalize,names): names.append(title)
        if not box: _,box=body_bounds(g,right,s)
    if not listed(names,title): title,box='',None
    previews,unread=sidebar(frame,info,rows,title,chats,default)
    return names,title,box,previews,unread


def sidebar(frame,info,rows,title,chats,default):
    import cv2,numpy as np
    g,left,right,s,_=info
    crops,targets,unread=[],[],[]
    px=lambda v:physical(v,s)
    for name,y in rows:
        if folded(name): continue
        key=vision.normalize(name)
        if not key or sum(vision.normalize(n)==key for n,_ in rows)!=1: continue
        candidates=[(i,cat) for i,n,cat in chats if matches(n,key) or matches(key,vision.normalize(n))]
        if len(candidates)>1: continue
        i,cat=candidates[0] if candidates else (None,default)
        if cat=='不监控' or matches(key,title): continue
        # The unread marker must extend outside the avatar, to avoid red profile photos.
        badge=frame[y-px(9):y+px(6),left+px(41):left+px(57)].astype('int16')
        b,gc,r=cv2.split(badge)
        red=(r>165)&(r-gc>65)&(r-b>50)
        marked=red.sum()>=12*s*s and red[:px(8)].sum()>=4*s*s
        if marked: unread.append((i,name))
        if y+px(39)>len(g): continue
        patch=g[y+px(20):y+px(39),left+px(54):right-px(12)]
        bg=int(np.median(patch[:,:max(1,px(2))]))
        ink=np.abs(patch-bg)
        mask=ink>max(10,min(24,ink.max()*.24))
        cols=np.flatnonzero(mask.any(0))
        if len(cols)<3 or cols[0]>10*s: continue
        gaps=np.flatnonzero(np.diff(cols)>16*s)
        end=cols[gaps[0]] if len(gaps) else cols[-1]
        ys=np.flatnonzero(mask[:,:end+1].any(1))
        if len(ys)<6*s: continue
        ink=ink[max(0,ys[0]-px(2)):ys[-1]+px(3),max(0,cols[0]-px(2)):end+px(3)]
        contrast=np.percentile(ink,97)
        if contrast<14: continue
        crop=np.clip(255-ink*(235/contrast),0,255).astype('uint8')
        crops.append(cv2.cvtColor(crop,cv2.COLOR_GRAY2BGR))
        targets.append((i,name,marked))
    previews=[]
    if crops:
        result,_=vision.engine().text_rec(crops,False)
        for target,(text,score,*_) in zip(targets,result):
            text=text.strip()
            if score>=.72 and text and not re.search(r'草稿|Draft',text,re.I):
                previews.append((*target,text))
    return previews,unread


def body_bounds(g,right,s):
    import numpy as np
    h,w=g.shape
    # Require a separator below the header AND a separator above the editor.
    pane=g[:,right+physical(8,s):w-physical(18,s)]
    lines=np.flatnonzero((abs(np.diff(pane,axis=0))>=3).mean(1)>.79)+1
    # A pinned group announcement replaces the divider under the title.
    # Locate the body below it, but keep the OCR crop on the title itself.
    heads=[int(y) for y in lines if 65*s<=y<=133*s]
    if not heads: return None,None
    top=max(heads)
    title_bottom=min(top,physical(80,s))
    editors=[int(y) for y in lines if max(top+75*s,h*.40)<y<h-82*s]
    return title_bottom,(right+physical(6,s),top+2,w-physical(12,s),min(editors)-2) if editors else None


def _raw_active(frame,g,right,s):
    title_bottom,body=body_bounds(g,right,s)
    if title_bottom is None: return '',None
    w=g.shape[1]
    tokens=vision.recognize(frame[max(0,title_bottom-physical(45,s)):title_bottom-physical(2,s),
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
    return vision.normalize(''.join(parts)),body


MEMBER_COUNT=re.compile(r'\(\d+\)$')


def active(frame,g,right,s):
    raw,box=_raw_active(frame,g,right,s)
    title=MEMBER_COUNT.sub('',raw)
    if not title or title.endswith(('…','..')): return '',None
    return title,box


def is_group_frame(frame):
    """Use the original title before active() strips the WeChat member count."""
    info=layout(frame)
    if not info: return None
    gray,_,right,scale,_=info
    raw,box=_raw_active(frame,gray,right,scale)
    if not raw or not box: return None
    if MEMBER_COUNT.search(raw): return True
    if raw.endswith(('…','..')) or re.search(r'\(\d+$|\d+\)$',raw): return None
    return False


def matches(name,title):
    name=vision.normalize(name)
    if name.endswith('…'): return len(name)>=4 and title.startswith(name[:-1])
    return name==title


def resolve(names,title,chats):
    if not title or folded(title) or sum(matches(n,title) for n in names)>1: return None
    found=[(i,cat) for i,name,cat in chats if matches(name,title)]
    if len(found)!=1 or found[0][1]=='不监控': return None
    if not any(i==found[0][0] and vision.normalize(name)==title for i,name,cat in chats): return None
    return found[0]


def sync(store,names,title=''):
    names=[n for n in names if not folded(n)]
    if folded(title): title=''
    seen={vision.normalize(r['name']):r['id'] for r in store.db.execute('SELECT id,name FROM chats')}
    added=0
    full=[vision.normalize(n) for n in names if not n.endswith('…')]
    if title and title not in full and any(matches(n,title) for n in names):
        full.append(title)
    for name in full:
        if name in seen or sum(matches(n,name) for n in names)!=1: continue
        prefixes=[key for key in seen if matches(key,name)]
        if len(prefixes)==1:
            old=prefixes[0]
            if sum(matches(old,n) for n in full)!=1: continue
            with store.db:
                store.db.execute('UPDATE chats SET name=? WHERE id=?',(name,seen[old]))
            seen[name]=seen.pop(old)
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


class NewMessages:
    """Queue rising unread indicators, changed previews, and newly active chats."""
    def __init__(self):
        self.last={}
        self.pending={}
        self.order=[]
        self.seen=False

    def update(self,names,title,chats,previews,unread,fresh=()):
        from history_capture import SYSTEM
        snippets={vision.normalize(name):text for _,name,_,text in previews}
        marked={vision.normalize(name) for _,name in unread}
        visible=[vision.normalize(n) for n in names]
        fresh=set(fresh)
        risen=set()
        if self.seen and self.order:
            prior={k:pos for pos,k in enumerate(self.order)}
            for pos,k in enumerate(visible):
                if k not in prior: continue
                if any(prior[k]>prior[other] for other in visible[pos+1:] if other in prior):
                    risen.add(k)
        active=resolve(names,title,chats)
        ids={i:cat for i,_,cat in chats if cat!='不监控'}
        if active:
            self.pending.pop(active[0],None)
            self.last.pop(active[0],None)
        for name in names:
            key=vision.normalize(name)
            if key in SYSTEM or folded(key) or key.endswith('…') or matches(key,title): continue
            target=resolve(names,key,chats)
            if not target: continue
            i,cat=target
            old=self.last.get(i)
            text=snippets.get(key,'')
            red=key in marked or bool(re.match(r'^[\[【]\s*\d+\+?条[\]】]',text))
            changed=bool(old and text and old[1]!=text)
            surfaced=self.seen and (i in fresh or key in risen)
            if (red and (not old or not old[0])) or changed or surfaced:
                self.pending[i]=key
            self.last[i]=(red,text or (old[1] if old else ''))
        if visible:
            self.order=list(dict.fromkeys(visible))
            self.seen=True
        for i,name in list(self.pending.items()):
            if i not in ids or name not in visible:
                self.pending.pop(i,None)
        if not self.pending: return None
        i=min(self.pending,key=lambda i: ids[i]!='重要私聊')
        return i,self.pending.pop(i)
