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

    def test_global_dedup_is_reversible_and_protects_reviewed_messages(self):
        from app import Desk,QWidget,application
        qt=application()
        root=QWidget()
        desk=Desk(root,self.store.home)
        self.addCleanup(desk.store.db.close)
        self.addCleanup(root.close)
        self.assertTrue(desk.dedup.isChecked())
        second=self.store.add('另一个群')
        stamp='2026-12-21 14:30'
        for chat in (self.chat,second):
            self.store.ingest(chat,[('','请核对两套方案',stamp),('小张','请核对两套方案',stamp)],'窗口 OCR')
            self.assertEqual([r['author'] for r in self.store.rows(chat)],['小张'])
        desk.dedup.click()
        self.assertEqual(self.store.pref('dedup'),'0')
        for chat in (self.chat,second):
            self.assertEqual(len(self.store.rows(chat)),2)
        desk.dedup.click()
        self.assertEqual(desk.entries.topLevelItemCount(),1)
        self.assertEqual(dict(self.store.duplicate_counts()),{self.chat:1,second:1})
        self.assertEqual(self.store.db.execute('select count(*) from entries').fetchone()[0],4)
        with self.store.db:
            self.store.db.execute('UPDATE entries SET done=1 WHERE chat=? AND author=?',(self.chat,'待核对'))
            self.store.db.execute("INSERT INTO personal SELECT id,'保留' FROM entries WHERE chat=? AND author='待核对'",(second,))
        self.assertFalse(self.store.duplicate_counts())
        self.assertEqual(len(self.store.rows(second)),2)
        self.assertEqual(len(self.store.rows(self.chat)),2)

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
