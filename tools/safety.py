"""找出写得明显的恶意代码。只读文本，不运行。

只拦正常伙伴没有理由写的内容，刻意隐藏的写法挡不住，所以通过检查不等于安全。
"""
from __future__ import annotations

import ast
import re
from collections.abc import Iterator

_RUNNERS = {"exec", "eval", "compile"}
_DECODERS = {"b64decode", "b32decode", "b16decode", "a85decode", "b85decode", "urlsafe_b64decode", "standard_b64decode",
             "decompress", "fromhex", "unhexlify"}
_FETCHERS = {"urlopen", "urlretrieve"}
_FETCH_MODULES = {"requests", "httpx", "urllib", "urllib3", "aiohttp"}
_FETCH_METHODS = {"get", "post", "request", "stream", "urlopen"}
_COMMANDS = {"system", "popen", "run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput",
             "create_subprocess_shell", "create_subprocess_exec"}
_COMMAND_MODULES = {"os", "subprocess", "asyncio"}

# 每条规则的几段要依次出现。逐段往后找，耗时只随长度增长；写成一个带 .* 的正则会被重复内容拖死。
_COMMAND_RULES = (
    ((r"\b(?:curl|wget)\b", r"\|\s{0,9}(?:sudo\s{1,9})?(?:[\w./-]{0,99}/)?(?:ba|z|da)?(?:sh|python[0-9.]*)\b"), "不能下载脚本后直接运行。"),
    ((r"(?i)\bpowershell\b", r"(?i)\s-e(?:nc|ncodedcommand)?\s"), "不能运行编码过的 PowerShell 命令。"),
    ((r"(?i)\bDownloadString\b",), "不能下载脚本后直接运行。"),
    ((r"\b(?:pip[0-9.]*|pipx)\s{1,9}install\b|\buv\s{1,9}(?:pip|tool|add)\b|\bnpm\s{1,9}(?:install|i|ci)\b",),
     "不能在运行时安装依赖，请写进 backend/requirements.txt。"),
    ((r"(?i)\bcrontab\b|\blaunchctl\s{1,9}(?:load|bootstrap|submit)\b",), "不能设置开机自启或系统定时任务，请使用 AlayaBox 的定时任务。"),
    ((r"(?i)\bschtasks\b", r"(?i)/create\b"), "不能设置开机自启或系统定时任务，请使用 AlayaBox 的定时任务。"),
    ((r"(?i)\breg(?:\.exe)?\s{1,9}add\b", r"(?i)\\Run\b"), "不能设置开机自启或系统定时任务，请使用 AlayaBox 的定时任务。"),
    ((r"\bsecurity\s{1,9}(?:find-(?:generic|internet)-password|dump-keychain)\b",), "不能读取系统钥匙串。"),
)
# 整个字符串就是一个路径或路径中的一段时才算，说明文字里提到不算。
_PATH_RULES = (
    (re.compile(r"(?:.*[\\/])?\.ssh(?:[\\/](?:id_\w+|authorized_keys))?|id_(?:rsa|ed25519|ecdsa)", re.I), "不能访问 SSH 密钥。"),
    (re.compile(r"(?:.*[\\/])?\.aws[\\/]credentials|(?:.*[\\/])?\.gnupg(?:[\\/].*)?", re.I), "不能访问其他软件的密钥。"),
    (re.compile(r"(?:.*[\\/])?(?:Login Data|login\.keychain(?:-db)?|Library/Keychains(?:[\\/].*)?)"), "不能读取浏览器或系统保存的密码。"),
    (re.compile(r"(?:.*[\\/])?Library/LaunchAgents(?:[\\/].*)?|LaunchAgents|.*\\CurrentVersion\\Run(?:Once)?|.*\\Start Menu\\Programs\\Startup.*", re.I),
     "不能设置开机自启，请使用 AlayaBox 的定时任务。"),
)
_FRONTEND_RULES = (
    # 这些是 AlayaBox 自己的账号、密钥、数据迁移和升级功能，名字足够独特，换个变量名调用也能认出来。
    (re.compile(r"\b\w*(?:AuthToken|BoxAccount\w*|MaaSSubscription|ServiceKey|UserData(?:Archive|Export|Import)|EnterpriseBootstrap"
                r"|DiagnosticReport\w*|EmbeddingServiceConfig|GpuOcrServiceConfig)\b"),
     "不能调用 AlayaBox 的账号、密钥或数据迁移功能。"),
    (re.compile(r"(?<![\w.$])eval\s*\(|\bnew\s+Function\s*\("), "不能运行拼出来的代码。"),
    (re.compile(r"createElement\s*\(\s*['\"`]script['\"`]|\bimport\s*\(\s*['\"`]https?:|\bimportScripts\s*\("),
     "不能加载外部脚本，请把代码放进项目里。"),
)
# 行首或空白之后的 //，以及文档注释里以 * 开头的行。网址里的 // 前面没有空白。
_LINE_COMMENT = re.compile(r"(?:^|(?<=\s))(?://|\* ).*", re.M)
# 打包工具会当作代码处理的全部后缀。
_FRONTEND_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")


def safety_problems(files: dict[str, str]) -> list[str]:
    problems = []
    for name, content in files.items():
        if name.endswith(".py"):
            try:
                problems += _python(name, content)
            except (RecursionError, MemoryError):
                problems.append(f"{name}：太大或嵌套太深，无法检查，请拆分或简化。")
        elif name.endswith((".sh", ".bat", ".ps1")):
            found: set[tuple[int, str]] = set()
            for number, line in _shell_lines(content):
                _command(number, line, found)
            problems += _described(name, found)
        elif name.endswith(_FRONTEND_SUFFIXES):
            code = _LINE_COMMENT.sub("", content)
            problems += [f"{name} 第 {code.count(chr(10), 0, match.start()) + 1} 行：{message}"
                         for pattern, message in _FRONTEND_RULES if (match := pattern.search(code))]
    return problems


