"""Account-local, chat-scoped reply examples. Only explicit edits create preferences."""
import re
import unicodedata

KINDS = ('回复示范', '偏好', '回复纠正', '清单纠正')
_SENSITIVE = re.compile(
    r'验证码|校验码|动态码|口令|密码|密钥|私钥|身份证|银行卡|收款码|手机号|电话号码|住址|'
    r'授权码|临时码|付款|收款|支付|转账|汇款|工资|薪资|账号|帐号|联系电话|令牌|'
    r'password|passcode|bearer|api[ _-]?key|secret|token|sk-[\w-]+|'
    r'https?://|[a-z]:[\\/]|\\\\|[\w.+-]+@[\w.-]+\.\w+|'
    r'\d{6,}|[a-z0-9_-]{20,}|^[0-9]{4,6}$', re.I)
_ECHO = re.compile(r'[✅❌✔✖☑✓✗]|^\[(?:图片|表情|语音|文件|视频|动画表情|链接)\]|'
                   r'^(?:【|\[)?(?:修改清单|项目修改|修改意见清单)|^引用|引用.+的消息[:：]|'
                   r'^转发|^撤回了|^\d{1,3}(?:\s|[.、:：])|'
                   r'^[xX×√口☒❎]\s*\d{1,3}|^\d{1,2}[一-鿿].*\s+\d{1,2}[一-鿿]')
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS wx_memory(
        id INTEGER PRIMARY KEY AUTOINCREMENT, chat INTEGER NOT NULL,
        kind TEXT NOT NULL, context TEXT NOT NULL, answer TEXT NOT NULL,
        source_id INTEGER, context_id INTEGER,
        created TEXT NOT NULL DEFAULT (datetime('now','localtime')))""",
    'CREATE INDEX IF NOT EXISTS wx_memory_chat ON wx_memory(chat,id)',
    'CREATE INDEX IF NOT EXISTS wx_memory_source ON wx_memory(source_id)',
    'CREATE INDEX IF NOT EXISTS wx_memory_context ON wx_memory(context_id)',
    """CREATE UNIQUE INDEX IF NOT EXISTS wx_memory_auto ON wx_memory(chat,source_id)
       WHERE context_id IS NOT NULL""",
    """CREATE TABLE IF NOT EXISTS wx_memory_ignored(
       chat INTEGER NOT NULL, source_id INTEGER NOT NULL, PRIMARY KEY(chat,source_id))""",
    """CREATE TRIGGER IF NOT EXISTS wx_memory_delete AFTER DELETE ON entries BEGIN
       DELETE FROM wx_memory WHERE source_id=OLD.id OR context_id=OLD.id;
       DELETE FROM wx_memory_ignored WHERE chat=OLD.chat AND source_id=OLD.id;
       END""",
    """CREATE TRIGGER IF NOT EXISTS wx_memory_edit AFTER UPDATE OF body,author,chat ON entries
       WHEN OLD.body IS NOT NEW.body OR OLD.author IS NOT NEW.author OR OLD.chat IS NOT NEW.chat
       BEGIN DELETE FROM wx_memory WHERE source_id=OLD.id OR context_id=OLD.id; END""",
    """CREATE TRIGGER IF NOT EXISTS wx_memory_chat_delete AFTER DELETE ON chats BEGIN
       DELETE FROM wx_memory WHERE chat=OLD.id;
       DELETE FROM wx_memory_ignored WHERE chat=OLD.id;
       END""",
)


def ensure(store):
    """Add the memory tables to an existing profile without committing caller writes."""
    for sql in _SCHEMA:
        store.db.execute(sql)
    if 'created' not in {r[1] for r in store.db.execute('PRAGMA table_info(wx_memory)')}:
        store.db.execute("ALTER TABLE wx_memory ADD COLUMN created TEXT NOT NULL DEFAULT ''")
        store.db.execute("""CREATE TRIGGER IF NOT EXISTS wx_memory_created AFTER INSERT ON wx_memory
                            WHEN NEW.created='' BEGIN UPDATE wx_memory SET created=datetime('now','localtime')
                            WHERE id=NEW.id; END""")


def _safe(text):
    compact = re.sub(r'[\s\u200b\ufeff]', '', unicodedata.normalize('NFKC', text))
    return not _SENSITIVE.search(compact) and not re.search(r'\d(?:[-().]*\d){9,}',compact)


def _available(store, i):
    chat = store.chat(i)
    return chat and chat['cat'] != '不监控'


def _example(row):
    body = row['body'].strip()
    return (row['source'].startswith(('窗口 OCR', '人工核对', '手动', '导入'))
            and '模拟' not in row['source'] and 0 < len(body) <= 500
            and body not in ('图片','表情','语音','视频','文件','动画表情','聊天记录')
            and not _ECHO.search(body) and _safe(body))


def profile(store):
    """Aggregate numeric habits only. Never export text or identifiers between chats."""
    ensure(store)
    rows = store.db.execute("""SELECT m.answer FROM wx_memory m JOIN chats c ON m.chat=c.id
        JOIN entries e ON m.source_id=e.id AND e.chat=m.chat
        WHERE m.kind='回复示范' AND m.context_id IS NOT NULL AND c.cat!='不监控'
        AND e.author='我' AND (e.source LIKE '窗口 OCR%' OR e.source='人工核对')""")
    count = chars = short = punctuated = 0
    for row in rows:
        text = row[0].strip()
        length = len(re.sub(r'\s','',text))
        count += 1
        chars += length
        short += length <= 10
        punctuated += text.endswith(tuple('。！？，、；：…!?.,;:'))
    if not count:
        return ''
    return (f'本人回复示范 {count} 条，平均 {chars/count:.1f} 字，'
            f'10 字以内占 {short/count:.0%}，句末带标点占 {punctuated/count:.0%}。')


def learn(store, i):
    """Pair a user's own reply with its immediate prompt, including late backfills."""
    ensure(store)
    if not _available(store, i):
        return 0
    seen = {r[0] for r in store.db.execute(
        """SELECT source_id FROM wx_memory WHERE chat=? AND source_id IS NOT NULL
           UNION ALL SELECT source_id FROM wx_memory_ignored WHERE chat=?""", (i,i))}
    count = 0
    prev = None
    with store.db:
        for reply in store.rows(i):
            if reply['author'] != '我':
                prev = reply
                continue
            if prev is None or reply['id'] in seen:
                continue
            if not _example(prev) or not _example(reply):
                prev = None
                continue
            count += store.db.execute(
                """INSERT OR IGNORE INTO wx_memory(chat,kind,context,answer,source_id,context_id)
                   VALUES(?,'回复示范',?,?,?,?)""",
                (i,prev['body'].strip(),reply['body'].strip(),reply['id'],prev['id'])).rowcount
    return count


