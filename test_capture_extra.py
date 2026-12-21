import unittest
from unittest.mock import Mock, patch

import numpy as np
import history_capture as hc


class CaptureExtra(unittest.TestCase):
    def setUp(self):
        self.img=np.random.default_rng(4).integers(0,256,(600,140,3),dtype=np.uint8)
        self.layout=([('项目',30)],'项目',(0,0,140,200),0,1)

    def test_overlap(self):
        self.assertAlmostEqual(hc.vertical_overlap(self.img[200:400],self.img[156:356]),.78)
        blank=np.zeros_like(self.img)
        self.assertIsNone(hc.vertical_overlap(blank,blank))
        self.assertIsNone(hc.vertical_overlap(self.img[:200],self.img[300:500]))

    def test_correction(self):
        driver=Mock()
        driver.grab.side_effect=[self.img[y:y+200] for y in (300,260,90,180,260,300)]
        with patch.object(hc,'visible',return_value=self.layout), patch.object(
                hc.vision,'bubble_rows',return_value=[('我','收到'),('我','收到')]):
            rows,count,status=hc.collect('项目',driver,2)
        self.assertEqual(count,3)
        self.assertEqual(len(rows),2)
        self.assertIn('纠偏',status)
        self.assertEqual([c.args[-1] for c in driver.send.call_args_list],[120,240,-120,-120,-120])

    def test_changed_title_during_correction(self):
        driver=Mock()
        driver.grab.side_effect=[self.img[y:y+200] for y in (300,260,90,180)]
        with patch.object(hc,'visible',side_effect=[self.layout]*3+[(None,'其他')]), patch.object(
                hc.vision,'bubble_rows',return_value=[]) as read:
            _,count,status=hc.collect('项目',driver,2)
        self.assertEqual(count,2)
        self.assertEqual(read.call_count,2)
        self.assertIn('标题',status)
        self.assertEqual(driver.send.call_count,3)
