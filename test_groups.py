import tempfile
import unittest
from unittest.mock import Mock,patch

import autochat
import history_capture
import period_report
from categories import ALL_PROJECTS,NOTICE,PROJECTS
from ledger import Store


class GroupTests(unittest.TestCase):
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
        self.assertEqual(autochat.visible_names(['折叠的群聊'],'工程群',None),[])
        names=autochat.visible_names(['折叠的群聊'],'工程群',(1,2,3,4))
        self.assertEqual(names,['工程群'])
        self.assertEqual(autochat.sync(self.s,names,'工程群'),1)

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
            with patch('vision.grab',return_value=object()),patch('autochat.monitor',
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
