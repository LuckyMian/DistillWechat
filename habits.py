"""Compute repeatable conversational decisions from attributable examples."""
import re
from collections import defaultdict


def situation(text):
    import shadow_reply
    if re.search('错|不对|有问题|异常|卡住|看不了|打不开|不行|失败|崩|黑屏',text):
        return '对方反馈异常'
    if re.search('哪一版|最新版|版本|源文件',text):
        return '对方询问版本或文件'
    return {'请求':'对方提出修改或请你查看','进度':'对方追问进度',
            '时间或决定':'对方确认时间或要求决定','招呼':'对方打招呼',
            '致谢':'对方致谢'}.get(shadow_reply.kind(text),'')


def action(text):
    for pattern,name in [
            ('截图|录屏|图发|发.{0,3}图|拍个','先要截图或录屏'),
            ('哪里|哪儿|哪个|哪一|具体|位置|哪块|说清楚','先追问具体位置或范围'),
            ('核对|确认|核实|查一下|先看|我看看|我看下|我瞅|过一遍','先核实再答复'),
            ('收到|明白|了解|^好[的嘞]?$|^ok$','先简短回应收到'),
            ('弄好|搞定|改完|好了|发了|已改|完成','直接说明当时进度')]:
        if re.search(pattern,text,re.I): return name
    return ''


def habits(records):
    groups=defaultdict(lambda:defaultdict(list))
    for row in records:
        if row['kind'] not in ('回复示范','回复纠正'): continue
        when=situation(row['context'])
        if when: groups[when][action(row['answer'])].append(row)
    result=[]
    for when,choices in groups.items():
        total=sum(map(len,choices.values()))
        for what,examples in choices.items():
            if not what or len(examples)<2 or len(examples)*2<=total: continue
            if len({row['context'] for row in examples})<2: continue
            result.append((when,what,len(examples),total,[row['id'] for row in examples]))
    return sorted(result,key=lambda r:-r[2])


def preference(records,target):
    for when,what,n,total,refs in habits(records):
        if when==situation(target) and what!='直接说明当时进度':
            return f'{when}时，过去 {total} 次有 {n} 次{what}。只作倾向参考。',refs[:3]
    return '',[]


def reusable(records,target):
    """Reuse a short clarification only when the user's own examples agree."""
    import shadow_reply as voice
    when=situation(target)
    if when!='对方反馈异常' or re.search('截图|录屏|图发|见图|不用|不必|已经发',target):
        return None
    for scene,what,_,_,refs in habits(records):
        if scene!=when or what not in ('先要截图或录屏','先追问具体位置或范围'):
            continue
        for row in records:
            answer=row['answer']
            if (row['id'] in refs and not voice.unsafe(answer) and voice.generic(answer)
                    and not voice.UNSUPPORTED.search(answer)):
                return dict(text=answer,reason='参考同类问题中你常用的追问',refs=[row['id']])
    return None
