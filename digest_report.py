"""Offline extractive digest and printable local reports."""
import re
from categories import PROJECTS, report_title
from html import escape
from pathlib import Path
from urllib.parse import quote

def keywords(text):
    s=''.join(re.findall('[一-龥a-z0-9]+',text.lower()))
    return {s[j:j+2] for j in range(len(s)-1)} or {s}

def key_points(rows,project):
    """Rank recent evidence, prioritizing open actions and reducing near duplicates."""
    areas=['风险','修改','进度','催办','约定','待办'] if project else ['通知','约定','催办','待办','风险','修改','进度']
    picked=[]
    counts={}
    pool=[]
    for pos,r in enumerate(rows[-240:]):
        if r['done'] or r['tags']=='记录': continue
        tags=r['tags'].split('、')
        category=next((t for t in areas if t in tags),None)
        if not category: continue
        score=(len(areas)-areas.index(category))*.17+bool(r['due'])*.55+pos/240+min(len(r['body'])/40,1)*.32
        pool.append((score,category,keywords(r['body']),r))
    for _ in range(8):
        best=None
        for score,tag,tokens,r in pool:
            overlap=max((len(tokens & t)/len(tokens | t) for t,_ in picked),default=0)
            if overlap>.8 or counts.get(tag,0)>=3: continue
            weight=score-overlap-counts.get(tag,0)*.8
            if best is None or weight>best[0]: best=(weight,tag,tokens,r)
        if not best: break
        _,tag,tokens,r=best
        counts[tag]=counts.get(tag,0)+1
        picked.append((tokens,r))
    return [r for _,r in picked]

def line(r):
    body=r['body']
    if len(body)>120: body=body[:120]+'…'
    return ' · '.join(str(x) for x in ('#'+str(r['id']),r['tags'],r['author'],r['due'],body) if x)

def html_report(chat,rows,files,summary,stamp):
    project=chat['cat'] in PROJECTS
    title=escape(chat['name'])+' · '+report_title(chat['cat'])
    out=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'">
    <title>'''+title+'''</title><style>
    *{box-sizing:border-box}body{background:#eef3f6;color:#163149;font:15px/1.75 "Microsoft YaHei",sans-serif;margin:0}
    main{max-width:1000px;margin:36px auto;background:white;padding:48px;border-top:6px solid #08836b}
    h1{font-size:28px;margin:0 0 8px}h2{margin:30px 0 12px;font-size:20px;color:#006957;break-after:avoid}
    small{color:#546b7d}article{padding:10px 0;border-bottom:1px solid #dee7ed;break-inside:avoid}
    article,pre,li,h1{overflow-wrap:anywhere}pre{font:inherit;white-space:pre-wrap;background:#eff8f5;padding:16px}
    a{color:#006957}img{display:block;max-width:420px;max-height:280px;margin:8px 0}li{margin:6px 0}
    @page{size:A4;margin:15mm}@media print{main{margin:0;padding:0}body{background:white;font-size:11pt}}
    </style><main><h1>'''+title+'</h1>',
    f'<small>{stamp} 生成　／　{len(rows)} 条记录　／　{len(files)} 个附件　／　时间与发言人请核对</small>']
    if summary: out.append('<h2>AI 草稿</h2><pre>'+escape(summary)+'</pre>')
    points=key_points(rows,project)
    if points:
        out.append('<h2>近期要点</h2><ul>')
        for r in points: out.append(f'<li><a href="#e{r["id"]}">'+escape(line(r))+'</a></li>')
        out.append('</ul>')
    out.append('<h2>记录时间线</h2>')
    for r in rows:
        info='　'.join(str(x) for x in ('#'+str(r['id']),r['stamp'],r['source'],r['author'],r['tags'],r['due'],'已完成' if r['done'] else '') if x)
        out.append(f'<article id="e{r["id"]}"><small>{escape(info)}</small><br>'+escape(r['body'])+'</article>')
    if files: out.append('<h2>附件与图片</h2>')
    for f in files:
        path=Path(f['path'])
        url=quote(path.as_posix())
        out.append('<article><small>'+escape(f['stamp']+'　'+f['source'])+'</small>　<a href="'+url+'">'+escape(path.name[13:])+'</a>')
        if path.suffix.lower() in {'.jpg','.png','.jpeg','.webp','.bmp','.gif'}:
            out.append('<img loading="lazy" src="'+url+'" alt="本地图片">')
        out.append('</article>')
    return '\n'.join(out+['</main></html>'])
