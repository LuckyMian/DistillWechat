import tempfile
import unittest

from ledger import Store
import wx_memory as mem


class MemoryTests(unittest.TestCase):
    def database(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        store = Store(home.name)
        self.addCleanup(store.db.close)
        return store

    def setUp(self):
        self.db = self.database()
        self.a = self.db.add('工程甲')
        self.b = self.db.add('工程乙')

    def capture(self, *messages, chat=None):
        tick = len(self.db.rows(chat or self.a))
        self.db.ingest(chat or self.a, [(*m, f'2026-01-01 12:{tick:02d}') for m in messages], '窗口 OCR')

    def test_incremental_and_migration(self):
        self.capture(('甲','图纸做好了吗'),('我','今晚给你'))
        self.assertEqual(mem.learn(self.db,self.a),1)
        self.assertEqual(mem.learn(self.db,self.a),0)
        self.capture(('乙','预览在哪里'),('我','我发你'))
        self.assertEqual(mem.learn(self.db,self.a),1)
        newest,old = mem.entries(self.db,self.a)
        self.assertEqual(old['source_id'], self.db.rows(self.a)[1]['id'])
        self.assertEqual(old['answer'],'今晚给你')
        self.assertEqual(newest['context'],'预览在哪里')
        self.assertRegex(newest['created'],r'^\d{4}-\d\d-\d\d ')
        self.assertEqual(mem.recall(self.db,self.a,'图纸',1)[0]['id'],old['id'])
        self.assertEqual(mem.entries(self.database(),self.a),[])
        self.assertEqual(mem.recall(self.db,self.b,'图纸'),[])

    def test_manual_priority_and_provenance(self):
        self.capture(('甲','图纸好了没'),('我','明天'))
        mem.learn(self.db,self.a)
        source = self.db.rows(self.a)[0]['id']
        args = (self.db,self.a,'回复纠正','图纸好了没','明早给你',source)
        key = mem.remember(*args)
        self.assertEqual(mem.remember(*args),key)
        self.assertEqual(mem.recall(self.db,self.a,'图纸')[0]['id'],key)
        with self.assertRaises(ValueError):
            mem.remember(self.db,self.b,'回复纠正','','可以',source)
        for kind in ('偏好','回复示范','非法'):
            with self.assertRaises(ValueError):
                mem.remember(self.db,self.a,kind,'','可以',source)
        with self.db.db:
            self.db.db.execute('DELETE FROM entries WHERE id=?',(source,))
        self.assertEqual(mem.entries(self.db,self.a),[])

    def test_exclusions(self):
        for j, text in enumerate(['✅1 修改','❌2 颜色','【修改清单】','X1 添加标签','1 替换图标',
                                  '验证码 7654','密码是四个零','138 0000 0000','测试@example.com',
                                  'https://example.org','api key = something','[图片] a123456789ab']):
            self.capture(('甲',f'请看第{j}页'),('我',text))
        self.capture(('乙','我的密码是123'),('我','好的'),('甲','请明天给我'),('乙','记得先保存'))
        self.db.ingest(self.a,'甲：收到了吗\n我：看到了','模拟数据')
        self.assertEqual(mem.learn(self.db,self.a),0)
        self.assertEqual(mem.profile(self.db),'')
        with self.assertRaises(ValueError):
            mem.remember(self.db,self.a,'偏好','','密码不外发')

    def test_forget_and_cascade(self):
        self.capture(('甲','请发资料'),('我','马上发'))
        mem.learn(self.db,self.a)
        key = mem.entries(self.db,self.a)[0]['id']
        self.assertTrue(mem.forget(self.db,key))
        self.assertFalse(mem.forget(self.db,key))
        self.assertEqual(mem.learn(self.db,self.a),0)
        self.capture(('甲','明天开会吗'),('我','可以'))
        self.assertEqual(mem.learn(self.db,self.a),1)
        self.assertEqual(mem.forget_chat(self.db,self.a),1)
        self.assertEqual(mem.learn(self.db,self.a),0)
        mem.remember(self.db,self.a,'偏好','','简短')
        self.db.forget(self.a)
        self.assertEqual(mem.entries(self.db,self.a),[])
        self.assertFalse(self.db.db.execute('SELECT 1 FROM wx_memory_ignored').fetchone())

    def test_style_has_only_numbers(self):
        self.capture(('姓名甲','这张可用吗'),('我','可以。'))
        self.capture(('姓名乙','进度如何'),('我','还有最后一些零碎的细节没有做好'),chat=self.b)
        mem.learn(self.db,self.a)
        mem.learn(self.db,self.b)
        mem.remember(self.db,self.a,'回复纠正','','别写公司名')
        style = mem.profile(self.db)
        for value in ('姓名甲','可以','姓名乙','公司名','工程甲','细节'):
            self.assertNotIn(value,style)
        self.assertEqual(style.count('50%'),2)
        self.db.category(self.a,'不监控')
        self.assertEqual(mem.recall(self.db,self.a,'可用'),[])
        self.assertNotIn('50%',mem.profile(self.db))
        self.db.category(self.b,'不监控')
        self.assertEqual(mem.profile(self.db),'')

    def test_edit_invalidation(self):
        self.capture(('甲','收到没有'),('我','收到啦'))
        mem.learn(self.db,self.a)
        with self.db.db:
            self.db.db.execute("UPDATE entries SET author='乙' WHERE author='我'")
        self.assertEqual(mem.entries(self.db,self.a),[])
        self.assertEqual(mem.learn(self.db,self.a),0)
