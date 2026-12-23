"""Qt presentation and interaction primitives for DistillWechat."""
from PySide6.QtCore import Qt, QRect, QSize
from PySide6.QtGui import QColor, QPainter, QPen, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QCheckBox, QComboBox, QLineEdit, QPlainTextEdit, QTabWidget, QDialog, QMenu, QWidgetAction,
    QTreeWidget, QTreeWidgetItem, QHeaderView, QSizePolicy, QSplitter,
    QScrollArea, QFrame, QMessageBox, QFileDialog, QStyledItemDelegate, QStyle,
)
from qt_material import apply_stylesheet
from ledger import CATS, DOMAINS
from categories import FILTERS

STYLE = """
QWidget {font: 14px "Microsoft YaHei UI"; color:#e2e8f1; letter-spacing:0px}
QWidget#panel {background:transparent} QWidget#desk {background:#10151e}
QWidget#card, QDialog {background:#192230; border-radius:14px}
QLabel, QCheckBox, QScrollArea, QScrollArea > QWidget > QWidget {background:transparent; border:none}
QLabel#brand {font-size:22px; font-weight:700; color:#58e2c1}
QLabel#heading {font-size:19px; font-weight:600}
QLabel#sub {font-size:13px; color:#9baec4}
QLabel#status {color:#58e2c1; background:#153c39; border-radius:14px; padding:5px 13px}
QPushButton, QLineEdit, QComboBox, QPlainTextEdit {
 background:#192230; border:1px solid #394658; border-radius:8px;
 padding:6px 11px; height:24px; min-height:21px; color:#dce6f2; text-transform:none}
QLineEdit, QPlainTextEdit {background:#121b27} QComboBox {padding-right:28px}
QPushButton:hover, QLineEdit:focus, QComboBox:hover {background:#28394a; border-color:#54ceb1}
QPushButton#primary {background:#45d5b1;color:#092922;border-color:#45d5b1}
QPushButton#primary:hover {background:#78e7c9}
QPushButton:disabled {color:#8796ab;background:#202a39}
QTabWidget::pane, QTabWidget QStackedWidget, QTabWidget QWidget#panel {border:none;background:#192230}
QTabBar::tab:top {height:34px;padding:2px 10px}
QTabBar::tab {background:#192230;color:#a6b6ca;border:none;border-bottom:3px solid #2b3748;padding:10px 15px;min-width:34px}
QTabBar::tab:selected {color:#5ce3c2;border-color:#48d7b5;font-weight:600}
QTabBar::tab:hover {background:#243644}
QTreeWidget {padding:0; background:#192230;border:none;outline:none;alternate-background-color:#1d2837}
QTreeWidget::item {height:40px;padding:0 6px;border:none}
QTreeWidget::item:hover {background:#28394d}
QTreeWidget::item:selected:focus, QTreeWidget::item:selected {selection-color:#a5ffe8;selection-background-color:#18453f;background:#18453f;color:#a5ffe8}
QHeaderView::section {background:#243041;color:#afc1d7;font-size:13px;height:36px;padding:0 6px;border:none}
QSplitter::handle {background:transparent}
QScrollBar:vertical {width:8px;background:transparent}
QScrollBar::handle:vertical {background:#44556a;border-radius:4px;min-height:30px}
"""

def application():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_stylesheet(app, theme='dark_teal.xml', extra={'density_scale':'-2'})
        app.setStyleSheet(app.styleSheet()+STYLE)
    return app


def panel(parent=None, horizontal=False, margin=0, card=False, stretch=0):
    widget = QWidget()
    widget.setObjectName('panel')
    if card:
        widget.setObjectName('card')
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(widget)
    layout.setContentsMargins(*([margin]*4))
    layout.setSpacing(8 if horizontal else 12)
    if parent:
        parent.addWidget(widget, stretch)
    layout.container = widget
    return layout


def label(layout, text, role='sub', stretch=0):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(role)
    if stretch:
        widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    layout.addWidget(widget, stretch)
    return widget


def button(layout, text, callback, primary=False):
    widget = QPushButton(text)
    if primary:
        widget.setObjectName('primary')
    widget.clicked.connect(lambda: callback())
    widget.setCursor(Qt.PointingHandCursor)
    layout.addWidget(widget)
    return widget


def combo(layout, values, value, callback=None):
    widget = QComboBox()
    widget.addItems(values)
    widget.setCurrentText(value)
    if callback:
        widget.activated.connect(callback)
    layout.addWidget(widget)
    return widget


class FilterOption(QCheckBox):
    def hitButton(self, pos):
        return self.rect().contains(pos)


