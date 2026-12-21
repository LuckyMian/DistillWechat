import json
import unittest
from unittest.mock import patch, Mock

import task_filter as review


class FilterTests(unittest.TestCase):
    @patch('task_filter.subprocess.check_output')
    def test_skip_busy_gpu(self, query):
        for stats, busy in [('9800, 3', False), ('4100, 2', True), ('9000, 88', True)]:
            query.return_value = stats
            self.assertEqual(review.gpu_busy(), busy)
        query.side_effect = OSError()
        self.assertTrue(review.gpu_busy())

    @patch('task_filter.http.client.HTTPConnection')
    def test_local_short_lived_batch(self, http):
        response = http.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({'response': '{"0":false,"1":true}'})
        result = review.classify(['今天周五啦：6天8亿票房', '请明天交模型'])
        self.assertEqual(result, {'0': False, '1': True})
        http.assert_called_once_with('127.0.0.1', 11434, timeout=120)
        body = json.loads(http.return_value.request.call_args.args[2])
        self.assertEqual(body['keep_alive'], 0)
        self.assertEqual(body['model'], 'qwen3:4b')
        self.assertFalse(body['think'])
        for bad in ['{}', '{"0":"false"}', 'invalid']:
            response.read.return_value = json.dumps({'response': bad})
            with self.assertRaises(ValueError):
                review.classify(['消息'])

    def test_preserve_manual_and_reveal_filtered(self):
        task = review.TaskReview.__new__(review.TaskReview)
        task.desk = Mock()
        task.desk.show_all.isChecked.return_value = False
        task.pending = {}
        task.cache = {}
        row = dict(source='列表摘要', body='[42条]今天周五啦：6天8亿票房')
        self.assertTrue(task.visible(row))
        key, text = task.pending.popitem()
        self.assertEqual(text, '今天周五啦：6天8亿票房')
        task.cache[key] = False
        self.assertFalse(task.visible(row))
        self.assertTrue(task.visible(dict(row, source='人工核对')))
        self.assertFalse(task.pending)
        task.desk.show_all.isChecked.return_value = True
        self.assertTrue(task.visible(row))

    @patch('task_filter.http.client.HTTPConnection')
    def test_no_work(self, http):
        self.assertEqual(review.classify([]), {})
        http.assert_not_called()