def remember(store, i, kind, context, answer, source_id=None):
    ensure(store)
    if not _available(store, i) or kind not in KINDS:
        raise ValueError('请检查会话和记忆类型')
    context, answer = context.strip(), answer.strip()
    if not answer or max(len(context),len(answer)) > 2000:
        raise ValueError('请填写内容，情境和内容各限 2000 字')
    if not _safe(context) or not _safe(answer):
        raise ValueError('可能包含敏感信息，请脱敏后保存')
    with store.db:
        if source_id is not None:
            source = store.db.execute('SELECT * FROM visible_entries WHERE chat=? AND id=?',
                                      (i,source_id)).fetchone()
            if not source or (kind in ('回复示范','偏好') and source['author'] != '我'):
                raise ValueError('请检查来源会话和发言人')
        old = store.db.execute(
            """SELECT id FROM wx_memory WHERE chat=? AND kind=? AND context=?
               AND answer=? AND source_id IS ?""",(i,kind,context,answer,source_id)).fetchone()
        if old:
            return old[0]
        return store.db.execute(
            'INSERT INTO wx_memory(chat,kind,context,answer,source_id) VALUES(?,?,?,?,?)',
            (i,kind,context,answer,source_id)).lastrowid


def entries(store, i):
    ensure(store)
    return store.db.execute('SELECT * FROM wx_memory WHERE chat=? ORDER BY id DESC',(i,)).fetchall()


def _terms(text):
    text = unicodedata.normalize('NFKC',text).casefold()
    tokens = set(re.findall('[a-z0-9]+',text))
    for word in re.findall('[一-鿿]+',text):
        tokens.update(word[i:i+2] for i in range(len(word)-1))
        if len(word) == 1:
            tokens.add(word)
    return tokens


def recall(store, i, query, limit=5):
    if limit <= 0 or not _available(store, i):
        return []
    terms = _terms(query)
    def score(row):
        matched = terms & _terms(row['context']+' '+row['answer'])
        manual = row['context_id'] is None
        return (bool(matched), manual, len(matched), row['kind']=='偏好', row['id'])
    return sorted(entries(store,i),key=score,reverse=True)[:limit]


def forget(store, id):
    ensure(store)
    with store.db:
        store.db.execute("""INSERT OR IGNORE INTO wx_memory_ignored(chat,source_id)
                            SELECT chat,source_id FROM wx_memory
                            WHERE id=? AND source_id IS NOT NULL""",(id,))
        return bool(store.db.execute('DELETE FROM wx_memory WHERE id=?',(id,)).rowcount)


def forget_chat(store, i):
    ensure(store)
    with store.db:
        store.db.execute("""INSERT OR IGNORE INTO wx_memory_ignored(chat,source_id)
                            SELECT chat,id FROM entries WHERE chat=? AND author='我'""",(i,))
        return store.db.execute('DELETE FROM wx_memory WHERE chat=?',(i,)).rowcount
