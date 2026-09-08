# action_list_manager.py
import os
import sys
import json
import shutil
import subprocess
import threading
import glob
import AppKit
import Foundation
import objc
from config import ASSETS_DIR, BASE_DIR

# ---------- 辅助函数 ----------
def get_action_frames_count(action_path):
    action_dir = os.path.join(action_path, "action")
    if not os.path.isdir(action_dir):
        return 0
    count = 0
    for f in os.listdir(action_dir):
        if f.startswith("frame_") and f.endswith(".png"):
            count += 1
    return count

def generate_thumbnail(video_path, thumb_path, size=120):
    cmd = [
        "ffmpeg", "-y", "-i", video_path,
        "-vframes", "1",
        "-vf", f"scale={size}:{size}:force_original_aspect_ratio=increase,crop={size}:{size}",
        "-f", "image2", thumb_path
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True)
        return True
    except Exception:
        return False

def load_gen_config(action_dir):
    config_path = os.path.join(action_dir, "generate_config.json")
    if os.path.exists(config_path):
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_gen_config(action_dir, config):
    config_path = os.path.join(action_dir, "generate_config.json")
    with open(config_path, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)

EXCLUDE_NAMES = {"photo.png", "persona.txt", "sequences.json", "sequence.txt", ".DS_Store", "sessions"}


