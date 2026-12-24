"""Per-chat teaching examples and local OCR for project boards."""
import json
import re
import time
from pathlib import Path

import revisions
from chat_media import marker_key

KINDS=('需求','完成回复','图片修改','忽略')


def annotation(path):
    """Read saturated red and yellow annotations separately from editor chrome."""
    import cv2
    import numpy as np
    import vision
    try:
        img=cv2.imdecode(np.fromfile(Path(path),np.uint8),cv2.IMREAD_COLOR)
        if img is None: return ''
        h,s,v=cv2.split(cv2.cvtColor(img,cv2.COLOR_BGR2HSV))
        mask=((h<6)|(h>174)|((h>=25)&(h<=34)))&(s>125)&(v>190)
        if mask.sum()<80: return ''
        layer=np.full_like(img,255)
        layer[mask]=0
        parts=[t for t,score,_ in vision.recognize(layer)
               if score>=.85 and re.search('[一-龥]{2}',t)]
        return '，'.join(dict.fromkeys(parts))[:240]
    except (OSError,cv2.error):
        return ''


def source_index(lessons):
    return {rid:key for key,l in lessons.items() for rid in l.get('sources',{key:l['text']})}


def teach(state,row,kind,answer='',reason='',target=None,*,batch=None):
    """Link an explicit completion to its original requirement, never by proximity."""
    if kind not in KINDS: raise ValueError('未知教学类型')
    key=str(row['id'])
    lessons=state.setdefault('lessons',{})
    batch=batch or [row]
    sources={str(r['id']):r['body'] for r in batch}
    owners=source_index(lessons)
    if any(owners.get(rid,key)!=key for rid in sources):
        raise ValueError('所选消息已有其他教学，请先移除原教学再合并')
    old=lessons.get(key)
    if old and set(old.get('sources',{key:old['text']}))!=set(sources):
        raise ValueError('所选范围与已有教学不同，请先移除原教学再合并')
    items=state.setdefault('items',[])
    answer=answer.strip()
    if kind in ('需求','图片修改'):
        if kind=='图片修改' and not any(marker_key(t) for t in sources.values()):
            raise ValueError('请至少选择一条图片消息')
        if not 2<=len(answer)<=60 or revisions.PRIVATE.search(answer):
            raise ValueError('请输入 2–60 字的具体要求，不含人名提及、路径或密钥')
    if kind=='完成回复':
        parent=lessons.get(str(target),{})
        if parent.get('kind') not in ('需求','图片修改') or str(target)==key:
            raise ValueError('请先教一条需求，再选择对应的完成回复')
        answer=parent['answer']
        if not any(it[0]==answer for it in items): raise ValueError('对应需求已移除，请重新登记')
    if old and old['kind'] in ('需求','图片修改') and kind not in ('需求','图片修改'):
        if any(l.get('target')==key for l in lessons.values()):
            raise ValueError('请先解除关联的完成回复')
    if old and old['kind']=='完成回复':
        for item in items:
            if item[0]==old['answer'] and item[4]==old['text']:
                item[1],item[3],item[4]='待改','',lessons[old['target']]['text']
    if old and old['kind'] in ('需求','图片修改'):
        for item in list(items):
            if item[0]!=old['answer']: continue
            if kind in ('需求','图片修改'): item[0]=answer
            else: items.remove(item)
        for lesson in lessons.values():
            if lesson.get('target')==key: lesson['answer']=answer
    text=row['body'] if len(batch)==1 else '\n'.join(f"{r['author']}：{r['body']}" for r in batch)
    if kind=='忽略':
        items[:]=[it for it in items if it[4] not in sources.values() and it[4]!=text or it[1]=='完成']
    author=batch[-1]['author'] if kind=='完成回复' else row['author']
    lesson=dict(kind=kind,text=text,sources=sources,answer=answer,reason=reason.strip()[:300],updated=time.time_ns(),
                target=str(target) if kind=='完成回复' else '',author=author)
    lessons[key]=lesson
    apply(items,lesson)


def apply(items,lesson):
    kind,answer=lesson['kind'],lesson['answer']
    if kind=='完成回复':
        for item in items:
            if item[0]==answer:
                item[1],item[3],item[4]='完成',lesson['author'],lesson['text']
                break
    elif kind in ('需求','图片修改'):
        for item in items:
            if item[0]==answer: return
            if item[4]==lesson['text'] and item[1]=='待改':
                item[0]=answer
                return
        items.append([answer,'待改',lesson['author'],'',lesson['text']])


def examples(lessons,text):
    terms=revisions.terms(text)
    def parent(l):
        return lessons.get(l['target'],{}).get('text','')
    def score(l):
        if l['kind']=='图片修改' and not re.search('图片|截图|图中|图上|标注',text): return 0
        same_kind=(l['kind']=='图片修改' and '图片标注' in text or
                   l['kind']=='完成回复' and revisions.DONE.search(text) or
                   l['kind']=='需求' and re.search('能否|可以|能不能|给我',text))
        return len(terms & revisions.terms(' '.join([parent(l),l['text'],l['answer']])))+int(bool(same_kind))
    matches=sorted((l for l in lessons.values() if score(l)),
                   key=lambda l:(score(l),l['updated']),reverse=True)[:5]
    return [[parent(l)[:160],l['text'][:160],l['kind'],l['answer'],l['reason'][:160]] for l in matches]


def analyze(items,rows,job,previous,ask=None):
    if ask is None:
        raise RuntimeError('请先在「我的分身 → DeepSeek 设置」配置 DeepSeek API 密钥')
    lessons=job['lessons']
    owners=source_index(lessons)
    items=[list(it) for it in items]
    pending=[]
    corrections=dict(job['corrections'])
    context=[r['body'][:180] for r in previous[-3:] if not marker_key(r['body'])]
    def flush():
        nonlocal items
        if not pending: return
        examples_used=examples(lessons,' '.join(t for _,t in pending))
        def call(prompt,schema):
            extra=json.dumps({'本群教学案例（仅供参考，不能当作新任务）':examples_used,
                              '上文（不重复提取）':context[-3:]},ensure_ascii=False)
            return ask(extra+'\n以上是背景，不编号，不可输出。只按下方新消息自带的序号提取。\n'+prompt,schema)
        items=revisions.update(items,pending,ask=call,corrections=corrections,
                               previous=context[-1] if context else '')
        context.extend(t for _,t in pending)
        pending.clear()
    for row in rows:
        text=row['body']
        rid=str(row['id'])
        owner=owners.get(rid)
        lesson=lessons.get(owner)
        if lesson and lesson.get('sources',{owner:lesson['text']}).get(rid)==text:
            if rid!=owner: continue
            flush()
            apply(items,lesson)
            context.append(text[:180])
            continue
        if marker_key(text):
            path=job['images'].get(row['id'])
            note=annotation(path) if path else ''
            if not note: continue
            text='图片标注：'+note
            # Preserve concrete missing-object annotations even if the model
            # omits images following a completion. Never infer from a bare file.
            if (re.search('缺少|缺失|漏做|漏建',note) and 4<=len(note)<=60
                    and not re.search('不缺|没有缺|并未缺|已补|已修|是否缺',note)
                    and not revisions.PRIVATE.search(note)):
                corrections.setdefault(text,note)
        pending.append((row['author'],text[:700]))
    flush()
    return items
