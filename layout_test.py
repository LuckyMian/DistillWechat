from app import *
with tempfile.TemporaryDirectory() as d:
    ctypes.windll.user32.SetProcessDPIAware()
    root=tk.Tk()
    root.withdraw()
    ui=Desk(root,d)
    ui.demo()
    root.update_idletasks()
    print(root.winfo_screenwidth(),root.winfo_screenheight(),root.tk.call('tk','scaling'))
    for frame in ui.pages:
        print([(c.winfo_reqwidth(),c.winfo_reqheight()) for c in frame.winfo_children()])
    print(ui.list.winfo_reqwidth(),ui.list.winfo_reqheight())
    ui.store.db.close()
    root.destroy()
