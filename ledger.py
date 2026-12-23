from pathlib import Path
import datetime as dt
import hashlib, re, json, sqlite3, shutil, os, uuid
from urllib.parse import quote
from digest_report import key_points, line, html_report
from chat_media import marker_key
from ocr_path import is_drive_line, repairs_path

from categories import CATS, PROJECTS, NOTICE, default_domain, report_title
DOMAINS = ('未划分','个人','公司')
EXT = set('.png .jpg .jpeg .webp .bmp .pdf .doc .docx .xls .xlsx .ppt .pptx .zip .7z .txt .md .csv .dwg .psd .mp4'.split())
IMAGE_TYPES={'.png','.jpg','.jpeg','.webp','.bmp','.gif'}
EXT.update(IMAGE_TYPES)
TIME = re.compile(r'(?:(?:今天|明天|后天|今晚|明早|明晚|下周[一二三四五六日天]?|周[一二三四五六日天]|星期[一二三四五六日天]|(?:\d{4}[-年/])?\d{1,2}[月/-]\d{1,2}日?)\s*)?(?:上午|下午|晚上|中午|早上)?\s*\d{1,2}(?:[点时](?:半|\d{1,2}分?)?|[:：]\d{2})|今天|明天|后天|今晚|明早|明晚|下周[一二三四五六日天]?|周[一二三四五六日天]|星期[一二三四五六日天]|\d{1,2}月\d{1,2}日?')
def now():
    return dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

def is_group_notice(body):
    compact=re.sub(r'[\s"“”‘’\x27]+','',body).rstrip('。.!！')
    return bool(re.fullmatch(
        r'.+邀请.+加入了群聊|.+与群里其他人都不是朋友关系[,，]?请注意隐私安全',
        compact))

def classify(body, cat):
    when = TIME.search(body)
    chinese = re.search(r'(?:今天|明天|后天|今晚|明早|明晚|下周[一二三四五六日天]|周[一二三四五六日天])?(?:上午|下午|晚上|中午|早上)?[零一二两三四五六七八九十]{1,3}点(?:半|一刻|三刻|[零一二三四五六七八九十]+分)?',body)
    if chinese and (not when or chinese.start()<=when.start()): when=chinese
    tags = []
    if cat==NOTICE and re.search('通知|公告|通告|全体|放假|调休|培训|安排|周知|请知悉|请查收',body): tags.append('通知')
    if cat in PROJECTS:
        if re.search('修改|改成|改为|调整|变更|替换|优化|重做|增加|删除|改一下|需求|返工|换成|改下',body): tags.append('修改')
        if re.search('进度|已完成|完成了|上线|交付|联调|通过|已发|提交了|已更新|验收|%|％',body): tags.append('进度')
        if re.search('延期|风险|阻塞|卡在|失败|故障|问题|未完成|缺陷',body): tags.append('风险')
    if re.search('约|见面|开会|会议|碰面|吃饭|面谈|面试|电话|见$|见[。！]|一起|讨论',body): tags.append('约定')
    if re.search('催|尽快|别忘|记得|麻烦|最晚|截止|务必|抓紧|请|发我|给我|了吗|好了没|之前|前交|前发|前完成|还没',body): tags.append('催办')
    elif re.search('需要|待办|我来|我会|安排|要交|提交|帮我|要做|答应',body) or (when and not tags): tags.append('待办')
    return '、'.join(tags) or '记录', when[0].strip() if when else ''

def digest(data):
    return hashlib.sha256(data).hexdigest()

STAMP=r'\d{4}[-/]\d\d?[-/]\d\d?\s+\d\d?:\d\d(?::\d\d)?'

