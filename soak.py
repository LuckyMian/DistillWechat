"""Timed regression with synthetic frames only. Never calls Windows capture."""
from pathlib import Path
import time, tempfile, traceback
from app import application, QWidget
import sys
from sample_ui import synthetic
from app import Desk, CATS, vision, now

log=Path('stability.log')
def record(*args):
    with log.open('a',encoding='utf8') as f:
        print(now(),*args,file=f,flush=True)

def run():
    import wx_access
    wx_access.messages=lambda _: []
    wx_access.sessions=lambda: []
    qt=application()
    root=QWidget()
    with tempfile.TemporaryDirectory() as d:
        desk=Desk(root,Path(d)/'data',lease_factory=lambda:None)
        store=desk.store
        x=store.add('模拟项目','内部项目群')
        y=store.add('模拟忽略',CATS[-1])
        desk.refresh()
        desk.current=x
        folder=Path(d)/'input'
        folder.mkdir()
        desk.folder(str(folder))
        store.set('default',CATS[-1])
        desk.discover.setChecked(True)
        desk.delay.setCurrentText('5')
        errors=[]
        desk.error=lambda e:errors.append(repr(e))
        sys.excepthook=lambda t,e,b:errors.append(repr(e))
        desk.toggle.click()
        captures=0
        def fake(session=None):
            nonlocal captures
            captures+=1
            title=['模拟项目','模拟项目','模拟忽略','其他会话','其他会话','模拟项目'][captures%6]
            body=['首页标题字号改成20','首页标题已改好','按钮换成蓝色','按钮已改好'][captures//6%4]+'。轮次 '+str(captures//6) if title=='模拟项目' else '禁止写入'
            return synthetic(title,body)
        vision.grab=fake
        start=time.monotonic()
        last=-1
        record('start 7200 seconds')
        while time.monotonic()-start<7200:
            qt.processEvents()
            if errors: raise RuntimeError(errors)
            step=int((time.monotonic()-start)//60)
            if step!=last:
                last=step
                (folder/'example.txt').write_text(str(step))
                assert not store.rows(y)
                assert not store.db.execute("SELECT 1 FROM entries WHERE chat!=?",(x,)).fetchone()
                assert not store.db.execute("SELECT 1 FROM entries WHERE body LIKE '%禁止%'").fetchone()
                assert store.db.execute('PRAGMA quick_check').fetchone()[0]=='ok'
                record('minute',step,'board',desk.boards.group.topLevelItemCount(), 'queue',len(desk.boards.pending),'frames',captures,'entries',len(store.rows(x)),'assets',len(store.files(x)),'chats',store.db.execute('select count(*) from chats').fetchone()[0])
            time.sleep(.08)
        desk.switch()
        while desk.busy:
            qt.processEvents()
            time.sleep(.1)
        assert captures>=1000
        assert len(store.files(x))>=110
        assert len(store.rows(x))>=100
        assert store.db.execute("select count(*) from chats where name='其他会话'").fetchone()[0]==1
        assert store.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        record('PASS',captures,len(store.rows(x)),len(store.files(x)))
        store.db.close()
        root.close()
        root.deleteLater()
if __name__=='__main__':
    try: run()
    except Exception:
        record(traceback.format_exc())
        raise
