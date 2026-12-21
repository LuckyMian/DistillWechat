"""Render only synthetic data. Pass a PNG path to save a preview."""
import sys
import tempfile
from PySide6.QtCore import Qt
from app import application, QWidget, Desk

qt = application()
with tempfile.TemporaryDirectory() as home:
    root = QWidget()
    ui = Desk(root,home)
    ui.demo()
    root.resize(1180,760)
    root.setAttribute(Qt.WA_DontShowOnScreen)
    root.show()
    for index in range(ui.tabs.count()):
        ui.tabs.setCurrentIndex(index)
        qt.processEvents()
        print(ui.tabs.tabText(index),root.size(),ui.tabs.currentWidget().size())
    ui.tabs.setCurrentIndex(1)
    ui.tasks.setCurrentItem(ui.tasks.topLevelItem(0))
    qt.processEvents()
    if len(sys.argv)>1:
        assert root.grab().save(sys.argv[1])
    ui.store.db.close()
    root.close()
