"""Parse WeChat separators independently of the local capture clock."""
from datetime import datetime,timedelta
import re

LABEL=re.compile(
    r'(?P<date>今天|昨天|前天|(?:星期|周)[一二三四五六日天]|(?:(?:\d{4})[年./-])?\d{1,2}[月./-]\d{1,2}日?)?'
    r'(?P<period>凌晨|早上|上午|中午|下午|晚上)?(?P<hour>\d{1,2}):(?P<minute>\d{2})'
)

def separator(text,reference=None):
    """Return a minute-precision local label, or None for an unrecognized line."""
    reference=reference or datetime.now()
    m=LABEL.fullmatch(re.sub(r'\s','',text).replace('：',':'))
    if not m: return None
    day=reference.date()
    label=m['date'] or ''
    hour,minute=int(m['hour']),int(m['minute'])
    if m['period']:
        if not 1<=hour<=12: return None
        hour%=12
        if m['period'] in ('下午','晚上','中午'): hour+=12
    try:
        if label in ('','今天','昨天','前天'):
            day-=timedelta(days={'昨天':1,'前天':2}.get(label,0))
        elif label.startswith(('星期','周')):
            weekday='一二三四五六日'.index(label[-1].replace('天','日'))
            day-=timedelta(days=(day.weekday()-weekday)%7)
        else:
            parts=[int(n) for n in re.findall(r'\d+',label)]
            if len(parts)==3: day=day.replace(year=parts[0])
            day=day.replace(month=parts[-2],day=parts[-1])
            if len(parts)==2 and day>reference.date(): day=day.replace(year=day.year-1)
        when=datetime(day.year,day.month,day.day,hour,minute)
        if when>reference+timedelta(minutes=1): return None
        return when.strftime('%Y-%m-%d %H:%M')
    except ValueError:
        return None


def _same_boundary(a,b,anchored):
    if len(a)==len(b)==3 and a[2]!=b[2]:
        return False
    if a[0]!=b[0]:
        # The first bubble in a viewport may have lost its name above the crop.
        return anchored and not (a[0] and b[0]) and a[1]==b[1]
    if a[1]==b[1]:
        return True
    # Tolerate typography only next to an exact match. Never discard
    # digits, units, colour names or signs through substring matching.
    if not anchored:
        return False
    def normalize(text):
        return re.sub(r'(?<=[一-鿿])\s+(?=[一-鿿])','',text).translate(
            str.maketrans('，：！？（）',',:!?()'))
    return normalize(a[1])==normalize(b[1])


def merge_page(history,page):
    """Join overlapping pages in reading order, preferring the visible time marker."""
    for size in range(min(len(history),len(page)),0,-1):
        pairs=list(zip(history[-size:],page[:size]))
        anchored=any(a[:2]==b[:2] for a,b in pairs)
        if all(_same_boundary(a,b,anchored) for a,b in pairs):
            history[-size:]=[(a[0] or b[0],a[1],*(a[2:] or b[2:])) for a,b in pairs]
            page=page[size:]
            if len(history[-1])==3:
                inherited=history[-1][2]
                page=list(page)
                for j,row in enumerate(page):
                    if len(row)==3: break
                    page[j]=(*row,inherited)
            break
    history.extend(page)
