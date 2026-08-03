import os
import shutil
import AppKit
import Foundation
import objc
from config import load_pets, save_pets, ASSETS_DIR, DEFAULT_CONFIG
from assets_loader import load_sequences, save_sequences

class PersonaEditor:
    """编辑宠物人设的模态窗口"""
    def __init__(self, pet_system):
        self.pet_system = pet_system
        persona_path = os.path.join(ASSETS_DIR, pet_system, "persona.txt")
        self.persona_path = persona_path

        self.window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 400, 300),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        self.window.setTitle_(f"{pet_system} 人设编辑")
        self.window.center()

        content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 400, 300))
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(Foundation.NSMakeRect(10, 50, 380, 200))
        scroll.setHasVerticalScroller_(True)
        self.text_view = AppKit.NSTextView.alloc().initWithFrame_(scroll.bounds())
        self.text_view.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        if os.path.exists(persona_path):
            with open(persona_path, 'r', encoding='utf-8') as f:
                self.text_view.setString_(f.read())
        else:
            self.text_view.setString_("")
        scroll.setDocumentView_(self.text_view)
        content.addSubview_(scroll)

        save_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(300, 10, 90, 30))
        save_btn.setTitle_("保存")
        save_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        save_btn.setTarget_(self)
        save_btn.setAction_("savePersona:")
        content.addSubview_(save_btn)
        cancel_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(200, 10, 90, 30))
        cancel_btn.setTitle_("取消")
        cancel_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        cancel_btn.setTarget_(self)
        cancel_btn.setAction_("closeWindow:")
        content.addSubview_(cancel_btn)

        self.window.setContentView_(content)
        self.window.makeKeyAndOrderFront_(None)

    def savePersona_(self, sender):
        text = self.text_view.string()
        try:
            os.makedirs(os.path.dirname(self.persona_path), exist_ok=True)
            with open(self.persona_path, 'w', encoding='utf-8') as f:
                f.write(text)
        except Exception as e:
            print(f"保存人设失败: {e}")
        self.window.close()

    def closeWindow_(self, sender):
        self.window.close()


