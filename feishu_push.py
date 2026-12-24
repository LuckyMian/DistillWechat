"""Incremental LAN HTTP pusher from WeiXin-bot to Zhang Beihai (feishu-bot)."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from categories import CATS
from ledger import Store

DEFAULT_URL = 'http://192.168.1.168:3080/api/wechat/ingest'
TOKEN_ENV = 'ZHANG_BEIHAI_TOKEN'
BATCH_SIZE = 50
PREVIEW_DELAY_SECONDS = 5
BACKOFF_SECONDS = (5, 15, 60)
IDLE_POLL_SECONDS = 15

PREF_ENABLED = 'feishu_push:enabled'
PREF_URL = 'feishu_push:url'
PREF_CATS = 'feishu_push:cats'
PREF_DOMAINS = 'feishu_push:domains'
PREF_SKIP_SELF = 'feishu_push:skip_self'
PREF_LAST_ID = 'feishu_push:last_id'

_SENSITIVE_RE = re.compile(
    r'(?:验证码|校验码|动态码|取件码|密码|口令|支付密码|银行卡|卡号|身份证号)\s*[:：是为]?\s*[A-Za-z0-9*]{4,}'
    r'|\b\d{16,19}\b'
)


def _token_location(home):
    identity = (os.path.normcase(str(Path(home).resolve())) + ':feishu_push').encode('utf-8')
    entropy = hashlib.sha256(identity).digest()
    root = Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'DistillWechatCredentials'
    return root / (entropy.hex() + '.dpapi'), entropy


def _validate_token(token):
    token = (token or '').strip()
    if not token or not token.isascii() or not token.isprintable() or any(c.isspace() for c in token):
        raise RuntimeError('请检查推送 Token，不能留空或包含空格、换行和非英文字符')
    return token


def load_token(home):
    env_token = os.environ.get(TOKEN_ENV, '').strip()
    if env_token:
        return _validate_token(env_token)
    path, entropy = _token_location(home)
    try:
        encrypted = path.read_bytes()
    except FileNotFoundError:
        return ''
    try:
        import win32crypt
        _, data = win32crypt.CryptUnprotectData(encrypted, entropy, None, None, 1)
        return _validate_token(data.decode('ascii'))
    except Exception:
        raise RuntimeError('无法解密本账号的章北海推送 Token，请在原 Windows 用户下打开或重新保存') from None


def save_token(home, token):
    import win32crypt
    path, entropy = _token_location(home)
    token = _validate_token(token)
    temp = None
    try:
        encrypted = win32crypt.CryptProtectData(token.encode('ascii'), 'DistillWechatFeishuPush', entropy, None, None, 1)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            f.write(encrypted)
        temp.replace(path)
    except Exception:
        raise RuntimeError('无法为当前 Windows 用户保存章北海推送 Token') from None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def clear_token(home):
    path, _ = _token_location(home)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        raise RuntimeError('无法清除当前账号的章北海推送 Token') from None


def _parse_json_list(raw):
    if not raw:
        return []
    try:
        val = json.loads(raw)
        return [str(x) for x in val] if isinstance(val, list) else []
    except (ValueError, TypeError):
        return []


def load_config(store):
    last_raw = store.pref(PREF_LAST_ID, '')
    last_id = int(last_raw) if last_raw.isdigit() else None
    return {
        'enabled': store.pref(PREF_ENABLED, '0') == '1',
        'url': (store.pref(PREF_URL, DEFAULT_URL) or DEFAULT_URL).strip(),
        'cats': _parse_json_list(store.pref(PREF_CATS, '')),
        'domains': _parse_json_list(store.pref(PREF_DOMAINS, '')),
        'skip_self': store.pref(PREF_SKIP_SELF, '0') == '1',
        'last_id': last_id,
    }


def save_config(store, *, enabled=None, url=None, cats=None, domains=None, skip_self=None, reset_cursor=False):
    if enabled is not None:
        store.set(PREF_ENABLED, '1' if enabled else '0')
    if url is not None:
        cleaned = url.strip() or DEFAULT_URL
        parsed = urllib.parse.urlparse(cleaned)
        if parsed.scheme not in ('http', 'https') or not parsed.netloc:
            raise ValueError('推送地址格式无效，请填写完整的 http(s) URL')
        store.set(PREF_URL, cleaned)
    if cats is not None:
        store.set(PREF_CATS, json.dumps(list(cats), ensure_ascii=False))
    if domains is not None:
        store.set(PREF_DOMAINS, json.dumps(list(domains), ensure_ascii=False))
    if skip_self is not None:
        store.set(PREF_SKIP_SELF, '1' if skip_self else '0')
    if reset_cursor:
        max_id = _current_max_id(store)
        store.set(PREF_LAST_ID, str(max_id))


def health_url(ingest_url):
    parsed = urllib.parse.urlparse((ingest_url or DEFAULT_URL).strip())
    path = parsed.path.rstrip('/')
    if path.endswith('/ingest'):
        path = path[:-len('/ingest')] + '/health'
    elif not path.endswith('/health'):
        path = (path + '/health') if path else '/api/wechat/health'
    return urllib.parse.urlunparse(parsed._replace(path=path, query='', fragment=''))


def test_connection(url, token, *, opener=None, timeout=5):
    token = _validate_token(token)
    target = health_url(url)
    req = urllib.request.Request(
        target,
        method='GET',
        headers={'Authorization': 'Bearer ' + token},
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=timeout) as resp:
            status = getattr(resp, 'status', 200)
            raw = resp.read(65536)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise RuntimeError('章北海鉴权失败（HTTP 401），请检查 Token') from None
        raise RuntimeError(f'章北海健康检查失败（HTTP {exc.code}）') from None
    except Exception:
        raise RuntimeError('无法连接章北海机器人，请检查局域网地址、端口与容器状态') from None
    if status != 200:
        raise RuntimeError(f'章北海健康检查失败（HTTP {status}）')
    try:
        data = json.loads(raw.decode('utf-8'))
    except Exception:
        raise RuntimeError('章北海返回的健康检查格式异常') from None
    if not data.get('ok'):
        raise RuntimeError('章北海服务未就绪')
    return '连接成功，章北海接收接口正常'


def is_sensitive(text):
    return bool(_SENSITIVE_RE.search(text or ''))


def _current_max_id(store):
    row = store.db.execute('SELECT COALESCE(MAX(id), 0) FROM entries').fetchone()
    return int(row[0]) if row else 0


def _stamp_age_seconds(stamp, now_ts):
    try:
        parsed = dt.datetime.strptime(stamp[:19], '%Y-%m-%d %H:%M:%S')
        return now_ts - parsed.timestamp()
    except Exception:
        return PREVIEW_DELAY_SECONDS + 1


def _row_to_item(row):
    return {
        'entry_id': int(row['entry_id']),
        'chat_id': int(row['chat_id']),
        'chat_name': row['chat_name'],
        'cat': row['cat'],
        'domain': row['domain'],
        'stamp': row['stamp'],
        'author': row['author'],
        'body': row['body'],
        'tags': row['tags'],
        'due': row['due'],
        'source': row['source'],
    }


def push_once(store, *, account=None, token=None, opener=None, timeout=5, batch_size=BATCH_SIZE, now_ts=None):
    cfg = load_config(store)
    if not cfg['enabled']:
        return {'status': 'disabled', 'accepted': 0, 'duplicated': 0, 'forwarded': 0}

    if cfg['last_id'] is None:
        max_id = _current_max_id(store)
        store.set(PREF_LAST_ID, str(max_id))
        return {'status': 'initialized', 'last_id': max_id, 'accepted': 0, 'duplicated': 0, 'forwarded': 0}

    resolved_token = token if token is not None else load_token(store.home)
    if not resolved_token:
        return {'status': 'missing_token', 'error': '未配置章北海推送 Token'}

    ignored_cat = CATS[-1]
    rows = store.db.execute(
        """SELECT e.id AS entry_id, e.chat AS chat_id, c.name AS chat_name,
                  c.cat, c.domain, e.stamp, e.author, e.body, e.tags, e.due, e.source
           FROM visible_entries e
           JOIN chats c ON c.id = e.chat
           WHERE e.id > ? AND c.cat != ?
           ORDER BY e.id ASC
           LIMIT ?""",
        (cfg['last_id'], ignored_cat, batch_size),
    ).fetchall()

    if not rows:
        return {'status': 'idle', 'last_id': cfg['last_id'], 'accepted': 0, 'duplicated': 0, 'forwarded': 0}

    now_val = time.time() if now_ts is None else now_ts
    cats_filter = set(cfg['cats'])
    domains_filter = set(cfg['domains'])

    items = []
    advance_to = cfg['last_id']
    for row in rows:
        source = row['source'] or ''
        if source.startswith('列表摘要') and _stamp_age_seconds(row['stamp'] or '', now_val) < PREVIEW_DELAY_SECONDS:
            break
        advance_to = int(row['entry_id'])
        if cats_filter and row['cat'] not in cats_filter:
            continue
        if domains_filter and row['domain'] not in domains_filter:
            continue
        if cfg['skip_self'] and row['author'] == '我':
            continue
        if is_sensitive(row['body']):
            continue
        items.append(_row_to_item(row))

    if advance_to == cfg['last_id']:
        return {'status': 'deferred', 'last_id': cfg['last_id'], 'accepted': 0, 'duplicated': 0, 'forwarded': 0}

    if not items:
        store.set(PREF_LAST_ID, str(advance_to))
        return {'status': 'filtered', 'last_id': advance_to, 'accepted': 0, 'duplicated': 0, 'forwarded': 0}

    payload = {
        'account': account or Path(store.home).name or 'default',
        'sent_at': dt.datetime.now().astimezone().isoformat(timespec='seconds'),
        'items': items,
    }
    req = urllib.request.Request(
        cfg['url'],
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        method='POST',
        headers={
            'Content-Type': 'application/json; charset=utf-8',
            'Authorization': 'Bearer ' + resolved_token,
        },
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=timeout) as resp:
            status = getattr(resp, 'status', 200)
            raw = resp.read(65536)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return {'status': 'auth_error', 'http_status': 401, 'error': '推送鉴权失败（HTTP 401）'}
        if exc.code == 400:
            return {'status': 'bad_request', 'http_status': 400, 'error': '推送数据格式被拒绝（HTTP 400）'}
        return {'status': 'retry', 'http_status': exc.code, 'error': f'推送失败（HTTP {exc.code}）'}
    except Exception as exc:
        return {'status': 'retry', 'error': f'网络异常：{exc}'}

    if status != 200:
        return {'status': 'retry', 'http_status': status, 'error': f'推送失败（HTTP {status}）'}

    try:
        data = json.loads(raw.decode('utf-8'))
    except Exception:
        return {'status': 'retry', 'error': '章北海返回非 JSON 响应'}

    if not data.get('ok'):
        return {'status': 'retry', 'error': '章北海返回 ok=false'}

    store.set(PREF_LAST_ID, str(advance_to))
    return {
        'status': 'ok',
        'last_id': advance_to,
        'sent': len(items),
        'accepted': int(data.get('accepted', len(items))),
        'duplicated': int(data.get('duplicated', 0)),
        'forwarded': int(data.get('forwarded', 0)),
    }


class FeishuPusher:
    """Background worker that incrementally pushes new entries without blocking capture."""

    def __init__(self, home, *, account=None, opener=None, timeout=5):
        self.home = Path(home)
        self.account = account or self.home.name or 'default'
        self._opener = opener
        self._timeout = timeout
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = None
        self.last_result = {'status': 'idle'}
        self.total_sent = 0
        self._auth_blocked = False

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='feishu-push', daemon=True)
        self._thread.start()

    def notify(self, *, clear_auth_block=False):
        if clear_auth_block:
            with self._lock:
                self._auth_blocked = False
        self._wake.set()

    def stop(self, timeout=2.0):
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=timeout)

    def _run(self):
        failures = 0
        while not self._stop.is_set():
            self._wake.clear()
            with self._lock:
                blocked = self._auth_blocked
            if blocked:
                self._wake.wait(IDLE_POLL_SECONDS)
                continue
            if not (self.home / 'local.db').exists():
                self._wake.wait(IDLE_POLL_SECONDS)
                continue
            store = None
            try:
                store = Store(self.home)
                res = push_once(
                    store,
                    account=self.account,
                    opener=self._opener,
                    timeout=self._timeout,
                )
            except Exception as exc:
                res = {'status': 'retry', 'error': str(exc)}
            finally:
                if store is not None:
                    try:
                        store.db.close()
                    except Exception:
                        pass

            with self._lock:
                self.last_result = res
                if res.get('status') == 'ok':
                    self.total_sent += int(res.get('sent', 0))

            st = res.get('status')
            if st in ('ok', 'filtered'):
                failures = 0
                # Drain immediately if more rows may be pending.
                continue
            if st == 'auth_error':
                with self._lock:
                    self._auth_blocked = True
                self._wake.wait(IDLE_POLL_SECONDS)
                continue
            if st == 'deferred':
                self._wake.wait(PREVIEW_DELAY_SECONDS)
                continue
            if st == 'retry':
                delay = BACKOFF_SECONDS[min(failures, len(BACKOFF_SECONDS) - 1)]
                failures += 1
                self._wake.wait(delay)
                continue
            failures = 0
            self._wake.wait(IDLE_POLL_SECONDS)
