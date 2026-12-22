"""按固定摘要取得 esbuild 和 uv。摘要不符就不用。"""
from __future__ import annotations

import hashlib
import io
import json
import platform
import sys
import tarfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def tool(name: str, cache: Path) -> Path:
    system = f"{sys.platform}-{platform.machine().lower()}"
    entry = json.loads((HERE / "toolchain.json").read_text(encoding="utf-8"))[name].get(system)
    if entry is None:
        raise RuntimeError(f"没有为 {system} 固定 {name}。")
    target = cache / f"{name}-{entry['sha256'][:16]}" / name
    if not target.is_file():
        with urllib.request.urlopen(entry["url"], timeout=60) as response:
            archive = response.read()
        if hashlib.sha256(archive).hexdigest() != entry["sha256"]:
            raise RuntimeError(f"{name} 的下载摘要不符。")
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as bundle:
            content = bundle.extractfile(entry["member"]).read()
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".partial")
        partial.write_bytes(content)
        partial.chmod(0o755)
        partial.replace(target)
    return target
