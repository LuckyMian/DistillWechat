import tempfile
import unittest
from unittest.mock import Mock,patch

import autochat
import history_capture
import period_report
from categories import ALL_PROJECTS,NOTICE,PROJECTS
from ledger import Store


class GroupTests(unittest.TestCase):
    def test_visible_history_verified_without_name_ocr(self):
        import session_link as link
        from contextlib import nullcontext
        from sample_ui import synthetic
        root=Mock(NativeWindowHandle=11)
        name='二八儿'
        with patch.object(link.wx_access,'controls',return_value=nullcontext(root)),patch.object(
                link.wx_access,'title',return_value=name) as title,patch.object(link,'snapshot') as snap:
            snap.return_value=(None,[(name,None)],name)
            self.assertEqual(link.confirmed_chat(),(11,name))
            title.return_value='另一会话'
            self.assertIsNone(link.confirmed_chat())
            title.return_value=name
            snap.return_value=(None,[(name,None)]*2,name)
            self.assertIsNone(link.confirmed_chat())
        frame=synthetic(name,'测试',dark=True)
        chats=[(3,name,'普通私聊')]
        with patch('autochat.session_rows',return_value=[('旧会话',94)]),patch(
                'autochat.active',return_value=('旧会话',(307,81,872,494))):
            self.assertIsNone(autochat.monitor(frame,chats,'普通私聊',confirmed=name)[2])
        with patch('autochat.session_rows',return_value=[]),patch('autochat.active',return_value=('',None)):
            names,key,box,*_=autochat.monitor(frame,chats,'普通私聊',confirmed=name)
            self.assertEqual(autochat.resolve(names,key,chats),(3,'普通私聊'))
            self.assertIsNone(autochat.resolve(names,key,[(3,name,'不监控')]))
            self.assertLess(box[3],496)
            with patch('autochat.folded_view',return_value=True):
                self.assertFalse(autochat.monitor(frame,chats,'普通私聊',confirmed=name)[1])

    def test_single_digit_bubble_missed_by_page_detector(self):
        import numpy as np
        import vision
        area=np.full((160,400,3),30,np.uint8)
        area[50:86,59:100]=47
        with patch('vision.recognize',return_value=[]),patch('vision.engine') as engine:
            engine.return_value.text_rec.return_value=([('1 ',.91)],0)
            self.assertEqual(vision.bubble_rows(area,1),[('','1')])
            engine.return_value.text_rec.return_value=([('1 ',.42)],0)
            self.assertEqual(vision.bubble_rows(area,1),[])

    def test_link_partial_rows_bursts_and_local_filters(self):
        from app import Desk,QWidget,application
        from PySide6.QtCore import Qt,QPoint
        from PySide6.QtGui import QWheelEvent
        qt=application()
        root=QWidget()
        d=Desk(root,self.s.home/'scrolling')
        d.link.timer.stop()
        try:
            d.running=True
            names=[f'会话{n}' for n in reversed(range(15))]
            d.store.add('本地归档','重要私聊')
            d.cat_filter.setCurrentText('重要私聊')
            d.list.setFixedHeight(440)
            d.link.apply(names[:8],names[2])
            d.next=123
            d.link.apply(names[:8],names[2],position=((1,100),))
            self.assertEqual(d.next,0)
            d.next=123
            d.link.apply(names[:8],names[2],position=((1,100),))
            self.assertEqual(d.next,123)
            d.link.apply(names[:8],names[2],position=((1,55),))
            self.assertEqual(d.next,0)
            self.assertEqual([item.text(0) for item in d.list.rows.values()],names[:8])
            bar=d.list.verticalScrollBar()
            height=d.list.sizeHintForRow(0)
            with patch.object(d,'refresh',wraps=d.refresh) as refresh:
                d.link.apply(names[:8],names[2],.5)
                self.assertEqual(bar.value(),round(height/2))
                refresh.assert_not_called()
            serial=d.link.serial
            for n in range(4):
                pos=bar.value()
                event=QWheelEvent(QPoint(),QPoint(),QPoint(),QPoint(0,-120),Qt.NoButton,
                                  Qt.NoModifier,Qt.ScrollUpdate,False)
                qt.sendEvent(d.list.viewport(),event)
                self.assertGreater(bar.value(),pos)
            self.assertEqual(d.link.delta,-480)
            self.assertEqual(d.link.serial,serial)
            d.link.apply(names[2:10],names[2],.25)
            self.assertEqual(bar.value(),round(2.25*height))
            d.follow.setChecked(False)
            self.assertEqual([item.text(0) for item in d.list.rows.values()],['本地归档'])
            d.follow.setChecked(True)
            self.assertEqual(d.title.text(),names[2])
            d.link.apply(names[10:],names[11])
            self.assertEqual([item.text(0) for item in d.list.rows.values()],names[10:])
        finally:
            d.link.timer.stop()
            d.running=False
            d.store.db.close()
            root.close()
            root.deleteLater()

    def test_link_opens_only_stable_unique_row(self):
        import session_link as link
        from contextlib import nullcontext
        root=Mock(NativeWindowHandle=11)
        bounds,rect=Mock(top=115),Mock(top=100,bottom=160)
        before=(bounds,[('目标',rect)],'原聊天')
        after=(bounds,[('目标',rect)],'目标')
        with patch.object(link.vision,'find',return_value=(11,12)),patch.object(
                link.wx_access,'controls',return_value=nullcontext(root)),patch.object(
                link,'post') as send,patch.object(link.time,'sleep'),patch.object(link,'snapshot') as snap:
            snap.side_effect=[before,before,after]
            self.assertEqual(link.read_live('目标',0,lambda:True),(['目标'],'目标',.25))
            self.assertEqual(send.call_count,1)
            self.assertEqual(send.call_args.args[2:4],(rect,0))
            send.reset_mock()
            snap.side_effect=[(bounds,before[1]*2,'原聊天'),before,(bounds,[('目标',Mock(top=120))],'原聊天')]
            for _ in range(2):
                with self.assertRaises(RuntimeError): link.read_live('目标',0,lambda:True)
            send.assert_not_called()

    def test_linked_list_and_history(self):
        from app import Desk,QWidget,application
        from PySide6.QtCore import QEvent,Qt,QPoint
        from PySide6.QtGui import QWheelEvent
        qt=application()
        root=QWidget()
        d=Desk(root,self.s.home/'linked')
        d.link.timer.stop()
        try:
            d.running=True
            names=[f'会话{n:02}' for n in reversed(range(35))]
            d.link.apply(names[:12],names[2])
            self.assertEqual(d.title.text(),names[2])
            self.assertEqual(d.list.topLevelItem(0).text(0),names[0])
            self.assertFalse(d.link.key)
            d.link.apply(names[4:16],'')
            self.assertEqual(d.link.order,names[:16])
            self.assertEqual(d.title.text(),names[2])
            d.link.apply(names[:12],names[3])
            i=d.current
            d.unread={i}
            d.refresh(preserve=True)
            self.assertFalse(d.list.rows[str(i)].icon(0).isNull())
            d.store.ingest(i,[('甲',f'历史记录{n}') for n in range(60)],'窗口 OCR')
            d.details()
            d.entries.doItemsLayout()
            bar=d.entries.verticalScrollBar()
            bar.setValue(5)
            d.entries.topLevelItem(30).setSelected(True)
            d.details()
            self.assertEqual(bar.value(),5)
            bar.setValue(0)
            def wheel(table):
                event=QWheelEvent(QPoint(),QPoint(),QPoint(),QPoint(0,120),Qt.NoButton,
                                  Qt.NoModifier,Qt.ScrollUpdate,False)
                qt.sendEvent(table.viewport(),event)
            wheel(d.entries)
            self.assertEqual(d.link.older,i)
            wheel(d.list)
            self.assertEqual(d.link.delta,120)
            d.list.itemClicked.emit(d.list.topLevelItem(0),0)
            self.assertEqual(d.link.key,names[0])
            self.assertFalse(d.link.delta)
        finally:
            d.running=False
            d.store.db.close()
            root.close()
            root.deleteLater()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s=Store(tmp.name)
        self.addCleanup(self.s.db.close)

    def test_personal_group(self):
        from categories import FILTERS,CATS,matches
        self.assertIn('个人群',CATS)
        self.assertIn('个人群',FILTERS)
        self.assertFalse(matches('个人群',ALL_PROJECTS))
        i=self.s.add('同学群','个人群')
        self.assertEqual(self.s.chat(i)['domain'],'个人')
        self.s.category(i,'内部项目群')
        self.s.category(i,'个人群')
        self.assertEqual(self.s.chat(i)['domain'],'个人')
        self.s.ingest(i,'2026-12-22 09:00 甲：周末一起去爬山')
        self.assertTrue(period_report.records(self.s,'2026-12-22 00:00','2026-12-22 23:59','个人群','个人'))

    def test_image_observations(self):
        i=self.s.add('设计','内部项目群')
        body='[图片] 012345abcdef'
        self.s.ingest(i,'设计师：[图片]','列表摘要 · 未读标记 · 采集时间',stamp='2026-12-22 11:57:27')
        self.s.ingest(i,[('设计师',body,'2026-12-22 11:57')],'窗口 OCR')
        with patch('ledger.now',return_value='2026-12-22 12:02:17'):
            self.s.ingest(i,[('设计帅',body)],'窗口 OCR')
        self.assertEqual([(r['author'],r['stamp']) for r in self.s.rows(i)],[('设计师','2026-12-22 11:57')])
        self.s.ingest(i,[('设计师',body,'2026-12-22 11:59')],'窗口 OCR')
        self.assertEqual(len(self.s.rows(i)),2)

    def test_white_table_viewer_match(self):
        import cv2,numpy as np
        from project_images import document_match
        def table(seed):
            image=np.full((720,1100,3),255,np.uint8)
            rng=np.random.default_rng(seed)
            for y in range(0,720,80):
                cv2.line(image,(0,y),(1099,y),(0,0,0),2)
                text=''.join(rng.choice(list('ABCDEF0123456789'),14))
                cv2.putText(image,text,(250,y+52),0,1.3,(0,0,0),3)
            cv2.line(image,(210,0),(210,719),(0,0,0),2)
            frame=np.full((840,1102,3),36,np.uint8)
            frame[60:780,1:1101]=image
            return image,frame
        image,frame=table(1)
        small=cv2.resize(image,(220,144),interpolation=cv2.INTER_AREA)
        self.assertTrue(document_match(small,frame))
        self.assertIsNone(document_match(small,table(2)[1]))
        self.assertIsNone(document_match(small,np.full_like(frame,255)))

    def test_manual_image_upgrade_outside_projects(self):
        from app import application,Desk,QWidget
        from PySide6.QtWidgets import QPushButton
        from dataclasses import replace
        from chat_media import extract
        from sample_ui import media_sample
        qt=application()
        root=QWidget()
        d=Desk(root,self.s.home/'image')
        try:
            i=d.store.add('通知测试',NOTICE)
            clip=extract(media_sample())[0]
            d.store.store_capture(i,[('甲',clip.marker)],[clip])
            d.refresh()
            d.preview_image(d.store.linked_media(i,clip.marker))
            next(b for b in root.findChildren(QPushButton) if b.text()=='采集大图').click()
            d.work=lambda fn,finish,**kwargs:finish(fn())
            with patch('history_capture.Driver'),patch('project_images.capture_visible',
                    return_value=replace(clip,large=b'verified')) as capture,patch.object(d,'preview_image') as preview:
                d.tick()
                self.assertEqual(capture.call_args.args[1:],('通知测试',clip.marker))
                self.assertEqual(preview.call_args.args[0]['source'],'微信查看器大图')
            self.assertEqual(len(d.store.rows(i)),1)
            self.assertEqual(d.entries.topLevelItem(0).text(0),'大图')
        finally:
            d.store.db.close()
            root.close()
            root.deleteLater()

    def test_viewer_image(self):
        import cv2,numpy as np
        from chat_media import Clip
        from project_images import enlarged
        art=np.random.default_rng(2).integers(0,255,(150,240,3),dtype=np.uint8)
        art=cv2.GaussianBlur(art,(5,5),1)
        thumb=cv2.imencode('.png',art)[1].tobytes()
        view=np.zeros((600,900,3),dtype=np.uint8)
        view[70:520,90:810]=cv2.resize(art,(720,450))
        data=enlarged(thumb,view)
        self.assertTrue(data)
        self.assertIsNone(enlarged(thumb,np.zeros_like(view)))
        clip=Clip('图片',(0,0,240,150),thumb,data)
        i=self.s.add('设计','内部项目群')
        self.assertEqual(self.s.store_capture(i,[('',clip.marker)],[clip]),(1,1))
        f=self.s.linked_media(i,clip.marker)
        self.assertEqual((self.s.directory(i)/f['path']).read_bytes(),data)
        self.assertIn(clip.marker,self.s.large_markers(i))

    def test_project_image_checks_before_open_and_preserves_thumbnail(self):
        from chat_media import Clip
        import project_images
        driver=Mock(automatic=True,known_images=set(),retry_images={},missed_images=0)
        driver.target=(10,20)
        box=(0,0,300,200)
        from sample_ui import media_sample
        driver.grab.return_value=media_sample()
        clip=Clip('图片',(20,10,200,140),b'thumbnail')
        clips=[clip]
        with patch('autochat.scan',return_value=(['其他群'],'其他群',box)):
            project_images.upgrade(driver,'设计群',box,clips)
        driver.send.assert_not_called()
        self.assertEqual(clips,[clip])
        self.assertEqual(driver.missed_images,1)
        with patch('project_images.open_large',return_value=b'large') as opened:
            project_images.upgrade(driver,'设计群',box,clips)
            opened.assert_not_called()
            driver.automatic=False
            project_images.upgrade(driver,'设计群',box,clips)
            self.assertEqual(clips[0].large,b'large')
            self.assertEqual(clips[0].marker,clip.marker)
            project_images.upgrade(driver,'设计群',box,clips)
            opened.assert_called_once()

    def test_company_types(self):
        for cat in PROJECTS:
            i=self.s.add(cat,cat)
            if cat=='项目群': self.s.set_domain(i,'公司')
            self.assertEqual(self.s.chat(i)['domain'],'公司')
            self.s.ingest(i,'2026-12-22 09:00 甲：请修改入口颜色')
            self.assertIn('修改',self.s.rows(i)[0]['tags'])
            self.assertTrue(self.s.archive(i,'方案.txt',data=b'x'))
            self.assertIn('修改意见线索',self.s.report(i).read_text(encoding='utf-8-sig'))
        with self.s.db: self.s.db.execute("UPDATE chats SET folder='项目资料' WHERE id=?",(i,))
        self.s.category(i,'内部项目群')
        self.assertEqual(self.s.chat(i)['folder'],'项目资料')
        self.s.category(i,'外部项目群')
        n=self.s.add('全员群','项目群')
        self.s.ingest(n,'2026-12-22 10:00 人事：全体通知，周五培训改为线上')
        self.s.category(n,NOTICE)
        self.assertEqual(self.s.chat(n)['domain'],'公司')
        self.assertIn('通知',self.s.rows(n)[0]['tags'])
        self.assertNotIn('修改',self.s.rows(n)[0]['tags'])
        self.assertIn('公司通知汇总',self.s.report(n).read_text(encoding='utf-8-sig'))
        def query(cat,changes=True):
            return period_report.records(self.s,'2026-12-22 00:00','2026-12-22 23:59',cat,changes=changes)
        self.assertEqual(len(query(ALL_PROJECTS)),3)
        self.assertEqual(len(query('')),3)
        self.assertEqual(len(query(NOTICE)),0)
        self.assertEqual(len(query(NOTICE,False)),1)
        for cat in PROJECTS:
            self.assertEqual([r['会话'] for r in query(cat)],[cat])

    def test_folded_container(self):
        for name in ['折叠的群聊','折叠的群聊（12）','[3条] 折叠的群聊','展开置顶聊天','折叠的群…']:
            self.assertTrue(autochat.folded(name))
            self.assertEqual(autochat.sync(self.s,[name],name),0)
            self.assertIsNone(autochat.resolve([name],name,[(1,name,'项目群')]))
            self.assertIsNone(history_capture.point(([(name,12)],'',None,60,1),name))
            self.assertEqual(autochat.sidebar(None,(None,0,0,1,[]),[(name,20)],'',[],'项目群'),([],[]))
        self.assertFalse(autochat.folded('折叠屏设计群'))
        from sample_ui import synthetic
        frame=synthetic('工程群','不应采集')
        with patch('autochat.session_rows',return_value=[('折叠的群聊',94)]):
            self.assertEqual(autochat.scan(frame),([],'',None))
            self.assertEqual(autochat.monitor(frame,[(1,'工程群','项目群')],'普通私聊'),([],'',None,[],[]))
            driver=Mock()
            driver.grab.return_value=frame
            with self.assertRaisesRegex(RuntimeError,'折叠'),patch('vision.bubble_rows') as read:
                history_capture.collect('工程群',driver)
            read.assert_not_called()
            driver.send.assert_not_called()
        with patch('autochat.folded_view',return_value=True),patch('autochat.labels') as labels:
            self.assertEqual(autochat.scan(frame),([],'',None))
            labels.assert_not_called()

    def test_edit_keeps_scroll_and_nearest_chat(self):
        from app import Desk,QWidget,application
        qt=application()
        root=QWidget()
        desk=Desk(root,self.s.home/'scroll')
        try:
            ids=[desk.store.add(f'会话{i:02}','普通私聊') for i in range(50)]
            desk.list.setFixedHeight(200)
            desk.cat_filter.setCurrentText('普通私聊')
            desk.current=ids[32]
            desk.refresh()
            desk.list.doItemsLayout()
            bar=desk.list.verticalScrollBar()
            bar.setValue(30)
            self.assertEqual(bar.value(),30)
            desk.domain.setCurrentText('个人')
            desk.change_domain(None)
            self.assertEqual(bar.value(),30)
            desk.cat.setCurrentText('重要私聊')
            desk.change(None)
            self.assertEqual(desk.current,ids[33])
            self.assertEqual(bar.value(),30)
        finally:
            desk.store.db.close()
            root.close()
            root.deleteLater()

    def test_unlock(self):
        from app import Desk,QWidget,application
        from PySide6.QtWidgets import QComboBox
        import period_ui
        qt=application()
        root=QWidget()
        guards=[Mock(),Mock()]
        desk=Desk(root,self.s.home/'ui',lease_factory=Mock(side_effect=guards))
        try:
            i=desk.store.add('工程群','内部项目群')
            desk.store.add('通知',NOTICE)
            desk.cat_filter.setCurrentText(ALL_PROJECTS)
            desk.refresh()
            self.assertEqual(list(desk.list.rows),[str(i)])
            desk.cat_filter.boxes[NOTICE].click()
            self.assertEqual(len(desk.list.rows),2)
            desk.domain_filter.boxes['个人'].click()
            desk.domain_filter.boxes['公司'].click()
            self.assertFalse(desk.matches_filters(dict(cat=NOTICE,domain='未划分')))
            self.assertTrue(desk.matches_filters(dict(cat=NOTICE,domain='个人')))
            desk.domain_filter.boxes['全部归属'].click()
            self.assertFalse(desk.domain_filter.selected)
            desk.cat_filter.boxes[NOTICE].click()
            self.assertEqual(list(desk.list.rows),[str(i)])
            window=period_ui.choose(desk,True)
            fields=window.findChildren(QComboBox)
            self.assertIn('外部项目群',[fields[1].itemText(j) for j in range(fields[1].count())])
            self.assertEqual(fields[-1].count(),2)
            window.close()
            desk.switch()
            gen=desk.generation
            desk.requested=i
            desk.unlock.click()
            self.assertTrue(desk.running)
            self.assertIsNone(desk.lease)
            self.assertIsNone(desk.requested)
            self.assertNotEqual(gen,desk.generation)
            guards[0].close.assert_called_once()
            desk.work=lambda fn,finish,**kwargs:finish(fn())
            with patch('session_link.confirmed_chat',return_value=None),patch('vision.grab',return_value=object()),patch('autochat.monitor',
                    return_value=(['工程群'],'',None,[],[(i,'工程群')])),patch.object(desk,'backfill') as backfill:
                desk.tick()
                backfill.assert_not_called()
                self.assertIn(i,desk.unread)
            desk.unlock.click()
            self.assertIs(desk.lease,guards[1])
            desk.switch()
            guards[1].close.assert_called_once()
        finally:
            desk.store.db.close()
            root.close()
            root.deleteLater()
