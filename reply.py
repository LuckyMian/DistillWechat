"""Confirmed single-line replies with a lease or interruptible window access."""
import re
import time

import numpy as np
import win32con
import win32gui

import autochat
import history_capture as history
import vision

AI_SUFFIX = '（本条通过AI发送）'
_MARKER = re.compile(r'[（(]\s*本条(?:内容|消息)?\s*(?:通过\s*AI\s*发送|由\s*AI\s*回复|来自\s*AI)\s*[）)]', re.I)


def ai_body(text):
    return _MARKER.sub('', text).strip()


def ai_draft(text):
    body = ai_body(text)
    return body + AI_SUFFIX if body else ''


def validate(chat_id, text, chats):
    name = next((name for i, name, _ in chats if i == chat_id), '')
    key = vision.normalize(name)
    if (not key or key.endswith(('…','..')) or key in history.SYSTEM
            or not autochat.resolve([], key, chats)):
        raise RuntimeError('请选择名称完整、唯一且允许监控的会话')
    body = text.removesuffix(AI_SUFFIX)
    if not body.strip() or text != text.strip() or not text.isprintable() or len(body) > 80:
        raise RuntimeError('正文限 1–80 个可打印字符，限单行，首尾不要留空格')
    return key


_PUNCT = str.maketrans('，。：？！；（）', ',.:?!;()')


def draft_matches(tokens, expected):
    if not tokens or any(t[1] < .9 for t in tokens):
        return False
    actual = ''.join(t[0] for t in tokens)
    if actual == expected:
        return True
    # Only tolerate OCR variants in the trailing disclosure, full/half-width
    # punctuation, and Word extension. Keep wording and spacing exact.
    disclosure = re.search(r' ?[（(](本条消息来自AI|本条由AI回复|本条通过AI发送)[）)]$', expected)
    if disclosure and disclosure.start():
        expected = expected[:disclosure.start()]
        marker = disclosure[1].replace('AI', 'A[Il]')
        actual, count = re.subn(r' ?[（(]' + marker + r'[）)]$', '', actual)
        if not count:
            return False
    actual = re.sub(r'^(已?收到文件[^，,]+\.doc)X([，,])', r'\1x\2', actual, count=1)
    return actual == expected or actual.translate(_PUNCT) == expected.translate(_PUNCT)


def inspect_editor(frame, layout, key, expected=''):
    rows, title, box, _, scale = layout
    if title != key or not box or sum(autochat.matches(n,key) for n,_ in rows) > 1:
        raise RuntimeError('无法唯一确认微信标题和输入区')
    def px(n):
        return round(n * scale)
    h,w = frame.shape[:2]
    x,y = box[0]+px(4), box[3]+px(9)
    bottom = h-px(57)
    if bottom-y < px(24) or w-x < px(165):
        raise RuntimeError('微信输入区过小')
    button = send_button(frame,scale)
    area = frame[y:bottom,x:w-px(20)]
    if not expected:
        # A blinking caret is at most a few narrow columns.
        ink = np.max(np.abs(area.astype(np.int16)-np.median(area,axis=(0,1))),axis=2)>25
        if ink.any(axis=0).sum() > px(2) or ink.sum() > px(2)*px(24):
            raise RuntimeError('微信输入区可能已有草稿，请先检查')
        return x+px(28), y+px(15)
    tokens = vision.recognize(area)
    if not draft_matches(tokens, expected):
        raise RuntimeError('无法核对输入文字，请检查微信草稿')
    return button


def send_button(frame,scale):
    h,w = frame.shape[:2]
    def px(n): return round(n*scale)
    bx,by = w-px(150), h-px(55)
    buttons = [(t,p,b) for t,p,b in vision.recognize(frame[by:,bx:])
               if t == '发送' and p >= .9]
    if len(buttons) != 1:
        raise RuntimeError('未识别到微信发送按钮')
    points = buttons[0][2]
    return (bx+round(sum(p[0] for p in points)/len(points)),
            by+round(sum(p[1] for p in points)/len(points)))


def type_text(driver, text):
    data = text.encode('utf-16-le')
    for pos in range(0,len(data),2):
        driver.check()
        unit = int.from_bytes(data[pos:pos+2],'little')
        win32gui.PostMessage(driver.target[0],win32con.WM_CHAR,unit,1)
    time.sleep(.4)


def send_reply(chat_id, text, chats, driver):
    """Return only after the editor clears. Never retry an uncertain click."""
    key = validate(chat_id,text,chats)
    driver.check()
    frame = driver.grab()
    layout = history.visible(frame,capture=True)
    if layout[1] != key:
        frame,layout = history.locate_session(driver,key,frame,layout,lambda _: None)
        target = history.point(layout,key)
        if not target:
            raise RuntimeError('无法唯一定位目标，请核对微信会话全名')
        driver.send(frame,target)
        frame = driver.grab()
        layout = history.visible(frame)
    driver.send(frame,inspect_editor(frame,layout,key))
    frame = driver.grab()
    inspect_editor(frame,history.visible(frame),key)
    type_text(driver,text)
    frame = driver.grab()
    button = inspect_editor(frame,history.visible(frame),key,text)
    try:
        driver.send(frame,button)
        frame = driver.grab()
        try:
            inspect_editor(frame,history.visible(frame),key)
        except RuntimeError:
            if isinstance(driver, history.Driver):
                import wx_access
                if wx_access.invoke_send(driver, key, text):
                    frame = driver.grab()
                    inspect_editor(frame,history.visible(frame),key)
                    return
            raise
    except Exception as exc:
        raise RuntimeError('发送结果未知，请先核对微信，避免重复发送') from exc