class PetManagerWindow(AppKit.NSWindow):
    def initWithController_(self, controller):
        self = objc.super(PetManagerWindow, self).initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 860, 520),
            AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
            AppKit.NSBackingStoreBuffered,
            False
        )
        if self is None:
            return None
        self.controller = controller
        self.setTitle_("宠物管理")
        self.setReleasedWhenClosed_(False)
        self.setDelegate_(self)
        self._buildUI()
        self.center()
        self.makeKeyAndOrderFront_(None)
        return self

    def windowWillClose_(self, notification):
        if self.controller:
            self.controller.manage_window = None

    def _buildUI(self):
        self._content = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 840, 420))
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(self.contentView().bounds())
        scroll.setHasVerticalScroller_(True)
        scroll.setBorderType_(AppKit.NSBezelBorder)
        scroll.setDocumentView_(self._content)
        self.setContentView_(scroll)
        self._rebuildCards()

    def _rebuildCards(self):
        for sub in self._content.subviews():
            sub.removeFromSuperview()
        pets = self.controller.pets
        y = 10
        for i, pet in enumerate(pets):
            self._card_pet = pet
            self._card_index = i
            self._card_y = y
            card = self._createCardNoArgs()
            self._content.addSubview_(card)
            y += 135
        add_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(10, y + 10, 100, 30))
        add_btn.setTitle_("新增宠物")
        add_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add_btn.setTarget_(self)
        add_btn.setAction_("addPet:")
        self._content.addSubview_(add_btn)
        total_height = y + 50
        self._content.setFrame_(Foundation.NSMakeRect(0, 0, 840, max(total_height, 420)))

    def _createCardNoArgs(self):
        pet = self._card_pet
        index = self._card_index
        y = self._card_y

        card = AppKit.NSBox.alloc().initWithFrame_(Foundation.NSMakeRect(10, y, 820, 125))
        card.setTitlePosition_(AppKit.NSNoTitle)
        card.setBoxType_(AppKit.NSBoxCustom)
        card.setBorderColor_(AppKit.NSColor.gridColor())
        card.setBorderWidth_(1)
        card.setCornerRadius_(8)
        content_view = AppKit.NSView.alloc().initWithFrame_(card.contentView().bounds())
        card.setContentView_(content_view)

        # 照片
        photo_path = os.path.join(ASSETS_DIR, pet["system_name"], "photo.png")
        image_view = AppKit.NSImageView.alloc().initWithFrame_(Foundation.NSMakeRect(10, 10, 100, 100))
        if os.path.exists(photo_path):
            img = AppKit.NSImage.alloc().initWithContentsOfFile_(photo_path)
            if img:
                image_view.setImage_(img)
                image_view.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
        content_view.addSubview_(image_view)

        # 展示名称和系统名称
        disp_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(120, 90, 200, 20))
        disp_label.setStringValue_(f"展示名称: {pet['display_name']}")
        disp_label.setBezeled_(False); disp_label.setDrawsBackground_(False); disp_label.setEditable_(False)
        content_view.addSubview_(disp_label)

        sys_label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(120, 70, 200, 20))
        sys_label.setStringValue_(f"系统名称: {pet['system_name']}")
        sys_label.setBezeled_(False); sys_label.setDrawsBackground_(False); sys_label.setEditable_(False)
        content_view.addSubview_(sys_label)

        # 状态按钮
        status_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(120, 40, 130, 28))
        if pet["status"] == "active":
            status_btn.setTitle_("巡游中 (点击回家)")
        else:
            status_btn.setTitle_("在家中 (点击巡游)")
        status_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        status_btn.setTarget_(self)
        status_btn.setAction_("toggleStatus:")
        status_btn.setTag_(index)
        content_view.addSubview_(status_btn)

        # 按钮行
        btn_y = 40
        x_start = 260

        # 动作序列按钮
        seq_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(x_start, btn_y, 100, 28))
        seq_btn.setTitle_("动作序列")
        seq_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        seq_btn.setTarget_(self)
        seq_btn.setAction_("openSequenceManager:")
        seq_btn.setTag_(index)
        content_view.addSubview_(seq_btn)

        # 编辑图片按钮
        img_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(x_start + 110, btn_y, 100, 28))
        img_btn.setTitle_("编辑图片")
        img_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        img_btn.setTarget_(self)
        img_btn.setAction_("editImage:")
        img_btn.setTag_(index)
        content_view.addSubview_(img_btn)

        # 人设按钮
        persona_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(x_start + 220, btn_y, 70, 28))
        persona_btn.setTitle_("人设")
        persona_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        persona_btn.setTarget_(self)
        persona_btn.setAction_("editPersona:")
        persona_btn.setTag_(index)
        content_view.addSubview_(persona_btn)

        # 改名称按钮
        edit_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(x_start + 300, btn_y, 70, 28))
        edit_btn.setTitle_("改名称")
        edit_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        edit_btn.setTarget_(self)
        edit_btn.setAction_("editPet:")
        edit_btn.setTag_(index)
        content_view.addSubview_(edit_btn)

        # 删除按钮
        del_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(x_start + 380, btn_y, 60, 28))
        del_btn.setTitle_("删除")
        del_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        del_btn.setTarget_(self)
        del_btn.setAction_("deletePet:")
        del_btn.setTag_(index)
        content_view.addSubview_(del_btn)

        # 动作管理按钮
        action_mgr_btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(x_start + 450, btn_y, 100, 28))
        action_mgr_btn.setTitle_("动作管理")
        action_mgr_btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        action_mgr_btn.setTarget_(self)
        action_mgr_btn.setAction_("actionManager:")
        action_mgr_btn.setTag_(index)
        content_view.addSubview_(action_mgr_btn)

        return card

    # ---------- 新增宠物 ----------
    def addPet_(self, sender):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("新增宠物")
        alert.setInformativeText_("请输入宠物的展示名称和系统名称（英文）。")
        alert.addButtonWithTitle_("创建")
        alert.addButtonWithTitle_("取消")

        view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 300, 80))
        label1 = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 40, 90, 25))
        label1.setStringValue_("展示名称:")
        label1.setBezeled_(False); label1.setDrawsBackground_(False); label1.setEditable_(False)
        view.addSubview_(label1)
        disp_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(95, 38, 195, 25))
        view.addSubview_(disp_input)

        label2 = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 5, 90, 25))
        label2.setStringValue_("系统名称:")
        label2.setBezeled_(False); label2.setDrawsBackground_(False); label2.setEditable_(False)
        view.addSubview_(label2)
        sys_input = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(95, 3, 195, 25))
        view.addSubview_(sys_input)

        alert.setAccessoryView_(view)
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            display_name = disp_input.stringValue().strip()
            system_name = sys_input.stringValue().strip()
            if not display_name or not system_name:
                return
            if any(p["system_name"] == system_name for p in self.controller.pets):
                err = AppKit.NSAlert.alloc().init()
                err.setMessageText_("系统名称已存在")
                err.runModal()
                return
            pet_dir = os.path.join(ASSETS_DIR, system_name)
            try:
                os.makedirs(pet_dir, exist_ok=True)
                default_action_dir = os.path.join(pet_dir, "静默", "action")
                os.makedirs(default_action_dir, exist_ok=True)
                import pygame
                surf = pygame.Surface((1, 1), pygame.SRCALPHA)
                pygame.image.save(surf, os.path.join(default_action_dir, "frame_0001.png"))
            except Exception as e:
                print(f"创建文件夹失败: {e}")
                return
            new_pet = {
                "display_name": display_name,
                "system_name": system_name,
                "status": "inactive",
                "window_x": None,
                "window_y": None,
                "settings": self.controller.config.get("default_pet_settings", {}).copy()
            }
            self.controller.pets.append(new_pet)
            save_pets(self.controller.pets)
            self._rebuildCards()

    # ---------- 编辑图片 ----------
    def editImage_(self, sender):
        index = sender.tag()
        pet = self.controller.pets[index]
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(True)
        panel.setCanChooseDirectories_(False)
        panel.setAllowsMultipleSelection_(False)
        panel.setAllowedFileTypes_(["png", "jpg", "jpeg"])
        if panel.runModal() == AppKit.NSModalResponseOK:
            url = panel.URLs().firstObject()
            if url:
                src_path = url.path()
                dest_path = os.path.join(ASSETS_DIR, pet["system_name"], "photo.png")
                try:
                    img = AppKit.NSImage.alloc().initWithContentsOfFile_(src_path)
                    if img:
                        new_img = AppKit.NSImage.alloc().initWithSize_(Foundation.NSMakeSize(200, 200))
                        new_img.lockFocus()
                        img.drawInRect_(Foundation.NSMakeRect(0, 0, 200, 200))
                        new_img.unlockFocus()
                        tiff_data = new_img.TIFFRepresentation()
                        bitmap = AppKit.NSBitmapImageRep.imageRepWithData_(tiff_data)
                        png_data = bitmap.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None)
                        png_data.writeToFile_atomically_(dest_path, True)
                except Exception as e:
                    print(f"图片处理失败: {e}")
                self._rebuildCards()

    # ---------- 编辑人设 ----------
    def editPersona_(self, sender):
        index = sender.tag()
        pet = self.controller.pets[index]
        PersonaEditor(pet["system_name"])

    # ---------- 状态切换 ----------
    def toggleStatus_(self, sender):
        index = sender.tag()
        pet = self.controller.pets[index]
        if pet["status"] == "active":
            self.controller.deactivate_pet(pet["system_name"])
        else:
            self.controller.activate_pet(pet["system_name"], pet["display_name"])
        self._rebuildCards()

    # ---------- 编辑名称 ----------
    def editPet_(self, sender):
        index = sender.tag()
        pet = self.controller.pets[index]
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("修改展示名称")
        alert.setInformativeText_("系统名称不可修改")
        alert.addButtonWithTitle_("保存")
        alert.addButtonWithTitle_("取消")
        view = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 300, 50))
        label = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, 20, 80, 25))
        label.setStringValue_("新名称:")
        label.setBezeled_(False); label.setDrawsBackground_(False); label.setEditable_(False)
        view.addSubview_(label)
        input_field = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(80, 18, 200, 25))
        input_field.setStringValue_(pet["display_name"])
        view.addSubview_(input_field)
        alert.setAccessoryView_(view)
        if alert.runModal() == AppKit.NSAlertFirstButtonReturn:
            new_name = input_field.stringValue().strip()
            if new_name:
                pet["display_name"] = new_name
                save_pets(self.controller.pets)
                self._rebuildCards()

    # ---------- 删除宠物 ----------
    def deletePet_(self, sender):
        index = sender.tag()
        pet = self.controller.pets[index]
        if pet["status"] == "active":
            self.controller.deactivate_pet(pet["system_name"])
        del self.controller.pets[index]
        save_pets(self.controller.pets)
        self._rebuildCards()

    # ---------- 动作管理 ----------
    def actionManager_(self, sender):
        idx = sender.tag()
        pet = self.controller.pets[idx]
        try:
            from action_list_manager import ActionListManagerWindow
            win = ActionListManagerWindow.alloc().initWithPetSystem_(pet["system_name"])
            if win:
                win.makeKeyAndOrderFront_(None)
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"打开动作管理失败: {e}")

    # ---------- 动作序列管理 ----------
    def openSequenceManager_(self, sender):
        idx = sender.tag()
        pet = self.controller.pets[idx]
        pet_view = None
        if pet["status"] == "active":
            window = self.controller.windows.get(pet["system_name"])
            if window:
                pet_view = window.contentView()
        if pet_view is None:
            from pet import Pet
            temp_pet = Pet(pet["system_name"], pet["display_name"], self.controller.config,
                           pet_settings=pet.get("settings", {}))
            from sequence_manager import SequenceManagerWindow
            SequenceManagerWindow.alloc().initWithPet_view_(temp_pet, None)
        else:
            from sequence_manager import SequenceManagerWindow
            SequenceManagerWindow.alloc().initWithPet_view_(pet_view.pet, pet_view)