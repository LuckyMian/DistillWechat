import unittest
from unittest.mock import Mock, patch

import numpy as np
import history_capture as hc


class CaptureExtra(unittest.TestCase):
    def setUp(self):
        self.img=np.random.default_rng(4).integers(0,256,(600,140,3),dtype=np.uint8)
        self.layout=([('项目',30)],'项目',(0,0,140,200),0,1)

    def test_backfill_retries_stalled_first_scroll(self):
        driver=Mock()
        first=self.img[300:500]
        driver.grab.side_effect=[first,first,first,self.img[240:440],first]
        with patch.object(hc,'visible',return_value=self.layout), patch.object(
                hc.vision,'bubble_rows',return_value=[]), patch.object(hc.time,'sleep'):
            _,count,_=hc.collect('项目',driver,1)
        self.assertEqual(count,2)
        self.assertEqual([c.args[-1] for c in driver.send.call_args_list],[120,120,-120])
        self.assertNotEqual(driver.send.call_args_list[0].args[1],driver.send.call_args_list[1].args[1])

    def test_browse_only_moves_up_in_verified_chat(self):
        driver=Mock()
        driver.grab.side_effect=[self.img[:200],self.img[300:500],self.img[240:440]]
        with patch.object(hc,'visible',return_value=self.layout), patch.object(
                hc.vision,'bubble_rows',return_value=[]):
            with self.assertRaises(RuntimeError): hc.collect('其他',driver,1,browse=True)
            driver.send.assert_not_called()
            _,count,_=hc.collect('项目',driver,1,browse=True)
        self.assertEqual(count,2)
        self.assertEqual([c.args[-1] for c in driver.send.call_args_list],[120])

    def test_backfill_waits_for_switch_and_rechecks_title(self):
        driver=Mock()
        driver.grab.return_value=self.img[:200]
        other=(self.layout[0],'其他',*self.layout[2:])
        with patch.object(hc,'visible',side_effect=[other,other,self.layout,self.layout,other]), patch.object(
                hc.vision,'bubble_rows',return_value=[]) as read, patch.object(hc.time,'sleep'):
            _,count,status=hc.collect('项目',driver,1)
        self.assertEqual(count,1)
        self.assertIn('标题',status)
        self.assertEqual(read.call_count,1)
        self.assertEqual(driver.send.call_count,2)

    def test_manual_locate_scrolls_then_rechecks(self):
        start=([('其他',30)],'其他',self.layout[2],61,1)
        found=([('项目',95)],'其他',self.layout[2],61,1)
        driver=Mock()
        driver.grab.return_value=self.img
        for state in ('scrolled','unsupported'):
            driver.reset_mock()
            with patch('wx_access.reveal_session',return_value=state),patch.object(
                    hc,'visible',return_value=found):
                _,layout=hc.locate_session(driver,'项目',self.img,start,Mock())
            self.assertEqual(hc.point(layout,'项目'),(135,110))
            self.assertEqual(driver.send.call_count,int(state=='unsupported'))
            if state=='unsupported': self.assertEqual(driver.send.call_args.args[-1],120)

    def test_manual_locate_stops_at_folded_list_or_duplicate(self):
        driver=Mock()
        for rows in ([],[('项目',30),('项目',95)]):
            with self.assertRaises(RuntimeError),patch('wx_access.reveal_session') as reveal:
                hc.locate_session(driver,'项目',self.img,(rows,*self.layout[1:]),Mock())
            reveal.assert_not_called()
        driver.send.assert_not_called()

    def test_manual_locate_stops_when_list_stalls(self):
        driver=Mock()
        with patch('wx_access.reveal_session',return_value='missing'),patch.object(
                hc,'visible',return_value=self.layout),self.assertRaisesRegex(RuntimeError,'翻页后'):
            hc.locate_session(driver,'其他',self.img,self.layout,Mock())
        self.assertEqual([c.args[-1] for c in driver.send.call_args_list],[120,120,-120,-120])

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

    def test_three_windows_and_quoted_reply(self):
        import autochat
        from sample_ui import synthetic
        for title,dark in [('模拟项目',False),('其他会话',True),('模拟忽略',False)]:
            frame=synthetic(title+'(17)','已改',dark)
            driver=object.__new__(hc.Driver)
            driver.grab=Mock(return_value=frame)
            driver.send=Mock()
            with patch('wx_access.messages',return_value=['已改 引用 小林 的消息 : 修复返回位置']) as access:
                rows,count,_=hc.collect(title,driver,0)
            self.assertEqual(count,1)
            self.assertIn('修复返回位置',rows[0][1])
            access.assert_called_once_with(title)
            self.assertIs(driver.is_group,True)
            driver.send.assert_not_called()

    def test_full_name_preserves_category(self):
        import tempfile,autochat
        from ledger import Store
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp)
            try:
                chat=store.add('项目测试…','内部项目群')
                with patch('autochat.labels',return_value=[('项目测试…',75)]), patch(
                        'wx_access.sessions',return_value=['项目测试一群']):
                    rows=autochat.session_rows((),True)
                self.assertEqual(rows,[('项目测试一群',75)])
                self.assertEqual(autochat.sync(store,[rows[0][0]]),1)
                self.assertEqual(store.chat(chat)['name'],'项目测试一群')
                self.assertEqual(store.chat(chat)['cat'],'内部项目群')
            finally: store.db.close()

    def test_latest_stops_at_stable_page(self):
        driver=Mock()
        frames=[self.img[y:y+200].copy() for y in (0,100,200,200)]
        frames[-1][:,-5:]=255
        driver.grab.side_effect=frames
        with patch.object(hc,'visible',return_value=self.layout), patch.object(
                hc.vision,'bubble_rows',return_value=[]) as read:
            hc.collect('项目',driver,0,newest=True)
        self.assertEqual(driver.send.call_count,3)
        np.testing.assert_array_equal(read.call_args.args[0],frames[-1])

    def test_overlap_missing_name(self):
        rows=[('小明','修复返回位置','2026-12-20 15:20'),('小林','收到')]
        hc.merge_page(rows,[('','修复返回位置'),('小林','收到'),('小明','已改')])
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[0],('小明','修复返回位置','2026-12-20 15:20'))

    def test_group_count_before_title_normalization(self):
        import autochat
        from sample_ui import synthetic
        for title,dark,expected in [('模拟项目(17)',False,True),('模拟项目（17）',True,True),
                                    ('模拟项目',False,False),('',True,None)]:
            with self.subTest(title=title):
                frame=synthetic(title,'请帮忙改一下',dark)
                self.assertIs(autochat.is_group_frame(frame),expected)
                self.assertEqual(autochat.scan(frame)[1],'模拟项目' if title else '')

    def test_ambiguous_member_count(self):
        import autochat
        from sample_ui import synthetic
        frame=synthetic('模拟项目','稍后处理')
        for raw,expected in [('项目(12',None),('项目12)',None),('项目…',None),
                             ('项目2026',False),('项目(3)组',False),('项目(38)',True)]:
            with patch.object(autochat,'_raw_active',return_value=(raw,(1,2,3,4))):
                self.assertIs(autochat.is_group_frame(frame),expected)

    def test_restore_own_quotes_and_mentions(self):
        import wx_access
        rows=[('我','@小林明天确认'),('我','好的'),('我','小林：请发一版…'),('小林','收到')]
        texts=['@小林 明天确认','好的 引用 小林 的消息 : 请发一版最终设计图','收到']
        wx_access.restore_quotes(rows,texts)
        self.assertEqual(rows,[
            ('我','@小林 明天确认'),
            ('我','好的 引用 小林 的消息 : 请发一版最终设计图'),
            ('小林','收到'),
        ])

    def test_incoming_tracks_switch_away_and_mobile_sent(self):
        import autochat
        q=autochat.NewMessages()
        chats=[(1,'项目甲','项目群'),(2,'小林','重要私聊'),(3,'老友','普通私聊')]
        # Baseline scan ignores existing previews even if fresh.
        self.assertIsNone(q.update(['项目甲','小林'],'项目甲',chats,
                                   [(2,'小林',False,'旧消息')],[],fresh={2}))
        # Switch away from 项目甲 before OCR captured own message -> fresh queues 项目甲.
        self.assertEqual(q.update(['项目甲','小林'],'小林',chats,
                                  [(1,'项目甲',False,'刚发的消息')],[],fresh={1}),
                         (1,'项目甲'))
        # Mobile send to previously off-screen chat 老友 -> fresh queues 老友.
        self.assertEqual(q.update(['老友','项目甲','小林'],'小林',chats,
                                  [(3,'老友',False,'手机刚发'),(1,'项目甲',False,'刚发的消息')],[],fresh={3}),
                         (3,'老友'))
        # Mobile send of identical short preview bumps 项目甲 above 老友 -> risen queues 项目甲.
        self.assertEqual(q.update(['项目甲','老友','小林'],'小林',chats,
                                  [(1,'项目甲',False,'刚发的消息'),(3,'老友',False,'手机刚发')],[]),
                         (1,'项目甲'))
