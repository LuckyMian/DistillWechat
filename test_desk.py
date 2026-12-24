from pathlib import Path
import unittest, tempfile, json
from unittest.mock import patch
from ledger import Store, CATS, classify
import vision, localai

class TestStore(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home=Path(folder.name)
        self.s=Store(self.home)
        self.addCleanup(self.s.db.close)

    def test_default(self):
        self.s.set('default',CATS[-1])
        i=self.s.add('新会话')
        self.assertEqual(self.s.ingest(i,'约见'),0)
        self.assertFalse(self.s.archive(i,'a.jpg',data=b'abc'))
        self.assertIsNone(self.s.report(i))
        self.s.category(i,CATS[2])
        self.assertEqual(self.s.add('新会话'),i)
        self.assertEqual(self.s.chat(i)['cat'],CATS[2])
        self.assertEqual(self.s.ingest(i,'小林：明天下午三点开会'),1)
        self.assertEqual(self.s.rows(i)[0]['due'],'明天下午三点')
        self.assertEqual(self.s.rows(i)[0]['author'],'小林')

    def test_project(self):
        i=self.s.add('施工',CATS[0])
        messages='2026-01-01 09:30 林：请把灯改成白色\n2026-01-02 09:30 林：请把灯改成白色\n水电已完成80%\n材料延期'
        self.assertEqual(self.s.ingest(i,messages),4)
        self.assertEqual(self.s.ingest(i,messages),0)
        self.assertIn('催办',self.s.rows(i)[0]['tags'])
        for tag in ['修改','进度','风险']:
            self.assertIn('## '+tag,self.s.report(i).read_text(encoding='utf-8-sig'))
        f=self.home/'项目资料.pdf'
        f.write_bytes(b'abc')
        self.assertEqual(self.s.archive(i,f),1)
        self.assertEqual(self.s.archive(i,f),0)
        f.write_bytes(b'new')
        self.assertEqual(self.s.archive(i,f),1)
        self.assertEqual(len(self.s.files(i)),2)
        self.assertEqual(f.read_bytes(),b'new')
        self.assertIn('项目资料.pdf',self.s.report(i).read_text(encoding='utf-8-sig'))

    def test_time(self):
        for expected in ['周五18:00','明天下午3点','后天上午九点半','下周一','今晚','2026年12月22日15:00']:
            self.assertEqual(classify('请在'+expected+'前发我',CATS[2])[1],expected)

    def test_boundaries(self):
        import numpy as np
        frame=np.zeros((200,200,3),dtype='uint8')
        cfg=dict(head=[0,0,100,50],body=[0,50,200,200],size=[200,200],token='项目')
        with patch('vision.title',return_value='项目'),patch('vision.read',return_value=[('内容',.9)]) as spy:
            self.assertIsNone(vision.analyze(frame,[(1,cfg,False),(2,cfg,False)]))
            spy.assert_not_called()
            self.assertEqual(vision.analyze(frame,[(1,cfg,False)]),(1,'内容',[]))
            self.assertIsNone(vision.analyze(frame[:150],[(1,cfg,False)]))

    def test_local_model(self):
        with patch('localai.http.client.HTTPConnection') as http:
            resp=http.return_value.getresponse.return_value
            resp.status=200
            resp.read.return_value=b'{"response":"KEEP"}'
            self.assertTrue(localai.relevant('vision',b'png'))
            http.assert_called_once_with('127.0.0.1',11434,timeout=90)
            resp.read.return_value=b'{"response":"SKIP"}'
            self.assertFalse(localai.relevant('vision',b'png'))
            with self.assertRaises(ValueError): localai.ask('model-cloud','x')

    def test_print_and_copy(self):
        i=self.s.add('项目 <测试>',CATS[0])
        self.s.ingest(i,'林工 2026/1/2 8:05\n请在周五18:00前发我\n<script>alert(0)</script>\n严工 2026/1/2 9:10\n已完成')
        rows=self.s.rows(i)
        self.assertEqual(rows[0]['stamp'],'2026-01-02 08:05:00')
        self.assertEqual(rows[0]['due'],'周五18:00')
        self.assertEqual(rows[2]['author'],'严工')
        html=self.s.printable(i).read_text(encoding='utf8')
        self.assertNotIn('<script>',html)
        self.assertIn('近期要点',html)
        self.assertIn('近期要点',self.s.report(i).read_text(encoding='utf-8-sig'))

    def test_preview(self):
        import numpy as np
        img=np.full((400,550,3),235,dtype=np.uint8)
        img[40:190,80:280]=np.random.default_rng(7).integers(0,255,(150,200,3),dtype=np.uint8)
        pictures=list(vision.previews(img))
        self.assertEqual(len(pictures),1)
        self.assertTrue(pictures[0].startswith(b'\x89PNG'))
        self.assertFalse(list(vision.previews(np.zeros_like(img))))

    def test_delete_keeps_source(self):
        i=self.s.add('测试',CATS[0])
        p=self.home/'用户原件.txt'
        p.write_text('test')
        self.s.archive(i,p)
        report=self.s.report(i)
        manual=report.parent/'manual.txt'
        manual.write_text('user')
        self.s.forget(i)
        self.assertFalse(report.exists())
        self.assertTrue(manual.is_file())
        self.assertTrue(p.is_file())
        self.assertIsNone(self.s.chat(i))

    def test_backup(self):
        from app import Desk, application, QWidget
        import zipfile
        qt=application()
        root=QWidget()
        desk=Desk(root,self.home/'archive')
        try:
            desk.demo()
            archive=self.home/'backup.zip'
            with patch('app.save_file',return_value=str(archive)),patch('app.confirm',return_value=True):
                desk.backup()
            with zipfile.ZipFile(archive) as z:
                self.assertIn('local.db',z.namelist())
                self.assertTrue(any(n.endswith('整理.md') for n in z.namelist()))
                self.assertIsNone(z.testzip())
        finally:
            desk.store.db.close()
            root.close()
            root.deleteLater()

    def test_auto_list(self):
        from sample_ui import synthetic
        import autochat,cv2
        for dark,scale in [(True,1),(False,1.25),(True,1.5)]:
            image=synthetic('模拟项目 (12)','请明天提交修改方案',dark)
            image=cv2.resize(image,None,fx=scale,fy=scale)
            names,title,box=autochat.scan(image)
            self.assertEqual(names,['模拟项目','模拟忽略','其他会话'])
            self.assertEqual(title,'模拟项目')
            self.assertLess(box[3],496*scale)
            self.assertGreater(box[1],78*scale)
        self.assertEqual(autochat.scan(synthetic('','')),(names,'',None))

    def test_auto_sync(self):
        import autochat
        self.s.set('default','不监控')
        i=self.s.add('原会话','项目群')
        self.assertEqual(autochat.sync(self.s,['原会话','测试项目…','原会话']),1)
        self.assertEqual(self.s.chat(i)['cat'],'项目群')
        self.assertEqual(autochat.sync(self.s,['测试项目…'],'测试项目甲'),1)
        self.assertEqual(autochat.sync(self.s,['测试项目…']),0)
        rows=[tuple(r) for r in self.s.db.execute('SELECT id,name,cat FROM chats')]
        self.assertEqual(len(rows),2)
        self.assertIsNone(autochat.resolve(['测试项目…'],'测试项目甲',rows))
        self.assertIsNone(autochat.resolve(['原会话','原会话'],'原会话',rows))
        self.assertEqual(autochat.resolve(['原会话'],'原会话',rows),(i,'项目群'))

    def test_auto_monitor(self):
        from app import Desk, application, QWidget
        from sample_ui import synthetic
        qt=application()
        root=QWidget()
        desk=Desk(root,self.home/'monitor',lease_factory=lambda:None)
        try:
            def immediate(fn,callback,**kwargs):
                if desk.running: self.assertTrue(kwargs.get('quiet'))
                callback(fn())
            desk.work=immediate
            with patch('vision.grab',return_value=synthetic('模拟项目','请明天提交修改方案')), \
                    patch('session_link.confirmed_chat',return_value=None) as confirmed:
                desk.scan_list(startup=True)
                self.assertEqual(len(desk.list.rows),3)
                i=desk.store.add('模拟项目')
                self.assertFalse(desk.store.rows(i))
                desk.switch()
                desk.tick()
                text=''.join(r['body'] for r in desk.store.rows(i))
                self.assertIn('修改',text)
                self.assertNotIn('草稿',text)
                desk.next=0
                confirmed.side_effect=[(11,'模拟项目'),(11,'其他会话')]
                with patch('vision.messages') as spy:
                    desk.tick()
                    spy.assert_not_called()
                confirmed.side_effect=None
                desk.store.category(i,'不监控')
                desk.next=0
                with patch('vision.messages') as spy:
                    desk.tick()
                    spy.assert_not_called()
        finally:
            desk.store.db.close()
            root.close()
            root.deleteLater()

    def test_sidebar_summary(self):
        from sample_ui import synthetic
        import autochat,cv2
        for dark in (True,False):
            image=synthetic('模拟项目','当前正文',dark)
            cv2.circle(image,(109,224),8,(56,70,245),-1)
            chats=[(1,'模拟项目','项目群'),(2,'模拟忽略','不监控'),(3,'其他会话','普通私聊')]
            names,title,box,previews,unread=autochat.monitor(image,chats,'普通私聊')
            self.assertEqual(unread,[(3,'其他会话')])
            self.assertEqual(previews,[(3,'其他会话',True,'消息预览')])
            self.assertFalse(autochat.monitor(image,[],'不监控')[3])

    def test_preview_upgrade(self):
        i=self.s.add('其他会话')
        self.assertEqual(self.s.ingest(i,'测试','列表摘要'),1)
        self.assertEqual(self.s.ingest(i,'测试','列表摘要'),0)
        self.s.ingest(i,'测试','窗口 OCR')
        self.assertEqual(len(self.s.rows(i)),1)
        self.assertTrue(self.s.rows(i)[0]['source'].startswith('窗口 OCR'))
        self.assertEqual(self.s.ingest(i,'测试','列表摘要'),0)

    def test_group_announcement_and_scrolled_list(self):
        import autochat
        from sample_ui import synthetic
        for dark in (True,False):
            frame=synthetic('模拟项目 (300)','请明天提交修改方案',dark)
            frame[79,301:]=frame[78,301:]
            frame[121,301:]=frame[496,301:]
            names,title,box=autochat.scan(frame)
            self.assertEqual(title,'模拟项目')
            self.assertTrue(122<=box[1]<130)
            self.assertEqual(autochat.resolve(names[1:],title,[(1,title,CATS[0])]),(1,CATS[0]))
            self.assertIsNone(autochat.resolve(names[1:],title,[(1,title,CATS[-1])]))
            _,rows,_=vision.messages(frame,1,box,False,scale=1)
            self.assertTrue(any('修改' in text for _,text in rows))

    def test_bubbles(self):
        import numpy as np
        img=np.zeros((370,560,3),dtype=np.uint8)
        img[82:115,20:30]=200
        def token(t,x,y): return t,.99,[(x,y),(x+70,y),(x+70,y+14),(x,y+14)]
        tokens=[token('小林',63,82),token('明天下午',76,111),token('三点开会',75,130),token('10:42',260,180)]
        with patch('vision.recognize',return_value=tokens):
            rows=vision.bubble_rows(img,1)
        self.assertEqual(rows,[('小林','明天下午三点开会')])
        i=self.s.add('测试')
        self.s.ingest(i,'小林：明天下午三点开会','列表摘要')
        self.s.ingest(i,rows,'窗口 OCR')
        self.s.ingest(i,'小林：明天下午三点开会','列表摘要')
        self.assertEqual(len(self.s.rows(i)),1)
        self.assertEqual(self.s.rows(i)[0]['author'],'小林')

    def test_patrol_filter(self):
        import history_capture as hc
        chats=[(1,'忽略',CATS[-1]),(2,'小明',CATS[1]),(3,'小林',CATS[2]),(4,'公众号',CATS[0])]
        names=[n for _,n,_ in chats]
        self.assertEqual(hc.choose(names,'',chats,set()),(3,'小林'))
        self.assertEqual(hc.choose(names,'小明',chats,set()),(2,'小明'))
        self.assertIsNone(hc.choose(names,'',chats,{2,3}))
        self.assertIsNone(hc.choose(names+['小明'],'',chats,{3}))

    def test_history_pages(self):
        import history_capture as hc
        from sample_ui import synthetic
        from unittest.mock import Mock
        d=Mock()
        before=synthetic('其他会话','不应收录')
        first=synthetic('模拟项目','请明天交付设计方案')
        second=synthetic('模拟项目','施工现场本周五验收')
        d.grab.side_effect=[before,first,second,second,first]
        rows,count,_=hc.collect('模拟项目',d,2)
        self.assertEqual(count,2)
        self.assertEqual(len(rows),2)
        self.assertTrue('验收' in rows[0][1] and '设计' in rows[1][1])
        self.assertEqual(d.send.call_count,5)
        d=Mock()
        d.grab.return_value=before
        with self.assertRaises(RuntimeError), patch('vision.bubble_rows') as read:
            hc.collect('模拟项目',d)
        read.assert_not_called()

    def test_history_stops_on_user_input(self):
        import history_capture as hc
        from sample_ui import synthetic
        from unittest.mock import Mock
        d=Mock()
        d.grab.return_value=synthetic('模拟项目','明天下午开会')
        d.send.side_effect=RuntimeError('user input')
        rows,count,status=hc.collect('模拟项目',d,6)
        self.assertEqual(count,1)
        self.assertIn('中断',status)
        self.assertTrue(any('开会' in text for _,text in rows))
        self.assertEqual(d.send.call_count,1)

    def test_history_stop_on_title_change(self):
        import history_capture as hc
        from sample_ui import synthetic
        from unittest.mock import Mock
        d=Mock()
        d.grab.side_effect=[synthetic('模拟项目','请明天交付设计方案'),synthetic('其他会话','禁止写入')]
        rows,count,_=hc.collect('模拟项目',d,6)
        self.assertEqual(count,1)
        self.assertNotIn('禁止',str(rows))
        self.assertEqual(d.send.call_count,1)

    def test_patrol_idle(self):
        import history_capture as hc
        with patch('win32api.GetTickCount',return_value=12000),patch('win32api.GetLastInputInfo',return_value=1000),patch('vision.find',return_value=(11,12)):
            with patch('win32gui.GetForegroundWindow',return_value=11):
                self.assertTrue(hc.idle())
            with patch('win32gui.GetForegroundWindow',return_value=21):
                self.assertFalse(hc.idle())
            with patch('win32api.GetLastInputInfo',return_value=11000):
                self.assertFalse(hc.idle())

    def test_wechat_times(self):
        from datetime import datetime
        from chat_time import separator
        ref=datetime(2026,12,21,16,39)
        for label,stamp in [
                ('昨天 22:43','2026-12-20 22:43'),('15：45','2026-12-21 15:45'),
                ('星期五 9:30','2026-12-18 09:30'),('2025年12月10日 下午3:30','2025-12-10 15:30'),
                ('12月30日 12:45','2025-12-30 12:45'),('75:20',None),('今天开会',None)]:
            self.assertEqual(separator(label,ref),stamp)

    def test_chronology(self):
        import numpy as np
        from datetime import datetime
        def token(text,x,y):
            return text,.98,[(x,y),(x+60,y),(x+60,y+14),(x,y+14)]
        tokens=[token('昨天 22:43',250,10),token('第一条',75,45),token('第二条',75,95),
                token('第三条',75,145),token('15:45',250,195),token('第四条',75,240)]
        with patch('vision.recognize',return_value=tokens):
            rows=vision.bubble_rows(np.zeros((310,560,3)),1,datetime(2026,12,21,16,39))
        i=self.s.add('聊天')
        for row in reversed(rows):
            self.s.ingest(i,[row[:2]],'窗口 OCR')
        self.assertEqual(self.s.ingest(i,rows,'窗口 OCR'),4)
        data=self.s.rows(i)
        self.assertEqual([r['body'] for r in data],[item[1] for item in rows])
        self.assertEqual([r['stamp'] for r in data],['2026-12-20 22:43']*3+['2026-12-21 15:45'])
        self.assertEqual(self.s.ingest(i,rows,'窗口 OCR'),0)
        self.assertEqual(self.s.ingest(i,[r[:2] for r in rows],'窗口 OCR'),0)
        self.assertEqual(len(self.s.rows(i)),4)

    def test_overlap_and_repeated_text(self):
        from chat_time import merge_page
        a='2026-12-20 22:43'
        b='2026-12-21 15:45'
        rows=[('小林','第一条',a),('小林','第二条',a)]
        merge_page(rows,[('小林','第二条'),('小林','第三条'),('小林','第一条',b)])
        self.assertEqual(rows[2],('小林','第三条',a))
        i=self.s.add('翻页')
        self.s.ingest(i,rows[1:],'窗口 OCR')
        self.s.ingest(i,rows[:2],'窗口 OCR')
        self.assertEqual([r['body'] for r in self.s.rows(i)],['第一条','第二条','第三条','第一条'])

    def test_undated_before_separator(self):
        i=self.s.add('没有分隔时间')
        self.s.ingest(i,[('小林','后文','2026-01-10 12:43')],'窗口 OCR')
        self.s.ingest(i,[('小林','前文'),('小林','后文','2026-01-10 12:43')],'窗口 OCR')
        data=self.s.rows(i)
        self.assertEqual(data[0]['body'],'前文')
        self.assertIn('采集时间',data[0]['source'])

    def test_resident_session(self):
        from unittest.mock import Mock
        import numpy as np
        stream=vision.PersistentCapture()
        parent,worker,proc=Mock(),Mock(),Mock()
        f=np.arange(60,dtype='uint8').reshape(4,5,3)
        parent.recv.side_effect=[(1,f),(1,f),(2,f+1)]
        proc.is_alive.side_effect=[True,True,True,False]
        with patch('vision.find',return_value=(1,2)),patch('vision.mp.Pipe',return_value=(parent,worker)),patch('vision.mp.Process',return_value=proc) as spawn:
            self.assertTrue(np.array_equal(vision.grab(stream),f))
            self.assertTrue(np.array_equal(vision.grab(stream),f))
            self.assertTrue(np.array_equal(vision.grab(stream),f+1))
            self.assertEqual(stream.serial,2)
            stream.close()
            stream.close()
            spawn.assert_called_once()
            parent.send.assert_called_with('stop')
            proc.kill.assert_not_called()
            with self.assertRaises(RuntimeError): stream.read()

    def test_capture_failed_session_cleanup(self):
        from unittest.mock import Mock
        stream=vision.PersistentCapture()
        proc=stream.child=Mock()
        conn=stream.pipe=Mock()
        conn.poll.return_value=False
        with self.assertRaises(RuntimeError): stream.read()
        self.assertIsNone(stream.child)
        proc.kill.assert_called_once()
        conn.close.assert_called_once()

    def test_incoming_priorities(self):
        from autochat import NewMessages
        q=NewMessages()
        chats=[(1,'项目甲','项目群'),(2,'小林','重要私聊'),(3,'忽略','不监控')]
        names=[n for _,n,_ in chats]
        unread=[(i,n) for i,n,_ in chats]
        self.assertEqual(q.update(names,'',chats,[],unread),(2,'小林'))
        self.assertEqual(q.update(names,'',chats,[],unread),(1,'项目甲'))
        self.assertIsNone(q.update(names,'',chats,[],unread))
        self.assertIsNone(q.update(names,'',chats,[],[]))
        self.assertEqual(q.update(names,'',chats,[(1,'项目甲',False,'新消息')],[]),(1,'项目甲'))
        self.assertIsNone(q.update(names,'项目甲',chats,[],[(1,'项目甲')]))
        self.assertIsNone(q.update(names+['小林'],'',chats,[],[(2,'小林')]))

    def test_count_filter(self):
        import numpy as np
        notes=[]
        tokens=[('176 条新消息',.99,[(1,1),(2,1),(2,2),(1,2)])]
        with patch('vision.recognize',return_value=tokens):
            self.assertEqual(vision.bubble_rows(np.zeros((100,100,3)),1,notices=notes),[])
        self.assertEqual(len(notes),1)
        self.assertFalse(vision.is_counter('请回复这条新消息'))

    def test_managed_driver_guard(self):
        from unittest.mock import Mock
        import history_capture as hc
        with patch('vision.find',return_value=(11,12)),patch('win32api.GetLastInputInfo',return_value=12):
            d=hc.Driver(lambda:True,True)
            d.lease=Mock(target=(11,12))
            d.input=99
            d.check()
            d.lease.active.return_value=False
            with self.assertRaises(RuntimeError): d.check()

    def test_keeper_restores_after_disconnect(self):
        from unittest.mock import Mock
        import window_lease as w
        pipe=Mock()
        pipe.recv.side_effect=['lock',EOFError()]
        with patch('vision.find',return_value=(11,12)),patch.object(w,'saved_state',return_value=((),False,())),patch.object(w,'same',return_value=True),patch.object(w,'USER'),patch.object(w.g,'IsWindowEnabled',side_effect=[True,False]),patch.object(w,'fix_size'),patch.object(w,'restore') as restore:
            w.keeper(pipe,(11,12))
            restore.assert_called_once_with((11,12),((),False,()))

    def test_window_lifecycle(self):
        from unittest.mock import Mock
        from app import Desk, application, QWidget
        qt=application()
        root=QWidget()
        guard=Mock()
        desk=Desk(root,self.home/'guard',lease_factory=lambda:guard)
        try:
            desk.switch()
            self.assertTrue(desk.running)
            desk.view_wx.click()
            guard.show.assert_called_once()
            guard.pulse.return_value=False
            desk.tick()
            guard.close.assert_called_once()
            self.assertFalse(desk.running)
        finally:
            desk.store.db.close()
            root.close()
            root.deleteLater()

    def test_media_frames(self):
        from sample_ui import media_sample
        from chat_media import extract
        import cv2
        for dark in (True,False):
            for s in (1,1.5):
                img=cv2.resize(media_sample(dark),None,fx=s,fy=s)
                clips=extract(img,s)
                self.assertEqual([x.kind for x in clips],['图片'])
                self.assertTrue(all(x.box[0]>50*s for x in clips))
                self.assertTrue(all(x.data.startswith(b'\x89PNG') for x in clips))

    def test_media_storage(self):
        from sample_ui import media_sample
        img=media_sample()
        i=self.s.add('普通朋友',CATS[1])
        with patch('vision.recognize',return_value=[]):
            _,rows,pics=vision.messages(img,i,(0,0,560,520),True,scale=1)
            self.assertEqual(self.s.store_capture(i,rows,pics),(1,1))
            self.assertEqual(self.s.store_capture(i,rows,pics),(0,0))
            self.assertFalse(vision.messages(img,i,(0,0,560,520),False,scale=1)[2])
        for r in self.s.rows(i):
            item=self.s.linked_media(i,r['body'])
            self.assertTrue((self.s.directory(i)/item['path']).is_file())
        self.assertEqual(self.s.printable(i).read_text(encoding='utf8').count('<img '),1)
        ignore=self.s.add('忽略',CATS[-1])
        self.assertEqual(self.s.store_capture(ignore,rows,pics),(0,0))
        self.assertFalse(self.s.directory(ignore).exists())
        project=self.s.add('项目',CATS[0])
        from chat_media import Clip
        sticker=Clip('表情',pics[0].box,b'sticker')
        self.assertEqual(self.s.store_capture(project,[('',sticker.marker)],[sticker]),(0,0))
        self.assertFalse(self.s.rows(project))
        self.assertEqual(self.s.store_capture(project,rows,pics),(1,1))

    def test_media_history(self):
        import history_capture as hc
        from unittest.mock import Mock
        from sample_ui import media_sample
        d=Mock()
        image=media_sample()
        d.grab.return_value=image
        clips={}
        with patch('history_capture.visible',return_value=([('聊天',45)],'聊天',(0,0,560,520),61,1)),patch('vision.recognize',return_value=[]):
            rows,count,_=hc.collect('聊天',d,steps=1,media=clips)
        self.assertEqual(len(clips),1)
        self.assertEqual(len(rows),1)
        self.assertEqual(count,1)

    def test_media_ui(self):
        from app import Desk, application, QWidget
        from sample_ui import media_sample
        from chat_media import extract
        qt=application()
        root=QWidget()
        desk=Desk(root,self.home/'media',lease_factory=lambda:None)
        try:
            i=desk.store.add('测试会话')
            clips=extract(media_sample())
            desk.store.store_capture(i,[('',p.marker) for p in clips],clips)
            desk.refresh()
            self.assertEqual(len(desk.thumbnails),1)
            self.assertEqual(desk.entries.topLevelItemCount(),1)
            desk.entries.reveal(next(iter(desk.entries.rows)))
            with patch.object(desk,'preview_image') as view:
                desk.view(None)
                view.assert_called_once()
        finally:
            desk.store.db.close()
            root.close()
            root.deleteLater()

    def test_transfer_card_not_saved_as_image(self):
        import cv2
        import numpy as np
        from chat_media import extract, _is_transfer_card
        # Build a synthetic WeChat transfer card with gentle shading + text/footer detail.
        canvas = np.full((240, 420, 3), 245, dtype=np.uint8)
        for col in range(90, 320):
            t = (col - 90) / 230.0
            canvas[50:120, col] = (int(50 + 25 * t), int(148 + 20 * t), int(245 - 8 * t))
        canvas[120:145, 90:320] = (255, 255, 255)
        canvas[72:88, 130:250] = (255, 255, 255)
        canvas[94:102, 130:200] = (240, 240, 240)
        canvas[128:138, 102:165] = (140, 140, 140)
        crop = canvas[50:145, 90:320]
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        with patch('vision.recognize', return_value=[('￥100.00', 0.99, []), ('已收款', 0.98, []), ('微信转账', 0.99, [])]):
            self.assertTrue(_is_transfer_card(crop, hsv, 1))
            self.assertEqual(extract(canvas), [])
        with patch('vision.recognize', return_value=[('风景照片', 0.95, [])]):
            self.assertFalse(_is_transfer_card(crop, hsv, 1))

    def test_qt_navigation(self):
        from app import Desk, application, QWidget
        qt=application()
        root=QWidget()
        desk=Desk(root,self.home/'navigation')
        try:
            desk.demo()
            self.assertEqual(desk.tabs.count(),1)
            self.assertEqual(desk.tabs.tabText(0),'会话记录')
            desk.search.setText('小林')
            self.assertEqual(desk.list.topLevelItemCount(),1)
            self.assertIn('小林',desk.title.text())
            desk.query.setText('报价单')
            self.assertEqual(desk.entries.topLevelItemCount(),1)
            desk.search.clear()
            desk.list.reveal(next(k for k,row in desk.list.rows.items() if '展厅' in row.text(0)))
            self.assertEqual(desk.query.text(),'')
            self.assertEqual(desk.entries.topLevelItemCount(),3)
            desk.entries.setCurrentItem(desk.entries.topLevelItem(0))
            desk.done()
            self.assertEqual(desk.entries.topLevelItem(0).text(0),'完成')
        finally:
            desk.store.db.close()
            root.close()
            root.deleteLater()
