"""检查作者提交的内容。只读文本，不运行其中任何代码。"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from alayabox_shared.partner_package import PackageError, portable_path, require_distinct_paths
from safety import safety_problems

PARTNER_ID = re.compile(r"created-[0-9a-f]{32}")
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
_FIELDS = {"schemaVersion": int, "partnerId": str, "version": str, "notes": str, "termsVersion": str}
_PLATFORM_MODULES = {"backend", "alayapilot", "alayadata", "alayamem"}
_PLATFORM_PACKAGES = {"alayapilot", "alayadata", "alayamem", "alayaboxpartnersdk"}
# 安装时会被忽略的名字，留在包里会让内容核对失败；.gitattributes 会让公开仓库里的源码和提交的不一样。
_RESERVED_NAMES = {".gitattributes", ".ds_store", ".idea", ".vscode", ".local_source_sha256"}
_REQUIREMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9._, -]+\])?\s*([<>=!~]=?[^;@]*)?(;.*)?")
_HOST = re.compile(r"\b(?:https?|wss?)://([A-Za-z0-9.-]+)")
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "www.w3.org"}

# 只收格式明确的凭据；看起来像乱码的普通内容不拦。
_CREDENTIALS = {
    "私钥": re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"),
    "模型服务密钥": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "GitHub 令牌": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})"),
    "AWS 访问密钥": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "腾讯云密钥": re.compile(r"\bAKID[A-Za-z0-9]{32}\b"),
    "阿里云密钥": re.compile(r"\bLTAI[A-Za-z0-9]{12,30}\b"),
    "Google 密钥": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "Slack 令牌": re.compile(r"\bxox[abprs]-[0-9A-Za-z-]{10,}"),
    "带密码的地址": re.compile(r"\b[a-z][a-z0-9+.-]{0,30}://[^\s/:@\"'{}<>$]+:[^\s/@\"'{}<>$]+@[A-Za-z0-9.-]+"),
}


class SubmissionError(ValueError):
    """提交内容不符合要求。problems 逐条给作者看。"""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


def read_submission(root: Path) -> tuple[dict, dict[str, str], str]:
    """返回提交资料、源码和换肤脚本。"""
    problems: list[str] = []
    extra = sorted(path.name for path in root.iterdir() if path.name not in {"submission.json", "source", "appearance.js"})
    if extra:
        problems.append(f"提交包里有多余的内容：{'、'.join(extra)}")
    try:
        facts = json.loads((root / "submission.json").read_text(encoding="utf-8"))
        appearance = (root / "appearance.js").read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        raise SubmissionError([*problems, "提交包缺少资料文件或格式不对。"]) from exc
    files: dict[str, str] = {}
    source = root / "source"
    for path in sorted(source.rglob("*"), key=lambda item: item.relative_to(source).parts):
        name = path.relative_to(source).as_posix()
        if path.is_symlink():
            problems.append(f"{name}：不能是符号链接。")
        elif path.is_file():
            try:
                files[portable_path(name)] = path.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                problems.append(f"{name}：只能提交 UTF-8 文本文件。")
            except PackageError:
                problems.append(f"{name}：文件名或目录名不受支持，请改名或移除。")
    try:
        require_distinct_paths(files)
    except PackageError as exc:
        problems.append(str(exc))
    if problems:
        raise SubmissionError(problems)
    return facts, files, appearance


def check_submission(facts: dict, files: dict[str, str], appearance: str) -> dict:
    """返回伙伴清单；有问题时一次报全。"""
    problems = [f"提交资料的 {name} 无效。" for name, kind in _FIELDS.items()
                if not isinstance(facts, dict) or type(facts.get(name)) is not kind]
    if problems:
        raise SubmissionError(problems)
    if facts["schemaVersion"] != 1:
        raise SubmissionError(["提交资料的格式版本不受支持，请更新 AlayaBox 后重新上架。"])
    license_name = facts.get("license")
    if license_name is not None and (not isinstance(license_name, str) or not license_name.strip()):
        problems.append("许可要么不填，要么写明名称。")
    if not PARTNER_ID.fullmatch(facts["partnerId"]) or not VERSION.fullmatch(facts["version"]):
        problems.append("伙伴编号或版本号无效。")
    for name in ("metadata.json", "backend/main.py", "frontend-src/index.tsx"):
        if name not in files:
            problems.append(f"缺少 {name}。")
    if problems:
        raise SubmissionError(problems)
    metadata = _metadata(facts, files["metadata.json"], problems)
    for name, content in files.items():
        if name.endswith(".py"):
            problems += _python_problems(name, content)
        reserved = _RESERVED_NAMES.intersection(name.casefold().split("/"))
        if reserved and (".gitattributes" in reserved or not name.startswith("frontend-src/")):
            problems.append(f"{name}：{'、'.join(sorted(reserved))} 是平台保留的名字，请改名或移除。")
    problems += _requirement_problems(files.get("backend/requirements.txt", ""))
    for name in ("frontend/index.js", "frontend/index.css", "backend/requirements.lock",
                 "backend/workshop-environment.json", "backend/editable-dependencies.json"):
        if name in {item.casefold() for item in files}:
            problems.append(f"{name}：由平台生成，不能提交。")
    # 换个不可能与源码重名的名字，否则会盖住作者自己的同名文件，那个文件就漏检了。
    everything = {**files, "../appearance.js": appearance, "../submission.json": json.dumps(facts, ensure_ascii=False)}
    problems += safety_problems(everything) + credential_problems(everything)
    if problems:
        raise SubmissionError(problems)
    return metadata


def _metadata(facts: dict, raw: str, problems: list[str]) -> dict:
    try:
        metadata = json.loads(raw)
        partner = metadata["partner"]
        checks = {
            "metadata.json 的伙伴编号与提交资料不一致。": metadata["id"] == partner["id"] == facts["partnerId"],
            "metadata.json 的版本与提交资料不一致。": metadata["version"] == facts["version"],
            "伙伴名称不能为空。": isinstance(metadata["name"], str) and bool(metadata["name"].strip()),
            "伙伴简介格式无效。": isinstance(metadata.get("description", ""), str),
            "伙伴图标格式无效。": isinstance(metadata.get("icon", ""), str),
            "伙伴权限格式无效。": isinstance(metadata.get("permissions", []), list)
                          and all(isinstance(item, str) and item.strip() for item in metadata.get("permissions", [])),
            "伙伴不能申请工坊开发权限。": "partner.develop" not in metadata.get("permissions", []),
            "界面版本不受支持。": metadata["frontend"]["uiApiVersion"] == "2",
            "启动方式不受支持。": metadata["runtimeRequirements"]["launchProtocol"] == "env-v1",
        }
    except (ValueError, KeyError, TypeError):
        problems.append("metadata.json 缺少必要内容或格式不对。")
        return {}
    problems += [message for message, passed in checks.items() if not passed]
    return metadata


def _python_problems(name: str, content: str) -> list[str]:
    try:
        tree = ast.parse(content, filename=name)
    except (RecursionError, MemoryError):
        return []  # 恶意代码检查会报告无法检查。
    except (SyntaxError, ValueError) as exc:
        return [f"{name}：Python 语法错误（第 {getattr(exc, 'lineno', None) or '?'} 行）。"]
    problems = []
    for node in ast.walk(tree):
        modules = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                   else [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else [])
        problems += [f"{name} 第 {node.lineno} 行：不能直接导入平台组件 {module}。"
                     for module in modules if module.split(".")[0].lower() in _PLATFORM_MODULES]
    return problems


def _requirement_problems(content: str) -> list[str]:
    problems = []
    for number, line in enumerate(content.splitlines(), 1):
        line = line.split(" #")[0].strip()
        if not line or line.startswith("#"):
            continue
        if not _REQUIREMENT.fullmatch(line):
            problems.append(f"backend/requirements.txt 第 {number} 行：只支持标准的包名和版本，不支持网址、本机路径或安装选项。")
        elif re.sub(r"[-_.]", "", re.match(r"[A-Za-z0-9._-]+", line)[0]).lower() in _PLATFORM_PACKAGES:
            problems.append(f"backend/requirements.txt 第 {number} 行：平台自带的包不需要声明。")
    return problems


def credential_problems(files: dict[str, str]) -> list[str]:
    """报告位置和种类，不回显匹配到的内容。"""
    return [f"{name} 第 {number} 行：疑似{kind}，公开后无法收回，请移除。"
            for name, content in files.items() for number, line in enumerate(content.splitlines(), 1)
            for kind, pattern in _CREDENTIALS.items() if pattern.search(line)]


def external_hosts(files: dict[str, str]) -> list[str]:
    """代码里写明的外部地址。运行时拼出来的地址扫不到，所以只作提示。"""
    found = {match.lower().rstrip(".") for name, content in files.items() if name.endswith((".py", ".ts", ".tsx", ".js", ".jsx"))
             for match in _HOST.findall(content)}
    return sorted(host for host in found if "." in host and host not in _LOCAL_HOSTS)
