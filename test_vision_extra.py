import unittest
from unittest.mock import patch
import numpy as np
import vision


def token(text,x,y):
    return text,.96,[(x,y),(x+50,y),(x+50,y+14),(x,y+14)]


class VisionExtra(unittest.TestCase):
    def test_path_crop(self):
        area=np.zeros((60,320,3),np.uint8)
        box=(51,10,282,46,False)
        with patch.object(vision,'engine') as engine:
            engine.return_value.return_value=([[r'"W:\城市_项目\地图数据”',.94]],None)
            for text in ['"W:城市项目V地图数据”',r'"W:\城市项目地图数据”']:
                self.assertEqual(vision.read_path(area,box,1,text),r'"W:\城市_项目\地图数据"')
            other='"W:城市项目其他数据”'
            self.assertEqual(vision.read_path(area,box,1,other),other)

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

    def test_own_cards_images_unboxed_and_short(self):
        from chat_media import Clip
        for bg,card,green in [(245,255,(105,235,150)),(17,44,(50,160,60))]:
            img=np.full((420,560,3),bg,np.uint8)
            # Right-side neutral file card with colorful icon inside
            img[20:100,280:500]=card
            img[35:85,435:485]=(30,60,220)
            # Small right-side green bubble for short "ok"
            img[120:156,456:500]=green
            # Left-side avatar & nickname above left image
            img[175:195,18:44]=130
            left_clip=Clip('图片',(60,200,220,300),b'left-img')
            right_clip=Clip('图片',(340,200,500,300),b'right-img')
            tokens=[
                token('方案终稿.pdf',292,34),
                token('2.4M',292,66),
                token('小林',58,176),
                # Unboxed right-aligned multiline text
                ('已发群里',.96,[(410,325),(488,325),(488,339),(410,339)]),
                ('请查收',.96,[(410,344),(466,344),(466,358),(410,358)]),
                # Centered system notice (should remain unattributed)
                ('撤回了一条消息',.96,[(230,380),(330,380),(330,394),(230,394)]),
            ]
            with patch('vision.recognize',return_value=tokens), patch('vision.engine') as engine:
                engine.return_value.text_rec.return_value=([('ok',.95)],0)
                rows=vision.bubble_rows(img,1,media=[left_clip,right_clip])
            self.assertEqual(rows,[
                ('我','方案终稿.pdf2.4M'),
                ('我','ok'),
                ('小林',left_clip.marker),
                ('我',right_clip.marker),
                ('我','已发群里请查收'),
                ('','撤回了一条消息'),
            ])
