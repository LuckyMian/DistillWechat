import tempfile
import unittest
from pathlib import Path
from accounts import OLD, profile_path, profiles
from ledger import Store, CATS


class AccountTests(unittest.TestCase):
    def test_separate_accounts_and_legacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            homes = {OLD: base / 'WeixinDesk'}
            for name in ('WeChat', 'wechat', '../工作'):
                homes[name] = profile_path(base, name)
                self.assertEqual(homes[name].parent, base / 'DistillWechatAccounts')
            for name, home in homes.items():
                db = Store(home)
                try:
                    chat = db.add('同名会话', CATS[0])
                    self.assertFalse(list(db.rows(chat)))
                    self.assertEqual(db.pref('model'), '')
                    db.set('model', name)
                    db.ingest(chat, name)
                    self.assertTrue(db.archive(chat, '相同.txt', data=b'abc'))
                finally:
                    db.db.close()
            self.assertEqual(profiles(base), homes)
            for name, home in profiles(base).items():
                db = Store(home)
                try:
                    self.assertEqual(db.pref('model'), name)
                    self.assertEqual([r['body'] for r in db.rows(db.add('同名会话'))], [name])
                finally:
                    db.db.close()
    def test_switch_rebuilds_window(self):
        from unittest.mock import patch
        from PySide6.QtCore import QTimer
        from desktop import application
        from app import Desk
        from accounts import run_profiles
        qt = application()
        seen = []

        def create(root, home):
            desk = Desk(root, home)
            seen.append(home)
            if len(seen) == 1:
                desk.store.add('旧会话')
                QTimer.singleShot(50, root, desk.account_button.click)
            else:
                seen.append(desk.store.db.execute('SELECT count(*) FROM chats').fetchone()[0])
                QTimer.singleShot(50, root, root.close)
            return desk

        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp)/'a', Path(tmp)/'b'
            with patch('accounts.choose', side_effect=[('A', a), ('B', b)]):
                run_profiles(qt, Path(tmp), create)
            self.assertEqual(seen, [a, b, 0])