def parse_lines(text,source,author,stamp):
    """Support timestamp-first lines and copied sender/time header blocks."""
    if source=='窗口 OCR' and isinstance(text,list):
        for speaker,body,*group in text:
            if body.strip(): yield group[0] if group else stamp,speaker,body.strip()
        return
    pending=None
    for raw in text.splitlines():
        line=raw.strip()
        if not line: continue
        if source=='窗口 OCR' or source.startswith('列表摘要'):
            yield stamp,author,line
            continue
        header=re.fullmatch(r'(.{1,45}?)\s+('+STAMP+r')\s*[:：]?',line)
        if header:
            pending=(header[2],header[1].strip(' ：:'))
            continue
        t,a=pending or (stamp,author)
        header=re.match(r'^\[?('+STAMP+r')\]?\s*',line)
        if header:
            pending=None
            t,a,line=header[1],author,line[header.end():]
            if not line:
                pending=(t,a)
                continue
        speaker=re.match(r'^([^:：]{1,24})[:：]\s*(.*)',line)
        if speaker and not a and not re.search(r'\d$',speaker[1]) and speaker[1].lower() not in ('http','https','ftp'):
            a,line=speaker.groups()
            if not line:
                pending=(t,a)
                continue
        if line:
            if t:
                for fmt in ['%Y-%m-%d %H:%M:%S','%Y-%m-%d %H:%M']:
                    try:
                        t=dt.datetime.strptime(t.replace('/','-'),fmt).strftime('%Y-%m-%d %H:%M:%S')
                        break
                    except ValueError: pass
            yield t,a,line

def capture_text(text):
    # WeChat inserts U+2005 after mentions. Preserve boundaries in numbers and Latin words.
    text=re.sub(r'[\u200b\ufeff]','',text).strip()
    text=re.sub(r'(?<=[A-Za-z0-9])\s+(?=[A-Za-z0-9])',' ',text)
    return re.sub(r'(?<![A-Za-z0-9])\s+|\s+(?![A-Za-z0-9])','',text)


def preview_matches(preview,body,author,record,full):
    if author and author!=capture_text(record['author']): return False
    if not author and preview['author'] not in ('待核对',record['author']): return False
    close=abs(preview['seconds']-record['seconds'])<=600
    # A sidebar snapshot can be hours newer than the message it describes.
    # Only extend the time window for a complete match, never a prefix.
    if full.rstrip('.。…')==body.rstrip('.。…'):
        return close or (preview['undated'] and preview['stamp'][:10]==record['stamp'][:10]
                         and record['seconds']<=preview['seconds'])
    return close and body.endswith(('…','...')) and full.startswith(body.rstrip('.…'))


AI_END=re.compile(r'[（(](本条(?:内容|消息)?由A[Il]回复|本条消息来自A[Il])[）)]$')


def scan_matches(rows):
    """Rows are ordered by chat, then by evidence quality. Never merge across chats."""
    from itertools import groupby
    from collections import defaultdict
    for _,group in groupby(rows,key=lambda r:r['chat']):
        bodies=defaultdict(list)
        prefixes=defaultdict(list)
        fragments=[]
        complete=defaultdict(list)
        for row in group:
            text=capture_text(row['body'])
            if not text or row['seconds'] is None: continue
            marker=AI_END.search(text)
            if marker:
                suffix='（'+marker[1].replace('Al','AI')+'）'
                text=text[:marker.start()]+suffix
                if not marker.start():
                    if not row['protected'] and row['author'] in ('我','待核对'):
                        fragments.append((row,suffix))
                    continue
            if row['source'].startswith('列表摘要'):
                author,sep,body=text.replace('：',':',1).partition(':')
                if not sep: author,body='',text
                if len(body.rstrip('.。…'))<6: continue
                candidates=[p for p,full in prefixes[body[:6]]
                            if preview_matches(row,body,author,p,full)]
                if not row['protected'] and len(candidates)==1:
                    yield row['id'],candidates[0]['id']
                continue
            ordinal=(row['key'] or '').partition(':')[2]
            bucket=bodies[text,ordinal]
            matches=[]
            if not row['protected']:
                for p in bucket:
                    if row['author']!=p['author'] and not (row['author']=='待核对' and p['author']!='我'): continue
                    gap=abs(row['seconds']-p['seconds'])
                    if not gap or (row['undated'] and not p['undated'] and gap<=(86400 if len(text)>=16 else 600)):
                        matches.append(p)
            if len(matches)==1:
                yield row['id'],matches[0]['id']
            else:
                bucket.append(row)
                prefixes[text[:6]].append((row,text))
                if marker and row['author']=='我':
                    complete[suffix].append(row)
        # OCR can miss a short answer before the disclosure. Never guess a
        # missing number from another message, or merge different real replies.
        for row,suffix in fragments:
            preview=row['source'].startswith('列表摘要')
            if not preview and row['author']!='我': continue
            candidates=[]
            for p in complete[suffix]:
                gap=abs(row['seconds']-p['seconds'])
                if preview or row['undated'] or p['undated']:
                    if gap>120: continue
                elif gap: continue
                if not preview and (row['key'] or '').partition(':')[2]!=(p['key'] or '').partition(':')[2]: continue
                candidates.append(p)
            if len(candidates)==1:
                yield row['id'],candidates[0]['id']


