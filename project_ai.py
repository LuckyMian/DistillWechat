"""Account-local project scopes and evidence-linked analysis drafts."""
import json
import re
import localai
from ledger import CATS

MODES = {
    '项目概览': '概括项目进度、关键决策、风险及下一步。',
    '重要事项': '提取重要通知、关键约定和交付日。',
    '待办提取': '列出尚未完成的承诺、催办、需回复和等待他人交付的任务。区分我和对方。',
    '需求变更': '按时间列出同一需求的原版本、变更和当前版本。保留尺寸、颜色和单位，冲突标待确认。',
    '历史问答': '内容字段直接回答用户的问题，只给最终结论，不逐条罗列历史。资料不足时明确说明，不得猜测。',
}
FIELDS = ('内容','负责人','期限','状态')
ITEM = dict(type='object', additionalProperties=False, required=[*FIELDS,'依据'],
            properties={**{k:dict(type='string',maxLength=180) for k in FIELDS},
                        '依据':dict(type='array',items=dict(type='integer'),minItems=1,maxItems=6)})
SCHEMA = dict(type='object',additionalProperties=False,required=['结果'],
              properties={'结果':dict(type='array',items=ITEM,maxItems=10)})


def scopes(store):
    enabled = {r[0] for r in store.db.execute('SELECT id FROM chats WHERE cat!=?', (CATS[-1],))}
    return {name:[i for i in ids if i in enabled]
            for name,ids in json.loads(store.pref('project_scopes','{}')).items()}


def save_scope(store,name,ids):
    groups = scopes(store)
    if not name.strip():
        raise ValueError('请填写项目名')
    if ids:
        groups[name.strip()] = list(dict.fromkeys(ids))
    else:
        groups.pop(name.strip(),None)
    store.set('project_scopes',json.dumps(groups,ensure_ascii=False))


def records(store,ids,keyword='',limit=30):
    data = []
    for i in dict.fromkeys(ids):
        chat = store.chat(i)
        if not chat or chat['cat']==CATS[-1]:
            continue
        rows = store.db.execute("""SELECT * FROM visible_entries WHERE chat=? AND instr(body,?)
            ORDER BY COALESCE(display_order,unixepoch(stamp)) DESC,stamp DESC,id DESC LIMIT ?""",
            (i,keyword.strip(),limit))
        for r in rows:
            data.append(dict(id=r['id'],会话=chat['name'],时间=r['stamp'],来源=r['source'],
                             发言人=r['author'],已完成=bool(r['done']),正文=r['body']))
    return sorted(reversed(data),key=lambda x:x['时间'])


def batches(data):
    block, size = [], 0
    for row in data:
        entry = dict(row,正文=row['正文'][:800])
        length = len(json.dumps(entry,ensure_ascii=False))
        if block and size+length>2600:
            yield block
            block, size = [], 0
        block.append(entry)
        size += length
    if block:
        yield block


def check_numbers(item,by_id):
    # Preserve decimals, sign, clock notation and units as single tokens.
    def numbers(text):
        return set(re.findall(r'[+-]?\d+(?:[.,:：/]\d+)*(?:\s*(?:[a-zA-Z]+|毫米|厘米|米|%|％|元|万|点|时|分|年|月|日|号))?',text))
    evidence = [by_id[i]['正文'] for i in item['依据']]
    allowed = set().union(*(numbers(text) for text in evidence))
    if any(numbers(item[key])-allowed for key in FIELDS):
        quote = ' / '.join(evidence)
        item.update(内容=quote if len(quote)<=180 else '数字与原文不符，请查看下方引用',
                    负责人='待核对',期限='待核对',状态='数字待核对')


def extract(model,mode,question,data,progress=None):
    if not data:
        raise ValueError('所选会话没有匹配的记录')
    if mode=='历史问答' and not question.strip():
        raise ValueError('请填写问题')
    result = []
    by_id = {r['id']:r for r in data}
    blocks = list(batches(data))
    for index,block in enumerate(blocks,1):
        if progress and not progress(index,len(blocks)):
            return []
        allowed = {row['id'] for row in block}
        allowed.update(i for item in result for i in item['依据'])
        prompt = (MODES[mode]+'根据本批记录更新前批草稿并保留仍然相关的结论，最多十项。'
                  '数值和单位必须逐字照录，禁止改写或换算。每项依据只能用提供的消息整数 id。采集时间不是发送时间。未知字段填待核对。'
                  '无依据返回空数组。问题仅用于历史问答。'+json.dumps(
                      dict(问题=question if mode=='历史问答' else '',前批草稿=result,记录=block),ensure_ascii=False))
        result = validated_items(model,prompt,allowed,by_id)
    return result


def validated_items(model,prompt,allowed,by_id,*,changes=False):
    from copy import deepcopy
    schema = deepcopy(SCHEMA)
    spec = schema['properties']['结果']['items']
    spec['properties']['依据']['items']['enum'] = sorted(allowed)
    if changes:
        for key in ('原要求','最新意见'):
            spec['required'].append(key)
            spec['properties'][key] = dict(type='string',maxLength=120)
    raw = json.loads(localai.ask(model,prompt,schema=schema))
    items = raw.get('结果') if isinstance(raw,dict) else None
    if not isinstance(items,list) or len(items)>10:
        raise ValueError('模型未返回有效的分析结果')
    for item in items:
        if (not isinstance(item,dict) or set(item)!=set(spec['required'])
                or any(not isinstance(item[k],str) or len(item[k])>180 for k in spec['required'] if k!='依据')
                or not isinstance(item['依据'],list) or not 1<=len(item['依据'])<=6
                or any(type(i)!=int or i not in allowed for i in item['依据'])):
            raise ValueError('结果字段或引用编号无效，请重新分析')
        if changes:
            old = item.pop('原要求').strip() or '待核对'
            new = item.pop('最新意见').strip() or '待核对'
            if old==new or old in ('照旧','按原来','不变','保持原样'):
                old='待核对'
            item['内容'] += ' · 原要求 '+old+' → 最新意见 '+new
        check_numbers(item,by_id)
    return items
