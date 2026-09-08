# main.py
import warnings
warnings.filterwarnings("ignore", message=r".*ObjCPointerWarning.*")
import os
import sys

# 在原生崩溃（segmentation fault）时打印 Python 调用栈，便于定位问题
import faulthandler
faulthandler.enable()

os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['SDL_AUDIODRIVER'] = 'dummy'
os.environ['SDL_KEYBOARD_DRIVER'] = 'dummy'

import pygame
pygame.init()
# dummy 模式下也需要 display 上下文，否则 pygame.image.load 和 convert_alpha 会失败
pygame.display.set_mode((1, 1), pygame.NOFRAME)

# 🔑 完全屏蔽 Pygame 对键盘事件的兴趣，将所有键盘事件留给 Cocoa
pygame.event.set_blocked(pygame.KEYDOWN)
pygame.event.set_blocked(pygame.KEYUP)
pygame.event.set_blocked(pygame.TEXTINPUT)
pygame.event.set_blocked(pygame.TEXTEDITING)

import AppKit
import Foundation
from config import load_config
from controller import PetController
from pet_window import PetWindow


def main():
    config = load_config()
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)

    # 禁用 Pygame dummy 窗口的关键窗口能力，避免干扰聊天窗口
    windows = AppKit.NSApp.windows()
    if windows:
        dummy_win = windows[0]
        dummy_win.setCanBecomeKeyWindow_(False)
        dummy_win.setCanBecomeMainWindow_(False)

    controller = PetController(config)
    controller.start()

    app.activateIgnoringOtherApps_(True)
    app.run()


if __name__ == '__main__':
    main()