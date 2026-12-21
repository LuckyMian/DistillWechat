from pathlib import Path
import datetime as dt
import hashlib, re, json, sqlite3, shutil, os, uuid
from urllib.parse import quote
from digest_report import key_points, line, html_report

CATS = ('项目群','普通私聊','重要私聊','不监控')
EXT = set('.png .jpg .jpeg .webp .bmp .pdf .doc .docx .xls .xlsx .ppt .pptx .zip .7z .txt .md .csv .dwg .psd .mp4'.split())
TIME = re.compile(r'(?:(?:今天|明天|后天|今晚|明早|明晚|下周[一二三四五六日天]?|周[一二三四五六日天]|星期[一二三四五六日天]|(?:\d{4}[-年/])?\d{1,2}[月/-]\d{1,2}日?)\s*)?(?:上午|下午|晚上|中午|早上)?\s*\d{1,2}(?:[点时](?:半|\d{1,2}分?)?|[:：]\d{2})|今天|明天|后天|今晚|明早|明晚|下周[一二三四五六日天]?|周[一二三四五六日天]|星期[一二三四五六日天]|\d{1,2}月\d{1,2}日?')
def now():
    return dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

def classify(body, cat):
    when = TIME.search(body)
    chinese = re.search(r'(?:今天|明天|后天|今晚|明早|明晚|下周[一二三四五六日天]|周[一二三四五六日天])?(?:上午|下午|晚上|中午|早上)?[零一二两三四五六七八九十]{1,3}点(?:半|一刻|三刻|[零一二三四五六七八九十]+分)?',body)
    if chinese and (not when or chinese.start()<=when.start()): when=chinese
    tags = []
    if cat == CATS[0]:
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
        for speaker,body in text:
            if body.strip(): yield stamp,speaker,body.strip()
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

class Store:
    def __init__(self, home):
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.home/'local.db')
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT UNIQUE,cat TEXT,folder TEXT DEFAULT '', config TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY,chat INTEGER,stamp TEXT,author TEXT,body TEXT,tags TEXT,due TEXT,source TEXT,key TEXT,done INTEGER DEFAULT 0,UNIQUE(chat,key));
        CREATE TABLE IF NOT EXISTS assets(id INTEGER PRIMARY KEY,chat INTEGER,stamp TEXT,path TEXT,source TEXT,key TEXT,UNIQUE(chat,key));
        CREATE TABLE IF NOT EXISTS prefs(k TEXT PRIMARY KEY,v TEXT);
        """)
    def pref(self,k,default=''):
        row=self.db.execute('SELECT v FROM prefs WHERE k=?',(k,)).fetchone()
        return row[0] if row else default
    def set(self,k,v):
        with self.db: self.db.execute('INSERT OR REPLACE INTO prefs VALUES(?,?)',(k,v))
    def chat(self,i):
        return self.db.execute('SELECT * FROM chats WHERE id=?',(i,)).fetchone()
    def add(self,name,cat=None):
        name=name.strip()
        if not name: raise ValueError('会话名不能为空')
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO chats(name,cat) VALUES(?,?)',(name,cat or self.pref('default',CATS[1])))
        return self.db.execute('SELECT id FROM chats WHERE name=?',(name,)).fetchone()[0]
    def category(self,i,cat):
        with self.db:
            self.db.execute("UPDATE chats SET cat=?, folder=CASE WHEN ?='项目群' THEN folder ELSE '' END WHERE id=?",(cat,cat,i))
            if cat!=CATS[-1]:
                for row in self.rows(i):
                    if row['source']=='人工核对': continue
                    self.db.execute('UPDATE entries SET tags=?,due=? WHERE id=?',(*classify(row['body'],cat),row['id']))
    def rows(self,i):
        return self.db.execute('SELECT * FROM entries WHERE chat=? ORDER BY stamp,id',(i,)).fetchall()
    def ingest(self,i,text,source='手动',author='',stamp=''):
        chat=self.chat(i)
        if chat['cat']==CATS[-1]: return 0
        n=0
        with self.db:
            for t,a,line in parse_lines(text,source,author,stamp):
                key=digest(json.dumps([t,a,line],ensure_ascii=False).encode())
                tags,due=classify(line,chat['cat'])
                if source=='窗口 OCR':
                    if a:
                        # Only merge an exact sidebar variant, never two different known speakers.
                        old=self.db.execute("""SELECT id FROM entries WHERE chat=? AND source LIKE '列表摘要%'
                            AND body IN (?,?,?) LIMIT 1""",(i,line,a+'：'+line,a+':'+line)).fetchone()
                        if old and not self.db.execute('SELECT 1 FROM entries WHERE chat=? AND key=?',(i,key)).fetchone():
                            self.db.execute("""UPDATE entries SET author=?,body=?,tags=?,due=?,key=?,
                                source='窗口 OCR · 已核对同文摘要 · 采集时间' WHERE id=?""",(a,line,tags,due,key,old[0]))
                            n+=1
                            continue
                    n+=self.db.execute("""UPDATE entries SET source='窗口 OCR · 已核对同文摘要 · 采集时间'
                        WHERE chat=? AND key=? AND source LIKE '列表摘要%'""",(i,key)).rowcount
                elif source.startswith('列表摘要') and self.db.execute("""SELECT 1 FROM entries
                    WHERE chat=? AND source LIKE '窗口 OCR%' AND (body=? OR author||'：'||body=? OR author||':'||body=?) LIMIT 1""",
                    (i,line,line,line)).fetchone():
                    continue
                n+=self.db.execute('INSERT OR IGNORE INTO entries(chat,stamp,author,body,tags,due,source,key) VALUES(?,?,?,?,?,?,?,?)',(i,t or now(),a or '待核对',line,tags,due,source if t else source+' · 采集时间',key)).rowcount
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
            self.db.execute('DELETE FROM prefs WHERE k=?',('summary'+str(i),))
            self.db.execute('DELETE FROM chats WHERE id=?',(i,))
    def archive(self,i,file,source='手动原件',data=None):
        if self.chat(i)['cat']!=CATS[0]: return 0
        p=Path(file)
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
    def report(self,i):
        c=self.chat(i)
        if c['cat']==CATS[-1]: return
        rows=self.rows(i)
        out=['# '+c['name']+' · '+('项目修改记录' if c['cat']==CATS[0] else '约定与催办'),'',now()+' 更新 · 规则提取，时间与发言人请核对','']
        summary=self.pref('summary'+str(i))
        points=key_points(rows,c['cat']==CATS[0])
        if points:
            out+=['## 近期要点（最近 240 条中摘录）','']
            out.extend('- '+line(r).replace('<','&lt;').replace('](','] (') for r in points)
            out.append('')
        if summary:
            out+=['## AI 摘要草稿（按生成时的最近 60 条，请核对）','']
            out.extend('    '+line for line in summary.splitlines())
            out.append('')
        for tag in ['修改','进度','风险','约定','催办','待办','记录']:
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
