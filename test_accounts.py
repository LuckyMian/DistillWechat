import tempfile
import unittest
from pathlib import Path
from accounts import OLD, profile_path, profiles
from ledger import Store, CATS


class AccountTests(unittest.TestCase):
    def test_dock_placement(self):
        from wechat_dock import placement
        work=(0,0,2560,1392)
        self.assertEqual(placement((100,200,1000,840),work,1,1280,False),
                         ((1004,200,1280,640),True))
        self.assertEqual(placement((1500,200,2400,840),work,1,1280,True),
                         ((1460,461,36,118),False))
        for closed in (True,False):
            (x,y,w,h),_=placement((-1920,-8,0,1088),(-1920,0,0,1040),1.5,1280,closed)
            self.assertTrue(-1920<=x<x+w<=0 and 0<=y<y+h<=1040)

    def test_dock_stays_above_wechat_without_stealing_focus(self):
        from unittest.mock import patch
        import wechat_dock as dock
        with patch.object(dock.gui,'GetForegroundWindow',return_value=44), \
                patch.object(dock.gui,'GetWindowLong',return_value=0) as style, \
                patch.object(dock.gui,'GetWindow',return_value=33) as above:
            self.assertEqual(dock.stack_after(11,22),33)
            above.return_value=22
            self.assertIsNone(dock.stack_after(11,22))
            above.return_value=33
            self.assertEqual(dock.stack_after(11,22),33)
            style.side_effect=lambda h,_:dock.c.WS_EX_TOPMOST if h==11 else 0
            self.assertEqual(dock.stack_after(11,22),dock.c.HWND_TOPMOST)
            style.side_effect=lambda h,_:dock.c.WS_EX_TOPMOST if h==22 else 0
            self.assertEqual(dock.stack_after(11,22),dock.c.HWND_NOTOPMOST)

    def test_dock_controls_and_lifecycle(self):
        from unittest.mock import patch
        from app import Desk,application,QWidget
        import wechat_dock as dock
        qt=application()
        with tempfile.TemporaryDirectory() as tmp, patch.object(dock.vision,'find',return_value=(11,12)), \
                patch.object(dock,'same',return_value=True) as same, \
                patch.object(dock.gui,'IsWindowVisible',return_value=True), \
                patch.object(dock.gui,'IsIconic',return_value=False) as iconic, \
                patch.object(dock,'is_cloaked',return_value=False) as cloaked, \
                patch.object(dock,'sync_desktop',return_value=False) as sync_desk, \
                patch.object(dock,'stack_after',return_value=None), \
                patch.object(dock.win32api,'GetAsyncKeyState',return_value=0) as mouse, \
                patch.object(dock,'window_info',return_value=((100,100,900,800),(0,0,2560,1400),1)) as info, \
                patch.object(dock.gui,'SetWindowPos') as move:
            root=QWidget()
            d=Desk(root,tmp)
            panel=dock.WeChatDock(d)
            try:
                panel.show()
                self.assertEqual(root.windowType(),dock.Qt.Tool)
                self.assertTrue(root.isVisible())
                self.assertEqual(move.call_args.args[2:6],(904,100,1280,700))
                panel.move_event(None,dock.MOVE_START,11,0,0,0,0)
                panel.move_event(None,dock.LOCATION_CHANGE,11,0,0,0,0)
                self.assertTrue(panel.update_timer.isActive())
                info.return_value=((600,80,1400,780),(0,0,2560,1400),1)
                panel.sync()
                self.assertTrue(root.isVisible())
                self.assertEqual(move.call_args.args[2:6],(1404,80,1280,700))
                self.assertTrue(move.call_args.args[-1]&dock.c.SWP_NOACTIVATE)
                panel.move_event(None,dock.MOVE_END,11,0,0,0,0)
                panel.sync()
                self.assertEqual(move.call_args.args[2:6],(1404,80,1156,700))
                info.return_value=((200,80,1000,850),(0,0,2560,1400),1)
                mouse.return_value=0x8000
                panel.sync()
                self.assertTrue(root.isVisible())
                mouse.return_value=0
                panel.sync()
                self.assertTrue(root.isVisible())
                self.assertEqual(move.call_args.args[2:6],(1004,80,1280,770))
                panel.fold_button.click()
                self.assertTrue(panel.handle.isVisible())
                self.assertFalse(panel.area.isVisible())
                self.assertEqual(d.store.pref('dock_closed'),'1')
                d.save_layout()
                panel.handle.click()
                self.assertTrue(panel.area.isVisible())
                iconic.return_value=True
                panel.sync()
                self.assertFalse(root.isVisible())
                iconic.return_value=False
                panel.sync()
                self.assertTrue(root.isVisible())
                sync_desk.reset_mock()
                cloaked.return_value=True
                panel.sync()
                self.assertFalse(root.isVisible())
                self.assertEqual(sync_desk.call_args.args[0],11)
                cloaked.return_value=False
                sync_desk.reset_mock()
                panel.sync()
                self.assertTrue(root.isVisible())
                self.assertEqual(sync_desk.call_args.args[0],11)
                same.return_value=False
                panel.sync()
                self.assertFalse(root.isVisible())
                same.return_value=True
                panel.next_find=0
                panel.sync()
                self.assertTrue(root.isVisible())
            finally:
                panel.stop()
                root.close()
                d.store.db.close()
                root.deleteLater()

    def test_saved_workspace(self):
        from app import Desk,application,QWidget
        from accounts import last_profile
        from PySide6.QtCore import QSettings
        qt=application()
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            home=profile_path(base,'A')
            settings=QSettings(str(base/'startup.ini'),QSettings.IniFormat)
            root=QWidget()
            desk=Desk(root,home)
            desk.cat_filter._select(['个人群','项目群'])
            desk.domain_filter.setCurrentText('个人')
            desk.tabs.setCurrentIndex(1)
            desk.save_layout()
            desk.cat_filter.setCurrentIndex(0)
            desk.tabs.setCurrentIndex(0)
            desk.restore_layout()
            self.assertEqual(desk.cat_filter.selected,('个人群','项目群'))
            self.assertEqual(desk.tabs.currentIndex(),1)
            self.assertEqual(desk.domain_filter.selected,('个人',))
            desk.store.db.close()
            root.close()
            root.deleteLater()
            Store(profile_path(base,'B')).db.close()
            settings.setValue('lastProfile','A')
            self.assertEqual(last_profile(base,settings),('A',home))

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
