"""What changed on the disk since the last look, told by Windows itself.

NTFS writes every change into a journal, and asking for its newest entries takes a fraction of a millisecond. So nobody walks
through folders or asks thousands of files for their size only to learn that nothing happened. Reading it needs no special
rights. It holds the last hours or days; where it cannot answer (another file system, a gap), `read` says so with None.
"""
import ctypes
import os
import struct
from ctypes import wintypes as w

CHANGED = 0x7 | 0x300 | 0x3000 | 0x8000 | 0x10000 | 0x100000  # contents, created, deleted, renamed, times and attributes, links
RENAMED, FOLDER = 0x3000, 0x10
QUERY, READ, OPLOCK = 0x900F4, 0x903AB, 0x90000  # FSCTL_QUERY_USN_JOURNAL, FSCTL_READ_UNPRIVILEGED_USN_JOURNAL, FSCTL_REQUEST_OPLOCK_LEVEL_1
KEEP = 20_000

_api = ctypes.WinDLL('kernel32', use_last_error=True)
_api.CreateFileW.restype = _api.OpenFileById.restype = w.HANDLE
_api.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
_api.OpenFileById.argtypes = [w.HANDLE, w.LPVOID, w.DWORD, w.DWORD, w.LPVOID, w.DWORD]
_api.DeviceIoControl.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD), w.LPVOID]
_api.GetFinalPathNameByHandleW.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD]
_api.CloseHandle.argtypes = [w.HANDLE]
NONE = w.HANDLE(-1).value


def _open(path, access, flags=0x02000000):
    handle = _api.CreateFileW(path, access, 7, None, 3, flags, None)
    if handle == NONE:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


_pending = ctypes.create_string_buffer(64)


def held(path):
    """Whether some program has the file open: until it lets go, the journal tells only the first of its changes. Windows gives an oplock
    to nobody but the only one who has a file open. Whoever opens it in that instant waits a moment; nobody is turned away."""
    try:
        handle = _open(path, 0x80, 0x40000000)
    except OSError:
        return False  # it is gone
    _api.DeviceIoControl(handle, OPLOCK, None, 0, None, 0, ctypes.byref(w.DWORD()), _pending)
    granted = ctypes.get_last_error() == 997
    _api.CloseHandle(handle)
    return not granted


class Journal:
    """The changes below some folders. `mark` says how far they were read: kept, it lets a later run go on from there."""

    def __init__(self, roots, mark=None, files=True):
        # Entries lead to real folders; the callers know them by the names of the roots.
        self.roots = [(os.path.realpath(root).lower().rstrip('\\'), str(root).rstrip('\\/')) for root in roots]
        self.mark = {drive: tuple(place) for drive, place in (mark or {}).items()}
        self.files = files
        self.paths = {}  # number of a file or folder -> its path, None outside the roots
        self.room, self.name = ctypes.create_string_buffer(65536), ctypes.create_unicode_buffer(32768)

    def read(self):
        """What changed since the last call as {(folder, path)}, or None when anything may have changed. The path is None when the file
        is gone (or `files` is off). A file that stays open (see `held`) is told at its first change and when it is closed."""
        changes, complete = set(), True
        for drive in sorted({real[:2] for real, _ in self.roots}):
            try:
                changes |= self._drive(drive)
            except OSError:
                complete = False
        return changes if complete else None

    def _drive(self, drive):
        volume, hint, changes = _open('\\\\.\\' + drive, 0x20), None, set()
        try:
            ident, _, end = struct.unpack_from('<Qqq', self._ask(volume, QUERY))
            known, at = self.mark.get(drive, (None, 0))
            self.mark[drive] = (ident, end)  # whatever happens, the next call goes on from here
            if known != ident:
                raise OSError('no place to go on from')
            while at < end:
                entries = self._ask(volume, READ, struct.pack('<qIIQQQHH', at, CHANGED, 0, 0, 0, ident, 2, 2))
                at, = struct.unpack_from('<q', entries)
                place = 8
                if len(entries) <= place:
                    break
                hint = hint or _open(drive + '\\', 0)
                while place < len(entries):
                    length, _, _, number, parent, _, _, reason, _, _, kind = struct.unpack_from('<IHHQQqqIIII', entries, place)
                    place += length
                    if reason & RENAMED:  # it, and whatever lies below a folder, is called differently now
                        self.paths.clear() if kind & FOLDER else self.paths.pop(number, None)
                    folder = self._path(hint, parent)
                    if folder:
                        changes.add((folder, self._path(hint, number) if self.files else None))
            return changes
        finally:
            _api.CloseHandle(volume)
            if hint:
                _api.CloseHandle(hint)

    def _ask(self, volume, code, question=b''):
        size = w.DWORD()
        if not _api.DeviceIoControl(volume, code, question, len(question), self.room, len(self.room), ctypes.byref(size), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return self.room.raw[:size.value]

    def _path(self, hint, number):
        """Where a file or folder with this number is, in the words of its root."""
        if number not in self.paths:
            if len(self.paths) > KEEP:
                self.paths.clear()
            self.paths[number] = None  # gone, not ours to see, or outside
            found = _api.OpenFileById(hint, struct.pack('<IIQQ', 24, 0, number, 0), 0, 7, None, 0x02000000)
            if found != NONE:
                _api.GetFinalPathNameByHandleW(found, self.name, len(self.name), 0)
                _api.CloseHandle(found)
                path = self.name.value.removeprefix('\\\\?\\')
                low = path.lower()
                self.paths[number] = next((root + path[len(real):] for real, root in self.roots if low == real or low.startswith(real + '\\')), None)
        return self.paths[number]
