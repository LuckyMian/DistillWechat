from datetime import datetime
import json
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QWidget

import app
import dafeiyu
from desktop import application
from ledger import Store, CATS


class DaFeiYuTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name)

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_messages_memory_and_unread(self):
        self.assertEqual(dafeiyu.unread_count(self.store), 0)
        dafeiyu.append_message(self.store, 'assistant', '早安，今天台州项目沙盘准备得怎么样啦？', proactive=True, read=False)
        self.assertEqual(dafeiyu.unread_count(self.store), 1)
        dafeiyu.mark_all_read(self.store)
        self.assertEqual(dafeiyu.unread_count(self.store), 0)

        dafeiyu.merge_memories(self.store, [
            {'topic': '偏好', 'content': '喜欢简短直接的沟通方式'},
            {'topic': '敏感', 'content': '我的密钥是 sk-1234567890abcdef'},
        ])
        mem = dafeiyu.load_memory(self.store)
        self.assertEqual(mem, {'偏好': '喜欢简短直接的沟通方式'})
        import learning
        self.assertEqual(learning.notes(self.store, 0), {'偏好': '喜欢简短直接的沟通方式'})
        learning.save(self.store, 0, 'notes', {'偏好': '喜欢简短直接的沟通方式', '称呼': '筷子指文涛'})
        self.assertEqual(dafeiyu.load_memory(self.store).get('称呼'), '筷子指文涛')
        self.store.set(dafeiyu.MEMORY_KEY, json.dumps({'旧记忆': '自动迁移'}, ensure_ascii=False))
        migrated = dafeiyu.load_memory(self.store)
        self.assertEqual(migrated.get('旧记忆'), '自动迁移')
        self.assertEqual(learning.notes(self.store, 0).get('旧记忆'), '自动迁移')
        self.assertEqual(self.store.pref(dafeiyu.MEMORY_KEY, ''), '')

    def test_quiet_hours_and_proactive_due(self):
        cfg = dict(dafeiyu.DEFAULT_SETTINGS, proactive=True, interval_min=30, quiet_start=23, quiet_end=8, last_proactive_ts=0)
        self.assertTrue(dafeiyu.in_quiet_hours(cfg, datetime(2026, 12, 23, 23, 30)))
        self.assertTrue(dafeiyu.in_quiet_hours(cfg, datetime(2026, 12, 24, 7, 15)))
        self.assertFalse(dafeiyu.in_quiet_hours(cfg, datetime(2026, 12, 24, 10, 0)))
        self.assertFalse(dafeiyu.proactive_due(cfg, now_ts=time.time(), now_dt=datetime(2026, 12, 23, 23, 30)))
        self.assertTrue(dafeiyu.proactive_due(cfg, now_ts=time.time(), now_dt=datetime(2026, 12, 24, 10, 0)))

    def test_context_excludes_summaries_and_chat_and_proactive(self):
        cid = self.store.add('项目群', CATS[0])
        self.store.ingest(cid, '黄金柱：这是列表摘要不应该进入', '列表摘要')
        self.store.ingest(cid, '黄金柱：下周一建发房产一把手要去看沙盘', '窗口 OCR · 微信分组时间')

        ctx, max_id, new_count = dafeiyu.build_context(self.store)
        self.assertGreater(max_id, 0)
        self.assertEqual(new_count, 1)
        self.assertEqual(len(ctx['近期微信动态']), 1)
        self.assertIn('沙盘', ctx['近期微信动态'][0]['内容'])

        def fake_chat_ask(prompt, schema):
            return json.dumps({
                'reply': '收到！下周一建发房产一把手来看沙盘，要不要我帮你列个准备清单？',
                'new_memories': [{'topic': '台州项目', 'content': '下周一建发房产一把手来看沙盘'}],
                'follow_up_hint': '周日提醒用户核对台州项目沙盘准备情况',
                'send_action': {'chat_name': '', 'message': ''},
            }, ensure_ascii=False)

        reply_text, mems, hint, action = dafeiyu.chat(fake_chat_ask, ctx, '大肥鱼，帮我记一下下周一沙盘的事')
        self.assertIn('沙盘', reply_text)
        self.assertEqual(len(mems), 1)
        self.assertIn('周日', hint)
        self.assertIsNone(action)

        def fake_send_ask(prompt, schema):
            return json.dumps({
                'reply': '好的，我帮你给项目群发一句确认。',
                'new_memories': [],
                'follow_up_hint': '',
                'send_action': {'chat_name': '项目群', 'message': '收到，下周一沙盘我来盯'},
            }, ensure_ascii=False)

        _, _, _, action = dafeiyu.chat(fake_send_ask, ctx, '帮我给项目群回一句：收到，下周一沙盘我来盯')
        self.assertEqual(action, {'chat_name': '项目群', 'message': '收到，下周一沙盘我来盯'})
        self.assertEqual(dafeiyu.resolve_chat(self.store, '项目'), (cid, '项目群'))

        def fake_proactive_ask(prompt, schema):
            return json.dumps({
                'should_message': True,
                'message': '刚看到项目群里提到下周一要看沙盘，需要我先帮你整理下待办吗？',
                'reason': '发现新的重要微信动态',
            }, ensure_ascii=False)

        should, msg, reason = dafeiyu.decide_proactive(fake_proactive_ask, ctx, force=False)
        self.assertTrue(should)
        self.assertIn('沙盘', msg)
        self.assertTrue(reason)

    def test_ui_hides_list_summaries_and_opens_dafeiyu_window(self):
        qt = application()
        root = QWidget()
        desk = app.Desk(root, self.tmp.name)
        try:
            cid = desk.store.add('测试会话', CATS[0])
            desk.store.ingest(cid, '这是列表摘要内容', '列表摘要')
            desk.store.ingest(cid, '小林：这是正式正文消息', '窗口 OCR · 微信分组时间')
            desk.current = cid
            desk.details()
            qt.processEvents()
            self.assertEqual(desk.entries.topLevelItemCount(), 1)
            self.assertIn('正式正文消息', desk.entries.topLevelItem(0).text(5))

            win = desk.dafeiyu.open()
            qt.processEvents()
            self.assertTrue(win.isVisible())
            win.show_send_card('测试会话', '收到，马上处理（本体由AI发送）')
            qt.processEvents()
            self.assertTrue(win.send_card.container.isVisible())
            self.assertEqual(win.send_target.currentText(), '测试会话')
            with patch('dafeiyu_ui.history.Driver') as drv, patch('dafeiyu_ui.reply.send_reply') as send_reply:
                desk.work = lambda fn, done, quiet=False: done(fn())
                win.confirm_send_wechat()
                qt.processEvents()
                send_reply.assert_called_once()
                self.assertEqual(send_reply.call_args.args[:2], (cid, '收到，马上处理（本体由AI发送）'))
                self.assertTrue(drv.return_value.ignore_other_input)
                self.assertFalse(win.send_card.container.isVisible())
                self.assertIn('已通过微信发送', dafeiyu.load_messages(desk.store)[-1]['text'])
            win.close()
        finally:
            desk.dafeiyu.toast.close()
            desk.store.db.close()
            root.close()

    def test_driver_ignore_other_input_only_aborts_on_wechat_foreground(self):
        import history_capture as history
        with patch('vision.find', return_value=(111, 222)), \
             patch('win32api.GetLastInputInfo', side_effect=[100, 200, 200]), \
             patch('win32gui.GetForegroundWindow', side_effect=[999, 111]), \
             patch('win32gui.IsWindowEnabled', return_value=True):
            drv = history.Driver(lambda: True)
            drv.ignore_other_input = True
            drv.check()
            with self.assertRaisesRegex(RuntimeError, '已检测到操作或暂停'):
                drv.check()
