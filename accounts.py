"""Manual WeChat profiles. Visible chat titles cannot identify the signed-in user."""
import sys
from PySide6.QtCore import QTimer, QCoreApplication, QEvent
from PySide6.QtWidgets import QWidget, QInputDialog, QMessageBox

NEW = '＋ 新建账号档案'
OLD = '旧版数据（未区分账号）'


def profile_path(base, name):
    # Reversible, case-safe Windows component even for reserved names and separators.
    return base / 'DistillWechatAccounts' / name.encode('utf8').hex()


def profiles(base):
    result = {}
    for path in sorted((base / 'DistillWechatAccounts').glob('*/local.db')):
        try:
            name = bytes.fromhex(path.parent.name).decode('utf8')
        except ValueError:
            continue
        if name and profile_path(base, name) == path.parent:
            result[name] = path.parent
    for folder in ('DistillWechat', 'WeixinDesk'):
        home = base / folder
        if (home / 'local.db').is_file():
            result[OLD] = home
            break
    return result


def choose(base, parent=None):
    known = profiles(base)
    while True:
        name, ok = QInputDialog.getItem(parent, 'DistillWechat · 选择微信账号',
            '请按当前登录的微信选择本地档案。程序无法自动判断登录账号。\n'
            '换号前请暂停监控，再点顶部「切换账号」。旧版数据可能包含多个账号。',
            [NEW, *known], 0, False)
        if not ok:
            return None
        if name in known:
            return name, known[name]
        name, ok = QInputDialog.getText(parent, '新建账号档案', '输入微信号或方便区分的别名（1–24 个字符）')
        if not ok:
            continue
        name = name.strip()
        if not 1 <= len(name) <= 24 or name in (NEW, OLD) or name in known:
            QMessageBox.warning(parent, '名称不可用', '请使用未重复的名称，长度为 1–24 个字符。')
            continue
        return name, profile_path(base, name)


def run_profiles(qt, base, desk_factory):
    selected = choose(base)
    while selected:
        name, home = selected
        selected = None
        root = QWidget()
        desk = desk_factory(root, home)
        root.setWindowTitle(f'DistillWechat · {name}')
        desk.account_button.setText(f'切换账号 · {name[:10]}' + ('…' if len(name)>10 else ''))
        desk.account_button.setToolTip(name)
        startup = QTimer(root)
        startup.setSingleShot(True)
        startup.timeout.connect(lambda: desk.scan_list(startup=True))

        def switch():
            nonlocal selected
            if desk.running or desk.busy or getattr(getattr(desk, 'composer', None), 'pending', False):
                desk.status('切换账号前请暂停监控并等待任务完成')
                return
            startup.stop()
            target = choose(base, root)
            if target and target[1] != home:
                selected = target
                root.close()

        desk.account_button.clicked.connect(switch)
        desk.account_button.show()
        sys.excepthook = lambda t,e,b: desk.error(e)
        root.show()
        startup.start(600)
        try:
            qt.exec()
        finally:
            desk.generation += 1
            if desk.lease: desk.lease.close()
            if desk.capture: desk.capture.close()
            desk.store.db.close()
            root.deleteLater()
            QCoreApplication.sendPostedEvents(root, QEvent.DeferredDelete)
            sys.excepthook = sys.__excepthook__