class Store:
    def __init__(self, home):
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.home/'local.db')
        self.db.row_factory = sqlite3.Row
        self.db.create_function('is_group_notice',1,is_group_notice)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT UNIQUE,cat TEXT,folder TEXT DEFAULT '', config TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY,chat INTEGER,stamp TEXT,author TEXT,body TEXT,tags TEXT,due TEXT,source TEXT,key TEXT,done INTEGER DEFAULT 0,UNIQUE(chat,key));
        CREATE TABLE IF NOT EXISTS personal(entry INTEGER PRIMARY KEY,description TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS drop_personal AFTER DELETE ON entries
            BEGIN DELETE FROM personal WHERE entry=OLD.id; END;
        CREATE INDEX IF NOT EXISTS image_window ON entries(chat,stamp) WHERE body LIKE '[图片] %';
        CREATE INDEX IF NOT EXISTS capture_body ON entries(chat,body);
        CREATE TABLE IF NOT EXISTS prefs(k TEXT PRIMARY KEY,v TEXT);
        CREATE TEMP VIEW duplicate_images AS SELECT e.chat,e.id FROM entries e
            WHERE e.done=0 AND e.source LIKE '%采集时间%' AND
                ((e.source LIKE '列表摘要%' AND e.body LIKE '%[图片]') OR
                 (e.source LIKE '窗口 OCR%' AND e.body LIKE '[图片] %'))
                AND NOT EXISTS(SELECT 1 FROM personal WHERE entry=e.id)
                AND EXISTS(SELECT 1 FROM entries p WHERE p.chat=e.chat
                    AND p.body LIKE '[图片] %' AND length(p.body)=17
                    AND p.stamp BETWEEN strftime('%Y-%m-%d %H:%M',e.stamp,'-10 minutes')
                                    AND datetime(e.stamp,'+10 minutes')
                    AND ((e.source LIKE '窗口 OCR%' AND p.source LIKE '%微信分组时间'
                          AND p.body=e.body)
                      OR (e.source LIKE '列表摘要%' AND p.source LIKE '窗口 OCR%'
                          AND e.body IN ('[图片]',p.author||'：[图片]',p.author||':[图片]')))
                );
        -- Match observations within one chat. An occurrence suffix distinguishes
        -- identical bubbles actually seen together in one capture.
        CREATE TEMP VIEW duplicate_text AS
        SELECT e.chat,e.id FROM entries e
        WHERE e.done=0 AND NOT EXISTS(SELECT 1 FROM personal WHERE entry=e.id)
          AND (e.source LIKE '窗口 OCR%' OR e.source LIKE '列表摘要%')
          AND NOT is_group_notice(e.body)
          AND EXISTS (
            SELECT 1 FROM entries p WHERE p.chat=e.chat AND p.body=e.body
              AND p.id<>e.id AND p.source LIKE '窗口 OCR%'
              AND (e.author=p.author
                   OR (e.author='待核对' AND p.author NOT IN ('待核对','我'))
                   OR (e.source LIKE '列表摘要%' AND e.author='待核对' AND p.author='我'))
              AND (e.source LIKE '列表摘要%' OR
                   coalesce(substr(e.key,nullif(instr(e.key,':'),0)),'')=
                   coalesce(substr(p.key,nullif(instr(p.key,':'),0)),''))
              AND (
                (e.source LIKE '%采集时间%' AND p.source LIKE '%微信分组时间'
                 AND (abs(unixepoch(e.stamp)-unixepoch(p.stamp))<=600
                      OR (length(e.body)>=16 AND abs(unixepoch(e.stamp)-unixepoch(p.stamp))<=86400)))
                OR (e.source LIKE '列表摘要%' AND abs(unixepoch(e.stamp)-unixepoch(p.stamp))<=600)
                OR (e.source=p.source AND e.stamp=p.stamp AND
                    (e.author<>p.author OR (e.author=p.author AND e.id>p.id)))
              )
          );
        CREATE TABLE IF NOT EXISTS scan_duplicates(entry INTEGER PRIMARY KEY, keeper INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS scan_keeper ON scan_duplicates(keeper);
        CREATE TRIGGER IF NOT EXISTS forget_scan AFTER DELETE ON entries BEGIN
            DELETE FROM scan_duplicates WHERE entry=OLD.id OR keeper=OLD.id;
        END;
        CREATE TRIGGER IF NOT EXISTS revise_scan AFTER UPDATE OF body,author,stamp,source ON entries BEGIN
            DELETE FROM scan_duplicates WHERE entry=OLD.id OR keeper=OLD.id;
        END;
        CREATE TEMP VIEW visible_entries AS SELECT e.* FROM entries e
          WHERE e.source='人工核对' OR (NOT is_group_notice(e.body) AND (
             coalesce((SELECT v FROM prefs WHERE k='dedup'),'1')='0'
             OR (NOT EXISTS(SELECT 1 FROM duplicate_images d WHERE d.id=e.id)
                 AND NOT EXISTS(SELECT 1 FROM duplicate_text d WHERE d.id=e.id)
                 AND (e.done OR EXISTS(SELECT 1 FROM personal WHERE entry=e.id)
                      OR NOT EXISTS(SELECT 1 FROM scan_duplicates WHERE entry=e.id)))));
        CREATE TABLE IF NOT EXISTS large_images(chat INTEGER,marker TEXT,asset_key TEXT,
            PRIMARY KEY(chat,marker));
        CREATE TABLE IF NOT EXISTS assets(id INTEGER PRIMARY KEY,chat INTEGER,stamp TEXT,path TEXT,source TEXT,key TEXT,UNIQUE(chat,key));
        """)
        if 'domain' not in {r[1] for r in self.db.execute('PRAGMA table_info(chats)')}:
            with self.db: self.db.execute("ALTER TABLE chats ADD COLUMN domain TEXT NOT NULL DEFAULT '未划分'")
        if 'display_order' not in {r[1] for r in self.db.execute('PRAGMA table_info(entries)')}:
            with self.db: self.db.execute('ALTER TABLE entries ADD COLUMN display_order REAL')
    def pref(self,k,default=''):
        row=self.db.execute('SELECT v FROM prefs WHERE k=?',(k,)).fetchone()
        return row[0] if row else default
    def set(self,k,v):
        with self.db: self.db.execute('INSERT OR REPLACE INTO prefs VALUES(?,?)',(k,v))
    def _refresh_duplicates(self,chat=None):
        where='' if chat is None else ' WHERE chat=?'
        args=() if chat is None else (chat,)
        self.db.execute('DELETE FROM scan_duplicates WHERE entry IN (SELECT id FROM entries'+where+')',args)
        rows=self.db.execute("""SELECT *,unixepoch(stamp) seconds,source LIKE '%采集时间%' undated,
            (done OR EXISTS(SELECT 1 FROM personal WHERE entry=e.id)) protected
            FROM visible_entries e WHERE (source LIKE '窗口 OCR%' OR source LIKE '列表摘要%')"""
            +(' AND chat=?' if chat is not None else '')+
            " ORDER BY chat,source LIKE '列表摘要%',protected DESC,undated,author='待核对',id",args)
        self.db.executemany('INSERT INTO scan_duplicates VALUES(?,?)',list(scan_matches(rows)))

    def scan_duplicates(self):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            before=self.db.execute('SELECT count(*) FROM visible_entries').fetchone()[0]
            self.db.execute("INSERT OR REPLACE INTO prefs VALUES('dedup','1')")
            self._refresh_duplicates()
            counts=self.db.execute('''SELECT chat,count(*) FROM (
                SELECT * FROM duplicate_images UNION SELECT * FROM duplicate_text
                UNION SELECT chat,id FROM entries JOIN scan_duplicates ON id=entry
            ) GROUP BY chat''').fetchall()
            after=self.db.execute('SELECT count(*) FROM visible_entries').fetchone()[0]
        return [r[0] for r in counts],max(0,before-after),sum(r[1] for r in counts)
    def chat(self,i):
        return self.db.execute('SELECT * FROM chats WHERE id=?',(i,)).fetchone()
    def add(self,name,cat=None):
        name=name.strip()
        if not name: raise ValueError('会话名不能为空')
        cat=cat or self.pref('default',CATS[1])
        domain=default_domain(cat) or self.pref('default_domain',DOMAINS[0])
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO chats(name,cat,domain) VALUES(?,?,?)',
                            (name,cat,domain))
        return self.db.execute('SELECT id FROM chats WHERE name=?',(name,)).fetchone()[0]
    def set_domain(self,i,value):
        if value not in DOMAINS: raise ValueError('无效归属')
        with self.db:
            self.db.execute('UPDATE chats SET domain=? WHERE id=?',(value,i))
        self.report(i)
    def category(self,i,cat):
        with self.db:
            self.db.execute("UPDATE chats SET cat=?, domain=COALESCE(?,domain), folder=CASE WHEN ? THEN folder ELSE '' END WHERE id=?",(cat,default_domain(cat),cat in PROJECTS,i))
            if cat!=CATS[-1]:
                for row in self.rows(i):
                    if row['source']=='人工核对': continue
                    self.db.execute('UPDATE entries SET tags=?,due=? WHERE id=?',(*classify(row['body'],cat),row['id']))
    def rows(self,i):
        return self.db.execute('''SELECT * FROM visible_entries WHERE chat=?
            ORDER BY COALESCE(display_order,unixepoch(stamp)),stamp,id''',(i,)).fetchall()

    def window_entry(self,i,t,a,line,key,tags,due,claimed):
        who=a or '待核对'
        old=self.db.execute('SELECT * FROM entries WHERE chat=? AND key=?',(i,key)).fetchone()
        if not old and t and a and is_drive_line(line):
            candidates=self.db.execute("""SELECT id,body FROM entries WHERE chat=? AND stamp=?
                AND author=? AND source='窗口 OCR · 微信分组时间'""",(i,t,a))
            for row in candidates:
                if row['id'] in claimed: continue
                if repairs_path(row['body'],line): return row['id'],False
                if repairs_path(line,row['body']):
                    self.db.execute('UPDATE entries SET body=?,key=?,tags=?,due=? WHERE id=?',
                                    (line,key,tags,due,row['id']))
                    return row['id'],True
        if not old:
            matches=self.db.execute("""SELECT * FROM entries WHERE chat=? AND
                ((source LIKE '窗口 OCR%' AND body=? AND author=? AND (?='' OR source LIKE '%采集时间%'))
                OR (source LIKE '列表摘要%' AND body IN (?,?,?)))
                ORDER BY stamp DESC,CASE WHEN ?='' THEN -id ELSE id END""",
                (i,line,who,t,line,a+'：'+line,a+':'+line,t))
            # Only one bubble in a capture may claim a previous observation.
            old=next((row for row in matches if row['id'] not in claimed),None)
        if old and (not old['source'].startswith(('窗口 OCR','列表摘要')) or
                    (old['source'].startswith('窗口 OCR') and (not t or '采集时间' not in old['source']))):
            return old['id'],False
        source='窗口 OCR · 微信分组时间' if t else '窗口 OCR · 采集时间'
        stamp=t or (old['stamp'] if old else now())
        if old:
            self.db.execute("""UPDATE entries SET stamp=?,author=?,body=?,tags=?,due=?,source=?,key=?,
                display_order=NULL WHERE id=?""",(stamp,who,line,tags,due,source,key,old['id']))
            return old['id'],True
        row=self.db.execute('INSERT INTO entries(chat,stamp,author,body,tags,due,source,key) VALUES(?,?,?,?,?,?,?,?)',
                            (i,stamp,who,line,tags,due,source,key))
        return row.lastrowid,True

    def order_batch(self,batch):
        # Fractions only define display order. Never show them as observed times.
        from itertools import groupby
        for t,group in groupby(batch,key=lambda item:item[0]):
            block=list(group)
            if t:
                base=self.db.execute('SELECT unixepoch(?)',(t,)).fetchone()[0]
                if base is None: continue
                anchors=[(-1,base)]
                for k,(_,rowid,changed) in enumerate(block):
                    if changed: continue
                    pos=self.db.execute('SELECT display_order FROM entries WHERE id=?',(rowid,)).fetchone()[0]
                    if pos and anchors[-1][1]<pos<base+1: anchors.append((k,pos))
                anchors.append((len(block),base+1))
                for (lo,start),(hi,end) in zip(anchors,anchors[1:]):
                    for k in range(lo+1,hi):
                        pos=start+(end-start)*(k-lo)/(hi-lo)
                        self.db.execute("UPDATE entries SET display_order=? WHERE id=? AND source LIKE '%微信分组时间'",
                                        (pos,block[k][1]))
        # An undated bubble immediately above a known message belongs before it,
        # even when it was discovered later by scrolling up.
        right=None
        right_id=None
        for t,rowid,changed in reversed(batch):
            row=self.db.execute('SELECT COALESCE(display_order,unixepoch(stamp)),source FROM entries WHERE id=?',(rowid,)).fetchone()
            if not row or row[0] is None: continue
            if (not t and right is not None and (row[0],rowid)>(right,right_id)
                    and '采集时间' in row[1]):
                right-=.001
                self.db.execute('UPDATE entries SET display_order=? WHERE id=?',(right,rowid))
            else: right=row[0]
            right_id=rowid
    def ingest(self,i,text,source='手动',author='',stamp=''):
        chat=self.chat(i)
        if chat['cat']==CATS[-1]: return 0
        n=0
        batch=[]
        occurrences={}
        claimed=set()
        with self.db:
            for t,a,line in parse_lines(text,source,author,stamp):
                if is_group_notice(line): continue
                key=digest(json.dumps([t,a,line],ensure_ascii=False).encode())
                tags,due=classify(line,chat['cat'])
                if source=='窗口 OCR':
                    # Keep the legacy first key (including manually edited rows).
                    # A second identical bubble in this capture is independent.
                    ordinal=occurrences.get(key,0)+1
                    occurrences[key]=ordinal
                    if ordinal>1:
                        key=f'{key}:{ordinal}'
                    rowid,changed=self.window_entry(i,t,a,line,key,tags,due,claimed)
                    claimed.add(rowid)
                    batch.append((t,rowid,changed))
                    n+=int(changed)
                    continue
                elif source.startswith('列表摘要') and self.db.execute("""SELECT 1 FROM entries
                    WHERE chat=? AND source LIKE '窗口 OCR%' AND (body=? OR author||'：'||body=? OR author||':'||body=?) LIMIT 1""",
                    (i,line,line,line)).fetchone():
                    continue
                n+=self.db.execute('INSERT OR IGNORE INTO entries(chat,stamp,author,body,tags,due,source,key) VALUES(?,?,?,?,?,?,?,?)',(i,t or now(),a or '待核对',line,tags,due,source if t else source+' · 采集时间',key)).rowcount
            if batch and n: self.order_batch(batch)
            if n and (batch or source.startswith('列表摘要')) and self.pref('dedup','1')!='0':
                self._refresh_duplicates(i)
        return n
    def files(self,i):
        return self.db.execute('SELECT * FROM assets WHERE chat=? ORDER BY id DESC',(i,)).fetchall()
    def directory(self,i):
        return self.home/str(i)
    def forget(self,i):
        if type(i)!=int or not self.chat(i): raise ValueError('无效会话')
        folder=self.directory(i)
        if folder.resolve()!=self.home.resolve()/str(i): raise ValueError('数据目录异常')
        paths=[folder/'整理.md',folder/'打印版.html']+[folder/f['path'] for f in self.files(i)]
        for path in paths:
            if not path.resolve().is_relative_to(folder.resolve()): raise ValueError('文件路径异常')
        for path in paths:
            path.unlink(missing_ok=True)
        with self.db:
            self.db.execute('DELETE FROM entries WHERE chat=?',(i,))
            self.db.execute('DELETE FROM assets WHERE chat=?',(i,))
            self.db.execute('DELETE FROM large_images WHERE chat=?',(i,))
            self.db.execute('DELETE FROM prefs WHERE k=?',('summary'+str(i),))
            self.db.execute('DELETE FROM prefs WHERE k=?',('board:'+str(i),))
            self.db.execute('DELETE FROM prefs WHERE k=?',('assistant:'+str(i),))
            self.db.execute('DELETE FROM prefs WHERE k IN (?,?)',(f'learning:{i}:thread',f'learning:{i}:notes'))
            self.db.execute('DELETE FROM chats WHERE id=?',(i,))
    def archive(self,i,file,source='手动原件',data=None):
        cat=self.chat(i)['cat']
        if cat==CATS[-1]: return 0
        p=Path(file)
        if cat not in PROJECTS and (p.suffix.lower() not in IMAGE_TYPES or source=='专用目录'): return 0
        if p.suffix.lower() not in EXT: return 0
        if data is None:
            with p.open('rb') as f: key=hashlib.file_digest(f,'sha256').hexdigest()
        else: key=digest(data)
        if self.db.execute('SELECT 1 FROM assets WHERE chat=? AND key=?',(i,key)).fetchone(): return 0
        folder=self.directory(i)/'附件'/now()[:10]
        folder.mkdir(parents=True,exist_ok=True)
        dst=folder/(key[:12]+'_'+p.stem[:64]+p.suffix)
        tmp=dst.with_suffix('.'+uuid.uuid4().hex+'.part')
        try:
            if data is None: shutil.copyfile(p,tmp)
            else: tmp.write_bytes(data)
            with tmp.open('rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest()!=key: return 0
            os.replace(tmp,dst)
            with self.db: self.db.execute('INSERT INTO assets(chat,stamp,path,source,key) VALUES(?,?,?,?,?)',(i,now(),str(dst.relative_to(self.directory(i))),source,key))
        finally: tmp.unlink(missing_ok=True)
        return 1

    def store_capture(self,i,text,clips,screened=False):
        if self.chat(i)['cat']==CATS[-1]: return 0,0
        saved=0
        accepted=set()
        for clip in clips:
            if clip.kind!='图片': continue
            if clip.large:
                key=digest(clip.large)
                saved+=self.archive(i,'修改意见大图.png','微信查看器大图',clip.large)
                with self.db:
                    self.db.execute('INSERT OR REPLACE INTO large_images VALUES(?,?,?)',(i,clip.marker,key))
                accepted.add(clip.marker)
                continue
            if self.has_large(i,clip.marker):
                accepted.add(clip.marker)
                continue
            source=('AI 筛选' if screened else '窗口')+'图片快照'
            saved+=self.archive(i,clip.kind+'.png',source,clip.data)
            accepted.add(clip.marker)
        if isinstance(text,list):
            text=[r for r in text if not marker_key(r[1]) or r[1] in accepted]
        return self.ingest(i,text,'窗口 OCR'),saved

    def large_markers(self,i):
        return {r[0] for r in self.db.execute('SELECT marker FROM large_images WHERE chat=?',(i,))}

    def has_large(self,i,body):
        return self.db.execute('''SELECT a.* FROM large_images l JOIN assets a
            ON a.chat=l.chat AND a.key=l.asset_key WHERE l.chat=? AND l.marker=?''',(i,body)).fetchone()

    def linked_media(self,i,body):
        key=marker_key(body)
        if key:
            return self.has_large(i,body) or self.db.execute('SELECT * FROM assets WHERE chat=? AND substr(key,1,12)=?',(i,key)).fetchone()
    def report(self,i):
        c=self.chat(i)
        if c['cat']==CATS[-1]: return
        rows=self.rows(i)
        out=['# '+c['name']+' · '+report_title(c['cat']),'',now()+' 更新 · 规则提取，时间与发言人请核对','']
        summary=self.pref('summary'+str(i))
        if c['domain']=='公司' and c['cat'] in PROJECTS:
            from period_report import change_log
            out+=['## 修改意见线索与上下文（自动收集，待核对）','']
            out.extend('    '+s for s in change_log(rows))
            out.append('')
        points=key_points(rows,c['cat'] in PROJECTS)
        if points:
            out+=['## 近期要点（最近 240 条中摘录）','']
            out.extend('- '+line(r).replace('<','&lt;').replace('](','] (') for r in points)
            out.append('')
        if summary:
            out+=['## AI 摘要草稿（按生成时的最近 60 条，请核对）','']
            out.extend('    '+line for line in summary.splitlines())
            out.append('')
        for tag in ['通知','修改','进度','风险','约定','催办','待办','记录']:
            subset=[r for r in rows if tag in r['tags']]
            if subset:
                out+=['## '+tag,'']
                for r in subset:
                    mark='x' if r['done'] else ' '
                    out.append(f"- [{mark}] #{r['id']} · {r['stamp']} · {r['author']} · {r['due']} · {r['body']} （{r['source']}）".replace('<','&lt;').replace('[!','[ !').replace('](','] ('))
                out.append('')
        out+=['## 附件索引','']
        for f in self.files(i):
            path=Path(f['path'])
            out.append(f"- {f['stamp']} · {f['source']} · [{path.name[13:]}]({quote(path.as_posix())})")
        folder=self.directory(i)
        folder.mkdir(parents=True,exist_ok=True)
        path=folder/'整理.md'
        tmp=folder/'整理.md.tmp'
        tmp.write_text('\n'.join(out),encoding='utf-8-sig')
        tmp.replace(path)
        return path

    def printable(self,i):
        c=self.chat(i)
        if c['cat']==CATS[-1]: raise ValueError('已忽略的会话不能导出')
        html=html_report(c,self.rows(i),self.files(i),self.pref('summary'+str(i)),now())
        folder=self.directory(i)
        folder.mkdir(parents=True,exist_ok=True)
        dst=folder/'打印版.html'
        tmp=dst.with_suffix('.html.tmp')
        tmp.write_text(html,encoding='utf8')
        tmp.replace(dst)
        return dst
