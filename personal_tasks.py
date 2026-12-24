"""Personal inbox. The model can select a request, never change its recipient or text."""
import json
import re


_QUOTE = re.compile(r'引用\s*[^\n]{1,60}?\s*的消息\s*[:：]|\n[-—]{3,}|\n\s*>')
_PLACEHOLDER = re.compile(r'(?:图片|视频|语音|文件|表情|收到|谢谢|好的?|OK|1|在吗)[。！!？?]*', re.I)
_BROADCAST = {'所有人', '全体成员', '全体', 'everyone', 'all'}
_SEP = ' ，,：:、。！!？?'
_ACTION = r'请你|麻烦|帮我|帮忙|辛苦|检查下|看一下|确认一下|记得|把这个'
_SELF = re.compile(r'^(?:我来|我会|我已经|我已|我负责|我去|不用|不需要|别改|取消了|已完成|已改|已处理)')
_CANCEL = re.compile(r'^(?:不用(?:做|改|发|管|弄|了)|算了|撤销|取消|先别|不需要了)')


def _plain(text):
    text = re.sub('[\u200b\ufeff]', '', text).replace('＠', '@')
    return ' '.join(_QUOTE.split(text, 1)[0].split())


def _mentions(aliases):
    choices = []
    for name in aliases:
        name = _plain(name).strip(' @')
        if name and name.casefold() not in _BROADCAST:
            choices.append(r' *'.join(map(re.escape, name.replace(' ', ''))))
    if not choices:
        return None
    return re.compile(r'(?<![a-zA-Z0-9._])@ *(?:' + '|'.join(sorted(choices, key=len, reverse=True))
                      + r')(?=$|[^\w]|' + _ACTION + ')', re.I)


def _targets(rows, aliases, private):
    mention = _mentions(aliases)
    texts = [_plain(body) for _, body in rows]
    for i, (author, _) in enumerate(rows):
        body = texts[i]
        if not body or author.strip() == '我' or body.startswith(('✅', '❌', '「', '“', '转发')):
            continue
        if private and '@' not in body:
            yield i, body
            continue
        if not mention or body.count('@') != 1 or not mention.search(body):
            continue
        target = mention.sub('', body).strip(_SEP)
        if target:
            yield i, target
            continue
        # A standalone ping can follow a request or precede it. Do not bridge
        # different speakers, missing OCR identities, or another addressee.
        if not author.strip() or author == '待核对':
            continue
        for j in (i + 1, i - 1):
            if not 0 <= j < len(rows) or rows[j][0] != author:
                continue
            nearby = texts[j]
            if nearby and '@' not in nearby and not nearby.startswith(('✅', '❌', '「', '“', '转发')):
                yield i, nearby


def extract(rows, aliases, private, ask=None):
    """Return (zero-based source index, request excerpt) for direct assignments."""
    candidates = []
    for i, text in _targets(rows, aliases, private):
        if _PLACEHOLDER.fullmatch(text) or len(text) < 2 or _SELF.match(text) or _CANCEL.fullmatch(text):
            continue
        if i+1 < len(rows) and rows[i+1][0] == rows[i][0] and _CANCEL.match(_plain(rows[i+1][1])):
            continue
        candidates.append((i, text))
    selected = {}
    for start in range(0, len(candidates), 4):
        batch = candidates[start:start+4]
        data = {str(k): text[:480] for k, (_, text) in enumerate(batch)}
        fields = {key: {'type':'boolean'} for key in data}
        schema = dict(type='object', properties=fields, required=list(fields), additionalProperties=False)
        prompt = ('下列每句是独立私聊中对方发给你的消息。逐句判断对方是否在请求你做一件事。是true，否false。'
                  '举例：“请明天发我封面”true，“我来改”false，“发一下资料”true，“我到家了”false，'
                  '“帮我改下尺寸”true，“麻烦核对一下”true，“我改完了”false，“吃饭了吗”false。返回JSON。'
                  + json.dumps(data, ensure_ascii=False))
        if ask is None:
            raise RuntimeError('请先在「我的分身 → DeepSeek 设置」配置 DeepSeek API 密钥')
        raw = ask(prompt, schema)
        flags = json.loads(raw)
        if (not isinstance(flags, dict) or flags.keys() != data.keys()
                or any(type(v) is not bool for v in flags.values())):
            raise ValueError('个人任务识别结果不完整')
        for k, (i, text) in enumerate(batch):
            if flags[str(k)]:
                selected.setdefault(i, text)
    return sorted(selected.items())
