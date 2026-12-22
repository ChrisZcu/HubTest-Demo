#!/usr/bin/env python3
"""从提交内容构建伙伴包。内网检查和 GitHub 上的独立重建运行同一份程序。

    build_partner.py build   partners/<id> --output 目录    # 首次构建：生成依赖锁和 build.json
    build_partner.py rebuild partners/<id> --output 目录    # 用已提交的锁重建，并与 build.json 逐字节比较
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if sys.version_info < (3, 11):
    raise SystemExit("需要 Python 3.11 或更高版本。")

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from alayabox_shared.partner_package import pack_directory, package_digest  # noqa: E402
from submission import SubmissionError, check_submission, external_hosts, read_submission  # noqa: E402
from toolchain import tool  # noqa: E402

BUILDER_VERSION = "hub-build-v1"
_GLOBAL_SELECTOR = re.compile(r"^(html|body|:root)\b|^\*(\s|:|$)")
_HOST_TOKEN = re.compile(r"(?<![\w(-])--(partner|alayadb-ai|mantine)-[\w-]+\s*:")
_TIMEOUT = 300


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def _run(command: list[str], cwd: Path) -> subprocess.CompletedProcess:
    # 不把本机的凭据和代理以外的环境带进构建。
    keep = {"PATH", "HOME", "TMPDIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
            "UV_CACHE_DIR", "UV_DEFAULT_INDEX", "SSL_CERT_FILE"}
    return subprocess.run(command, cwd=cwd, env={key: value for key, value in os.environ.items() if key in keep},
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=_TIMEOUT, check=False)


def _bundle(files: dict[str, str], appearance: str, metadata: dict, package: Path, cache: Path) -> None:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        for name, content in files.items():
            if name.startswith("frontend-src/"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content.encode())
        result = _run([str(tool("esbuild", cache)), "frontend-src/index.tsx", "--bundle", "--format=iife", "--platform=browser",
                       "--external:react", "--external:react-dom", "--external:@alayadb-ai/partner-ui",
                       "--jsx-factory=React.createElement", "--jsx-fragment=React.Fragment", "--log-level=warning",
                       "--tsconfig-raw={}", "--metafile=meta.json", "--outfile=out/index.js"], root)
        if result.returncode:
            raise SubmissionError(["界面编译失败：" + result.stderr.strip()[-2000:].replace(str(root), "")])
        for name in json.loads((root / "meta.json").read_text(encoding="utf-8"))["inputs"]:
            if not (root / name).resolve().is_relative_to(root / "frontend-src"):
                raise SubmissionError([f"界面引用了项目以外的文件：{name}"])
        bundle = (root / "out/index.js").read_text(encoding="utf-8")
        styles = root / "out/index.css"
        if styles.exists():
            css = styles.read_text(encoding="utf-8")
            _require_scoped(css)
            bundle += "\n{const style=document.createElement('style');style.textContent=" + json.dumps(css) + ";document.head.appendChild(style);}\n"
    meta = {key: metadata[key] for key in ("id", "name", "version", "description", "icon") if key in metadata}
    bundle += ("\nwindow.AlayaBoxPartner.meta=" + json.dumps(meta, ensure_ascii=False)
               + ";\nwindow.AlayaBoxPartner.partner=" + json.dumps(metadata["partner"], ensure_ascii=False)
               + ";\nwindow.AlayaBoxPartner.sidebar={visible:true,group:'智能伙伴'};\n" + appearance)
    target = package / "frontend/index.js"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(bundle.encode())


def _require_scoped(css: str) -> None:
    for block in re.finditer(r"([^{}]+)\{", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        for selector in map(str.strip, block[1].split(",")):
            if selector and not selector.startswith("@") and _GLOBAL_SELECTOR.search(selector):
                raise SubmissionError([f"样式选择器「{selector[:60]}」会影响整个 AlayaBox 界面，请限定在伙伴自己的类名之下。"])
    if _HOST_TOKEN.search(css):
        raise SubmissionError(["样式不能改写 AlayaBox 的全局变量，请改用伙伴自己的变量名。"])


def _lock(requirements: str, contract: dict, existing: str | None, cache: Path) -> str:
    """生成同时适用于各平台的依赖锁。给了已有的锁就沿用其中的版本。"""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "requirements.in").write_text(requirements + "\n" + "\n".join(contract["sdkDependencies"]) + "\n", encoding="utf-8")
        lock = root / "requirements.lock"
        if existing is not None:
            lock.write_text(existing, encoding="utf-8")
        result = _run([str(tool("uv", cache)), "pip", "compile", "requirements.in", "--universal", "--generate-hashes",
                       "--python-version", contract["pythonMinor"], "--no-build", "--no-header", "--no-annotate",
                       "--no-emit-index-url", "--no-emit-find-links", "--no-config", "--output-file", "requirements.lock"], root)
        if result.returncode:
            raise SubmissionError(["依赖锁定失败：" + result.stderr.strip()[-2000:]])
        return lock.read_text(encoding="utf-8")


def _platforms(lock: str, contract: dict, cache: Path) -> list[str]:
    """逐个平台确认锁里的包都有现成的安装文件，安装时不需要在用户电脑上编译。"""
    supported, reasons = [], []
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "requirements.lock").write_text(lock, encoding="utf-8")
        for name, triple in contract["platforms"].items():
            result = _run([str(tool("uv", cache)), "pip", "install", "--dry-run", "--no-config", "--no-build", "--require-hashes", "--no-deps",
                           "--python-platform", triple, "--python-version", contract["pythonMinor"], "--target", "target",
                           "-r", "requirements.lock"], root)
            if result.returncode:
                reasons.append(f"{name}：{result.stderr.strip()[-600:]}")
            else:
                supported.append(name)
    if not supported:
        raise SubmissionError(["依赖在所有平台上都没有现成的安装包。", *reasons])
    return supported


def build(partner: Path, output: Path, cache: Path, *, lock: str | None = None) -> dict:
    contract = json.loads((HERE / "contract.json").read_text(encoding="utf-8"))
    submission = partner / "submission"
    facts, files, appearance = read_submission(submission)
    metadata = check_submission(facts, files, appearance)
    if partner.name != facts["partnerId"]:
        raise SubmissionError(["提交目录与伙伴编号不一致。"])
    if output.exists():
        shutil.rmtree(output)
    package = output / "package"
    for name, content in files.items():
        if not name.startswith("frontend-src/"):
            path = package / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode())
    _bundle(files, appearance, metadata, package, cache)
    locked = _lock(files.get("backend/requirements.txt", ""), contract, lock, cache)
    if lock is not None and locked != lock:
        raise SubmissionError(["依赖锁与依赖声明不一致。"])
    platforms = _platforms(locked, contract, cache)
    (package / "backend/requirements.lock").write_bytes(locked.encode())
    (package / "backend/workshop-environment.json").write_bytes(_json({
        "schemaVersion": 3, "lockDigest": hashlib.sha256(locked.encode()).hexdigest(),
        "runtimeContract": {"platforms": platforms, **{key: contract[key] for key in ("pythonMinor", "sdkApi", "uiApi", "launchProtocol")}},
    }).encode())
    packed = pack_directory(package, output / "package.zip")
    record = {
        "schemaVersion": 1, "builder": BUILDER_VERSION, "partnerId": facts["partnerId"], "version": facts["version"],
        "sourceDigest": package_digest(submission),
        "name": metadata["name"].strip(), "description": metadata.get("description", ""), "icon": metadata.get("icon", ""),
        "notes": facts["notes"], "license": facts.get("license"), "termsVersion": facts["termsVersion"],
        "permissions": sorted(set(metadata.get("permissions", []))), "externalHosts": external_hosts(files),
        "platforms": platforms, "minBoxVersion": contract["minBoxVersion"],
        # zip 的字节取决于压缩库版本，不能跨机器比较；这里只记内容，zip 的摘要以发布附件为准。
        "package": {key: packed[key] for key in ("digest", "fileCount", "unpackedSize")},
    }
    (output / "requirements.lock").write_bytes(locked.encode())
    (output / "build.json").write_bytes(_json(record).encode())
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("build", "rebuild"))
    parser.add_argument("partner", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()) / "alayahub-tools")
    options = parser.parse_args()
    partner = options.partner.resolve()
    try:
        if options.mode == "build":
            build(partner, options.output, options.cache.resolve())
        else:
            build(partner, options.output, options.cache.resolve(), lock=(partner / "requirements.lock").read_bytes().decode())
            if (options.output / "build.json").read_bytes() != (partner / "build.json").read_bytes():
                raise SubmissionError(["重建结果与仓库里的 build.json 不一致。"])
    except SubmissionError as exc:
        print("\n".join(exc.problems), file=sys.stderr)
        return 1
    print((options.output / "build.json").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