class CheckFilter(QPushButton):
    def __init__(self, layout, title, options, refresh):
        super().__init__()
        self.title = title
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setStyleSheet('QPushButton {text-align:left; padding-right:22px}')
        menu = QMenu(self)
        menu.setStyleSheet('QMenu {background:#192230; border:1px solid #394658; padding:4px}'
                            'QCheckBox {padding:7px 12px; spacing:9px}'
                            'QCheckBox:hover {background:#28394a}')
        self.setMenu(menu)
        menu.aboutToShow.connect(lambda: menu.setMinimumWidth(self.width()))
        self.boxes = {}
        for name in (title,*options):
            action = QWidgetAction(menu)
            box = FilterOption(name)
            action.setDefaultWidget(box)
            menu.addAction(action)
            self.boxes[name] = box
            box.clicked.connect(lambda _, key=name: self._clicked(key,refresh))
        self.setCurrentIndex(0)
        layout.addWidget(self,1)

    def _clicked(self, name, refresh):
        self._select([key for key,box in self.boxes.items()
                      if name!=self.title and key!=self.title and box.isChecked()])
        refresh()

    def _select(self, values):
        self.selected = tuple(values)
        for key,box in self.boxes.items():
            box.setChecked(key in values or (not values and key==self.title))
        self.setText(self.currentText())
        self.setToolTip('、'.join(values) or self.title)

    def currentText(self):
        if len(self.selected)>1:
            return f'{self.title[2:]}已选 {len(self.selected)} 项'
        return self.selected[0] if self.selected else self.title

    def setCurrentText(self, name):
        if name in self.boxes:
            self._select([] if name==self.title else [name])

    def setCurrentIndex(self, index):
        self.setCurrentText(tuple(self.boxes)[index])


def dialog(parent, title):
    win = QDialog(parent)
    win.setWindowTitle(title)
    win.setAttribute(Qt.WA_DeleteOnClose)
    layout = QVBoxLayout(win)
    layout.setContentsMargins(20,20,20,20)
    layout.setSpacing(12)
    return win, layout


def confirm(title, message):
    return QMessageBox.question(QApplication.activeWindow(), title, message,
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes


def save_file(initialfile, defaultextension, parent=None):
    return QFileDialog.getSaveFileName(parent or QApplication.activeWindow(),
        '另存为', initialfile, f'文件 (*{defaultextension})')[0]


class Badge(QStyledItemDelegate):
    colors = {'不监控':'#9eaebf','重要私聊':'#ffbf77','项目群':'#b5baff',
              '内部项目群':'#b5baff','外部项目群':'#f0b9f2','公司通知群':'#74caf6','风险':'#ff938b','催办':'#ffbf77','普通私聊':'#a2b7cf'}

    def paint(self, painter, option, index):
        text = index.data()
        if not text:
            return super().paint(painter, option, index)
        painter.save()
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, QColor('#18453f'))
        color = QColor(self.colors.get(text.split('、')[0], '#62dcbf'))
        font = option.font
        font.setPixelSize(12)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        rect = option.rect.adjusted(6, 8, -4, -8)
        rect.setWidth(min(rect.width(), metrics.horizontalAdvance(text)+16))
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        background = QColor(color)
        background.setAlpha(28)
        painter.setBrush(background)
        painter.drawRoundedRect(rect,6,6)
        painter.setPen(color)
        painter.drawText(rect, Qt.AlignCenter, metrics.elidedText(text,Qt.ElideRight,rect.width()-8))
        painter.restore()


class Table(QTreeWidget):
    def __init__(self, layout, columns, stretch=-1):
        super().__init__()
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setHeaderLabels([name for name, width in columns])
        self.header().setStretchLastSection(False)
        for index, (name, width) in enumerate(columns):
            self.setColumnWidth(index, width)
            if name.startswith('分类') or name=='事项':
                self.setItemDelegateForColumn(index, Badge(self))
        self.header().setSectionResizeMode(stretch % len(columns), QHeaderView.Stretch)
        self.header().setMinimumSectionSize(62)
        self.setMinimumWidth(100)
        layout.addWidget(self, 1)
        self.rows = {}

    def clear(self):
        self.rows.clear()
        super().clear()

    def append(self, values, iid=None):
        item = QTreeWidgetItem(self, [str(v) for v in values])
        item.setData(0, Qt.UserRole, iid)
        self.rows[iid] = item
        for col, value in enumerate(values):
            item.setToolTip(col, str(value))
        return item

    def selected_id(self):
        items = self.selectedItems()
        return items[0].data(0, Qt.UserRole) if items else None

    def reveal(self, key):
        item = self.rows[key]
        self.setCurrentItem(item)
        self.scrollToItem(item)


