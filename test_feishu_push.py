import io
import json
import tempfile
import time
import unittest
import urllib.error

import feishu_push as fp
from categories import CATS
from ledger import Store


class _FakeResp:
    def __init__(self, status=200, body=None):
        self.status = status
        self._body = json.dumps(body if body is not None else {'ok': True}).encode('utf-8')

    def read(self, _n=-1):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FeishuPushTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name)

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_first_enable_initializes_cursor_without_backfill(self):
        c = self.store.add('项目A群', CATS[1])
        self.store.ingest(c, [('小陈', '历史旧消息')], '窗口 OCR')
        fp.save_config(self.store, enabled=True, url='http://192.168.1.168:3080/api/wechat/ingest')

        called = []
        res = fp.push_once(self.store, token='tok123', opener=lambda req, timeout=5: called.append(req))
        self.assertEqual(res['status'], 'initialized')
        self.assertEqual(called, [])
        self.assertGreater(res['last_id'], 0)

        res2 = fp.push_once(self.store, token='tok123', opener=lambda req, timeout=5: called.append(req))
        self.assertEqual(res2['status'], 'idle')
        self.assertEqual(called, [])

    def test_filters_and_payload_format(self):
        c_imp = self.store.add('老板', '重要私聊')
        c_ign = self.store.add('广告群', CATS[-1])
        c_norm = self.store.add('普通群', '内部项目群')
        self.store.set_domain(c_imp, '个人')
        self.store.set_domain(c_norm, '公司')

        fp.save_config(
            self.store,
            enabled=True,
            url='http://192.168.1.168:3080/api/wechat/ingest',
            cats=['重要私聊', '内部项目群'],
            domains=['公司'],
            skip_self=True,
            reset_cursor=True,
        )

        self.store.ingest(c_imp, [('老板', '个人消息应被归属过滤')], '窗口 OCR')
        self.store.ingest(c_ign, [('甲', '不监控应被忽略')], '窗口 OCR')
        self.store.ingest(c_norm, [
            ('我', '本人消息应被跳过'),
            ('小陈', '验证码：884210 请勿泄露'),
            ('小陈', '施工图已更新到 v3，明天上午 10 点前确认'),
        ], '窗口 OCR')

        captured = []

        def fake_open(req, timeout=5):
            captured.append(req)
            return _FakeResp(200, {'ok': True, 'accepted': 1, 'duplicated': 0, 'forwarded': 1})

        res = fp.push_once(self.store, account='acc1', token='secret-tok', opener=fake_open)
        self.assertEqual(res['status'], 'ok')
        self.assertEqual(res['sent'], 1)
        self.assertEqual(len(captured), 1)
        req = captured[0]
        self.assertEqual(req.get_header('Authorization'), 'Bearer secret-tok')
        payload = json.loads(req.data.decode('utf-8'))
        self.assertEqual(payload['account'], 'acc1')
        self.assertEqual(len(payload['items']), 1)
        item = payload['items'][0]
        self.assertEqual(item['chat_name'], '普通群')
        self.assertEqual(item['author'], '小陈')
        self.assertIn('施工图已更新', item['body'])

    def test_preview_delay_defers_recent_summary(self):
        c = self.store.add('项目B群', '内部项目群')
        fp.save_config(self.store, enabled=True, reset_cursor=True)
        self.store.ingest(c, '小陈：刚发来的摘要', '列表摘要', stamp='2026-12-24 23:20:00')

        now_ts = time.mktime(time.strptime('2026-12-24 23:20:02', '%Y-%m-%d %H:%M:%S'))
        res = fp.push_once(self.store, token='tok', now_ts=now_ts, opener=lambda *a, **k: _FakeResp())
        self.assertEqual(res['status'], 'deferred')

        later_ts = time.mktime(time.strptime('2026-12-24 23:20:10', '%Y-%m-%d %H:%M:%S'))
        res2 = fp.push_once(self.store, token='tok', now_ts=later_ts, opener=lambda *a, **k: _FakeResp())
        self.assertEqual(res2['status'], 'ok')
        self.assertEqual(res2['sent'], 1)

    def test_retry_on_500_and_auth_error_on_401(self):
        c = self.store.add('项目C群', '内部项目群')
        fp.save_config(self.store, enabled=True, reset_cursor=True)
        self.store.ingest(c, [('小陈', '需要重试的消息')], '窗口 OCR')
        before_id = fp.load_config(self.store)['last_id']

        def fail_500(req, timeout=5):
            raise urllib.error.HTTPError(req.full_url, 500, 'err', {}, io.BytesIO(b''))

        res = fp.push_once(self.store, token='tok', opener=fail_500)
        self.assertEqual(res['status'], 'retry')
        self.assertEqual(fp.load_config(self.store)['last_id'], before_id)

        def fail_401(req, timeout=5):
            raise urllib.error.HTTPError(req.full_url, 401, 'unauth', {}, io.BytesIO(b''))

        res2 = fp.push_once(self.store, token='tok', opener=fail_401)
        self.assertEqual(res2['status'], 'auth_error')
        self.assertEqual(fp.load_config(self.store)['last_id'], before_id)

        res3 = fp.push_once(self.store, token='tok', opener=lambda *a, **k: _FakeResp())
        self.assertEqual(res3['status'], 'ok')
        self.assertGreater(fp.load_config(self.store)['last_id'], before_id)

    def test_health_url_and_connection(self):
        self.assertEqual(
            fp.health_url('http://192.168.1.168:3080/api/wechat/ingest'),
            'http://192.168.1.168:3080/api/wechat/health',
        )
        msg = fp.test_connection(
            'http://192.168.1.168:3080/api/wechat/ingest',
            'tok123',
            opener=lambda req, timeout=5: _FakeResp(200, {'ok': True, 'wechat_ingest': True}),
        )
        self.assertIn('连接成功', msg)

    def test_background_pusher_thread(self):
        c = self.store.add('项目D群', '内部项目群')
        fp.save_config(self.store, enabled=True, reset_cursor=True)
        fp.save_token(self.tmp.name, 'bg-token-123')
        try:
            sent = []

            def fake_open(req, timeout=5):
                sent.append(json.loads(req.data.decode('utf-8')))
                return _FakeResp(200, {'ok': True, 'accepted': 1})

            pusher = fp.FeishuPusher(self.tmp.name, account='bg', opener=fake_open)
            pusher.start()
            try:
                self.store.ingest(c, [('小陈', '后台线程推送测试')], '窗口 OCR')
                pusher.notify()
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline and not sent:
                    time.sleep(0.05)
                self.assertEqual(len(sent), 1)
                self.assertEqual(sent[0]['items'][0]['body'], '后台线程推送测试')
            finally:
                pusher.stop()
        finally:
            fp.clear_token(self.tmp.name)


if __name__ == '__main__':
    unittest.main()
