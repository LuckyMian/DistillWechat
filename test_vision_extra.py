import unittest
from unittest.mock import patch
import numpy as np
import vision


def token(text,x,y):
    return text,.96,[(x,y),(x+50,y),(x+50,y+14),(x,y+14)]


class VisionExtra(unittest.TestCase):
    def test_boundaries_direction_and_nickname(self):
        for bg,other,green in [(245,255,(105,235,150)),(17,44,(50,160,60))]:
            img=np.full((220,500,3),bg,np.uint8)
            img[5:28,17:31]=123
            img[30:54,60:170]=other
            img[56:80,60:170]=other
            img[90:159,265:440]=green
            tokens=[token('小林',60,5),token('第一条',74,38),token('第二条',74,59),
                    token('明天',285,100),token('给你',312,130)]
            with patch('vision.recognize',return_value=tokens):
                self.assertEqual(vision.bubble_rows(img,1),
                                 [('小林','第一条'),('','第二条'),('我','明天给你')])

    def test_preview_does_not_modify_source(self):
        frame=np.zeros((220,500,3),np.uint8)
        with patch('autochat.layout',return_value=(None,0,0,1,[])), \
             patch('autochat.active',return_value=('群',(0,0,500,220))), \
             patch('vision.recognize',return_value=[token('好',76,60)]):
            self.assertTrue(vision.debug_frame(frame).any())
            self.assertFalse(frame.any())
