"""Windows primitives for atomic file replacement and per-file JSON coordination."""

import ctypes
import hashlib
import os
from contextlib import contextmanager, nullcontext
from ctypes import wintypes
from pathlib import Path


class _RenameInformation(ctypes.Structure):
    _fields_ = [
        ("replace", wintypes.BOOLEAN),
        ("root", wintypes.HANDLE),
        ("length", wintypes.ULONG),
        ("name", wintypes.WCHAR * 1),
    ]


_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_nt = ctypes.WinDLL("ntdll")
_open = _kernel.CreateFileW
_open.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                  wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
_open.restype = wintypes.HANDLE
_close = _kernel.CloseHandle
_close.argtypes = [wintypes.HANDLE]
_close.restype = wintypes.BOOL
_set = _nt.NtSetInformationFile
_set.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.LPVOID, wintypes.ULONG, ctypes.c_int]
_set.restype = wintypes.LONG
_error_code = _nt.RtlNtStatusToDosError
_error_code.argtypes = [wintypes.LONG]
_error_code.restype = wintypes.ULONG

_DELETE = 0x00010000
_SHARE_READ_WRITE_DELETE = 7
_OPEN_EXISTING = 3
_OPEN_REPARSE_POINT = 0x00200000
_BACKUP_SEMANTICS = 0x02000000
_FILE_TRAVERSE = 0x20
_FILE_RENAME_INFORMATION = 10


_create_mutex = _kernel.CreateMutexW
_create_mutex.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_create_mutex.restype = wintypes.HANDLE
_wait = _kernel.WaitForSingleObject
_wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_wait.restype = wintypes.DWORD
_release = _kernel.ReleaseMutex
_release.argtypes = [wintypes.HANDLE]
_release.restype = wintypes.BOOL


@contextmanager
def json_file_mutex(path: Path):
    # Only the name is shared between processes. Windows reclaims this object
    # and wakes the next waiter if its owner exits during a file operation.
    # Replacing the file changes its ID. The containing directory and the leaf
    # continue to identify it through drive, junction and loopback SMB aliases.
    try:
        parent = path.parent.stat()
    except OSError:
        parent = None
    if parent is not None and parent.st_dev and parent.st_ino:
        identity = f"id:{parent.st_dev}:{parent.st_ino}:{os.path.normcase(path.name)}"
    else:
        identity = "path:" + os.path.normcase(str(path))
    digest = hashlib.sha256(identity.encode("utf-16-le", errors="surrogatepass")).hexdigest()
    handle = _create_mutex(None, False, "Local\\Alaya.Json." + digest)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        result = _wait(handle, 15_000)
        if result == 258:  # WAIT_TIMEOUT
            raise TimeoutError("Timed out waiting for the local JSON file operation")
        if result not in {0, 0x80}:  # WAIT_OBJECT_0 / WAIT_ABANDONED
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            _release(handle)
    finally:
        _close(handle)


@contextmanager
def _entry_handle(path: Path, access: int, flags: int):
    handle = _open(str(path), access, _SHARE_READ_WRITE_DELETE, None, _OPEN_EXISTING, flags, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield handle
    finally:
        _close(handle)


def replace_at(source: Path, destination: Path) -> None:
    # A NULL RootDirectory denotes the source directory. For a different parent,
    # the destination handle lets SMB resolve only the leaf without copying data.
    parent = (nullcontext(None) if source.parent == destination.parent
              else _entry_handle(destination.parent, _FILE_TRAVERSE, _BACKUP_SEMANTICS))
    encoded = destination.name.encode("utf-16-le", errors="surrogatepass")
    size = max(ctypes.sizeof(_RenameInformation), _RenameInformation.name.offset + len(encoded))
    buffer = ctypes.create_string_buffer(size)
    header = _RenameInformation.from_buffer(buffer)
    header.replace = True
    header.length = len(encoded)
    ctypes.memmove(ctypes.addressof(buffer) + _RenameInformation.name.offset, encoded, len(encoded))
    with _entry_handle(source, _DELETE, _OPEN_REPARSE_POINT | _BACKUP_SEMANTICS) as handle, parent as directory:
        header.root = directory
        io_status = (ctypes.c_void_p * 2)()
        status = _set(handle, io_status, buffer, size, _FILE_RENAME_INFORMATION)
        if status < 0:
            raise ctypes.WinError(_error_code(status))


if __name__ == "__main__":
    # The desktop has already streamed the archive into a private sibling file.
    import sys

    temporary, selected = map(Path, sys.argv[1:])
    if not temporary.is_absolute() or temporary.parent != selected.parent:
        raise ValueError("The export must be published in its selected directory")
    replace_at(temporary, selected)
