"""Match the native Windows caption to the current AquaLink palette."""
import os


def apply_window_chrome(root, palette, dark=False):
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        hwnd = user32.GetAncestor(root.winfo_id(), 2)
        dwm = ctypes.windll.dwmapi
        dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                             ctypes.c_void_p, wintypes.DWORD]
        def attribute(number, value):
            value = wintypes.DWORD(value)
            dwm.DwmSetWindowAttribute(hwnd, number, ctypes.byref(value), ctypes.sizeof(value))
        def color(hex_value):
            r, g, b = (int(hex_value[i:i + 2], 16) for i in (1, 3, 5))
            return r | (g << 8) | (b << 16)
        attribute(20, int(dark))
        attribute(33, 2)  # Rounded native corners when supported by Windows.
        attribute(34, color(palette["line"]))
        attribute(35, color(palette["bg"]))
        attribute(36, color(palette["navy"]))
    except (AttributeError, OSError, RuntimeError):
        # Older Windows versions keep their normal, fully functional caption.
        pass
