"""Dedicated private chat window and proactive toast popup for DaFeiYu."""
from datetime import datetime
from html import escape
import queue
import threading
import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSplitter, QTextBrowser,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

import dafeiyu
import history_capture as history
import reply
import task_boards
import task_filter
from desktop import button, confirm, dialog, label, panel


class ChatInput(QPlainTextEdit):
    """Enter sends message; Shift+Enter inserts a newline."""
    submitted = Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier):
            event.accept()
            self.submitted.emit()
            return
        super().keyPressEvent(event)


class ProactiveToast(QWidget):
    """Gentle bottom-right popup when DaFeiYu proactively sends a private message."""
    def __init__(self, on_open, parent=None):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedWidth(360)
        self.setStyleSheet(
            'QWidget#toastCard {background:#162231; border:1.5px solid #48d7b5; border-radius:14px}'
            'QLabel#toastTitle {font-size:15px; font-weight:700; color:#58e2c1; background:transparent}'
            'QLabel#toastTime {font-size:12px; color:#8ea4be; background:transparent}'
            'QLabel#toastBody {font-size:14px; color:#e6eef8; background:transparent; padding:4px 0}'
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QWidget(self)
        card.setObjectName('toastCard')
        outer.addWidget(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        head = QHBoxLayout()
        self.title = QLabel('🐟 大肥鱼 发来一条私聊')
        self.title.setObjectName('toastTitle')
        self.when = QLabel('')
        self.when.setObjectName('toastTime')
        head.addWidget(self.title, 1)
        head.addWidget(self.when)
        layout.addLayout(head)

        self.body = QLabel('')
        self.body.setObjectName('toastBody')
        self.body.setWordWrap(True)
        layout.addWidget(self.body)

        bar = QHBoxLayout()
        bar.addStretch()
        later = QPushButton('稍后')
        later.clicked.connect(self.hide)
        reply = QPushButton('回复大肥鱼')
        reply.setObjectName('primary')
        def open_chat():
            self.hide()
            on_open()
        reply.clicked.connect(open_chat)
        bar.addWidget(later)
        bar.addWidget(reply)
        layout.addLayout(bar)

        self.auto_hide = QTimer(self)
        self.auto_hide.setSingleShot(True)
        self.auto_hide.timeout.connect(self.hide)

    def notify(self, text, stamp=''):
        preview = text.strip()
        if len(preview) > 120:
            preview = preview[:117] + '…'
        self.body.setText(preview)
        self.when.setText(stamp[-5:] if len(stamp) >= 5 else datetime.now().strftime('%H:%M'))
        self.adjustSize()
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(geo.right() - self.width() - 22, geo.bottom() - self.height() - 22)
        self.show()
        self.raise_()
        self.auto_hide.start(25000)


class DaFeiYuWindow(QDialog):
    """Dedicated companion chat window for talking with DaFeiYu."""
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle('🐟 大肥鱼 · 私人助手与伙伴')
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinimizeButtonHint | Qt.WindowMaximizeButtonHint)
        self.resize(620, 740)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header
        header = panel(root, True)
        title_col = panel(header)
        title_col.setSpacing(2)
        label(title_col, '🐟 大肥鱼', 'heading')
        self.subtitle = label(title_col, '在线 · 你的私人 AI 伙伴与助手')
        header.addStretch()
        self.memory_btn = button(header, '记忆本', self.toggle_memory)
        self.poke_btn = button(header, '主动聊一句', lambda: self.controller.trigger_proactive(force=True))
        self.poke_btn.setToolTip('让大肥鱼结合近况现在主动给你发一条私聊')
        button(header, '设置', self.open_settings)
        button(header, '清空', self.clear_chat)

        # Body: chat bubbles + collapsible memory drawer
        self.splitter = QSplitter()
        self.splitter.setChildrenCollapsible(False)
        root.addWidget(self.splitter, 1)

        chat_wrap = panel()
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        self.browser.setStyleSheet(
            'QTextBrowser {background:#111a26; border:1px solid #2b3a4f; border-radius:12px; padding:12px}'
        )
        chat_wrap.addWidget(self.browser, 1)
        self.splitter.addWidget(chat_wrap.container)

        self.memory_panel = panel()
        mem_head = panel(self.memory_panel, True)
        label(mem_head, '大肥鱼的记忆本', 'heading')
        mem_head.addStretch()
        button(mem_head, '添加', self.add_memory)
        self.del_mem_btn = button(mem_head, '删除', self.delete_memory)
        label(self.memory_panel, '与「学习窗口」及 DeepSeek 简报共享长期记忆，在这里添加或删除会同步生效。').setWordWrap(True)
        self.memory_tree = QTreeWidget()
        self.memory_tree.setRootIsDecorated(False)
        self.memory_tree.setHeaderHidden(True)
        self.memory_tree.setWordWrap(True)
        self.memory_tree.setAlternatingRowColors(True)
        self.memory_panel.addWidget(self.memory_tree, 1)
        self.splitter.addWidget(self.memory_panel.container)
        self.memory_panel.container.hide()

        # Pending WeChat send card (shown when DaFeiYu prepares a WeChat message)
        self.send_card = panel(root, card=True, margin=10)
        self.send_card.container.setStyleSheet(
            'QWidget#card {background:#162834; border:1px solid #3c8c7c; border-radius:10px}'
        )
        card_top = panel(self.send_card, True)
        label(card_top, '📤 待发送微信消息', 'heading')
        card_top.addStretch()
        self.send_ai_suffix = QCheckBox('附加「（本条由AI回复）」')
        card_top.addWidget(self.send_ai_suffix)
        card_target = panel(self.send_card, True)
        label(card_target, '发给')
        self.send_target = QComboBox()
        card_target.addWidget(self.send_target, 1)
        self.send_text = QLineEdit()
        self.send_text.setMaxLength(80)
        self.send_text.setPlaceholderText('单行微信正文（1–80 字）')
        self.send_card.addWidget(self.send_text)
        card_bar = panel(self.send_card, True)
        self.send_hint = label(card_bar, '确认后将通过本机微信自动定位会话并发送', stretch=1)
        button(card_bar, '取消', self.hide_send_card)
        self.send_confirm_btn = button(card_bar, '立即发送到微信', self.confirm_send_wechat, True)
        self.send_card.container.hide()

        # Input area
        input_row = panel(root, True)
        self.editor = ChatInput()
        self.editor.setPlaceholderText('和大肥鱼说点什么…（Enter 发送，Shift+Enter 换行）')
        self.editor.setFixedHeight(78)
        self.editor.submitted.connect(self.send)
        input_row.addWidget(self.editor, 1)
        self.send_btn = button(input_row, '发送', self.send, True)
        self.send_btn.setFixedHeight(78)

        self.status_line = label(root, 'DeepSeek 驱动 · 支持共享长期记忆与通过微信机器人发消息')
        self.status_line.setWordWrap(True)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.controller.mark_read()
        self.refresh()
        self.editor.setFocus()

    def toggle_memory(self):
        visible = not self.memory_panel.container.isVisible()
        self.memory_panel.container.setVisible(visible)
        if visible:
            self.resize(max(self.width(), 880), self.height())
            self.splitter.setSizes([540, 300])
        self.refresh_memories()

    def refresh(self):
        messages = dafeiyu.load_messages(self.controller.desk.store)
        if not messages:
            html = (
                '<div style="text-align:center; padding:36px 20px; color:#9bb0c9;">'
                '<div style="font-size:36px; margin-bottom:8px;">🐟</div>'
                '<div style="font-size:17px; font-weight:600; color:#58e2c1; margin-bottom:10px;">嗨，我是大肥鱼</div>'
                '<div style="line-height:1.7;">我是你的私人 AI 伙伴兼助手。你可以像找朋友私聊一样随时找我说话、'
                '让我帮你盯微信动态和待办、出主意或写回复。<br>'
                '平时我也会在合适的时候主动给你发私聊提醒或打个招呼。</div>'
                '</div>'
            )
        else:
            blocks = []
            for m in messages:
                who = m.get('role')
                text = escape(m.get('text', '')).replace('\n', '<br>')
                stamp = escape(m.get('time', ''))
                if who == 'user':
                    blocks.append(
                        '<table width="100%" cellspacing="0" cellpadding="0" style="margin:6px 0;">'
                        '<tr><td width="18%"></td>'
                        '<td align="right">'
                        f'<div style="font-size:11px; color:#8096b0; margin-bottom:3px;">我 · {stamp}</div>'
                        '<div style="display:inline-block; text-align:left; background:#1a4b44; '
                        'color:#ecfffb; border:1px solid #2e786d; border-radius:12px; '
                        f'padding:9px 13px; line-height:1.55;">{text}</div>'
                        '</td></tr></table>'
                    )
                else:
                    tag = ' · <span style="color:#58e2c1;">主动私聊</span>' if m.get('proactive') else ''
                    blocks.append(
                        '<table width="100%" cellspacing="0" cellpadding="0" style="margin:6px 0;">'
                        '<tr><td align="left">'
                        f'<div style="font-size:11px; color:#8096b0; margin-bottom:3px;">🐟 大肥鱼{tag} · {stamp}</div>'
                        '<div style="display:inline-block; text-align:left; background:#1d2a3b; '
                        'color:#e6eef8; border:1px solid #32445c; border-radius:12px; '
                        f'padding:9px 13px; line-height:1.55;">{text}</div>'
                        '</td><td width="18%"></td></tr></table>'
                    )
            html = ''.join(blocks)
        self.browser.setHtml(html)
        bar = self.browser.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.refresh_memories()

    def refresh_memories(self):
        self.memory_tree.clear()
        memories = dafeiyu.load_memory(self.controller.desk.store)
        for topic, content in reversed(memories.items()):
            item = QTreeWidgetItem(self.memory_tree, [f'{topic} · {content}'])
            item.setData(0, Qt.UserRole, topic)
            item.setToolTip(0, f'{topic}\n{content}')
        self.del_mem_btn.setEnabled(bool(memories))
        self.memory_btn.setText(f'记忆本 ({len(memories)})' if memories else '记忆本')

    def set_busy(self, busy, note=''):
        self.send_btn.setEnabled(not busy)
        self.poke_btn.setEnabled(not busy)
        self.send_confirm_btn.setEnabled(not busy and not self.controller.sending)
        if note:
            self.subtitle.setText(note)
        else:
            self.subtitle.setText('正在输入…' if busy else '在线 · 你的私人 AI 伙伴与助手')

    def show_send_card(self, chat_name, message, hint=''):
        store = self.controller.desk.store
        cfg = dafeiyu.load_settings(store)
        chats = dafeiyu.sendable_chats(store)
        self.send_target.clear()
        for cid, name, _ in chats:
            self.send_target.addItem(name, cid)
        resolved = dafeiyu.resolve_chat(store, chat_name)
        if resolved:
            idx = self.send_target.findData(resolved[0])
            if idx >= 0:
                self.send_target.setCurrentIndex(idx)
            self.send_hint.setText(hint or f'已匹配微信会话「{resolved[1]}」，核对后点击发送')
        else:
            self.send_hint.setText(hint or f'未唯一匹配「{chat_name}」，请在下拉框选择目标会话')
        self.send_text.setText(dafeiyu.sanitize_wechat_text(message)[:80])
        self.send_ai_suffix.setChecked(bool(cfg.get('ai_suffix', False)))
        self.send_confirm_btn.setEnabled(bool(chats) and not self.controller.sending)
        self.send_card.container.show()

    def hide_send_card(self):
        self.send_card.container.hide()

    def confirm_send_wechat(self):
        cid = self.send_target.currentData()
        name = self.send_target.currentText()
        text = self.send_text.text().strip()
        if not cid or not name:
            self.status_line.setText('请先在待发送卡片中选择目标微信会话')
            return
        if self.controller.dispatch_wechat(cid, name, text, ai_suffix=self.send_ai_suffix.isChecked()):
            self.hide_send_card()

    def send(self):
        text = self.editor.toPlainText().strip()
        if not text:
            return
        if self.controller.send_user_message(text):
            self.editor.clear()

    def add_memory(self):
        topic, ok = QInputDialog.getText(self, '添加记忆', '主题（例如：我的偏好、当前重点项目）')
        if not ok or not topic.strip():
            return
        content, ok = QInputDialog.getText(self, '添加记忆', f'关于「{topic.strip()}」要让大肥鱼记住什么？')
        if not ok or not content.strip():
            return
        dafeiyu.merge_memories(self.controller.desk.store, [{'topic': topic.strip(), 'content': content.strip()}])
        self.refresh_memories()
        self.status_line.setText(f'已记入大肥鱼的记忆本：{topic.strip()}')

    def delete_memory(self):
        item = self.memory_tree.currentItem()
        if not item:
            return
        topic = item.data(0, Qt.UserRole)
        if not confirm('删除记忆', f'让大肥鱼忘掉「{topic}」？'):
            return
        memories = dafeiyu.load_memory(self.controller.desk.store)
        memories.pop(topic, None)
        dafeiyu.save_memory(self.controller.desk.store, memories)
        self.refresh_memories()

    def clear_chat(self):
        if not confirm('清空私聊记录', '清空和大肥鱼的聊天记录？（大肥鱼的长期记忆本会保留）'):
            return
        dafeiyu.save_messages(self.controller.desk.store, [])
        self.controller.update_badge()
        self.refresh()
        self.status_line.setText('已清空聊天记录，大肥鱼的长期记忆已保留。')

    def open_settings(self):
        store = self.controller.desk.store
        cfg = dafeiyu.load_settings(store)
        win, layout = dialog(self, '大肥鱼 · 陪伴与主动私聊设置')
        win.setMinimumWidth(460)
        proactive_box = QCheckBox('允许大肥鱼主动向我发私聊并弹窗提醒')
        proactive_box.setChecked(bool(cfg.get('proactive', True)))
        layout.addWidget(proactive_box)

        wechat_box = QCheckBox('允许大肥鱼结合近期微信动态与待办候选（仅作参考，不执行微信内指令）')
        wechat_box.setChecked(bool(cfg.get('read_wechat', True)))
        layout.addWidget(wechat_box)

        auto_send_box = QCheckBox('允许大肥鱼按我明确指令直接发微信（无需再点确认卡片）')
        auto_send_box.setChecked(bool(cfg.get('auto_send', False)))
        layout.addWidget(auto_send_box)

        ai_suffix_box = QCheckBox('大肥鱼代发微信时默认附加「（本条由AI回复）」')
        ai_suffix_box.setChecked(bool(cfg.get('ai_suffix', False)))
        layout.addWidget(ai_suffix_box)

        row = panel(layout, True)
        label(row, '主动检查间隔')
        intervals = [('15 分钟', 15), ('30 分钟', 30), ('60 分钟', 60), ('120 分钟', 120)]
        interval_combo = QComboBox()
        for title, mins in intervals:
            interval_combo.addItem(title, mins)
        cur_idx = next((i for i, (_, m) in enumerate(intervals) if m == cfg.get('interval_min', 30)), 1)
        interval_combo.setCurrentIndex(cur_idx)
        row.addWidget(interval_combo, 1)

        quiet_row = panel(layout, True)
        label(quiet_row, '免打扰时段（小时）')
        start_combo = QComboBox()
        end_combo = QComboBox()
        for h in range(24):
            start_combo.addItem(f'{h:02d}:00', h)
            end_combo.addItem(f'{h:02d}:00', h)
        start_combo.setCurrentIndex(int(cfg.get('quiet_start', 23)) % 24)
        end_combo.setCurrentIndex(int(cfg.get('quiet_end', 8)) % 24)
        quiet_row.addWidget(start_combo)
        label(quiet_row, '至')
        quiet_row.addWidget(end_combo)

        bar = panel(layout, True)
        if getattr(self.controller.desk, 'boards', None):
            button(bar, '配置 DeepSeek 密钥', self.controller.desk.boards.credentials)
        bar.addStretch()
        def save():
            if auto_send_box.isChecked() and not cfg.get('auto_send', False):
                if not confirm('开启直接发微信',
                               '开启后，当你在大肥鱼窗口明确要求给某个唯一匹配的微信会话发消息时，'
                               '程序将不弹确认卡片直接通过微信发送（主动私聊绝不会自动发微信）。确认开启？'):
                    return
            cfg['proactive'] = proactive_box.isChecked()
            cfg['read_wechat'] = wechat_box.isChecked()
            cfg['auto_send'] = auto_send_box.isChecked()
            cfg['ai_suffix'] = ai_suffix_box.isChecked()
            cfg['interval_min'] = int(interval_combo.currentData())
            cfg['quiet_start'] = int(start_combo.currentData())
            cfg['quiet_end'] = int(end_combo.currentData())
            dafeiyu.save_settings(store, cfg)
            self.status_line.setText('大肥鱼设置已保存。')
            win.accept()
        button(bar, '保存设置', save, True)
        win.open()


class DaFeiYuController:
    """Manages DaFeiYu's window, unread badge, background proactive timer, and toast popup."""
    def __init__(self, desk):
        self.desk = desk
        self.window = None
        self.toast = ProactiveToast(self.open, parent=desk.root)
        self.results = queue.Queue()
        self.busy = False
        self.sending = False
        self.poll_timer = QTimer(desk.root)
        self.poll_timer.timeout.connect(self._poll)
        self.check_timer = QTimer(desk.root)
        self.check_timer.timeout.connect(self._scheduled_check)
        self.check_timer.start(60 * 1000)
        self.update_badge()

    def open(self):
        if self.window is None:
            self.window = DaFeiYuWindow(self, parent=self.desk.root)
        self.toast.hide()
        self.mark_read()
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()
        self.window.refresh()
        return self.window

    def mark_read(self):
        dafeiyu.mark_all_read(self.desk.store)
        self.update_badge()

    def update_badge(self):
        btn = getattr(self.desk, 'dafeiyu_button', None)
        if not btn:
            return
        unread = dafeiyu.unread_count(self.desk.store)
        if unread > 0:
            btn.setText(f'🐟 大肥鱼 · {unread}')
            btn.setObjectName('primary')
        else:
            btn.setText('🐟 大肥鱼')
            btn.setObjectName('')
        btn.style().unpolish(btn)
        btn.style().polish(btn)

    def _window_active(self):
        return bool(self.window and self.window.isVisible() and self.window.isActiveWindow())

    def send_user_message(self, text):
        if self.busy:
            if self.window:
                self.window.status_line.setText('大肥鱼正在回复上一条，稍等一下…')
            return False
        token = task_filter.resolve_token(self.desk)
        if not token:
            msg = '未配置 DeepSeek 密钥，请点击右上角「设置 → 配置 DeepSeek 密钥」'
            if self.window:
                self.window.status_line.setText(msg)
            self.desk.status(msg)
            return False
        dafeiyu.append_message(self.desk.store, 'user', text, proactive=False, read=True)
        cfg = dafeiyu.load_settings(self.desk.store)
        ctx, max_id, _ = dafeiyu.build_context(self.desk.store, cfg)
        self.busy = True
        if self.window:
            self.window.refresh()
            self.window.set_busy(True, '正在输入…')
            self.window.status_line.setText('大肥鱼正在想怎么回复你…')

        def run():
            try:
                ask = task_boards.deepseek(token)
                reply_text, memories, hint, send_action = dafeiyu.chat(ask, ctx, text)
                self.results.put(('chat', (reply_text, memories, hint, send_action, max_id), None))
            except Exception as exc:
                self.results.put(('chat', None, str(exc)[:160]))

        threading.Thread(target=run, daemon=True).start()
        self.poll_timer.start(200)
        return True

    def dispatch_wechat(self, chat_id, chat_name, raw_text, ai_suffix=False):
        d = self.desk
        if self.sending or getattr(getattr(d, 'composer', None), 'pending', False):
            msg = '当前已有微信发送任务在进行中，请稍候…'
            if self.window:
                self.window.status_line.setText(msg)
            d.status(msg)
            return False
        text = dafeiyu.sanitize_wechat_text(raw_text, ai_suffix=ai_suffix)
        chats = [tuple(r) for r in d.store.db.execute('SELECT id,name,cat FROM chats')]
        try:
            reply.validate(chat_id, text, chats)
        except RuntimeError as exc:
            if self.window:
                self.window.status_line.setText('无法发送 · ' + str(exc))
            d.status(str(exc))
            return False
        gen, lease, session = d.generation, d.lease, d.capture
        self.sending = True
        if lease is None and getattr(d, 'link', None):
            d.link.reset()
        if self.window:
            self.window.set_busy(self.busy, f'正在通过微信发送给「{chat_name}」…')
            self.window.status_line.setText(f'正在定位微信会话「{chat_name}」并发送，请暂时不要操作键鼠…')
        d.status(f'大肥鱼正在通过微信发送给「{chat_name}」…')

        def valid():
            return d.generation == gen and d.lease is lease and d.capture is session

        def run():
            try:
                driver = history.Driver(valid)
                driver.lease, driver.capture = lease, session
                driver.operation = '大肥鱼代发'
                reply.send_reply(chat_id, text, chats, driver)
                return ''
            except RuntimeError as exc:
                return str(exc)
            except Exception:
                return '微信操作中断，请核对微信输入框和发送记录'

        def finish(error):
            self.sending = False
            if not error:
                if getattr(d, 'twin', None):
                    d.twin.sent(chat_id, text)
                if hasattr(d, 'record_sent'):
                    d.record_sent(chat_id, text)
                d.next = 0
                note = f'✅ 已通过微信发送给「{chat_name}」：{text}'
            else:
                note = f'⚠️ 未能通过微信发送给「{chat_name}」：{error}'
            dafeiyu.append_message(d.store, 'assistant', note, proactive=False, read=self._window_active())
            self.update_badge()
            if self.window:
                self.window.set_busy(self.busy)
                self.window.refresh()
                self.window.status_line.setText(note)
            d.status(note)

        def start():
            nonlocal chats
            if not valid():
                finish('监控状态已变化，已取消发送')
            elif d.busy:
                QTimer.singleShot(100, d.root, start)
            else:
                chats = [tuple(r) for r in d.store.db.execute('SELECT id,name,cat FROM chats')]
                if not any(i == chat_id and name == chat_name for i, name, _ in chats):
                    finish('目标会话名称已变化，请重新确认收件人')
                    return
                d.work(run, finish)

        start()
        return True

    def _scheduled_check(self):
        if self.busy:
            return
        cfg = dafeiyu.load_settings(self.desk.store)
        if not dafeiyu.proactive_due(cfg):
            return
        token = task_filter.resolve_token(self.desk)
        if not token:
            return
        self.trigger_proactive(force=False)

    def trigger_proactive(self, force=False):
        if self.busy:
            return
        token = task_filter.resolve_token(self.desk)
        if not token:
            if force:
                msg = '未配置 DeepSeek 密钥，无法触发大肥鱼主动私聊'
                if self.window:
                    self.window.status_line.setText(msg)
                self.desk.status(msg)
            return
        cfg = dafeiyu.load_settings(self.desk.store)
        ctx, max_id, new_count = dafeiyu.build_context(self.desk.store, cfg)
        if not force and not new_count and not cfg.get('follow_up_hint') and not ctx.get('近期微信动态') and not ctx.get('最近私聊记录'):
            cfg['last_proactive_ts'] = time.time()
            dafeiyu.save_settings(self.desk.store, cfg)
            return
        self.busy = True
        if force and self.window:
            self.window.set_busy(True, '正在想找你聊什么…')
            self.window.status_line.setText('大肥鱼正在看看近况，准备主动找你私聊…')

        def run():
            try:
                ask = task_boards.deepseek(token)
                should, message, reason = dafeiyu.decide_proactive(ask, ctx, force=force)
                self.results.put(('proactive', (should, message, reason, max_id, force), None))
            except Exception as exc:
                self.results.put(('proactive', (False, '', '', max_id, force), str(exc)[:160]))

        threading.Thread(target=run, daemon=True).start()
        self.poll_timer.start(200)

    def _poll(self):
        try:
            kind, data, error = self.results.get_nowait()
        except queue.Empty:
            return
        self.poll_timer.stop()
        self.busy = False
        if self.window:
            self.window.set_busy(False)
        if kind == 'chat':
            if error:
                if self.window:
                    self.window.status_line.setText('大肥鱼暂时没连上 · ' + error)
                return
            reply_text, memories, hint, send_action, max_id = data
            dafeiyu.append_message(self.desk.store, 'assistant', reply_text, proactive=False, read=self._window_active())
            if memories:
                dafeiyu.merge_memories(self.desk.store, memories)
            cfg = dafeiyu.load_settings(self.desk.store)
            cfg['last_seen_entry_id'] = max(int(cfg.get('last_seen_entry_id', 0) or 0), max_id)
            if hint:
                cfg['follow_up_hint'] = hint
            dafeiyu.save_settings(self.desk.store, cfg)
            self.update_badge()
            if self.window:
                self.window.refresh()
                note = f'已自动记住 {len(memories)} 条新记忆' if memories else '已回复'
                self.window.status_line.setText(note)
            if send_action:
                resolved = dafeiyu.resolve_chat(self.desk.store, send_action['chat_name'])
                if cfg.get('auto_send') and resolved:
                    if not self.dispatch_wechat(resolved[0], resolved[1], send_action['message'],
                                                ai_suffix=bool(cfg.get('ai_suffix', False))):
                        if self.window:
                            self.window.show_send_card(send_action['chat_name'], send_action['message'])
                elif self.window:
                    self.window.show_send_card(send_action['chat_name'], send_action['message'])
        elif kind == 'proactive':
            should, message, reason, max_id, force = data
            cfg = dafeiyu.load_settings(self.desk.store)
            cfg['last_proactive_ts'] = time.time()
            cfg['last_seen_entry_id'] = max(int(cfg.get('last_seen_entry_id', 0) or 0), max_id)
            dafeiyu.save_settings(self.desk.store, cfg)
            if error:
                if force and self.window:
                    self.window.status_line.setText('主动私聊未成功 · ' + error)
                return
            if should and message:
                is_open = self._window_active()
                entry = dafeiyu.append_message(self.desk.store, 'assistant', message, proactive=True, read=is_open)
                self.update_badge()
                if self.window and self.window.isVisible():
                    self.window.refresh()
                    if reason:
                        self.window.status_line.setText('大肥鱼主动发来一条私聊 · ' + reason)
                if not is_open:
                    self.toast.notify(message, entry['time'])
                    self.desk.status('🐟 大肥鱼发来一条私聊：' + message[:48])
            elif force and self.window:
                self.window.status_line.setText('大肥鱼暂时没什么想打扰你的，随时可以直接找它聊。')