class SessionTable(Table):
    # The visible WeChat page can be shorter than our viewport. Let its
    # first row reach the top even before we've seen any subsequent pages.
    linked=False

    def updateGeometries(self):
        bar=self.verticalScrollBar()
        value=bar.value()
        super().updateGeometries()
        if self.linked and self.topLevelItemCount():
            bar.setMaximum(self.sizeHintForRow(0)*self.topLevelItemCount())
            bar.setValue(value)


class Regions(QLabel):
    def __init__(self, img, message):
        super().__init__()
        self.message = message
        h,w = img.shape[:2]
        screen = self.screen().availableGeometry()
        self.scale_factor = min(1,(screen.width()-100)/w,(screen.height()-220)/h)
        image = QImage(img.copy().tobytes(),w,h,w*3,QImage.Format_BGR888).copy()
        self.setPixmap(QPixmap.fromImage(image).scaled(int(w*self.scale_factor),
            int(h*self.scale_factor),Qt.IgnoreAspectRatio,Qt.SmoothTransformation))
        self.setFixedSize(self.pixmap().size())
        self.setCursor(Qt.CrossCursor)
        self.reset()

    def reset(self):
        self.boxes = []
        self.rectangles = []
        self.drag = None
        self.message.setText('第 1 步   拖框选中完整聊天标题，避开图标。')
        self.update()

    def mousePressEvent(self, event):
        if len(self.boxes)<2:
            self.drag = QRect(event.position().toPoint(), event.position().toPoint())

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            self.drag.setBottomRight(event.position().toPoint())
            self.update()

    def mouseReleaseEvent(self, event):
        if self.drag is None:
            return
        self.mouseMoveEvent(event)
        r = self.drag.normalized().intersected(self.rect())
        self.drag = None
        self.update()
        if r.width()<25 or r.height()<14:
            return
        self.rectangles.append(r)
        self.boxes.append([int(v/self.scale_factor) for v in
                           (r.left(),r.top(),r.right()+1,r.bottom()+1)])
        self.message.setText('第 2 步   拖框选中消息区，避开输入框。'
                             if len(self.boxes)==1 else '请检查两个区域并确认绑定。')

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(QPen(QColor('#48d7b5'),3))
        for rect in self.rectangles+[self.drag]:
            if rect is not None:
                painter.drawRect(rect.normalized())
        painter.end()


def check(layout, text, checked, callback=None):
    widget = QCheckBox(text)
    widget.setChecked(checked)
    if callback:
        widget.clicked.connect(lambda: callback())
    layout.addWidget(widget)
    return widget


