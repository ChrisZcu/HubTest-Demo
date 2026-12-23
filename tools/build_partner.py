#!/usr/bin/env python3
"""从提交内容构建伙伴包。内网检查和 GitHub 上的独立重建运行同一份程序。

    build_partner.py build   partners/<id> --output 目录    # 首次构建：生成依赖锁和 build.json
    build_partner.py rebuild partners/<id> --output 目录    # 从源码重新推导，并与仓库里的锁和 build.json 逐字节比较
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
from datetime import datetime, timezone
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
_LOCK_LINE = re.compile(r"[a-z0-9][a-z0-9._-]*==[A-Za-z0-9.!+_-]+( ; [^@\\]+)?( \\)?|    --hash=sha256:[0-9a-f]{64}( \\)?")
_LOCKED_AT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
PYPI = "https://pypi.org/simple"
# 连不上依赖源不是作者的问题，要重试而不是退回。
_NETWORK = re.compile(r"Failed to fetch|error sending request|Could not connect|timed out|HTTP status server error", re.I)
_TIMEOUT = 300
# 每个用户打开市场都会下载全部伙伴的这份资料，不能让一个伙伴把它撑大。
MAX_RECORD = 64 << 10


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def _run(command: list[str], cwd: Path) -> subprocess.CompletedProcess:
    # 不把本机的凭据和代理以外的环境带进构建。
    keep = {"PATH", "HOME", "TMPDIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
            "UV_CACHE_DIR", "SSL_CERT_FILE"}
    environment = {key: value for key, value in os.environ.items() if key in keep}
    # 只解析依赖，不需要另外下载 Python。
    environment["UV_PYTHON_DOWNLOADS"] = "never"
    return subprocess.run(command, cwd=cwd, env=environment,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=_TIMEOUT, check=False)


def _uv(arguments: list[str], root: Path, cache: Path) -> subprocess.CompletedProcess:
    result = _run([str(tool("uv", cache)), "pip", *arguments], root)
    if result.returncode and _NETWORK.search(result.stderr):
        raise RuntimeError("暂时连不上 PyPI：" + result.stderr.strip()[-600:])
    return result


def _uv_problem(stderr: str) -> str:
    """去掉工具自己的日志，只留结论。"""
    found = re.search(r"^\s*(×|error:).*", stderr, re.M | re.S)
    text = found[0] if found else stderr
    return " ".join(re.sub(r"[×╰─▶│]|\berror:", " ", text).split())[:2000]


def _bundle(files: dict[str, str], appearance: str, metadata: dict, package: Path, cache: Path) -> None:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        # 与工坊相同：界面可以引用项目里的共享文件，并按项目自己的 tsconfig.json 编译。
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode())
        output = root / ".hub-out"
        result = _run([str(tool("esbuild", cache)), "frontend-src/index.tsx", "--bundle", "--format=iife", "--platform=browser",
                       "--external:react", "--external:react-dom", "--external:@alayadb-ai/partner-ui",
                       "--jsx-factory=React.createElement", "--jsx-fragment=React.Fragment", "--log-level=warning",
                       "--metafile=" + str(output / "meta.json"), "--outfile=" + str(output / "index.js")], root)
        if result.returncode:
            raise SubmissionError(["界面编译失败：" + result.stderr.strip()[-2000:].replace(str(root), "")])
        for name in json.loads((output / "meta.json").read_text(encoding="utf-8"))["inputs"]:
            resolved = (root / name).resolve()
            if not resolved.is_relative_to(root) or "node_modules" in resolved.parts:
                raise SubmissionError([f"界面引用了项目以外的文件：{name}"])
        bundle = (output / "index.js").read_text(encoding="utf-8")
        styles = output / "index.css"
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


def _lock(requirements: str, contract: dict, locked_at: str, cache: Path) -> str:
    """生成同时适用于各平台的依赖锁。

    只看 locked_at 之前发布到 PyPI 的文件，所以任何人都能从源码重新推导出同一份锁，
    不需要相信生成它的那台机器。
    """
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "requirements.in").write_text(requirements + "\n" + "\n".join(contract["sdkDependencies"]) + "\n", encoding="utf-8")
        result = _uv(["compile", "requirements.in", "--universal", "--generate-hashes",
                       "--python-version", contract["pythonMinor"], "--no-build", "--no-header", "--no-annotate",
                       "--no-emit-index-url", "--no-emit-find-links", "--no-config", "--default-index", PYPI,
                       "--exclude-newer", locked_at, "--output-file", "requirements.lock"], root, cache)
        if result.returncode:
            raise SubmissionError(["依赖无法安装：" + _uv_problem(result.stderr)])
        lock = (root / "requirements.lock").read_text(encoding="utf-8")
    unexpected = [line for line in lock.splitlines() if line.strip() and not _LOCK_LINE.fullmatch(line)]
    if unexpected:
        raise SubmissionError(["依赖锁里出现了 PyPI 以外的来源：" + unexpected[0]])
    return lock


def _platforms(lock: str, contract: dict, cache: Path) -> list[str]:
    """逐个平台确认锁里的包都有现成的安装文件，安装时不需要在用户电脑上编译。"""
    supported, reasons = [], []
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "requirements.lock").write_text(lock, encoding="utf-8")
        for name, triple in contract["platforms"].items():
            result = _uv(["install", "--dry-run", "--no-config", "--no-build", "--require-hashes", "--no-deps",
                           "--default-index", PYPI, "--python-platform", triple, "--python-version", contract["pythonMinor"], "--target", "target",
                           "-r", "requirements.lock"], root, cache)
            if result.returncode:
                reasons.append(f"{name}：{_uv_problem(result.stderr)}")
            else:
                supported.append(name)
    if not supported:
        raise SubmissionError(["依赖在所有平台上都没有现成的安装包。", *reasons])
    return supported


def build(partner: Path, output: Path, cache: Path, *, locked_at: str) -> dict:
    if not isinstance(locked_at, str) or not _LOCKED_AT.fullmatch(locked_at):
        raise SubmissionError(["build.json 的依赖锁定时间无效。"])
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
    locked = _lock(files.get("backend/requirements.txt", ""), contract, locked_at, cache)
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
        "notes": facts["notes"], "license": facts.get("license"), "termsVersion": facts["termsVersion"], "lockedAt": locked_at,
        "permissions": sorted(set(metadata.get("permissions", []))), "externalHosts": external_hosts({**files, "../appearance.js": appearance}),
        "platforms": platforms, "minBoxVersion": contract["minBoxVersion"],
        # zip 的字节取决于压缩库版本，不能跨机器比较；这里只记内容，zip 的摘要以发布附件为准。
        "package": {key: packed[key] for key in ("digest", "fileCount", "unpackedSize")},
    }
    (output / "requirements.lock").write_bytes(locked.encode())
    raw = _json(record).encode()
    if len(raw) > MAX_RECORD:
        raise SubmissionError(["名称、简介、更新说明、权限和外部地址加起来太长，请精简。"])
    (output / "build.json").write_bytes(raw)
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
            build(partner, options.output, options.cache.resolve(), locked_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        else:
            committed = json.loads((partner / "build.json").read_text(encoding="utf-8"))
            build(partner, options.output, options.cache.resolve(), locked_at=committed["lockedAt"])
            for name in ("requirements.lock", "build.json"):
                if (options.output / name).read_bytes() != (partner / name).read_bytes():
                    raise SubmissionError([f"重建结果与仓库里的 {name} 不一致。"])
    except SubmissionError as exc:
        print("\n".join(exc.problems), file=sys.stderr)
        return 3
    print((options.output / "build.json").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
