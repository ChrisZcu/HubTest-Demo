"""伙伴包的内容摘要与安全解包。桌面端和 AlayaHub 的检查程序共用，只依赖标准库。"""
from __future__ import annotations

import hashlib
import os
import shutil
import stat
import unicodedata
import zipfile
import zlib
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from alayabox_shared.filesystem_paths import filesystem_path

_DEVELOPMENT_PARTS = {".git", "__pycache__", ".venv", "venv", "logs"}
_RUNTIME_DIRECTORIES = {".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__", ".local", ".cache", ".build", "logs"}
_RESERVED = {"con", "prn", "aux", "nul", "clock$", "conin$", "conout$", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
# macOS 和 Windows 文件系统对单个名字的上限。
_NAME_BYTES = 255
_CHUNK = 1024 * 1024
# 固定时间戳，同样的内容打出同样的 zip。
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)


class PackageError(ValueError):
    """包的内容与约定不符，不能使用。"""


def portable_path(value: str) -> str:
    """只接受在 macOS 和 Windows 上含义相同的相对路径。"""
    path = PurePosixPath(value)
    if (not value or "\\" in value or "\x00" in value or path.is_absolute()
        or value != path.as_posix()
        or any(part in {".", ".."} or any(c in part for c in ':<>"|?*') or any(ord(c) < 32 for c in part)
               or part.rstrip(" .") != part or part.split(".")[0].lower() in _RESERVED or len(part.encode("utf-8", "surrogatepass")) > _NAME_BYTES
               for part in path.parts)
        or any(part.casefold() in _RUNTIME_DIRECTORIES for part in path.parts)
        or ((path.name == ".env" or path.name.startswith(".env.")) and path.name not in {".env.example", ".env.sample"})):
        raise PackageError("只能编辑伙伴项目内可跨平台使用的源码、Skill 和资源相对路径。")
    return value


def require_distinct_paths(names: Iterable[str]) -> None:
    """拒绝在不区分大小写的文件系统上会互相覆盖或合并的路径。"""
    kinds: dict[str, tuple[str, bool]] = {}
    for name in names:
        path = PurePosixPath(name)
        for item, is_file in ((path, True), *((parent, False) for parent in path.parents if parent.parts)):
            value = item.as_posix()
            known = kinds.setdefault(unicodedata.normalize("NFC", value).casefold(), (value, is_file))
            if known != (value, is_file):
                raise PackageError(f"文件路径互相冲突：{value}")


def package_digest(root: Path) -> str:
    """各平台结果一致的内容摘要。

    Windows 的 Path 比较不区分大小写，直接排序会让同一个包在不同系统上得到不同摘要，
    所以按路径分段的原始字符排序。
    """
    root = filesystem_path(root)
    if root.is_symlink() or not root.is_dir():
        raise PackageError("伙伴包目录无效。")
    paths = list(root.rglob("*"))
    for path in paths:
        if path.is_symlink():
            raise PackageError("伙伴包不能包含符号链接。")
        if any(part in _DEVELOPMENT_PARTS for part in path.relative_to(root).parts):
            raise PackageError("伙伴交付包不能包含开发历史、环境、字节码或日志。")
    return _digest(root, paths)


def installed_digest(root: Path) -> str:
    """安装后的目录里会多出运行环境和日志，跳过它们再算；没被改过时与安装包的摘要相同。"""
    root = filesystem_path(root)
    paths = []
    for current, folders, files in os.walk(root):
        folder = Path(current)
        folders[:] = [name for name in folders if name not in _DEVELOPMENT_PARTS]
        paths += [folder / name for name in files if name not in _DEVELOPMENT_PARTS]
        if any((folder / name).is_symlink() for name in (*folders, *files)):
            raise PackageError("伙伴包不能包含符号链接。")
    return _digest(root, paths)


def _digest(root: Path, paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda item: item.relative_to(root).parts):
        if path.is_file() and path.name != ".local_source_sha256":
            relative = path.relative_to(root).as_posix().encode()
            digest.update(len(relative).to_bytes(8, "big"))
            digest.update(relative)
            digest.update(path.stat().st_size.to_bytes(8, "big"))
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(_CHUNK), b""):
                    digest.update(chunk)
    return digest.hexdigest()


def file_sha256(path: Path) -> str:
    with filesystem_path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pack_directory(root: Path, target: Path) -> dict[str, int | str]:
    """把目录打成 zip，返回写进市场目录的五项数据。"""
    root = filesystem_path(root)
    digest = package_digest(root)
    files = sorted((path for path in root.rglob("*") if path.is_file()), key=lambda item: item.relative_to(root).parts)
    require_distinct_paths(path.relative_to(root).as_posix() for path in files)
    unpacked = 0
    with zipfile.ZipFile(filesystem_path(target), "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            name = portable_path(path.relative_to(root).as_posix())
            info = zipfile.ZipInfo(name, _ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            content = path.read_bytes()
            unpacked += len(content)
            archive.writestr(info, content)
    return {"sha256": file_sha256(target), "size": filesystem_path(target).stat().st_size,
            "digest": digest, "fileCount": len(files), "unpackedSize": unpacked}


def unpack_archive(archive_path: Path, target: Path, *, file_count: int, unpacked_size: int, digest: str) -> None:
    """解到一个尚不存在的目录，它的上级目录必须已经存在。任何一项对不上都删掉已解出的内容并报错。"""
    target = filesystem_path(target)
    target.mkdir()
    try:
        _unpack(filesystem_path(archive_path), target, file_count, unpacked_size)
        if package_digest(target) != digest:
            raise PackageError("伙伴包内容与市场目录不一致。")
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as exc:
        shutil.rmtree(target, ignore_errors=True)
        raise PackageError("伙伴包已损坏。") from exc
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise


def _unpack(archive_path: Path, target: Path, file_count: int, unpacked_size: int) -> None:
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) != file_count or sum(entry.file_size for entry in entries) != unpacked_size:
            raise PackageError("伙伴包的文件数或大小与市场目录不一致。")
        seen: set[str] = set()
        for entry in entries:
            name = portable_path(entry.filename)
            mode = entry.external_attr >> 16
            if entry.is_dir() or entry.flag_bits & 0x1 or (mode and not stat.S_ISREG(mode)):
                raise PackageError("伙伴包只能包含普通文件。")
            if name in seen:
                raise PackageError("伙伴包含有重复的文件路径。")
            seen.add(name)
        require_distinct_paths(seen)
        remaining = unpacked_size
        for entry in entries:
            destination = target / entry.filename
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, destination.open("xb") as output:
                while chunk := source.read(min(_CHUNK, remaining + 1)):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise PackageError("伙伴包解压后的大小与市场目录不一致。")
                    output.write(chunk)
        if remaining:
            raise PackageError("伙伴包解压后的大小与市场目录不一致。")
