"""Box 本地文件系统边界。路径拼写的转换不负责授权或解析链接。"""

from __future__ import annotations

import ntpath
import os
import re
import sys
from contextlib import nullcontext
from pathlib import Path


def filesystem_path(path: Path) -> Path:
    """在 Windows 使用绝对的扩展路径做 I/O，其他平台沿用调用方的路径。"""
    if sys.platform != "win32":
        return path
    value = ntpath.abspath(path)
    if value.startswith(("\\\\?\\", "\\\\.\\")):
        return Path(value)
    if value.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + value[2:])
    return Path("\\\\?\\" + value)


def logical_path(path: Path) -> Path:
    """将扩展盘符和 UNC 文件路径还原为可用于记录、比较或返回的普通路径。"""
    if sys.platform != "win32":
        return path
    value = str(path)
    if value[:8].casefold() == "\\\\?\\unc\\":
        return Path("\\\\" + value[8:])
    if value.startswith("\\\\?\\") and re.match(r"[A-Za-z]:\\", value[4:]):
        return Path(value[4:])
    return path


def resolved_logical_path(path: Path, *, strict: bool = False) -> Path:
    """Resolve a local path using native I/O, returning a name suitable for public records."""
    return logical_path(filesystem_path(path.expanduser()).resolve(strict=strict))


def json_io_guard(path: Path):
    """Serialize a JSON snapshot across cooperating Windows processes and path aliases."""
    if sys.platform != "win32":
        return nullcontext()
    from ._windows_file_rename import json_file_mutex

    return json_file_mutex(filesystem_path(path))


def replace_file(source: Path, destination: Path) -> None:
    """Atomically rename an entry on its original volume, including Windows SMB."""
    source, destination = filesystem_path(source), filesystem_path(destination)
    try:
        os.replace(source, destination)
    except PermissionError as error:
        if (sys.platform != "win32" or getattr(error, "winerror", None) != 5
                or len(str(destination).encode("utf-16-le", errors="surrogatepass")) < 520):
            raise
        # A Windows SMB server can reject the full rename target even in a writable
        # directory. The native rename still observes ACLs and existing open handles.
        from ._windows_file_rename import replace_at
        replace_at(source, destination)


def replace_sibling_file(source: Path, destination: Path) -> None:
    """Publish a staged sibling for Partners using the existing shared package API."""
    replace_file(source, destination)
