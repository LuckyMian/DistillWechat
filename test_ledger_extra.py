import tempfile
import unittest

from chat_time import merge_page
from ledger import Store


class LedgerCaptureTests(unittest.TestCase):
    def setUp(self):
        home=tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.store=Store(home.name)
        self.addCleanup(self.store.db.close)
        self.chat=self.store.add('测试群')

    def collect(self,rows):
        return self.store.ingest(self.chat,rows,'窗口 OCR')

    def test_ai_fragment_and_sidebar_in_any_order(self):
        stamp='2026-12-22 18:01'
        full='1 (本条由AI回复)'
        fragment='(本条由AI回复)'
        for reverse in (False,True):
            self.chat=self.store.add('群'+str(reverse))
            first,last=(full,fragment) if reverse else (fragment,full)
            self.collect([('我',first,stamp)])
            self.store.ingest(self.chat,'1（本条由AI回复）','列表摘要 · 采集时间',stamp=stamp+':47')
            self.collect([('我',last,stamp)])
            self.assertEqual([r['body'] for r in self.store.rows(self.chat)],[full])
        self.assertEqual(self.store.scan_duplicates()[1:],(0,4))
        self.collect([('我','2（本条由AI回复）',stamp)])
        self.assertEqual(len(self.store.rows(self.chat)),3)

    def test_ai_fragment_not_another_sender_or_group_time(self):
        self.collect([('我','（本条由AI回复）','2026-12-22 18:01'),
                      ('甲','1（本条由AI回复）','2026-12-22 18:01'),
                      ('我','1（本条由AI回复）','2026-12-22 18:02')])
        self.assertEqual(len(self.store.rows(self.chat)),3)

    def test_scan_button_covers_all_chats_and_protects_reviewed_messages(self):
        from app import Desk,QWidget,application
        qt=application()
        root=QWidget()
        desk=Desk(root,self.store.home)
        self.addCleanup(desk.store.db.close)
        self.addCleanup(root.close)
        self.assertEqual(desk.dedup.text(),'一键去重')
        desk.work=lambda fn,finish,**kwargs:finish(fn())
        second=self.store.add('另一个群')
        self.store.set('dedup','0')
        stamp='2026-12-21 14:30'
        for chat in (self.chat,second):
            self.store.ingest(chat,[('','请核对 两套方案',stamp),('小张','请核对两套方案',stamp)],'窗口 OCR')
            self.assertEqual(len(self.store.rows(chat)),2)
        desk.dedup.click()
        self.assertEqual(desk.entries.topLevelItemCount(),1)
        self.assertIn('新增折叠 2 条',desk.note.text())
        for chat in (self.chat,second):
            self.assertEqual([r['author'] for r in self.store.rows(chat)],['小张'])
        desk.dedup.click()
        self.assertIn('新增折叠 0 条',desk.note.text())
        self.assertEqual(self.store.db.execute('select count(*) from entries').fetchone()[0],4)
        with self.store.db:
            self.store.db.execute('UPDATE entries SET done=1 WHERE chat=? AND author=?',(self.chat,'待核对'))
            self.store.db.execute("INSERT INTO personal SELECT id,'保留' FROM entries WHERE chat=? AND author='待核对'",(second,))
        self.assertEqual(self.store.scan_duplicates(),([],0,0))
        self.assertEqual(len(self.store.rows(second)),2)
        self.assertEqual(len(self.store.rows(self.chat)),2)

    def test_scan_mention_spacing_preview_and_recapture(self):
        self.store.set('dedup','0')
        stamp='2026-12-22 15:58'
        self.collect([('甲','@小张 @Lin 新的建筑和景观模型',stamp),('甲','@小张@Lin新的建筑和景观模型',stamp),
                      ('乙','@小张UI做了吗',stamp),('乙','@小张\u2005UI做了吗',stamp)])
        self.store.ingest(self.chat,'甲：@小张@Lin新的...','列表摘要',stamp='2026-12-22 16:02:37')
        from unittest.mock import patch
        with patch('ledger.now',return_value='2026-12-22 16:24:59'):
            self.collect([('甲','@小张\u2005\u2005@Lin\u2005新的建筑和景观模型')])
        self.assertEqual(self.store.scan_duplicates(),([self.chat],4,4))
        self.assertEqual([r['body'] for r in self.store.rows(self.chat)],['@小张 @Lin 新的建筑和景观模型','@小张UI做了吗'])
        with self.store.db:
            self.store.db.execute('DELETE FROM entries WHERE body=?',('@小张UI做了吗',))
        self.assertEqual(len(self.store.rows(self.chat)),2)

    def test_late_sidebar_preview_in_all_tasks(self):
        from task_filter import candidates
        self.store.set('dedup','0')
        self.collect([('','方案提交了吗..','2026-12-22 11:04')])
        self.store.ingest(self.chat,'方案提交了吗','列表摘要 · 采集时间',stamp='2026-12-22 14:31:30')
        def tasks():
            return [r['body'] for r in candidates(self.store.db)]
        self.assertEqual(len(tasks()),2)
        self.assertEqual(self.store.scan_duplicates(),([self.chat],1,1))
        self.assertEqual(tasks(),['方案提交了吗..'])
        self.assertEqual(self.store.scan_duplicates(),([self.chat],0,1))
        self.collect([('','方案提交了吗。','2026-12-22 13:04')])
        self.assertEqual(len(tasks()),3)
        self.assertEqual(self.store.scan_duplicates(),([],0,0))

    def test_late_prefix_and_other_day_are_not_matches(self):
        self.collect([('甲','请确认设计文件版本','2026-12-22 11:04')])
        self.store.ingest(self.chat,'甲：请确认设计文…','列表摘要 · 采集时间',stamp='2026-12-22 14:31:30')
        self.store.ingest(self.chat,'请确认设计文件版本..','列表摘要 · 采集时间',stamp='2026-12-23 14:31:30')
        self.assertEqual(self.store.scan_duplicates(),([],0,0))

    def test_scan_preserves_ambiguous_preview_and_numbers(self):
        stamp='2026-12-22 15:58'
        self.collect([('甲',t,stamp) for t in ('核对会议时间版本1','核对会议时间版本2','尺寸12 34','尺寸1234','收到','收到')])
        self.store.ingest(self.chat,'甲：核对会议时间…','列表摘要',stamp=stamp)
        self.assertEqual(self.store.scan_duplicates(),([],0,0))
        self.assertEqual(len(self.store.rows(self.chat)),7)

    def test_dedup_preserves_repeats_and_distinct_times(self):
        stamp='2026-12-21 14:30'
        self.collect([('甲','收到',stamp)]*2+[('乙','收到',stamp),('甲','收到','2026-12-21 14:32')])
        with self.store.db:
            self.store.db.execute("""INSERT INTO entries(chat,stamp,author,body,source,key)
                VALUES(?,'2026-12-21 14:34:00','甲','收到','窗口 OCR · 采集时间','old')""",(self.chat,))
        self.assertEqual(len(self.store.rows(self.chat)),4)
        self.store.set('dedup','0')
        self.assertEqual(len(self.store.rows(self.chat)),5)

    def test_path_recapture(self):
        stamp='2026-12-21 15:24'
        good=('甲',r'"W:\城市_项目\地图数据"',stamp)
        bad=('甲','"W:城市项目V地图数据”',stamp)
        self.assertEqual(self.collect([bad]),1)
        self.assertEqual(self.collect([good]),1)
        self.assertEqual(self.collect([bad]),0)
        self.assertEqual([r['body'] for r in self.store.rows(self.chat)],[good[1]])
        self.assertEqual(self.collect([good,good]),1)
        self.assertEqual(self.collect([('甲',r'"W:\城市项目\地图数据"',stamp)]),1)

    def test_group_notices(self):
        notices=['示例用户”邀请"Test"加入了群聊','“甲” 邀请 “乙” 加入了群聊',
                 '"test"与群里其他人都不是朋友关系，请注意隐私安全']
        self.assertEqual(self.collect([('',s) for s in notices]),0)
        self.assertEqual(self.collect([('甲','请注意隐私安全'),('乙','请邀请小王加入群聊')]),2)
        self.store.db.execute("INSERT INTO entries(chat,body,source) VALUES(?,?,?)",
                              (self.chat,notices[0],'窗口 OCR'))
        self.assertEqual(len(self.store.rows(self.chat)),2)

    def test_repeat_upgrade_and_replay(self):
        rows=[('小张','收到'),('我','明天再确认'),('小张','收到'),('小张','收到')]
        dated=[(*r,'2026-12-21 14:30') for r in rows]
        for batch in [rows,dated]:
            self.assertEqual(self.collect(batch),4)
            self.assertEqual(self.collect(batch),0)
            self.assertEqual([r['body'] for r in self.store.rows(self.chat)],
                             [r[1] for r in rows])
        self.assertEqual(self.collect(rows),0)
        self.assertEqual(len(self.store.rows(self.chat)),4)

    def test_manual_review_keeps_original_identity(self):
        rows=[('小张','收到','2026-12-21 14:30')]*2
        self.assertEqual(self.collect(rows),2)
        first=self.store.rows(self.chat)[0]['id']
        with self.store.db:
            self.store.db.execute("UPDATE entries SET source='人工核对',body='收到了',done=1 WHERE id=?",(first,))
        self.assertEqual(self.collect(rows),0)
        result=self.store.rows(self.chat)
        self.assertEqual([(r['body'],r['done']) for r in result],[('收到了',1),('收到',0)])

    def test_overlap_requires_anchor_and_preserves_changes(self):
        anchor=('我','已提交')
        for left,right,count in [
            ('请 确认：尺寸','请确认:尺寸',2),
            ('1200mm','1800mm',4),
            ('绿色','深绿色',4),
            ('1.25','125',4),
        ]:
            rows=[anchor,('小张',left)]
            merge_page(rows,[anchor,('小张',right)])
            self.assertEqual(len(rows),count)
        rows=[('小张','请 确认')]
        merge_page(rows,[('小张','请确认')])
        self.assertEqual(len(rows),2)

    def test_own_short_preview_folds_against_ocr(self):
        stamp='2026-12-23 10:15'
        self.collect([('我','好的',stamp)])
        self.store.ingest(self.chat,'好的','列表摘要 · 采集时间',stamp=stamp+':20')
        self.assertEqual([(r['author'],r['body']) for r in self.store.rows(self.chat)],[('我','好的')])
        # An OCR bubble from the other speaker in a private chat stays distinct.
        self.collect([('','好的',stamp)])
        self.assertEqual(len(self.store.rows(self.chat)),2)

    def test_record_sent_upgrades_on_later_ocr(self):
        from app import Desk,QWidget,application
        qt=application()
        root=QWidget()
        desk=Desk(root,self.store.home)
        self.addCleanup(desk.store.db.close)
        self.addCleanup(root.close)
        desk.current=self.chat
        self.assertEqual(desk.record_sent(self.chat,'已发你邮箱'),1)
        rows=desk.store.rows(self.chat)
        self.assertEqual([(r['author'],r['body']) for r in rows],[('我','已发你邮箱')])
        self.assertIn('采集时间',rows[0]['source'])
        # Later OCR with WeChat timestamp upgrades in place without duplicating.
        self.assertEqual(desk.store.ingest(self.chat,[('我','已发你邮箱','2026-12-23 11:20')],'窗口 OCR'),1)
        rows=desk.store.rows(self.chat)
        self.assertEqual([(r['author'],r['body'],r['stamp']) for r in rows],
                         [('我','已发你邮箱','2026-12-23 11:20')])
