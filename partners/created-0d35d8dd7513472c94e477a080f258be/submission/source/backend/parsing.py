from __future__ import annotations

import csv
import io
import json
from typing import Any

try:
    from .store import DomainError, validate_requirement_fields
except ImportError:  # pragma: no cover
    from store import DomainError, validate_requirement_fields

MAX_ROWS = 500

_ALIASES: dict[str, set[str]] = {
    "title": {"标题", "title", "需求标题", "需求", "需求名称", "name"},
    "detail": {"描述", "详情", "detail", "description", "需求描述"},
    "source": {"来源", "source"},
    "category": {"类别", "分类", "category"},
    "priority": {"优先级", "priority"},
    "estimatedHours": {"预估工时", "工时", "hours", "estimatedhours", "estimated_hours"},
}


def _detect_format(filename: str, text: str) -> str:
    name = (filename or "").strip().lower()
    if name.endswith(".json"):
        return "json"
    if name.endswith(".csv"):
        return "csv"
    if name.endswith(".txt") or name.endswith(".md"):
        return "lines"
    stripped = text.strip()
    first_line = stripped.splitlines()[0] if stripped else ""
    if stripped.startswith("[") or stripped.startswith("{"):
        return "json"
    if "," in first_line and any(k in first_line.lower() for k in ("标题", "title", "需求")):
        return "csv"
    return "lines"


def _parse_lines(text: str) -> dict[str, Any]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise DomainError(400, "导入内容为空，请粘贴需求文本或选择文件")
    if len(lines) > MAX_ROWS:
        raise DomainError(400, f"单次最多导入 {MAX_ROWS} 条需求")
    drafts: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for idx, line in enumerate(lines, start=1):
        try:
            drafts.append(validate_requirement_fields({"title": line}))
        except DomainError as exc:
            failed.append({"row": idx, "message": exc.message})
    return {"drafts": drafts, "failed": failed, "total": len(lines)}


def _parse_csv(text: str) -> dict[str, Any]:
    reader = csv.reader(io.StringIO(text))
    rows = [row for row in reader if any(str(cell).strip() for cell in row)]
    if not rows:
        raise DomainError(400, "CSV 内容为空，请检查文件")
    header = [str(cell).strip().lstrip("\ufeff") for cell in rows[0]]
    colmap: dict[str, int] = {}
    for index, raw in enumerate(header):
        key = raw.strip().lower().replace(" ", "")
        for field, names in _ALIASES.items():
            if key in {n.lower() for n in names}:
                colmap.setdefault(field, index)
    if "title" not in colmap:
        raise DomainError(400, "CSV 缺少「标题」列，请检查表头（需包含：标题, 描述, 来源, 类别, 优先级, 预估工时）")
    data_rows = rows[1:]
    if not data_rows:
        raise DomainError(400, "CSV 只有表头，没有需求数据")
    if len(data_rows) > MAX_ROWS:
        raise DomainError(400, f"单次最多导入 {MAX_ROWS} 条需求")
    drafts: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for idx, row in enumerate(data_rows, start=2):
        record: dict[str, Any] = {}
        for field, col in colmap.items():
            record[field] = row[col].strip() if col < len(row) else ""
        try:
            drafts.append(validate_requirement_fields(record))
        except DomainError as exc:
            failed.append({"row": idx, "message": exc.message})
    return {"drafts": drafts, "failed": failed, "total": len(data_rows)}


def _parse_json(text: str) -> dict[str, Any]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DomainError(400, f"JSON 解析失败：第 {exc.lineno} 行附近格式有误")
    if isinstance(payload, dict):
        payload = payload.get("items")
    if not isinstance(payload, list):
        raise DomainError(400, "JSON 需为需求数组，或包含 items 数组的对象")
    if not payload:
        raise DomainError(400, "JSON 中没有需求数据")
    if len(payload) > MAX_ROWS:
        raise DomainError(400, f"单次最多导入 {MAX_ROWS} 条需求")
    drafts: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for idx, item in enumerate(payload, start=1):
        try:
            if not isinstance(item, dict):
                raise DomainError(400, "每条需求需为对象")
            drafts.append(validate_requirement_fields(item))
        except DomainError as exc:
            failed.append({"row": idx, "message": exc.message})
    return {"drafts": drafts, "failed": failed, "total": len(payload)}


def parse_import_text(filename: Any, content: Any) -> dict[str, Any]:
    if content is None or not isinstance(content, str):
        raise DomainError(400, "导入内容为空，请粘贴需求文本或选择文件")
    text = content.lstrip("\ufeff")
    if not text.strip():
        raise DomainError(400, "导入内容为空，请粘贴需求文本或选择文件")
    name = filename if isinstance(filename, str) else ""
    fmt = _detect_format(name, text)
    if fmt == "json":
        return _parse_json(text)
    if fmt == "csv":
        return _parse_csv(text)
    return _parse_lines(text)
