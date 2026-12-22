"""Visible WeChat controls. No clipboard, database or global keyboard access."""
from contextlib import contextmanager
import re
import vision


@contextmanager
def controls():
    import uiautomation as ui
    with ui.UIAutomationInitializerInThread():
        yield ui.ControlFromHandle(vision.find()[0])


def find(root,aid):
    ctl=root.Control(AutomationId=aid)
    if not ctl.Exists(.2,.05):
        raise RuntimeError('未找到微信控件')
    return ctl


def title(root):
    aid='content_view.top_content_view.title_h_view.left_v_view.left_content_v_view.left_ui_.big_title_line_h_view.current_chat_name_label'
    return re.sub(r'\(\d+\)$','',vision.normalize(find(root,aid).Name))


def sessions():
    try:
        with controls() as root:
            return [vision.normalize(x.AutomationId.removeprefix('session_item_'))
                    for x in find(root,'session_list').GetChildren()
                    if x.AutomationId.startswith('session_item_')]
    except Exception:
        return []


def reveal_session(driver,key):
    """Scroll an exact, unique normal-list item into view without selecting it."""
    try:
        with controls() as root:
            items=[item for item in find(root,'session_list').GetChildren()
                   if item.AutomationId.startswith('session_item_') and
                   vision.normalize(item.AutomationId.removeprefix('session_item_'))==key]
            if len(items)>1: return 'duplicate'
            if not items: return 'missing'
            pattern=items[0].GetScrollItemPattern()
            if not pattern: return 'unsupported'
            driver.check()
            pattern.ScrollIntoView(waitTime=.35)
            return 'scrolled'
    except Exception:
        driver.check()
        return 'unsupported'


def expand(rows,names):
    result=[]
    for label,y in rows:
        key=vision.normalize(label)
        if key.endswith('…') and len(key)>=4:
            matches=[n for n in names if n.startswith(key[:-1])]
            if len(matches)==1: label=matches[0]
        result.append((label,y))
    return result


def messages(key):
    try:
        with controls() as root:
            if title(root)!=key: return []
            texts=[x.Name.strip() for x in find(root,'chat_message_list').GetChildren()
                   if x.AutomationId.endswith('chat_bubble_item_view')]
            return texts if title(root)==key else []
    except Exception:
        return []


def restore_quotes(rows,texts):
    # OCR often drops a leading check mark or reads it as a square root.
    # Map these bubbles back to their original lines before classification.
    def canonical(text):
        return re.sub(r'[\s\u200b✅❌√✓✔✕✖×☑️]','',text.replace('＠','@'))
    for i,row in enumerate(rows):
        key=canonical(row[1])
        if not key: continue
        if row[0]=='我':
            echoes=[t for t in texts if re.match(r'^[✅❌]\s*\d',t)
                    and canonical(t)==key]
            if echoes:
                # Two revisions may differ only in emoji. Either way this is
                # an outgoing list and must not re-enter the model.
                rows[i]=(row[0],echoes[0] if len(echoes)==1 else '【修改清单】'+row[1],*row[2:])
        elif '@' in key:
            matches=[t for t in texts if canonical(t)==key]
            if len(matches)==1:
                rows[i]=(row[0],matches[0],*row[2:])
    # Restore embedded replies only when the parent text matches a unique bubble.
    for text in texts:
        parts=re.split(r'\s*引用\s+.+?\s+的消息\s*[:：]\s*',text,maxsplit=1)
        if len(parts)!=2 or not all(parts): continue
        prefix=vision.normalize(parts[0])
        matches=[i for i,r in enumerate(rows) if vision.normalize(r[1])==prefix]
        if len(matches)!=1 or sum(vision.normalize(t).startswith(prefix) for t in texts)!=1: continue
        i=matches[0]
        rows[i]=(rows[i][0],text,*rows[i][2:])
    return rows


def write_list(driver,key,text):
    """Set and read back the whole multiline draft before a separate verified click."""
    with controls() as root:
        editor=root.EditControl(AutomationId='chat_input_field')
        if not editor.Exists(.2,.05) or title(root)!=key:
            raise RuntimeError('微信输入框或群名变化')
        value=editor.GetValuePattern()
        if value.Value: raise RuntimeError('微信已有草稿')
        driver.check()
        if title(root)!=key: raise RuntimeError('群名变化')
        value.SetValue(text)
        if title(root)!=key or value.Value.replace('\r\n','\n')!=text:
            raise RuntimeError('正文回读不一致，请检查草稿')


def send_brief(driver,chat_id,chats,text):
    import reply
    from categories import PROJECTS, NOTICE, PERSONAL_GROUP
    key=reply.validate(chat_id,'简报',chats)
    if not text.strip() or len(text)>1800 or any(c!='\n' and not c.isprintable() for c in text):
        raise RuntimeError('请核对简报，正文限 1–1800 字，请移除特殊控制字符')
    group=any(i==chat_id and cat in (*PROJECTS,NOTICE,PERSONAL_GROUP) for i,_,cat in chats)
    _send_multiline(driver,key,text,group)


def publish(driver,chat_id,chats,text):
    """Send one verified multiline checklist. No Enter key or automatic retry."""
    import reply
    key=reply.validate(chat_id,'清单',chats)
    project=any(i==chat_id and cat=='内部项目群' for i,_,cat in chats)
    if not project and key!='文件传输助手':
        raise RuntimeError('清单只能发到内部项目群')
    if driver.lease is None or not text or len(text)>1800 or not all(
            re.fullmatch(r'[✅❌]\d+ [^@＠\r\n]+',line) for line in text.split('\n')):
        raise RuntimeError('未接管或清单格式异常')
    _send_multiline(driver,key,text,project)


def _send_multiline(driver,key,text,project):
    import history_capture as history
    import reply
    import autochat
    if sessions().count(key)!=1:
        raise RuntimeError('目标不在可见会话列表或群名不唯一')
    frame=driver.grab()
    layout=history.visible(frame)
    if layout[1]!=key:
        point=history.point((expand(layout[0],sessions()),*layout[1:]),key)
        if not point: raise RuntimeError('未能唯一定位会话')
        driver.send(frame,point)
        frame=driver.grab()
        layout=history.visible(frame)
    if project and autochat.is_group_frame(frame) is not True:
        raise RuntimeError('未核实群成员数，已停止')
    reply.inspect_editor(frame,layout,key)
    write_list(driver,key,text)
    frame=driver.grab()
    layout=history.visible(frame)
    if layout[1]!=key or not layout[2] or (project and autochat.is_group_frame(frame) is not True):
        raise RuntimeError('标题变化，已停止')
    with controls() as root:
        editor=root.EditControl(AutomationId='chat_input_field')
        if not editor.Exists(.2,.05) or title(root)!=key or sessions().count(key)!=1:
            raise RuntimeError('无法确认目标，已停止')
        value=editor.GetValuePattern()
        prior=messages(key).count(text)
        button=reply.send_button(frame,layout[4])
        if value.Value.replace('\r\n','\n')!=text or title(root)!=key:
            raise RuntimeError('正文或会话变化')
        try:
            driver.send(frame,button)
            driver.check()
            if title(root)!=key or value.Value:
                raise RuntimeError()
        except Exception as exc:
            # Bringing the window to the front may interrupt the driver after
            # the actual click. Verify a new matching bubble without retrying.
            if not value.Value and messages(key).count(text)>prior:
                return
            raise RuntimeError('发送结果未知，已停止重试，请核对微信') from exc
