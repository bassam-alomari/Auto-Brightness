"""Sample and soften the desktop below a layered Glass window on Windows."""

import ctypes as ct
from ctypes import wintypes as wt
from functools import lru_cache

from PySide6.QtGui import QImage


@lru_cache(maxsize=1)
def desktop_functions():
    user = ct.WinDLL("user32")
    gdi = ct.WinDLL("gdi32")
    for function, result, arguments in (
        (user.GetDC, wt.HDC, [wt.HWND]),
        (user.GetWindowLongW, ct.c_long, [wt.HWND, ct.c_int]),
        (user.ReleaseDC, ct.c_int, [wt.HWND, wt.HDC]),
        (user.GetWindowRect, wt.BOOL, [wt.HWND, ct.POINTER(wt.RECT)]),
        (gdi.CreateCompatibleDC, wt.HDC, [wt.HDC]),
        (
            gdi.CreateDIBSection,
            wt.HBITMAP,
            [wt.HDC, ct.c_void_p, wt.UINT, ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD],
        ),
        (gdi.SelectObject, wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]),
        (gdi.DeleteObject, wt.BOOL, [wt.HGDIOBJ]),
        (gdi.DeleteDC, wt.BOOL, [wt.HDC]),
        (gdi.SetStretchBltMode, ct.c_int, [wt.HDC, ct.c_int]),
        (gdi.StretchBlt, wt.BOOL, [wt.HDC, *([ct.c_int] * 4), wt.HDC, *([ct.c_int] * 4), wt.DWORD]),
    ):
        function.argtypes = arguments
        function.restype = result
    return user, gdi


def blur_pixels(data, width, height):
    import cv2
    import numpy as np

    pixels = np.frombuffer(data, dtype=np.uint8).reshape(height, width, 4)
    # The fourth byte in a Windows RGB bitmap is undefined. Strip it before
    # painting so raw desktop pixels cannot show through the blurred image.
    rgb = cv2.cvtColor(pixels, cv2.COLOR_BGRA2RGB)
    blurred = cv2.GaussianBlur(rgb, (0, 0), sigmaX=2.6)
    return QImage(blurred.data, width, height, width * 3, QImage.Format_RGB888).copy()


def sample_desktop(hwnd):
    """Read only the window's physical rectangle, without capturing layered windows."""
    user, gdi = desktop_functions()
    if not user.GetWindowLongW(hwnd, -20) & 0x00080000:  # WS_EX_LAYERED
        return QImage()
    rect = wt.RECT()
    if not user.GetWindowRect(hwnd, ct.byref(rect)):
        return QImage()
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return QImage()
    small_width, small_height = max(1, width // 12), max(1, height // 12)
    screen = user.GetDC(None)
    if not screen:
        return QImage()
    buffer = bitmap = previous = None
    try:
        buffer = gdi.CreateCompatibleDC(screen)
        if not buffer:
            return QImage()
        # BITMAPINFOHEADER, 32-bit RGB, top-down rows.
        header = (ct.c_uint32 * 10)(40, small_width, (-small_height) & 0xFFFFFFFF, 0x00200001)
        pixels = ct.c_void_p()
        bitmap = gdi.CreateDIBSection(buffer, header, 0, ct.byref(pixels), None, 0)
        if not bitmap or not pixels:
            return QImage()
        previous = gdi.SelectObject(buffer, bitmap)
        if not previous:
            return QImage()
        gdi.SetStretchBltMode(buffer, 4)  # HALFTONE
        # SRCCOPY without CAPTUREBLT leaves layered windows out of the source.
        if not gdi.StretchBlt(
            buffer,
            0,
            0,
            small_width,
            small_height,
            screen,
            rect.left,
            rect.top,
            width,
            height,
            0x00CC0020,
        ):
            return QImage()
        data = ct.string_at(pixels, small_width * small_height * 4)
        return blur_pixels(data, small_width, small_height)
    finally:
        if previous:
            gdi.SelectObject(buffer, previous)
        if bitmap:
            gdi.DeleteObject(bitmap)
        if buffer:
            gdi.DeleteDC(buffer)
        user.ReleaseDC(None, screen)
