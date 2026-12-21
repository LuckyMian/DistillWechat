"""Timed regression with synthetic frames only. Never calls Windows capture."""
from pathlib import Path
import time, tempfile, json, traceback, os, sqlite3
import tkinter as tk
from PIL import Image, ImageDraw, ImageFont
import numpy as np
from app import Desk, CATS, vision, now

log=Path('stability.log')
def record(*args):
    with log.open('a',encoding='utf8') as f:
        print(now(),*args,file=f,flush=True)

def run():
    root=tk.Tk()
    root.withdraw()
    with tempfile.TemporaryDirectory() as d:
        desk=Desk(root,Path(d)/'data')
        store=desk.store
        x=store.add('模拟项目',CATS[0])
        y=store.add('模拟忽略',CATS[-1])
        desk.refresh()
        desk.current=x
        folder=Path(d)/'input'
        folder.mkdir()
        desk.folder(str(folder))
        cfg=dict(head=[0,0,280,76],body=[0,80,640,300],size=[640,300],token='模拟项目')
        desk.bind_conf(json.dumps(cfg))
        desk.discover.set(True)
        desk.delay.set('5')
        errors=[]
        desk.error=lambda e:errors.append(repr(e))
        root.report_callback_exception=lambda t,e,b:errors.append(repr(e))
        desk.toggle.invoke()
        captures=0
        font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',28)
        def fake():
            nonlocal captures
            captures+=1
            image=Image.new('RGB',(640,300),'white')
            draw=ImageDraw.Draw(image)
            title=['模拟项目','模拟项目','模拟忽略','其他会话','其他会话','模拟项目'][captures%6]
            draw.text((20,15),title,font=font,fill='black')
            body='请明天提交修改方案 '+str(captures//6) if title=='模拟项目' else '禁止写入'
            draw.text((20,115),body,font=font,fill='black')
            return np.array(image)[:,:,::-1].copy()
        vision.grab=fake
        start=time.monotonic()
        last=-1
        record('start 7200 seconds')
        while time.monotonic()-start<7200:
            root.update()
            if errors: raise RuntimeError(errors)
            step=int((time.monotonic()-start)//60)
            if step!=last:
                last=step
                (folder/'example.txt').write_text(str(step))
                assert not store.rows(y)
                assert not store.db.execute("SELECT 1 FROM entries WHERE chat!=?",(x,)).fetchone()
                assert not store.db.execute("SELECT 1 FROM entries WHERE body LIKE '%禁止%'").fetchone()
                assert store.db.execute('PRAGMA quick_check').fetchone()[0]=='ok'
                record('minute',step,'frames',captures,'entries',len(store.rows(x)),'assets',len(store.files(x)),'chats',store.db.execute('select count(*) from chats').fetchone()[0])
            time.sleep(.08)
        desk.switch()
        while desk.busy:
            root.update()
            time.sleep(.1)
        assert captures>=1000
        assert len(store.files(x))>=110
        assert len(store.rows(x))>=100
        assert store.db.execute("select count(*) from chats where name='其他会话'").fetchone()[0]==1
        assert store.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        record('PASS',captures,len(store.rows(x)),len(store.files(x)))
        store.db.close()
        root.destroy()
try: run()
except Exception:
    record(traceback.format_exc())
    raise