# ============== 自定义行视图 ==============
class ActionTableCellView(AppKit.NSTableCellView):
    def initWithFrame_(self, frame):
        self = objc.super(ActionTableCellView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.action_name = None
        self.pet_system = None
        self.window_ref = None
        self._build_static_ui()
        return self

    def _build_static_ui(self):
        card_height = 220
        card_width = 1200
        self.card = AppKit.NSBox.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, card_width, card_height))
        self.card.setTitlePosition_(AppKit.NSNoTitle)
        self.card.setBoxType_(AppKit.NSBoxCustom)
        self.card.setBorderColor_(AppKit.NSColor.gridColor())
        self.card.setBorderWidth_(1)
        self.card.setCornerRadius_(8)
        self.card.setAutoresizingMask_(AppKit.NSViewWidthSizable)
        self.addSubview_(self.card)

        self.content_view = AppKit.NSView.alloc().initWithFrame_(self.card.bounds())
        self.card.setContentView_(self.content_view)

        padding = 10
        img_w, img_h = 80, 80
        gap = 20
        label_h = 16
        font_size_title = 16  # 名称字号加大
        btn_h = 22
        btn_w = 80

        # ----- 第一行：名称、帧数、状态（增加顶部间距到 20）-----
        row1_y = card_height - 20 - 20  # 顶部留 20px
        info_x = padding

        self.name_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(info_x, row1_y, 200, 22))
        self.name_label.setBezeled_(False);
        self.name_label.setDrawsBackground_(False);
        self.name_label.setEditable_(False)
        self.name_label.setFont_(AppKit.NSFont.boldSystemFontOfSize_(font_size_title))  # 加粗
        self.content_view.addSubview_(self.name_label)

        self.frame_count_label = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(info_x + 210, row1_y, 120, 20))
        self.frame_count_label.setBezeled_(False);
        self.frame_count_label.setDrawsBackground_(False);
        self.frame_count_label.setEditable_(False)
        self.frame_count_label.setFont_(AppKit.NSFont.systemFontOfSize_(13))
        self.content_view.addSubview_(self.frame_count_label)

        self.status_dot = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(info_x + 340, row1_y + 5, 12, 12))
        self.status_dot.setWantsLayer_(True)
        self.status_dot.layer().setCornerRadius_(6)
        self.content_view.addSubview_(self.status_dot)

        self.state_label = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(info_x + 358, row1_y, 60, 20))
        self.state_label.setBezeled_(False);
        self.state_label.setDrawsBackground_(False);
        self.state_label.setEditable_(False)
        self.state_label.setFont_(AppKit.NSFont.systemFontOfSize_(13))
        self.content_view.addSubview_(self.state_label)

        # ----- 第二行左侧：缩略图 -----
        thumb_top = row1_y - 40 - img_h  # 增加标题与第一行间距
        thumb_label_top = thumb_top - label_h - 2

        # 视频
        self.video_label = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(info_x, thumb_label_top, img_w, label_h))
        self.video_label.setStringValue_("视频");
        self.video_label.setBezeled_(False);
        self.video_label.setDrawsBackground_(False);
        self.video_label.setEditable_(False)
        self.video_label.setFont_(AppKit.NSFont.systemFontOfSize_(10));
        self.video_label.setAlignment_(AppKit.NSTextAlignmentCenter)
        self.content_view.addSubview_(self.video_label)

        self.video_view = AppKit.NSImageView.alloc().initWithFrame_(
            Foundation.NSMakeRect(info_x, thumb_top, img_w, img_h))
        self.video_view.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
        self.content_view.addSubview_(self.video_view)

        first_x = info_x + img_w + gap
        self.first_label = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(first_x, thumb_label_top, img_w, label_h))
        self.first_label.setStringValue_("首帧");
        self.first_label.setBezeled_(False);
        self.first_label.setDrawsBackground_(False);
        self.first_label.setEditable_(False)
        self.first_label.setFont_(AppKit.NSFont.systemFontOfSize_(10));
        self.first_label.setAlignment_(AppKit.NSTextAlignmentCenter)
        self.content_view.addSubview_(self.first_label)

        self.first_view = AppKit.NSImageView.alloc().initWithFrame_(
            Foundation.NSMakeRect(first_x, thumb_top, img_w, img_h))
        self.first_view.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
        self.content_view.addSubview_(self.first_view)

        last_x = first_x + img_w + gap
        self.last_label = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(last_x, thumb_label_top, img_w, label_h))
        self.last_label.setStringValue_("尾帧");
        self.last_label.setBezeled_(False);
        self.last_label.setDrawsBackground_(False);
        self.last_label.setEditable_(False)
        self.last_label.setFont_(AppKit.NSFont.systemFontOfSize_(10));
        self.last_label.setAlignment_(AppKit.NSTextAlignmentCenter)
        self.content_view.addSubview_(self.last_label)

        self.last_view = AppKit.NSImageView.alloc().initWithFrame_(
            Foundation.NSMakeRect(last_x, thumb_top, img_w, img_h))
        self.last_view.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
        self.content_view.addSubview_(self.last_view)

        # ----- 第二行右侧：背景色、参数（增大间距）-----
        right_x = last_x + img_w + 30
        bg_row_y = thumb_top + img_h - 10  # 背景色行 Y 坐标
        self.bg_title = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(right_x, bg_row_y, 50, 16))
        self.bg_title.setStringValue_("背景色：");
        self.bg_title.setBezeled_(False);
        self.bg_title.setDrawsBackground_(False);
        self.bg_title.setEditable_(False)
        self.content_view.addSubview_(self.bg_title)
        self.bg_container = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(right_x + 52, bg_row_y, 500, 16))
        self.content_view.addSubview_(self.bg_container)

        # 参数行：与背景色底部间距增大到 15px
        param_y = bg_row_y - 35  # 原来 -25，现 -35 增加间距
        self.param_view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(right_x, param_y, 600, 20))
        self.content_view.addSubview_(self.param_view)

        # ----- 最下行按钮 -----
        btn_y = padding
        self.video_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(info_x, btn_y, img_w, btn_h))
        self.video_btn.setTitle_("查看");
        self.video_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        self.video_btn.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        self.video_btn.setTarget_(self);
        self.video_btn.setAction_("playVideo:")
        self.content_view.addSubview_(self.video_btn)

        self.first_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(first_x, btn_y, img_w, btn_h))
        self.first_btn.setTitle_("查看");
        self.first_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        self.first_btn.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        self.first_btn.setTarget_(self);
        self.first_btn.setAction_("openFilePreview:")
        self.content_view.addSubview_(self.first_btn)

        self.last_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(last_x, btn_y, img_w, btn_h))
        self.last_btn.setTitle_("查看");
        self.last_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        self.last_btn.setFont_(AppKit.NSFont.systemFontOfSize_(10))
        self.last_btn.setTarget_(self);
        self.last_btn.setAction_("openFilePreview:")
        self.content_view.addSubview_(self.last_btn)

        btn_start_x = last_x + img_w + gap
        self.upload_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(btn_start_x, btn_y, btn_w, btn_h))
        self.upload_btn.setTitle_("上传视频");
        self.upload_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        self.upload_btn.setTarget_(self);
        self.upload_btn.setAction_("uploadVideoAction:")
        self.content_view.addSubview_(self.upload_btn)

        self.gen_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(btn_start_x + btn_w + 10, btn_y, btn_w, btn_h))
        self.gen_btn.setTitle_("生成序列");
        self.gen_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        self.gen_btn.setTarget_(self);
        self.gen_btn.setAction_("generateFramesAction:")
        self.content_view.addSubview_(self.gen_btn)

        self.view_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(btn_start_x + (btn_w + 10) * 2, btn_y, btn_w, btn_h))
        self.view_btn.setTitle_("打开文件夹");
        self.view_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        self.view_btn.setTarget_(self);
        self.view_btn.setAction_("viewActionFolder:")
        self.content_view.addSubview_(self.view_btn)

        self.rename_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(btn_start_x + (btn_w + 10) * 3, btn_y, btn_w, btn_h))
        self.rename_btn.setTitle_("重命名");
        self.rename_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        self.rename_btn.setTarget_(self);
        self.rename_btn.setAction_("renameAction:")
        self.content_view.addSubview_(self.rename_btn)

        self.del_btn = AppKit.NSButton.alloc().initWithFrame_(
            Foundation.NSMakeRect(btn_start_x + (btn_w + 10) * 4, btn_y, btn_w, btn_h))
        self.del_btn.setTitle_("删除");
        self.del_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        self.del_btn.setTarget_(self);
        self.del_btn.setAction_("deleteAction:")
        self.content_view.addSubview_(self.del_btn)


    def configureWithActionName_petSystem_window_(self, action_name, pet_system, window):
        self.action_name = action_name
        self.pet_system = pet_system
        self.window_ref = window
        self._refresh_info()
        threading.Thread(target=self._load_images, daemon=True).start()

    def _refresh_info(self):
        pet_dir = os.path.join(ASSETS_DIR, self.pet_system)
        action_dir = os.path.join(pet_dir, self.action_name)
        frame_count = get_action_frames_count(action_dir)
        gen_config = load_gen_config(action_dir)

        self.name_label.setStringValue_(f"名称：{self.action_name}")
        self.frame_count_label.setStringValue_(f"帧数：{frame_count}" if frame_count > 0 else "无帧")

        valid = frame_count >= 2
        green = AppKit.NSColor.greenColor().CGColor()
        red = AppKit.NSColor.redColor().CGColor()
        self.status_dot.layer().setBackgroundColor_(green if valid else red)
        self.state_label.setStringValue_("有效" if valid else "无效")

        for sub in self.bg_container.subviews():
            sub.removeFromSuperview()
        colors_str = gen_config.get("colors", "")
        if colors_str:
            x_off = 0
            for part in colors_str.split(";"):
                vals = [v.strip() for v in part.split(",") if v.strip()]
                if len(vals) == 3:
                    try:
                        r, g, b = int(vals[0]), int(vals[1]), int(vals[2])
                        chip = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(x_off, 0, 12, 12))
                        chip.setWantsLayer_(True)
                        _chip_bg = AppKit.NSColor.colorWithRed_green_blue_alpha_(r/255., g/255., b/255., 1.0)
                        if not hasattr(self, '_retained_nscolors'):
                            self._retained_nscolors = []
                        self._retained_nscolors.append(_chip_bg)
                        chip.layer().setBackgroundColor_(_chip_bg.CGColor())
                        chip.layer().setBorderWidth_(0.5)
                        chip.layer().setBorderColor_(AppKit.NSColor.grayColor().CGColor())
                        self.bg_container.addSubview_(chip)
                        x_off += 14
                        rgb_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x_off, 0, 70, 12))
                        rgb_label.setStringValue_(f"({r},{g},{b})")
                        rgb_label.setBezeled_(False); rgb_label.setDrawsBackground_(False); rgb_label.setEditable_(False)
                        self.bg_container.addSubview_(rgb_label)
                        x_off += 74
                    except: pass
        else:
            no_color = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 60, 16))
            no_color.setStringValue_("-")
            no_color.setBezeled_(False); no_color.setDrawsBackground_(False); no_color.setEditable_(False)
            self.bg_container.addSubview_(no_color)

        for sub in self.param_view.subviews():
            sub.removeFromSuperview()
        mode = gen_config.get("mode", "-")
        simple_w = gen_config.get("simple_width", "-")
        canvas_w = gen_config.get("canvas_width", "-")
        canvas_h = gen_config.get("canvas_height", "-")
        hard_dist = gen_config.get("hard_distance", "-")
        feather_dist = gen_config.get("feather_distance", "-")
        if mode == "simple":
            size_str = f"simple宽:{simple_w}"
        elif mode == "canvas":
            size_str = f"canvas:{canvas_w}x{canvas_h}"
        else:
            size_str = "-"
        param_data = [f"模式: {mode}", f"尺寸: {size_str}", f"硬距: {hard_dist}", f"羽距: {feather_dist}"]
        param_x = 0
        param_w = 150
        for i, text in enumerate(param_data):
            pf = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(param_x + i*(param_w+5), 0, param_w, 20))
            pf.setStringValue_(text)
            pf.setBezeled_(False); pf.setDrawsBackground_(False); pf.setEditable_(False)
            self.param_view.addSubview_(pf)

        self.upload_btn.setRepresentedObject_(self.action_name)
        self.gen_btn.setRepresentedObject_(self.action_name)
        self.view_btn.setRepresentedObject_(action_dir)
        self.rename_btn.setRepresentedObject_(self.action_name)
        self.del_btn.setRepresentedObject_(self.action_name)

    def _load_images(self):
        pet_dir = os.path.join(ASSETS_DIR, self.pet_system)
        action_dir = os.path.join(pet_dir, self.action_name)
        video_path = os.path.join(action_dir, "pet.mp4")
        thumb_path = os.path.join(action_dir, "thumb.png")

        if os.path.exists(video_path) and not os.path.exists(thumb_path):
            generate_thumbnail(video_path, thumb_path, 120)

        thumb_image = None
        if os.path.exists(thumb_path):
            thumb_image = AppKit.NSImage.alloc().initWithContentsOfFile_(thumb_path)

        first_frame = None
        last_frame = None
        action_sub = os.path.join(action_dir, "action")
        if os.path.isdir(action_sub):
            frames = sorted(glob.glob(os.path.join(action_sub, "frame_*.png")))
            if frames:
                first_frame = AppKit.NSImage.alloc().initWithContentsOfFile_(frames[0])
                last_frame = AppKit.NSImage.alloc().initWithContentsOfFile_(frames[-1])

        images = {"thumb": thumb_image, "first": first_frame, "last": last_frame}
        self.performSelectorOnMainThread_withObject_waitUntilDone_('_updateImagesWithDict:', images, False)

    def _updateImagesWithDict_(self, images):
        if images.get("thumb"):
            self.video_view.setImage_(images["thumb"])
        if images.get("first"):
            self.first_view.setImage_(images["first"])
        if images.get("last"):
            self.last_view.setImage_(images["last"])

    def playVideo_(self, sender):
        if self.action_name and self.pet_system:
            video_path = os.path.join(ASSETS_DIR, self.pet_system, self.action_name, "pet.mp4")
            if os.path.exists(video_path):
                subprocess.Popen(["open", "-a", "QuickTime Player", video_path])

    def openFilePreview_(self, sender):
        if self.action_name and self.pet_system:
            action_dir = os.path.join(ASSETS_DIR, self.pet_system, self.action_name, "action")
            frames = sorted(glob.glob(os.path.join(action_dir, "frame_*.png")))
            if sender == self.first_btn and frames:
                AppKit.NSWorkspace.sharedWorkspace().openFile_(frames[0])
            elif sender == self.last_btn and frames:
                AppKit.NSWorkspace.sharedWorkspace().openFile_(frames[-1])

    def uploadVideoAction_(self, sender):
        if self.window_ref:
            self.window_ref.uploadVideo_(sender)

    def generateFramesAction_(self, sender):
        if self.window_ref:
            self.window_ref.generateFrames_(sender)

    def viewActionFolder_(self, sender):
        if self.action_name:
            action_dir = os.path.join(ASSETS_DIR, self.pet_system, self.action_name)
            if os.path.exists(action_dir):
                subprocess.Popen(["open", action_dir])

    def renameAction_(self, sender):
        if self.window_ref:
            self.window_ref.renameAction_(sender)

    def deleteAction_(self, sender):
        if self.window_ref:
            self.window_ref.deleteAction_(sender)


