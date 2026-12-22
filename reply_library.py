"""Portable reply knowledge. Public material never contains private teaching."""
import json
import os
from pathlib import Path
import re
import tempfile


SOURCES={
    'CrossWOZ':'https://github.com/thu-coai/CrossWOZ',
    'Daily':'https://huggingface.co/datasets/yiwu2/daily_dialogue_mixed_chinese_english',
}
FORMAT='DistillWechat.reply.v1'
PUBLIC_FIELDS=('source','ref','context','intent','strategy','avoid')
UNSUITABLE=re.compile(r'https?://|@|\d{5,}|[a-zA-Z]{5,}|转账|密码|验证码|支付|身份证|银行卡|诊断|药物|投资|私钥')
PERSONAL=re.compile(r'个人经历|自己.{0,12}(?:经历|体验|看过|观看|感受|故事|偏好|喜好|类似|想法|喜爱)|'
                    r'分享.{0,6}(?:个人|自身|曾经|过去)|肯定回应|直接提供|直接答应|承诺|保证|虚构|编造|假装|曾经|亲身')


def folder():
    return Path(os.environ['LOCALAPPDATA'])/'DistillWechatKnowledge'


def eligible(item):
    return (isinstance(item,dict) and set(item)==set(PUBLIC_FIELDS)
            and all(isinstance(item[k],str) and 0<len(item[k])<=100 for k in PUBLIC_FIELDS)
            and item['source'] in SOURCES and not UNSUITABLE.search(' '.join(item[k] for k in PUBLIC_FIELDS[2:]))
            and not PERSONAL.search(item['strategy']))


def public_records():
    records={}
    for name in ('public.jsonl','imported.jsonl'):
        path=folder()/name
        if not path.is_file(): continue
        with path.open('rb') as f:
            for line in f:
                try: item=json.loads(line)
                except (UnicodeError,ValueError): continue
                if eligible(item): records[item['context']]=item
    return list(records.values())


def terms(text):
    return {word[i:i+2] for word in re.findall(r'[\w]+',text.lower()) for i in range(len(word)-1)}


def retrieve(rows,records):
    # Shortlist by text only. Qwen separately checks intent before using any suggestion.
    focus=terms(rows[-1]['body'])
    background=terms(' '.join(r['body'] for r in rows[-4:-1]))
    ranked=[]
    for item in records:
        words=terms(item['context']+' '+item['intent'])
        hits=len(words & focus)
        if hits<2: continue
        score=(hits+0.25*len(words & background))/max(1,len(words))**0.5
        ranked.append((score,item))
    return [item for _,item in sorted(ranked,key=lambda p:p[0],reverse=True)[:3]]


def atomic_write(path,text):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
    try:
        tmp.write_text(text,encoding='utf8')
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def export_file(path,examples=None,chat=''):
    if examples is None:
        data=dict(kind='public',sources=SOURCES,license='Apache-2.0',items=public_records())
    else:
        data=dict(kind='personal',chat=chat,items=[personal(r) for r in examples])
    if not data['items']: raise ValueError('暂无可导出的示范')
    data['format']=FORMAT
    atomic_write(path,json.dumps(data,ensure_ascii=False,indent=2))
    return len(data['items'])


def personal(item):
    if not isinstance(item,dict): raise ValueError('无效的示范')
    result={key:item.get(key,'') for key in ('condition','strategy','reason','reply')}
    turns=item.get('turns')
    sample=item.get('sample')
    if not (all(isinstance(s,str) for s in result.values())
            and isinstance(turns,list) and turns and all(isinstance(s,str) for s in turns)
            and isinstance(sample,list) and sample and all(isinstance(pair,list) and len(pair)==2
                and all(isinstance(s,str) for s in pair) for pair in sample)
            and len(json.dumps([sample,turns],ensure_ascii=False))<=6500):
        raise ValueError('教学数据格式错误或过长')
    return dict(**result,turns=turns,sample=sample,ids=[])


def read_file(path):
    if Path(path).stat().st_size>32_000_000: raise ValueError('知识库文件超过 32 MB')
    data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not (isinstance(data,dict) and data.get('format')==FORMAT
            and isinstance(data.get('items'),list) and data['items']):
        raise ValueError('不是有效的回复知识库')
    if data.get('kind')=='personal':
        data['items']=[personal(r) for r in data['items']]
    elif data.get('kind')!='public' or not all(eligible(r) for r in data['items']):
        raise ValueError('公开知识库格式或内容不符合要求')
    return data


def merge_public(items):
    if not all(eligible(r) for r in items): raise ValueError('无效的公开参考')
    current={r['context'] for r in public_records()}
    merged={r['context']:r for r in items if r['context'] not in current}
    if merged:
        path=folder()/'imported.jsonl'
        previous=path.read_text(encoding='utf8') if path.exists() else ''
        atomic_write(path,previous+''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in merged.values()))
    return len(merged)


def merge_personal(saved,items):
    added=[]
    for item in items:
        if not any(r['sample']==item['sample'] and r['turns']==item['turns'] for r in saved+added):
            added.append(item)
    # Existing local corrections take priority.
    saved[:0]=added
    return len(added)