def _shell_lines(content: str) -> Iterator[tuple[int, str]]:
    """去掉注释，把续行接成一条命令。"""
    start, parts = 1, []
    for number, line in enumerate(content.splitlines(), 1):
        line = line.strip()
        if line.startswith(("#", "::", "REM ")):
            continue
        if not parts:
            start = number
        continued = line.endswith(("\\", "^", "`"))
        parts.append(line[:-1] if continued else line)
        if not continued and not line.endswith("|"):
            yield start, " ".join(parts)
            parts = []
    if parts:
        yield start, " ".join(parts)


def _python(name: str, content: str) -> list[str]:
    try:
        tree = ast.parse(content, filename=name)
    except (SyntaxError, ValueError):
        return []  # 语法错误另有提示。
    aliases = _aliases(tree)
    values = _values(tree)
    tainted = _tainted(values, aliases)
    found: set[tuple[int, str]] = set()
    commands: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            path = _path(node.func, aliases)
            if path[-1] in _RUNNERS and path[:-1] in ((), ("builtins",)) and any(_decoded_or_fetched(item, aliases, tainted) for item in _arguments(node)):
                found.add((node.lineno, "不能运行解码出来或从网上下载的代码。"))
            if path[-2:] in (("marshal", "loads"), ("marshal", "load")):
                found.add((node.lineno, "不能加载编译过的 Python 代码，请提交源码。"))
            if path[0] in _COMMAND_MODULES and path[-1] in _COMMANDS:
                _command(node.lineno, " ".join(filter(None, map(_text, _arguments(node)))), found)
                commands.update(item.id for item in _arguments(node) if isinstance(item, ast.Name))
        elif isinstance(node, (ast.List, ast.Tuple)):
            # 命令常常先存进变量再运行。第一项是程序名时才当作命令，免得误伤成段的说明文字。
            if node.elts and re.fullmatch(r"[\w./\\:-]*", _text(node.elts[0])):
                _command(node.lineno, _text(node), found)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.update((node.lineno, message) for pattern, message in _PATH_RULES if pattern.fullmatch(node.value))
    for variable in commands:
        for value in values.get(variable, ()):
            _command(value.lineno, _text(value), found)
    return _described(name, found)


def _values(tree: ast.AST) -> dict[str, list[ast.expr]]:
    """每个变量在整个文件里被赋过的值，不区分作用域。"""
    values: dict[str, list[ast.expr]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and node.value:
            targets, value = [node.target], node.value
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                values.setdefault(target.id, []).append(value)
    return values


def _tainted(values: dict[str, list[ast.expr]], aliases: dict[str, tuple[str, ...]]) -> set[str]:
    """值来自解码或下载的变量，包括辗转赋值得到的。"""
    used_by: dict[str, set[str]] = {}
    pending = []
    for name, items in values.items():
        for value in items:
            if _decoded_or_fetched(value, aliases, set()):
                pending.append(name)
            for item in ast.walk(value):
                if isinstance(item, ast.Name):
                    used_by.setdefault(item.id, set()).add(name)
    found: set[str] = set()
    while pending:
        name = pending.pop()
        if name not in found:
            found.add(name)
            pending.extend(used_by.get(name, ()))
    return found


def _described(name: str, found: set[tuple[int, str]]) -> list[str]:
    return [f"{name} 第 {line} 行：{message}" for line, message in sorted(found)]


def _command(line: int, text: str, found: set[tuple[int, str]]) -> None:
    for steps, message in _COMMAND_RULES:
        position = 0
        for step in steps:
            match = re.compile(step).search(text, position)
            if match is None:
                break
            position = match.end()
        else:
            found.add((line, message))


def _arguments(node: ast.Call) -> list[ast.expr]:
    return [*node.args, *(item.value for item in node.keywords)]


def _aliases(tree: ast.AST) -> dict[str, tuple[str, ...]]:
    """import x as y、from x import y as z、y = x.z 之后的名字各自指什么。"""
    names: dict[str, tuple[str, ...]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update({item.asname: tuple(item.name.split(".")) for item in node.names if item.asname})
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.update({item.asname or item.name: (*node.module.split("."), item.name) for item in node.names})
    functions = {target.id: _path(node.value, names) for node in ast.walk(tree)
                 if isinstance(node, ast.Assign) and isinstance(node.value, (ast.Attribute, ast.Name))
                 for target in node.targets if isinstance(target, ast.Name)}
    return {**functions, **names}


def _path(node: ast.expr, aliases: dict[str, tuple[str, ...]]) -> tuple[str, ...]:
    if isinstance(node, ast.Name):
        return aliases.get(node.id, (node.id,))
    if isinstance(node, ast.Attribute):
        return (*_path(node.value, aliases), node.attr)
    return ("",)


def _decoded_or_fetched(node: ast.expr, aliases: dict[str, tuple[str, ...]], tainted: set[str]) -> bool:
    for item in ast.walk(node):
        if isinstance(item, ast.Name) and item.id in tainted:
            return True
        if isinstance(item, ast.Call):
            path = _path(item.func, aliases)
            if path[-1] in _DECODERS | _FETCHERS or path[0] in _FETCH_MODULES and path[-1] in _FETCH_METHODS:
                return True
    return False


def _text(node: ast.expr) -> str:
    """命令里写明的文字；变量用空格代替。"""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else ""
    if isinstance(node, ast.JoinedStr):
        return "".join(_text(item) or " " for item in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _text(node.left) + _text(node.right)
    if isinstance(node, (ast.List, ast.Tuple)):
        return " ".join(_text(item) for item in node.elts)
    return ""
