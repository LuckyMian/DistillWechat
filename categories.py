"""Shared chat categories, including the original unsplit project category."""
PROJECTS = ('项目群','内部项目群','外部项目群')
NOTICE = '公司通知群'
COMPANY = (*PROJECTS[1:],NOTICE)
PERSONAL_GROUP = '个人群'
CATS = ('项目群','普通私聊','重要私聊',*COMPANY,PERSONAL_GROUP,'不监控')
ALL_PROJECTS = '全部项目群'
FILTERS = (ALL_PROJECTS,*PROJECTS,NOTICE,PERSONAL_GROUP,'普通私聊','重要私聊','不监控')


def default_domain(cat):
    if cat in COMPANY: return '公司'
    if cat==PERSONAL_GROUP: return '个人'
    return None


def matches(cat,selection):
    return not selection or (cat in PROJECTS if selection==ALL_PROJECTS else cat==selection)


def report_title(cat):
    if cat in PROJECTS: return '项目修改记录'
    return '公司通知汇总' if cat==NOTICE else '约定与催办'
