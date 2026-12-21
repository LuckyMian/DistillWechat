import json
import unittest
from unittest.mock import Mock

from personal_tasks import extract


def accept(prompt, schema):
    return json.dumps({k: True for k in schema['required']})


class PersonalTests(unittest.TestCase):
    def test_private_incoming(self):
        rows = [('甲','请先发我一版'), ('我','请你确认一下'), ('甲','我来改'), ('甲','收到')]
        self.assertEqual(extract(rows, [], True, accept), [(0,'请先发我一版')])

    def test_unaddressed_not_passed_to_model(self):
        ask = Mock()
        rows = [('甲',text) for text in ('@所有人 请开会', '@王小明天 请开会', '@王小明 @乙 请开会',
                '明早一起开会', '收到 引用 甲 的消息 : @王小明 请开会', '「@王小明 请开会」',
                'abc@王小明.com', '@乙 请开会', '✅1 校对')]
        rows.append(('我','@王小明 请开会'))
        self.assertEqual(extract(rows, ['王小明','所有人'], False, ask), [])
        ask.assert_not_called()

    def test_nearby(self):
        rows = [('甲','@小明'),('甲','核对一下尺寸'),('乙','请另出一版'),('乙','@小明')]
        self.assertEqual(extract(rows, ['小明'], False, accept), [(0,'核对一下尺寸'),(3,'请另出一版')])
        self.assertEqual(extract([('甲','@小明'),('乙','请核对')], ['小明'], False, accept), [])

    def test_group_aliases(self):
        rows = [('甲','＠ 王 小 明\u2005请发我图纸'), ('乙','@alex麻烦把标题改白色'), ('甲','请看下 @王小明')]
        self.assertEqual(extract(rows,['王小明','Alex'],False,accept),
                         [(0,'请发我图纸'),(1,'麻烦把标题改白色'),(2,'请看下')])

    def test_withdrawal_and_model_validation(self):
        self.assertEqual(extract([('甲','发封面'),('甲','算了')], [], True, accept), [])
        self.assertEqual(extract([('甲','在忙吗')], [], True, lambda *_:'{"0":false}'), [])
        for raw in ['{"0":"false"}','{"1":true}','[]']:
            with self.assertRaises(ValueError):
                extract([('甲','发个版本')], [], True, lambda *_:raw)