def build_ui(d):
    root = d.root
    root.setObjectName('desk')
    root.setWindowTitle('DistillWechat   /   微信会话整理')
    screen = root.screen().availableGeometry()
    root.resize(min(1280,screen.width()-36), min(820,screen.height()-48))
    outer = QVBoxLayout(root)
    outer.setContentsMargins(18,12,18,10)
    outer.setSpacing(14)
    bar = d.toolbar = panel(outer, True)
    label(bar,'DistillWechat','brand')
    d.account_button = QPushButton('切换账号')
    bar.addWidget(d.account_button)
    d.account_button.hide()
    bar.addStretch()
    d.dafeiyu_button = button(bar,'🐟 大肥鱼',lambda:d.dafeiyu.open())
    d.dafeiyu_button.setToolTip('打开大肥鱼专属私聊窗口（你的私人 AI 伙伴与助手，支持主动私聊与长期记忆）')
    d.dedup=button(bar,'一键去重',d.scan_duplicates)
    d.dedup.setToolTip('扫描当前账号全部本地聊天记录，折叠重复采集的正文，保留原始记录。')
    d.state = label(bar,'●  已暂停','status')
    d.view_wx = button(bar,'查看微信',lambda:d.lease and d.lease.show())
    d.view_wx.setEnabled(False)
    d.unlock = button(bar,'解锁微信',d.toggle_control)
    d.unlock.setEnabled(False)
    d.unlock.setToolTip('解锁后可双向联动。恢复接管将锁定微信并自动切换会话。')
    d.toggle = button(bar,'开始监控',lambda:d.switch(linked=True),True)

    split = d.split = QSplitter()
    split.setChildrenCollapsible(False)
    split.setHandleWidth(14)
    outer.addWidget(split,1)
    side = panel(margin=14,card=True)
    main = panel(margin=16,card=True)
    split.addWidget(side.parentWidget())
    split.addWidget(main.parentWidget())
    split.setSizes([350,870])
    split.setStretchFactor(1,1)
    top = panel(side,True)
    label(top,'会话','heading')
    top.addStretch()
    button(top,'识别微信',d.scan_list,True)
    button(top,'添加',d.add)
    d.search = QLineEdit()
    d.search.setPlaceholderText('搜索会话名称或分类')
    d.search.setClearButtonEnabled(True)
    search_row=panel(side,True)
    search_row.addWidget(d.search,1)
    d.follow=QCheckBox('微信顺序')
    d.follow.setChecked(True)
    d.follow.setToolTip('按微信顺序显示会话。取消勾选或搜索时可查看和筛选全部本地会话。')
    search_row.addWidget(d.follow)
    filters = panel(side,True)
    d.cat_filter = CheckFilter(filters,'全部分类',FILTERS,d.refresh)
    d.domain_filter = CheckFilter(filters,'全部归属',DOMAINS,d.refresh)
    d.list = SessionTable(side,[('名称',160),('分类  ▾',104),('归属 ▾',70)],0)
    d.list.setVerticalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
    d.list.itemSelectionChanged.connect(d.select)
    d.list.itemClicked.connect(d.category_menu)
    d.search.textChanged.connect(lambda: d.link.view_changed())
    d.follow.toggled.connect(lambda: d.link.view_changed())
    label(side,'新增会话默认分类与归属')
    defaults = panel(side,True)
    d.default = combo(defaults,CATS,d.store.pref('default',CATS[1]),
                      lambda _:d.store.set('default',d.default.currentText()))
    d.default_domain = combo(defaults,DOMAINS,d.store.pref('default_domain',DOMAINS[0]),
                             lambda _:d.store.set('default_domain',d.default_domain.currentText()))
    import period_ui
    import learning_ui
    documents=panel(side,True)
    button(documents,'今日聊天文档 · DeepSeek',lambda:period_ui.choose(d),True)
    button(documents,'学习窗口',lambda:learning_ui.open_chat(d))

    heading = panel(main,True)
    d.title = label(heading,'','heading',1)
    button(heading,'整理文档',d.report)
    import os
    button(heading,'打印预览',lambda:os.startfile(d.store.printable(d.need())))
    d.cat = combo(heading,CATS,'',d.change)
    d.domain = combo(heading,DOMAINS,'',d.change_domain)
    d.tabs = QTabWidget()
    main.addWidget(d.tabs,1)
    pages = []
    for name in ['会话记录','全部待办','图片与附件','窗口采集','本地 AI','诊断']:
        page = panel()
        page.setContentsMargins(0,14,0,0)
        widget = page.parentWidget()
        if name in ('窗口采集','本地 AI','诊断'):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidget(widget)
            widget = scroll
        d.tabs.addTab(widget,name)
        pages.append(page)
    log,tasks,assets,capture,ai,debug = pages
    actions = panel(log,True)
    button(actions,'录入 / 粘贴',d.paste,True)
    button(actions,'导入 TXT',d.load)
    button(actions,'补采历史',d.request_history)

    button(actions,'完成 / 恢复',d.done)
    button(actions,'删除记录',d.remove)
    d.query = QLineEdit()
    d.query.setPlaceholderText('搜索记录')
    d.query.setClearButtonEnabled(True)
    d.query.textChanged.connect(d.details)
    actions.addWidget(d.query,1)
    label(log,'点「替我处理」和助手对话  ·  Ctrl / Shift 多选消息  ·  分组为微信时间线索，采为采集时间')
    d.entries = Table(log,[('状态',66),('时间',166),('发言人',90),('分类',94),('时间线索',100),('内容',220)])
    d.entries.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
    d.entries.setIconSize(QSize(42,30))
    d.entries.setToolTip('联动时滚到顶部继续上翻，可读取微信当前聊天的更早消息')
    d.entries.itemDoubleClicked.connect(d.view)
    actions = panel(tasks,True)
    button(actions,'完成所选',d.done,True)
    button(actions,'导出汇总',d.export)
    from task_filter import TaskReview
    d.task_review = TaskReview(d)
    button(actions,'DeepSeek 分析待办',d.task_review.start).setToolTip(
        '使用 DeepSeek 分析待办候选，过滤闲聊和已取消事项，保留人工标记和原文')
    actions.addStretch()
    d.auto_review = QCheckBox('每 30 分钟')
    d.auto_review.setToolTip('仅监控期间定时用 DeepSeek 自动分析新增待办候选')
    d.auto_review.setChecked(d.store.pref('auto_review','1')=='1')
    d.auto_review.toggled.connect(lambda on: d.store.set('auto_review',str(int(on))))
    actions.addWidget(d.auto_review)
    d.show_all = QCheckBox('含已过滤')
    d.show_all.toggled.connect(d.refresh_tasks)
    actions.addWidget(d.show_all)
    d.tasks = Table(tasks,[('会话',158),('发言人',95),('事项',108),('时间线索',110),('内容',250)])
    d.tasks.itemDoubleClicked.connect(d.view)
    actions = panel(assets,True)
    button(actions,'归档图片 / 文件',d.attach,True)
    button(actions,'绑定专用目录',d.watch)
    button(actions,'解除绑定',lambda:d.folder(''))
    button(actions,'打开目录',d.open_folder)
    button(actions,'预览',d.view_asset)
    actions.addStretch()
    d.watchnote = label(assets,'')
    d.watchnote.setWordWrap(True)
    d.assets = Table(assets,[('归档时间',165),('来源',138),('文件',320)])

    d.assets.itemDoubleClicked.connect(d.view_asset)
    label(capture,'自动识别微信会话','heading')
    label(capture,'接管时自动切换可能标为已读。点「解锁微信」可自己操作，仍采集当前可见消息。\n手动点「恢复接管」可重新开启自动切换和补采。暂停监控将停止采集。')
    d.discover = check(capture,'启动时自动识别，监控时自动添加新会话（关闭后仅使用手动框选）',
                       d.store.pref('auto_list','1')=='1',d.discovery_setting)
    d.patrol = check(capture,'没有新消息时逐个补采可见会话（每个会话一次）',False,d.patrol_changed)
    d.pics = check(capture,'提取图片（项目群接管或补采时尝试打开并保存大图，未核实时保留快照）',
                   d.store.pref('preview','1')=='1',d.picture_setting)
    a = panel(capture,True)
    for key,attr,title,values,default in [
        ('seconds','delay','采集间隔（秒）',['2','3','5','10','20','30','60'],'2'),
        ('depth','depth','补采上翻次数',['0','3','6','12','24'],'6')]:
        label(a,title)
        widget = combo(a,values,d.store.pref(key,default))
        widget.textActivated.connect(lambda value,k=key:d.store.set(k,value))
        setattr(d,attr,widget)
    a.addStretch()
    a = panel(capture,True)
    button(a,'识别微信',d.scan_list,True)
    button(a,'高级：手动框选',d.calibrate)
    button(a,'清除手动设置',lambda:d.bind_conf(''))
    a.addStretch()
    d.bound = label(capture,'')
    label(capture,'文字识别可能误读、拆行或漏读，约定与截止时间请核对。')
    capture.addStretch()

    label(ai,'本地模型整理','heading')
    label(ai,'仅连接本机 127.0.0.1 的 Ollama 服务，请使用已下载的离线模型。\n摘要读取所选会话最近 60 条，生成后会写入整理文档，请核对原文。')
    a = panel(ai,True)
    label(a,'模型名称')
    d.model = QLineEdit(d.store.pref('model'))
    a.addWidget(d.model,1)
    button(a,'保存设置',d.save_model)
    button(a,'生成当前摘要',d.summary,True)
    import project_ui
    button(ai,'项目分析与历史问答',lambda:project_ui.choose(d))
    button(ai,'公司项目群 · 修改意见汇总',lambda:period_ui.choose(d,True),True)
    d.filter = check(ai,'自动用视觉模型筛选项目预览图（需保存设置，模型失败时不保存该图）',
                     d.store.pref('filter')=='1')
    d.ai_text = QPlainTextEdit()
    d.ai_text.setReadOnly(True)
    ai.addWidget(d.ai_text,1)
    a = panel(debug,True)
    import vision
    button(a,'检测微信窗口',lambda:d.work(vision.find,lambda _:d.status('已核验微信进程、窗口类和句柄')),True)
    button(a,'单帧统计',d.check_frame)
    button(a,'离线自检',d.check_offline)
    button(a,'打开数据目录',lambda:os.startfile(d.store.home))
    button(a,'载入示例',d.demo)
    a = panel(debug,True)
    button(a,'使用说明',d.guide)
    button(a,'气泡与 OCR 预览',lambda:project_ui.preview(d))
    button(a,'备份到 ZIP',d.backup)
    button(a,'移除所选会话',d.forget)
    a.addStretch()
    label(debug,'诊断日志仅在本次运行中保留，不记录聊天正文。数据目录包含明文记录和附件。')
    d.console = QPlainTextEdit()
    d.console.setReadOnly(True)
    d.console.setMaximumBlockCount(300)
    debug.addWidget(d.console,1)
    bottom = panel(outer,True)
    d.note = label(bottom,'','sub',1)
    label(bottom,'本地存储  ·  离线 OCR')
