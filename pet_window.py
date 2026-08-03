import AppKit
import Foundation

class PetWindow(AppKit.NSWindow):
    _allowKeyWindow = True

    def canBecomeKeyWindow(self):
        return self._allowKeyWindow

    def setCanBecomeKeyWindow_(self, value):
        self._allowKeyWindow = value