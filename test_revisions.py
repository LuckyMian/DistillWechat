import json
import unittest
from unittest.mock import Mock

import revisions as rev


def model(*events):
    return Mock(return_value=json.dumps({'修改': [
        {'消息': n, '要求': desc, '替换编号': ref} for n,desc,ref in events
    ]}))


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.items = rev.update([], [('甲','把首页标题字号从16改到20，底部图标换灰色')],
                                model((1,'把首页标题字号从16改到20，底部图标换灰色',0)))

    def test_different_actors_and_reopen(self):
        done = rev.update(self.items, [('乙','标题已改好，图标还没动')], model())
        self.assertEqual(done[0][1:4], ['完成','甲','乙'])
        self.assertEqual(done[1][1], '待改')
        self.assertEqual(self.items[0][1], '待改')
        both = rev.update(done, [('丙','第二条也改完了')], model())
        self.assertEqual(both[1][3], '丙')
        revised = rev.update(both, [('丁','图标还是改成红色吧')], model((1,'图标改成红色',1)))
        self.assertEqual(revised[1][:4], ['图标改成红色','待改','丁',''])
        self.assertEqual(rev.render(revised), '✅1 把首页标题字号从16改到20\n❌2 图标改成红色')

    def test_quote_and_evidence_same_batch(self):
        source = '第一个按钮进去后返回到第二个按钮了'
        reply = '已改 引用 甲 的消息 : '+source
        result = rev.update(self.items, [('甲',source),('乙',reply)],
                            model((1,'修复按钮返回位置',0),(2,'修改按钮',0)))
        self.assertEqual(result[2][1:], ['完成','甲','乙',reply])
        self.assertEqual(result[:2],self.items)
        self.assertEqual(len(result),3)

    def test_ambiguous_reports_do_not_close(self):
        separate=rev.update([], [('甲','请将入口标牌换成蓝色'),('乙','请把大厅标题调大'),('丙','处理完了')],
                            model((1,'更换入口标牌颜色',0),(2,'放大大厅标题',0)))
        self.assertEqual([it[1] for it in separate],['待改','待改'])
        for text in ['改完了','我的改完上传了','更新完了','1.7 版本更新完了','标题改好了吗','我来搞定标题',
                     '图标还没改好','标题和图标都改完了','标题已改？','第三条改好了',
                     '收到 引用 甲 的消息 : 标题已改好','标题改完再发','图标改完之后再看']:
            with self.subTest(text=text):
                self.assertEqual(rev.update(self.items, [('乙',text)],model()),self.items)

    def test_shared_label_and_progress(self):
        items = rev.update([], [('甲','新增车站标签'),('乙','新增广场标签')],
                           model((1,'新增车站标签',0),(2,'新增广场标签',0)))
        done = rev.update(items, [('丙','车站标签已改'), ('丁','广场标签还在做')],
                          model((2,'广场标签还在做',1)))
        self.assertEqual([i[1] for i in done], ['完成','待改'])
        self.assertEqual(rev.update(items, [('丙','标签已改')],model()),items)

    def test_rendered_messages_skip_model(self):
        self.assertEqual(rev.update(self.items, [('我',rev.render(self.items))],
                                    Mock(side_effect=AssertionError)), self.items)

    def test_clarification_after_question(self):
        first='进入面板后返回的位置错了'
        detail='第一个按钮里的场景标签进入面板后返回到了第二个按钮'
        result=rev.update([], [('甲',first),('乙','哪一个'),('甲',detail),
                               ('丙','已改 引用 甲 的消息 : '+detail)],
                          model((1,first,0),(3,detail,0)))
        self.assertEqual(len(result),1)
        self.assertEqual(result[0][:4],[detail,'完成','甲','丙'])

    def test_explicit_rework_even_when_model_missed_it(self):
        items=[['新增地铁标签 东门站 紫色','完成','甲','甲','东门站已改好'],
               ['新增标签 西门广场（商业类型）','待改','乙','','新增标签 西门广场（商业类型）']]
        result=rev.update(items,[('丙','西门广场的标签也改完了'),('甲','东门站还是改成蓝色吧')],model())
        self.assertEqual(result[0][:4],['东门站改成蓝色','待改','甲',''])
        self.assertEqual(result[1][1:4],['完成','乙','丙'])
        for body in ['东门站还是改成蓝色吗','东门站还是改成蓝色？','那个还是改成红色吧','东门站还是改成紫色吧']:
            self.assertEqual(rev.update(items,[('甲',body)],model()),items)

    def test_echoing_every_message_is_not_a_valid_task_list(self):
        texts=['我在输出','辛苦了','打包了吗','我这部分已经上传了','这个要改','图片',
               '最新版本2.0','晚安','左边有三个按钮','图标还在做','标题还没改']
        reply=model(*[(n,text,0) for n,text in enumerate(texts,1)])
        self.assertEqual(rev.update([], [('甲',text) for text in texts],reply),[])

    def test_invalid_model_output(self):
        result = rev.update([], [('甲','按钮改成120px')],
            model((1,'按钮改成12px',0),(1,'按钮改成120mm',0),(1,'按钮 @甲',0),
                  (1,'按钮 https://example.com',0),(2,'按钮改成120px',0),
                  (1,'放大标题',0),(1,'按钮改成120px',0),(1,'按钮改成120px',0)))
        self.assertEqual(len(result),1)
        self.assertEqual(result[0][0],'按钮改成120px')
        with self.assertRaises(ValueError):
            rev.update([], [('甲','按钮')],Mock(return_value='{}'))