# ============== 主窗口 ==============
class ActionListManagerWindow(AppKit.NSWindow):
    def initWithPetSystem_(self, pet_system):
        self = objc.super(ActionListManagerWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 1280, 960),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.pet_system = pet_system
        self.setTitle_(f"原子动作管理 - {pet_system}")
        self.setReleasedWhenClosed_(False)
        self._alertMsg = ""
        self._genParams = None
        self._genColorList = []
        self._colorChipsView = None
        self._colorWell = None
        self._genModePopup = None
        self._genSimpleW = None
        self._genCanvasW = None
        self._genCanvasH = None
        self._genHardDist = None
        self._genFeatherDist = None
        self._genFps = None
        self._genTopMargin = None
        self._lastAddedAction = None
        self._action_names = []
        self._buildUI()
        self.center()
        self.makeKeyAndOrderFront_(None)
        return self

    def _buildUI(self):
        self._rootView = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 1260, 940))
        self._rootView.setFlipped_(True)

        add_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(10, 10, 100, 30))
        add_btn.setTitle_("新增动作")
        add_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add_btn.setTarget_(self)
        add_btn.setAction_("addAction:")
        self._rootView.addSubview_(add_btn)

        scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 50, 1260, 890))
        scroll.setHasVerticalScroller_(True)
        scroll.setBorderType_(AppKit.NSBezelBorder)

        table_width = scroll.contentSize().width if scroll.contentSize().width > 0 else 1260
        self._tableView = AppKit.NSTableView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, table_width, 100))
        self._tableView.setDelegate_(self)
        self._tableView.setDataSource_(self)
        self._tableView.setAllowsColumnReordering_(False)
        self._tableView.setAllowsColumnResizing_(False)
        self._tableView.setHeaderView_(None)
        self._tableView.setIntercellSpacing_(Foundation.NSMakeSize(0, 10))  # 垂直间距 10pt
        self._tableView.setSelectionHighlightStyle_(AppKit.NSTableViewSelectionHighlightStyleNone)  # 去除选中高亮

        col = AppKit.NSTableColumn.alloc().initWithIdentifier_("action")
        col.setMinWidth_(table_width)
        col.setMaxWidth_(table_width)
        col.setWidth_(table_width)
        self._tableView.addTableColumn_(col)

        scroll.setDocumentView_(self._tableView)
        self._rootView.addSubview_(scroll)
        self._scrollView = scroll
        self.setContentView_(self._rootView)

        # 监听滚动视图 frame 变化，动态调整列宽
        self._scrollView.setPostsFrameChangedNotifications_(True)
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self, 'scrollViewFrameDidChange:', AppKit.NSViewFrameDidChangeNotification, self._scrollView
        )

        self._refreshData()

    def scrollViewFrameDidChange_(self, notification):
        self._sync_column_width()

    def _sync_column_width(self):
        if not self._tableView.tableColumns():
            return
        col = self._tableView.tableColumns()[0]
        w = self._scrollView.contentSize().width
        if w > 0:
            col.setMinWidth_(w)
            col.setMaxWidth_(w)
            col.setWidth_(w)
            frame = self._tableView.frame()
            frame.size.width = w
            self._tableView.setFrame_(frame)

    def _refreshData(self):
        pet_dir = os.path.join(ASSETS_DIR, self.pet_system)
        actions = []
        if os.path.isdir(pet_dir):
            for name in os.listdir(pet_dir):
                full_path = os.path.join(pet_dir, name)
                if os.path.isdir(full_path) and name not in EXCLUDE_NAMES:
                    actions.append(name)
        actions.sort()
        if self._lastAddedAction and self._lastAddedAction in actions:
            actions.remove(self._lastAddedAction)
            actions.insert(0, self._lastAddedAction)
            self._lastAddedAction = None
        self._action_names = actions
        self._tableView.reloadData()
        self._sync_column_width()

    def dealloc(self):
        Foundation.NSNotificationCenter.defaultCenter().removeObserver_(self)
        objc.super(ActionListManagerWindow, self).dealloc()

    # ---------- NSTableView DataSource / Delegate ----------
    def numberOfRowsInTableView_(self, tv):
        return len(self._action_names)

    def tableView_heightOfRow_(self, tv, row):
        return 230

    def tableView_viewForTableColumn_row_(self, tv, col, row):
        if row >= len(self._action_names):
            return None
        ident = "action_cell"
        cell = tv.makeViewWithIdentifier_owner_(ident, self)
        if cell is None:
            cell = ActionTableCellView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, tv.bounds().size.width, 180))
            cell.setIdentifier_(ident)
        action_name = self._action_names[row]
        cell.configureWithActionName_petSystem_window_(action_name, self.pet_system, self)
        return cell

    # ---------- 动作回调 ----------
    def addAction_(self, sender):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("新建动作")
        alert.setInformativeText_("输入动作名称（英文或中文）")
        alert.addButtonWithTitle_("创建")
        alert.addButtonWithTitle_("取消")
        input_field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 200, 24))
        alert.setAccessoryView_(input_field)
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            name = input_field.stringValue().strip()
            if not name:
                return
            pet_dir = os.path.join(ASSETS_DIR, self.pet_system)
            action_dir = os.path.join(pet_dir, name, "action")
            try:
                os.makedirs(action_dir, exist_ok=True)
            except Exception as e:
                self._alertMsg = f"创建失败: {e}"
                self._showAlert()
                return
            self._lastAddedAction = name
            self._refreshData()

    def uploadVideo_(self, sender):
        action_name = sender.representedObject()
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(True)
        panel.setAllowedFileTypes_(["mp4"])
        panel.setAllowsMultipleSelection_(False)
        if panel.runModal() == AppKit.NSModalResponseOK:
            url = panel.URLs().firstObject()
            if url:
                src = url.path()
                dest = os.path.join(ASSETS_DIR, self.pet_system, action_name, "pet.mp4")
                try:
                    shutil.copy2(src, dest)
                    thumb_path = os.path.join(ASSETS_DIR, self.pet_system, action_name, "thumb.png")
                    generate_thumbnail(dest, thumb_path, 120)
                except Exception as e:
                    self._alertMsg = f"上传失败: {e}"
                    self._showAlert()
                    return
                self._refreshData()

    # ========== 生成序列界面（完整保留） ==========
    def generateFrames_(self, sender):
        action_name = sender.representedObject()
        pet_dir = os.path.join(ASSETS_DIR, self.pet_system)
        action_dir = os.path.join(pet_dir, action_name)
        video_path = os.path.join(action_dir, "pet.mp4")
        if not os.path.exists(video_path):
            self._alertMsg = "请先上传视频 (pet.mp4)"
            self._showAlert()
            return

        saved_config = load_gen_config(action_dir)
        wm_cfg = saved_config.get("watermark", {})
        wm_tl = wm_cfg.get("top_left", False); wm_tl_w = wm_cfg.get("tl_width", "0"); wm_tl_h = wm_cfg.get("tl_height", "0")
        wm_tr = wm_cfg.get("top_right", False); wm_tr_w = wm_cfg.get("tr_width", "0"); wm_tr_h = wm_cfg.get("tr_height", "0")
        wm_bl = wm_cfg.get("bottom_left", False); wm_bl_w = wm_cfg.get("bl_width", "0"); wm_bl_h = wm_cfg.get("bl_height", "0")
        wm_br = wm_cfg.get("bottom_right", False); wm_br_w = wm_cfg.get("br_width", "0"); wm_br_h = wm_cfg.get("br_height", "0")

        colors_str = saved_config.get("colors", "")
        color_list = []
        if colors_str:
            for part in colors_str.split(";"):
                part = part.strip()
                if part:
                    vals = [int(v) for v in part.split(",")]
                    if len(vals) == 3:
                        color_list.append(vals)
        if not color_list:
            color_list.append([80, 125, 73])
        self._genColorList = color_list[:]

        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("生成动作序列参数")
        alert.addButtonWithTitle_("开始生成")
        alert.addButtonWithTitle_("取消")

        view_w = 920
        view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, view_w, 820))
        view.setFlipped_(True)
        y = 10
        input_w = 240
        popup_w = 320

        # ---- 去水印 ----
        step1_check = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 150, 25))
        step1_check.setButtonType_(AppKit.NSButtonTypeSwitch)
        step1_check.setTitle_("去水印")
        step1_check.setState_(1 if saved_config.get("enable_watermark", False) else 0)
        view.addSubview_(step1_check)
        wm_out_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(480, y+2, 400, 20))
        wm_out_label.setStringValue_("→ pet_nowm.mp4  (若关闭则直接使用 pet.mp4)")
        wm_out_label.setBezeled_(False); wm_out_label.setDrawsBackground_(False); wm_out_label.setEditable_(False)
        wm_out_label.setTextColor_(AppKit.NSColor.grayColor())
        view.addSubview_(wm_out_label)
        y += 30

        wm_checks = {}
        wm_inputs = {}
        corners = [("tl","左上",wm_tl,wm_tl_w,wm_tl_h),("tr","右上",wm_tr,wm_tr_w,wm_tr_h),("bl","左下",wm_bl,wm_bl_w,wm_bl_h),("br","右下",wm_br,wm_br_w,wm_br_h)]
        for key, label, enabled, w_val, h_val in corners:
            check = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(30, y, 80, 25))
            check.setButtonType_(AppKit.NSButtonTypeSwitch)
            check.setTitle_(label)
            check.setState_(1 if enabled else 0)
            view.addSubview_(check)

            w_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(110, y+2, 30, 20))
            w_label.setStringValue_("宽:"); w_label.setBezeled_(False); w_label.setDrawsBackground_(False); w_label.setEditable_(False)
            view.addSubview_(w_label)
            w_inp = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(140, y, input_w, 22))
            w_inp.setStringValue_(str(w_val))
            view.addSubview_(w_inp)

            h_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(390, y+2, 30, 20))
            h_label.setStringValue_("高:"); h_label.setBezeled_(False); h_label.setDrawsBackground_(False); h_label.setEditable_(False)
            view.addSubview_(h_label)
            h_inp = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(420, y, input_w, 22))
            h_inp.setStringValue_(str(h_val))
            view.addSubview_(h_inp)

            wm_checks[key] = check
            wm_inputs[key] = (w_inp, h_inp)
            y += 35
        y += 5

        # ---- 拆分关键帧 ----
        step2_check = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 200, 25))
        step2_check.setButtonType_(AppKit.NSButtonTypeSwitch)
        step2_check.setTitle_("拆分关键帧")
        step2_check.setState_(1 if saved_config.get("enable_split", True) else 0)
        step2_check.setEnabled_(True)
        view.addSubview_(step2_check)
        split_out_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(480, y+2, 400, 20))
        split_out_label.setStringValue_("→ frames_input/   (若关闭则保留上次切帧结果)")
        split_out_label.setBezeled_(False); split_out_label.setDrawsBackground_(False); split_out_label.setEditable_(False)
        split_out_label.setTextColor_(AppKit.NSColor.grayColor())
        view.addSubview_(split_out_label)
        y += 30
        fps_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(30, y, 100, 20))
        fps_label.setStringValue_("每秒帧数:")
        fps_label.setBezeled_(False); fps_label.setDrawsBackground_(False); fps_label.setEditable_(False)
        view.addSubview_(fps_label)
        self._genFps = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, input_w, 22))
        self._genFps.setStringValue_(str(saved_config.get("fps", "12")))
        view.addSubview_(self._genFps)
        y += 35

        # ---- 去背景色 ----
        step3_check = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 150, 25))
        step3_check.setButtonType_(AppKit.NSButtonTypeSwitch)
        step3_check.setTitle_("去背景色")
        step3_check.setState_(1 if saved_config.get("enable_bg_remove", True) else 0)
        view.addSubview_(step3_check)
        bg_out_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(480, y+2, 400, 20))
        bg_out_label.setStringValue_("→ frames_output/   (若关闭则从 frames_input/ 复制)")
        bg_out_label.setBezeled_(False); bg_out_label.setDrawsBackground_(False); bg_out_label.setEditable_(False)
        bg_out_label.setTextColor_(AppKit.NSColor.grayColor())
        view.addSubview_(bg_out_label)
        y += 30

        color_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(30, y+5, 80, 20))
        color_label.setStringValue_("背景色:")
        color_label.setBezeled_(False); color_label.setDrawsBackground_(False); color_label.setEditable_(False)
        view.addSubview_(color_label)
        self._colorWell = AppKit.NSColorWell.alloc().initWithFrame_(Foundation.NSMakeRect(110, y, 40, 22))
        r, g, b = self._genColorList[-1]
        self._colorWell.setColor_(AppKit.NSColor.colorWithRed_green_blue_alpha_(r/255.0, g/255.0, b/255.0, 1.0))
        view.addSubview_(self._colorWell)
        add_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(160, y, 80, 22))
        add_btn.setTitle_("添加"); add_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add_btn.setTarget_(self); add_btn.setAction_("addColorToWell:")
        view.addSubview_(add_btn)
        self._colorChipsView = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(250, y, 600, 20))
        view.addSubview_(self._colorChipsView)
        self._renderColorChips()
        y += 40

        hard_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(30, y+5, 80, 20))
        hard_label.setStringValue_("硬距离:")
        hard_label.setBezeled_(False); hard_label.setDrawsBackground_(False); hard_label.setEditable_(False)
        view.addSubview_(hard_label)
        self._genHardDist = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(110, y, input_w, 22))
        self._genHardDist.setStringValue_(saved_config.get("hard_distance", "30"))
        view.addSubview_(self._genHardDist)

        feather_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(390, y+5, 80, 20))
        feather_label.setStringValue_("羽化距离:")
        feather_label.setBezeled_(False); feather_label.setDrawsBackground_(False); feather_label.setEditable_(False)
        view.addSubview_(feather_label)
        self._genFeatherDist = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(470, y, input_w, 22))
        self._genFeatherDist.setStringValue_(saved_config.get("feather_distance", "50"))
        view.addSubview_(self._genFeatherDist)
        y += 40

        # ===== 缩放 =====
        step4_check = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 150, 25))
        step4_check.setButtonType_(AppKit.NSButtonTypeSwitch)
        step4_check.setTitle_("缩放")
        step4_check.setState_(1 if saved_config.get("enable_scale", True) else 0)
        view.addSubview_(step4_check)
        scale_out_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(480, y+2, 400, 20))
        scale_out_label.setStringValue_("→ action/   (若关闭则从 frames_output/ 复制)")
        scale_out_label.setBezeled_(False); scale_out_label.setDrawsBackground_(False); scale_out_label.setEditable_(False)
        scale_out_label.setTextColor_(AppKit.NSColor.grayColor())
        view.addSubview_(scale_out_label)
        y += 30

        mode_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(30, y+5, 80, 20))
        mode_label.setStringValue_("缩放模式:")
        mode_label.setBezeled_(False); mode_label.setDrawsBackground_(False); mode_label.setEditable_(False)
        view.addSubview_(mode_label)
        self._genModePopup = AppKit.NSPopUpButton.alloc().initWithFrame_(Foundation.NSMakeRect(110, y, popup_w, 22))
        self._genModePopup.addItemsWithTitles_(["simple", "canvas"])
        saved_mode = saved_config.get("mode", "canvas")
        self._genModePopup.selectItemWithTitle_(saved_mode if saved_mode in ["simple","canvas"] else "canvas")
        self._genModePopup.setTarget_(self)
        self._genModePopup.setAction_("switchScaleMode:")
        view.addSubview_(self._genModePopup)
        y += 35

        # 顶部边距
        self._topMarginLabel = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(30, y+5, 100, 20))
        self._topMarginLabel.setStringValue_("顶部边距:")
        self._topMarginLabel.setBezeled_(False); self._topMarginLabel.setDrawsBackground_(False); self._topMarginLabel.setEditable_(False)
        view.addSubview_(self._topMarginLabel)
        self._genTopMargin = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, input_w, 22))
        self._genTopMargin.setStringValue_(str(saved_config.get("top_margin", "0")))
        view.addSubview_(self._genTopMargin)
        top_margin_hint = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(380, y+2, 400, 20))
        top_margin_hint.setStringValue_("原图顶部与画布距离：正数在画布内，负数在画布外（裁剪）")
        top_margin_hint.setBezeled_(False); top_margin_hint.setDrawsBackground_(False); top_margin_hint.setEditable_(False)
        top_margin_hint.setTextColor_(AppKit.NSColor.grayColor())
        view.addSubview_(top_margin_hint)
        self._topMarginHint = top_margin_hint
        y += 35

        # simple 宽
        self._simpleWLabel = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(30, y+5, 100, 20))
        self._simpleWLabel.setStringValue_("simple宽:")
        self._simpleWLabel.setBezeled_(False); self._simpleWLabel.setDrawsBackground_(False); self._simpleWLabel.setEditable_(False)
        view.addSubview_(self._simpleWLabel)
        self._genSimpleW = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, input_w, 22))
        self._genSimpleW.setStringValue_(saved_config.get("simple_width", ""))
        view.addSubview_(self._genSimpleW)
        y += 35

        # canvas 宽
        self._canvasWLabel = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(30, y+5, 100, 20))
        self._canvasWLabel.setStringValue_("canvas宽:")
        self._canvasWLabel.setBezeled_(False); self._canvasWLabel.setDrawsBackground_(False); self._canvasWLabel.setEditable_(False)
        view.addSubview_(self._canvasWLabel)
        self._genCanvasW = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, input_w, 22))
        self._genCanvasW.setStringValue_(saved_config.get("canvas_width", ""))
        view.addSubview_(self._genCanvasW)
        y += 35

        # canvas 高
        self._canvasHLabel = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(30, y+5, 100, 20))
        self._canvasHLabel.setStringValue_("canvas高:")
        self._canvasHLabel.setBezeled_(False); self._canvasHLabel.setDrawsBackground_(False); self._canvasHLabel.setEditable_(False)
        view.addSubview_(self._canvasHLabel)
        self._genCanvasH = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(130, y, input_w, 22))
        self._genCanvasH.setStringValue_(saved_config.get("canvas_height", ""))
        view.addSubview_(self._genCanvasH)
        y += 35

        # 根据当前模式设置初始隐藏状态
        self._apply_scale_visibility(saved_mode)

        alert.setAccessoryView_(view)
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            enable_watermark = bool(step1_check.state())
            watermark = {
                "top_left": bool(wm_checks["tl"].state()),
                "top_right": bool(wm_checks["tr"].state()),
                "bottom_left": bool(wm_checks["bl"].state()),
                "bottom_right": bool(wm_checks["br"].state()),
                "tl_width": wm_inputs["tl"][0].stringValue().strip(),
                "tl_height": wm_inputs["tl"][1].stringValue().strip(),
                "tr_width": wm_inputs["tr"][0].stringValue().strip(),
                "tr_height": wm_inputs["tr"][1].stringValue().strip(),
                "bl_width": wm_inputs["bl"][0].stringValue().strip(),
                "bl_height": wm_inputs["bl"][1].stringValue().strip(),
                "br_width": wm_inputs["br"][0].stringValue().strip(),
                "br_height": wm_inputs["br"][1].stringValue().strip()
            }
            enable_split = bool(step2_check.state())
            fps_str = self._genFps.stringValue().strip() if self._genFps else "12"
            enable_bg = bool(step3_check.state())
            colors = "; ".join([f"{r},{g},{b}" for r,g,b in self._genColorList])
            mode = self._genModePopup.titleOfSelectedItem() if self._genModePopup else "canvas"
            simple_w = self._genSimpleW.stringValue().strip() if self._genSimpleW else ""
            canvas_w = self._genCanvasW.stringValue().strip() if self._genCanvasW else ""
            canvas_h = self._genCanvasH.stringValue().strip() if self._genCanvasH else ""
            top_margin = self._genTopMargin.stringValue().strip() if self._genTopMargin else "0"
            hard_dist = self._genHardDist.stringValue().strip() if self._genHardDist else "30"
            feather_dist = self._genFeatherDist.stringValue().strip() if self._genFeatherDist else "50"
            enable_scale = bool(step4_check.state())

            if not simple_w: simple_w = "1500"
            if not canvas_w: canvas_w = "150"
            if not canvas_h: canvas_h = "200"
            if not fps_str: fps_str = "12"
            if not top_margin: top_margin = "0"

            gen_params = {
                "action_name": action_name,
                "enable_watermark": enable_watermark,
                "watermark": watermark,
                "enable_split": enable_split,
                "fps": fps_str,
                "enable_bg_remove": enable_bg,
                "colors": colors,
                "mode": mode,
                "simple_w": simple_w,
                "canvas_w": canvas_w,
                "canvas_h": canvas_h,
                "top_margin": top_margin,
                "hard_dist": hard_dist,
                "feather_dist": feather_dist,
                "enable_scale": enable_scale
            }
            self._genParams = gen_params
            threading.Thread(target=self._doGenerateThread, daemon=True).start()

    def switchScaleMode_(self, sender):
        mode = sender.titleOfSelectedItem()
        self._apply_scale_visibility(mode)

    def _apply_scale_visibility(self, mode):
        if mode == "simple":
            self._topMarginLabel.setHidden_(True)
            self._genTopMargin.setHidden_(True)
            self._topMarginHint.setHidden_(True)
            self._canvasWLabel.setHidden_(True)
            self._genCanvasW.setHidden_(True)
            self._canvasHLabel.setHidden_(True)
            self._genCanvasH.setHidden_(True)
            self._simpleWLabel.setHidden_(False)
            self._genSimpleW.setHidden_(False)
        else:  # canvas
            self._topMarginLabel.setHidden_(False)
            self._genTopMargin.setHidden_(False)
            self._topMarginHint.setHidden_(False)
            self._canvasWLabel.setHidden_(False)
            self._genCanvasW.setHidden_(False)
            self._canvasHLabel.setHidden_(False)
            self._genCanvasH.setHidden_(False)
            self._simpleWLabel.setHidden_(True)
            self._genSimpleW.setHidden_(True)

    def _renderColorChips(self):
        if not self._colorChipsView: return
        for sub in self._colorChipsView.subviews(): sub.removeFromSuperview()
        x = 0
        for idx, rgb in enumerate(self._genColorList):
            chip_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(x, 0, 20, 20))
            chip_btn.setBordered_(False); chip_btn.setTitle_(""); chip_btn.setWantsLayer_(True)
            _chip_btn_bg = AppKit.NSColor.colorWithRed_green_blue_alpha_(rgb[0]/255.0, rgb[1]/255.0, rgb[2]/255.0, 1.0)
            if not hasattr(self, '_retained_nscolors'):
                self._retained_nscolors = []
            self._retained_nscolors.append(_chip_btn_bg)
            chip_btn.layer().setBackgroundColor_(_chip_btn_bg.CGColor())
            chip_btn.layer().setBorderWidth_(1); chip_btn.layer().setBorderColor_(AppKit.NSColor.darkGrayColor().CGColor())
            menu = AppKit.NSMenu.alloc().initWithTitle_("")
            delete_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("删除", "deleteChipFromMenu:", "")
            delete_item.setTarget_(self); delete_item.setRepresentedObject_(idx)
            menu.addItem_(delete_item)
            chip_btn.setMenu_(menu)
            self._colorChipsView.addSubview_(chip_btn)
            x += 25

    def deleteChipFromMenu_(self, sender):
        idx = sender.representedObject()
        if isinstance(idx, int) and 0 <= idx < len(self._genColorList):
            del self._genColorList[idx]
            self._renderColorChips()

    def addColorToWell_(self, sender):
        if not hasattr(self, '_genColorList') or self._colorWell is None: return
        color = self._colorWell.color()
        r = int(color.redComponent()*255); g = int(color.greenComponent()*255); b = int(color.blueComponent()*255)
        self._genColorList.append([r,g,b])
        self._renderColorChips()

    def _doGenerateThread(self):
        params = self._genParams
        action_name = params["action_name"]
        enable_watermark = params.get("enable_watermark", False)
        watermark = params.get("watermark", {})
        enable_split = params.get("enable_split", True)
        fps = params.get("fps", "12")
        enable_bg = params.get("enable_bg_remove", True)
        colors_str = params["colors"]
        mode = params["mode"]
        simple_w = params["simple_w"]
        canvas_w = params["canvas_w"]
        canvas_h = params["canvas_h"]
        top_margin = params.get("top_margin", "0")
        hard_dist = params["hard_dist"]
        feather_dist = params["feather_dist"]
        enable_scale = params.get("enable_scale", True)

        pet_dir = os.path.join(ASSETS_DIR, self.pet_system)
        action_dir = os.path.join(pet_dir, action_name)
        video_path = os.path.join(action_dir, "pet.mp4")
        frames_input = os.path.join(action_dir, "frames_input")
        frames_output = os.path.join(action_dir, "frames_output")
        action_output = os.path.join(action_dir, "action")

        # ==================== STEP 1: 去水印 ====================
        current_video = video_path
        if enable_watermark:
            probe_cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
                         "-show_entries", "stream=width,height", "-of", "csv=p=0", video_path]
            try:
                out = subprocess.run(probe_cmd, capture_output=True, text=True, check=True).stdout.strip()
                vid_w, vid_h = [int(x) for x in out.split(",")]
            except Exception as e:
                self._alertMsg = f"无法获取视频尺寸: {e}"
                self.performSelectorOnMainThread_withObject_waitUntilDone_("_showAlert", None, False)
                return
            delogo_parts = []
            corners_def = [
                ("tl", watermark.get("top_left", False), 0, 0, watermark.get("tl_width", "0"), watermark.get("tl_height", "0")),
                ("tr", watermark.get("top_right", False), vid_w, 0, watermark.get("tr_width", "0"), watermark.get("tr_height", "0")),
                ("bl", watermark.get("bottom_left", False), 0, vid_h, watermark.get("bl_width", "0"), watermark.get("bl_height", "0")),
                ("br", watermark.get("bottom_right", False), vid_w, vid_h, watermark.get("br_width", "0"), watermark.get("br_height", "0"))
            ]
            for name, enabled, base_x, base_y, w_str, h_str in corners_def:
                if not enabled: continue
                w = int(w_str) if w_str and w_str.isdigit() else 0
                h = int(h_str) if h_str and h_str.isdigit() else 0
                if w <= 0 or h <= 0: continue
                if name in ("tr","br"): x = base_x - w
                else: x = base_x
                if name in ("bl","br"): y = base_y - h
                else: y = base_y
                x = max(1, min(x, vid_w - w - 1))
                y = max(1, min(y, vid_h - h - 1))
                if w + x > vid_w - 1: w = vid_w - x - 1
                if h + y > vid_h - 1: h = vid_h - y - 1
                if w % 2: w -= 1
                if h % 2: h -= 1
                if w <= 0 or h <= 0: continue
                delogo_parts.append(f"delogo=x={x}:y={y}:w={w}:h={h}:show=0")
                print(f"[去水印] {name}: x={x} y={y} w={w} h={h}")
            if delogo_parts:
                vf = ",".join(delogo_parts)
                wm_video = os.path.join(action_dir, "pet_nowm.mp4")
                cmd = ["ffmpeg", "-y", "-i", video_path, "-vf", vf, "-c:a", "copy", wm_video]
                print(f"[去水印] 执行: {' '.join(cmd)}")
                try:
                    subprocess.run(cmd, check=True, capture_output=True)
                except subprocess.CalledProcessError as e:
                    self._alertMsg = f"去水印失败: {e.stderr.decode() if e.stderr else str(e)}"
                    self.performSelectorOnMainThread_withObject_waitUntilDone_("_showAlert", None, False)
                    return
                current_video = wm_video
            else:
                print("[去水印] 无有效水印区域，跳过")
        else:
            print("[去水印] 未启用，使用原始视频")

        # ==================== STEP 2: 拆分关键帧 ====================
        if enable_split:
            if os.path.exists(frames_input):
                shutil.rmtree(frames_input)
            os.makedirs(frames_input, exist_ok=True)

            ffmpeg_cmd = ["ffmpeg", "-y", "-i", current_video, "-vf", f"fps={fps}",
                          os.path.join(frames_input, "frame_%04d.png")]
            print(f"[切帧] 执行: {' '.join(ffmpeg_cmd)}")
            try:
                subprocess.run(ffmpeg_cmd, check=True, capture_output=True)
            except subprocess.CalledProcessError as e:
                self._alertMsg = f"FFmpeg 切帧失败: {e.stderr.decode() if e.stderr else str(e)}"
                self.performSelectorOnMainThread_withObject_waitUntilDone_("_showAlert", None, False)
                return
        else:
            if not os.path.isdir(frames_input) or not os.listdir(frames_input):
                print("[切帧] 未启用，但 frames_input 为空，自动补切一帧")
                os.makedirs(frames_input, exist_ok=True)
                ffmpeg_cmd = ["ffmpeg", "-y", "-i", current_video, "-vframes", "1",
                              os.path.join(frames_input, "frame_0001.png")]
                try:
                    subprocess.run(ffmpeg_cmd, check=True, capture_output=True)
                except subprocess.CalledProcessError:
                    pass
            else:
                print("[切帧] 未启用，使用已有的 frames_input 数据")

        # ==================== STEP 3: 去背景色 ====================
        if enable_bg:
            if os.path.exists(frames_output):
                shutil.rmtree(frames_output)
            os.makedirs(frames_output, exist_ok=True)

            env_bg = os.environ.copy()
            env_bg["REMOVE_BG_COLORS"] = colors_str
            env_bg["HARD_DISTANCE"] = hard_dist
            env_bg["FEATHER_DISTANCE"] = feather_dist
            env_bg["DISABLE_GREEN_CHECK"] = "1"
            bg_script = os.path.join(BASE_DIR, "assets", "remove_bg_multicolor.py")
            print(f"[去背景] 执行: {sys.executable} {bg_script} {self.pet_system} {action_name}")
            try:
                subprocess.run([sys.executable, bg_script, self.pet_system, action_name],
                               cwd=BASE_DIR, env=env_bg, check=True, capture_output=True)
            except subprocess.CalledProcessError as e:
                self._alertMsg = f"去背景失败: {e.stderr.decode() if e.stderr else str(e)}"
                self.performSelectorOnMainThread_withObject_waitUntilDone_("_showAlert", None, False)
                return
        else:
            if os.path.exists(frames_output):
                shutil.rmtree(frames_output)
            shutil.copytree(frames_input, frames_output)
            print("[去背景] 未启用，从 frames_input 复制到 frames_output")

        # ==================== STEP 4: 缩放 ====================
        if enable_scale:
            if os.path.exists(action_output):
                shutil.rmtree(action_output)
            os.makedirs(action_output, exist_ok=True)

            env_scale = os.environ.copy()
            env_scale["RESIZE_MODE"] = mode
            env_scale["SIMPLE_WIDTH"] = simple_w
            env_scale["CANVAS_WIDTH"] = canvas_w
            env_scale["CANVAS_HEIGHT"] = canvas_h
            env_scale["IMAGE_WIDTH"] = canvas_w
            env_scale["TOP_MARGIN"] = top_margin
            resize_script = os.path.join(BASE_DIR, "assets", "resize_images.py")
            print(f"[缩放] 执行: {sys.executable} {resize_script} {self.pet_system} {action_name}")
            try:
                subprocess.run([sys.executable, resize_script, self.pet_system, action_name],
                               cwd=BASE_DIR, env=env_scale, check=True, capture_output=True)
            except subprocess.CalledProcessError as e:
                self._alertMsg = f"缩放失败: {e.stderr.decode() if e.stderr else str(e)}"
                self.performSelectorOnMainThread_withObject_waitUntilDone_("_showAlert", None, False)
                return
        else:
            if os.path.exists(action_output):
                shutil.rmtree(action_output)
            shutil.copytree(frames_output, action_output)
            print("[缩放] 未启用，从 frames_output 复制到 action")

        save_gen_config(action_dir, {
            "colors": colors_str, "mode": mode, "simple_width": simple_w, "canvas_width": canvas_w, "canvas_height": canvas_h,
            "top_margin": top_margin,
            "hard_distance": hard_dist, "feather_distance": feather_dist, "fps": fps, "enable_watermark": enable_watermark,
            "watermark": watermark, "enable_bg_remove": enable_bg, "enable_split": enable_split, "enable_scale": enable_scale
        })
        self._alertMsg = "动作序列生成完成！"
        self.performSelectorOnMainThread_withObject_waitUntilDone_("_showAlert", None, False)
        self.performSelectorOnMainThread_withObject_waitUntilDone_("_refreshData", None, False)

    def renameAction_(self, sender):
        old_name = sender.representedObject()
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(f"重命名 '{old_name}'")
        alert.addButtonWithTitle_("确定"); alert.addButtonWithTitle_("取消")
        input_field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 200, 24))
        input_field.setStringValue_(old_name)
        alert.setAccessoryView_(input_field)
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            new_name = input_field.stringValue().strip()
            if not new_name or new_name == old_name: return
            pet_dir = os.path.join(ASSETS_DIR, self.pet_system)
            src = os.path.join(pet_dir, old_name); dst = os.path.join(pet_dir, new_name)
            try:
                os.rename(src, dst)
            except Exception as e:
                self._alertMsg = f"重命名失败: {e}"
                self._showAlert()
                return
            self._refreshData()

    def deleteAction_(self, sender):
        action_name = sender.representedObject()
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(f"删除动作 '{action_name}'")
        alert.setInformativeText_("此操作会删除该动作文件夹及其所有内容，确定吗？")
        alert.addButtonWithTitle_("删除"); alert.addButtonWithTitle_("取消")
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            pet_dir = os.path.join(ASSETS_DIR, self.pet_system)
            action_dir = os.path.join(pet_dir, action_name)
            try:
                shutil.rmtree(action_dir)
            except Exception as e:
                self._alertMsg = f"删除失败: {e}"
                self._showAlert()
                return
            self._refreshData()

    def _showAlert(self):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(self._alertMsg)
        alert.runModal()
