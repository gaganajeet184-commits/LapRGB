"""Low-memory screen capture using GDI.

``mss`` is convenient, but every grab allocates a full BGRA frame (about 8 MB
on a 1080p monitor).  At 30 FPS that creates a large amount of short-lived
memory and makes the Python heap grow.  Screen Sync only needs a small sample,
so this helper asks GDI to stretch the monitor directly into a small DIB.  The
same bitmap is reused for every frame; no full-screen Python/NumPy buffer is
created.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Mapping

import numpy as np

from .log import get_logger

log = get_logger("capture")

try:
    _user32 = ctypes.windll.user32
    _gdi32 = ctypes.windll.gdi32
    _GDI_IMPORTED = True
except Exception:  # pragma: no cover - only used on Windows
    _user32 = None
    _gdi32 = None
    _GDI_IMPORTED = False

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
DIB_RGB_COLORS = 0
COLORONCOLOR = 3
HALFTONE = 4


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


def _configure_signatures() -> None:
    if not _GDI_IMPORTED:
        return
    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.ReleaseDC.restype = ctypes.c_int

    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _gdi32.DeleteDC.restype = wintypes.BOOL
    _gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(_BITMAPINFO),
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    _gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteObject.restype = wintypes.BOOL
    _gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
    _gdi32.SetStretchBltMode.restype = ctypes.c_int
    _gdi32.SetBrushOrgEx.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
    ]
    _gdi32.SetBrushOrgEx.restype = wintypes.BOOL
    _gdi32.StretchBlt.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    _gdi32.StretchBlt.restype = wintypes.BOOL
    _gdi32.GdiFlush.argtypes = []
    _gdi32.GdiFlush.restype = wintypes.BOOL


if _GDI_IMPORTED:
    try:
        _configure_signatures()
    except Exception:  # pragma: no cover - defensive
        _GDI_IMPORTED = False


class GDIScreenCapture:
    """Reusable GDI capture that writes directly into a small DIB section."""

    def __init__(self) -> None:
        self._screen_dc: int | None = None
        self._memory_dc: int | None = None
        self._bitmap: int | None = None
        self._old_bitmap: int | None = None
        self._bits: ctypes.c_void_p | None = None
        self._array: np.ndarray | None = None
        self._buffer = None
        self._width = 0
        self._height = 0
        self._failed = False
        if not _GDI_IMPORTED:
            self._failed = True
            return
        try:
            self._screen_dc = _user32.GetDC(None)
            if not self._screen_dc:
                self._failed = True
                return
            self._memory_dc = _gdi32.CreateCompatibleDC(self._screen_dc)
            if not self._memory_dc:
                self.close()
                self._failed = True
        except Exception as exc:
            log.warning("GDI screen capture unavailable: %s", exc)
            self.close()
            self._failed = True

    @property
    def available(self) -> bool:
        return not self._failed and bool(self._screen_dc and self._memory_dc)

    def _release_bitmap(self) -> None:
        if self._memory_dc and self._old_bitmap:
            try:
                _gdi32.SelectObject(self._memory_dc, self._old_bitmap)
            except Exception:
                pass
        if self._bitmap:
            try:
                _gdi32.DeleteObject(self._bitmap)
            except Exception:
                pass
        self._bitmap = None
        self._old_bitmap = None
        self._bits = None
        self._array = None
        self._buffer = None
        self._width = 0
        self._height = 0

    def _ensure_bitmap(self, width: int, height: int) -> bool:
        if width <= 0 or height <= 0:
            return False
        if (
            self._bitmap
            and self._array is not None
            and self._width == width
            and self._height == height
        ):
            return True
        self._release_bitmap()
        if not self._memory_dc:
            return False
        try:
            info = _BITMAPINFO()
            info.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            info.bmiHeader.biWidth = width
            # Negative height requests a top-down DIB, so row zero is the top
            # of the screen and NumPy indexing matches the image.
            info.bmiHeader.biHeight = -height
            info.bmiHeader.biPlanes = 1
            info.bmiHeader.biBitCount = 32
            info.bmiHeader.biCompression = 0
            info.bmiHeader.biSizeImage = width * height * 4
            bits = ctypes.c_void_p()
            bitmap = _gdi32.CreateDIBSection(
                self._screen_dc,
                ctypes.byref(info),
                DIB_RGB_COLORS,
                ctypes.byref(bits),
                None,
                0,
            )
            if not bitmap or not bits.value:
                if bitmap:
                    _gdi32.DeleteObject(bitmap)
                return False
            old = _gdi32.SelectObject(self._memory_dc, bitmap)
            if not old:
                _gdi32.DeleteObject(bitmap)
                return False
            _gdi32.SetStretchBltMode(self._memory_dc, COLORONCOLOR)
            _gdi32.SetBrushOrgEx(self._memory_dc, 0, 0, None)
            buffer = (ctypes.c_uint8 * (width * height * 4)).from_address(bits.value)
            self._bitmap = int(bitmap)
            self._old_bitmap = int(old)
            self._bits = bits
            self._buffer = buffer
            self._array = np.frombuffer(buffer, dtype=np.uint8).reshape(height, width, 4)
            self._width = width
            self._height = height
            return True
        except Exception as exc:
            log.warning("Could not create GDI capture bitmap: %s", exc)
            self._release_bitmap()
            return False

    def grab(self, monitor: Mapping[str, int], size: tuple[int, int]) -> np.ndarray | None:
        """Return a small RGB frame for ``monitor`` or None if capture failed.

        ``size`` is the destination (width, height).  The returned array is a
        contiguous RGB uint8 copy; it stays valid after the next grab.
        """
        if not self.available or self._array is None and not self._ensure_bitmap(*size):
            return None
        width, height = int(size[0]), int(size[1])
        if width <= 0 or height <= 0:
            return None
        if not self._ensure_bitmap(width, height):
            self._failed = True
            return None
        try:
            left = int(monitor.get("left", 0))
            top = int(monitor.get("top", 0))
            source_w = int(monitor.get("width", width))
            source_h = int(monitor.get("height", height))
            if source_w <= 0 or source_h <= 0:
                return None
            ok = _gdi32.StretchBlt(
                self._memory_dc,
                0,
                0,
                width,
                height,
                self._screen_dc,
                left,
                top,
                source_w,
                source_h,
                SRCCOPY | CAPTUREBLT,
            )
            if not ok:
                return None
            _gdi32.GdiFlush()
            assert self._array is not None
            # DIB is BGRA; reverse the first three channels to make RGB.
            return np.ascontiguousarray(self._array[:, :, 2::-1])
        except Exception as exc:
            log.warning("GDI screen grab failed: %s", exc)
            self._failed = True
            return None

    def close(self) -> None:
        self._release_bitmap()
        if self._memory_dc:
            try:
                _gdi32.DeleteDC(self._memory_dc)
            except Exception:
                pass
            self._memory_dc = None
        if self._screen_dc:
            try:
                _user32.ReleaseDC(None, self._screen_dc)
            except Exception:
                pass
            self._screen_dc = None

    def __del__(self) -> None:  # pragma: no cover - best-effort cleanup
        try:
            self.close()
        except Exception:
            pass
