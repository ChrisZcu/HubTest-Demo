from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

STATUSES = ["待派发", "已派发", "处理中", "已完成"]
PRIORITIES = ["P0", "P1", "P2", "P3"]
CATEGORIES = ["功能", "缺陷", "优化", "数据", "其他"]
ACTIVE_STATUSES = ("已派发", "处理中")


class DomainError(Exception):
    def __init__(self, status_code: int, message: str, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.status_code = int(status_code)
        self.message = message
        self.extra = dict(extra or {})


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_text(value: Any, limit: int, label: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    text = value.strip()
    if len(text) > limit:
        raise DomainError(400, f"{label}不能超过 {limit} 字")
    return text


def parse_hours(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, bool):
        raise DomainError(400, "预估工时需为 0 到 200 之间的数字")
    if isinstance(value, (int, float)):
        hours = float(value)
    elif isinstance(value, str):
        text = value.strip()
        if text == "":
            return 0.0
        try:
            hours = float(text)
        except ValueError:
            raise DomainError(400, "预估工时需为 0 到 200 之间的数字")
    else:
        raise DomainError(400, "预估工时需为 0 到 200 之间的数字")
    if hours != hours or hours in (float("inf"), float("-inf")):
        raise DomainError(400, "预估工时需为 0 到 200 之间的数字")
    if hours < 0 or hours > 200:
        raise DomainError(400, "预估工时需为 0 到 200 之间的数字")
    return round(hours, 2)


def parse_capacity(value: Any) -> int:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return 5
    if isinstance(value, bool):
        raise DomainError(400, "每周可承接量需为 1 到 20 之间的整数")
    if isinstance(value, int):
        number = value
    elif isinstance(value, float) and float(value).is_integer():
        number = int(value)
    elif isinstance(value, str):
        try:
            number = int(value.strip())
        except ValueError:
            raise DomainError(400, "每周可承接量需为 1 到 20 之间的整数")
    else:
        raise DomainError(400, "每周可承接量需为 1 到 20 之间的整数")
    if number < 1 or number > 20:
        raise DomainError(400, "每周可承接量需为 1 到 20 之间的整数")
    return number


def validate_requirement_fields(draft: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(draft, dict):
        raise DomainError(400, "每条需求需为对象")
    raw_title = draft.get("title")
    if raw_title is not None and not isinstance(raw_title, str):
        raise DomainError(400, "需求标题需为文本")
    title = _clean_text(raw_title, 200, "需求标题")
    if not title:
        raise DomainError(400, "需求标题不能为空")
    detail = _clean_text(draft.get("detail", draft.get("description")), 2000, "需求描述")
    source = _clean_text(draft.get("source"), 100, "来源")
    category = _clean_text(draft.get("category"), 20, "类别") or "其他"
    if category not in CATEGORIES:
        raise DomainError(400, "类别只能是：功能、缺陷、优化、数据、其他")
    priority = _clean_text(draft.get("priority"), 10, "优先级").upper() or "P2"
    if priority not in PRIORITIES:
        raise DomainError(400, "优先级只能是：P0、P1、P2、P3")
    hours = parse_hours(draft.get("estimatedHours", draft.get("hours", draft.get("estimatedhours", draft.get("estimated_hours")))))
    return {
        "title": title,
        "detail": detail,
        "source": source,
        "category": category,
        "priority": priority,
        "estimatedHours": hours,
    }


SCHEMA = """
CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS members (
  id TEXT PRIMARY KEY, seq INTEGER NOT NULL, name TEXT NOT NULL UNIQUE, role TEXT NOT NULL DEFAULT '',
  capacity INTEGER NOT NULL DEFAULT 5, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS requirements (
  id TEXT PRIMARY KEY, seq INTEGER NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '', category TEXT NOT NULL, priority TEXT NOT NULL,
  estimated_hours REAL NOT NULL DEFAULT 0, status TEXT NOT NULL, assignee_id TEXT,
  dispatch_reason TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  dispatched_at TEXT, completed_at TEXT
);
CREATE TABLE IF NOT EXISTS dispatch_plans (
  id TEXT PRIMARY KEY, seq INTEGER NOT NULL, summary TEXT NOT NULL, status TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dispatch_plan_items (
  id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, seq INTEGER NOT NULL, requirement_id TEXT NOT NULL,
  assignee_id TEXT NOT NULL, priority TEXT NOT NULL, reason TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '待确认', skip_reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, message TEXT NOT NULL,
  requirement_id TEXT, created_at TEXT NOT NULL
);
"""


class Store:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    @contextmanager
    def _tx(self):
        with self._lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    def _next_counter(self, conn: sqlite3.Connection, name: str) -> int:
        row = conn.execute("SELECT value FROM counters WHERE name=?", (name,)).fetchone()
        value = (row["value"] if row else 0) + 1
        conn.execute(
            "INSERT INTO counters(name, value) VALUES(?, ?) "
            "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
            (name, value),
        )
        return value

    def _add_event(self, conn: sqlite3.Connection, kind: str, message: str, requirement_id: str | None, created_at: str) -> None:
        conn.execute(
            "INSERT INTO events(kind, message, requirement_id, created_at) VALUES(?,?,?,?)",
            (kind, message, requirement_id, created_at),
        )

    # ---------- requirements ----------

    def _req_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        keys = row.keys()
        return {
            "id": row["id"],
            "title": row["title"],
            "detail": row["detail"] or "",
            "source": row["source"] or "",
            "category": row["category"],
            "priority": row["priority"],
            "estimatedHours": row["estimated_hours"],
            "status": row["status"],
            "assigneeId": row["assignee_id"],
            "assigneeName": row["assignee_name"] if "assignee_name" in keys else None,
            "dispatchReason": row["dispatch_reason"] or "",
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "dispatchedAt": row["dispatched_at"],
            "completedAt": row["completed_at"],
        }

    def _fetch_requirement(self, conn: sqlite3.Connection, requirement_id: str) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT r.*, m.name AS assignee_name FROM requirements r "
            "LEFT JOIN members m ON m.id = r.assignee_id WHERE r.id=?",
            (requirement_id,),
        ).fetchone()

    def get_requirement(self, requirement_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._fetch_requirement(self.conn, requirement_id)
            if not row:
                raise DomainError(404, f"需求 {requirement_id} 不存在")
            return self._req_to_dict(row)

    def get_requirement_detail(self, requirement_id: str) -> dict[str, Any]:
        requirement = self.get_requirement(requirement_id)
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM events WHERE requirement_id=? ORDER BY id DESC LIMIT 50",
                (requirement_id,),
            ).fetchall()
        events = [
            {"id": r["id"], "kind": r["kind"], "message": r["message"], "requirementId": r["requirement_id"], "createdAt": r["created_at"]}
            for r in rows
        ]
        return {"requirement": requirement, "events": events}

    def _insert_requirements(self, conn: sqlite3.Connection, prepared: list[dict[str, Any]]) -> list[str]:
        created: list[str] = []
        for item in prepared:
            seq = self._next_counter(conn, "requirement")
            rid = f"REQ-{seq:04d}"
            now = now_iso()
            conn.execute(
                "INSERT INTO requirements(id, seq, title, detail, source, category, priority, estimated_hours, status, assignee_id, dispatch_reason, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, seq, item["title"], item["detail"], item["source"], item["category"], item["priority"], item["estimatedHours"], "待派发", None, "", now, now),
            )
            self._add_event(conn, "登记", f"登记需求 {rid}「{item['title']}」", rid, now)
            created.append(rid)
        return created

    def add_requirements(self, drafts: list[dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(drafts, list) or not drafts:
            raise DomainError(400, "请至少提供一条需求")
        if len(drafts) > 200:
            raise DomainError(400, "单次最多登记 200 条需求")
        prepared = [validate_requirement_fields(d) for d in drafts]
        with self._tx() as conn:
            created_ids = self._insert_requirements(conn, prepared)
        return {"created": [self.get_requirement(rid) for rid in created_ids], "count": len(created_ids)}

    def insert_import(self, prepared: list[dict[str, Any]], filename: str) -> list[dict[str, Any]]:
        if not prepared:
            raise DomainError(400, "没有可导入的有效需求")
        with self._tx() as conn:
            created_ids = self._insert_requirements(conn, prepared)
            now = now_iso()
            self._add_event(conn, "导入", f"从「{filename}」导入 {len(created_ids)} 条需求", None, now)
        return [self.get_requirement(rid) for rid in created_ids]

    def list_requirements(
        self,
        status: str | None = None,
        priority: str | None = None,
        category: str | None = None,
        keyword: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            if status not in STATUSES:
                raise DomainError(400, "状态只能是：待派发、已派发、处理中、已完成")
            clauses.append("r.status = ?")
            params.append(status)
        if priority:
            if priority not in PRIORITIES:
                raise DomainError(400, "优先级只能是：P0、P1、P2、P3")
            clauses.append("r.priority = ?")
            params.append(priority)
        if category:
            if category not in CATEGORIES:
                raise DomainError(400, "类别只能是：功能、缺陷、优化、数据、其他")
            clauses.append("r.category = ?")
            params.append(category)
        kw = (keyword or "").strip()
        if kw:
            like = f"%{kw}%"
            clauses.append("(r.title LIKE ? OR r.detail LIKE ? OR r.source LIKE ? OR r.id LIKE ? OR IFNULL(m.name,'') LIKE ?)")
            params.extend([like, like, like, like, like])
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        base = (
            "FROM requirements r LEFT JOIN members m ON m.id = r.assignee_id"
            + where
        )
        with self._lock:
            total = self.conn.execute("SELECT COUNT(*) AS c " + base, params).fetchone()["c"]
            lim = 200 if limit is None else max(1, min(int(limit), 200))
            rows = self.conn.execute(
                "SELECT r.*, m.name AS assignee_name " + base + " ORDER BY r.seq DESC LIMIT ?",
                params + [lim],
            ).fetchall()
        return {"items": [self._req_to_dict(r) for r in rows], "total": total}

    def dispatch_requirement(self, requirement_id: str, assignee_id: str, note: Any = None) -> dict[str, Any]:
        note_text = _clean_text(note, 500, "派发说明")
        rid = _clean_text(requirement_id, 20, "需求编号")
        aid = _clean_text(assignee_id, 20, "成员编号")
        if not rid:
            raise DomainError(400, "请提供需求编号")
        if not aid:
            raise DomainError(400, "请提供负责人编号")
        action = "unchanged"
        with self._tx() as conn:
            req = conn.execute("SELECT * FROM requirements WHERE id=?", (rid,)).fetchone()
            if not req:
                raise DomainError(404, f"需求 {rid} 不存在")
            member = conn.execute("SELECT * FROM members WHERE id=?", (aid,)).fetchone()
            if not member:
                raise DomainError(404, f"成员 {aid} 不存在")
            if req["status"] == "已完成":
                raise DomainError(409, "已完成的需求不可改派")
            now = now_iso()
            if req["status"] == "待派发":
                conn.execute(
                    "UPDATE requirements SET assignee_id=?, status='已派发', dispatch_reason=?, dispatched_at=?, updated_at=? WHERE id=?",
                    (aid, note_text, now, now, rid),
                )
                self._add_event(conn, "派发", f"{rid}「{req['title']}」派发给 {member['name']}" + (f"：{note_text}" if note_text else ""), rid, now)
                action = "dispatched"
            else:
                if req["assignee_id"] == aid:
                    action = "unchanged"
                else:
                    old = conn.execute("SELECT name FROM members WHERE id=?", (req["assignee_id"],)).fetchone()
                    old_name = old["name"] if old else "原负责人"
                    conn.execute(
                        "UPDATE requirements SET assignee_id=?, status='已派发', dispatch_reason=?, dispatched_at=?, updated_at=? WHERE id=?",
                        (aid, note_text, now, now, rid),
                    )
                    self._add_event(conn, "改派", f"{rid}「{req['title']}」从 {old_name} 改派给 {member['name']}" + (f"：{note_text}" if note_text else ""), rid, now)
                    action = "reassigned"
        return {"requirement": self.get_requirement(rid), "changed": action != "unchanged", "action": action}

    def update_requirement_status(self, requirement_id: str, status: Any) -> dict[str, Any]:
        st = _clean_text(status, 20, "状态")
        if st not in STATUSES:
            raise DomainError(400, "状态只能是：待派发、已派发、处理中、已完成")
        rid = _clean_text(requirement_id, 20, "需求编号")
        with self._tx() as conn:
            req = conn.execute("SELECT * FROM requirements WHERE id=?", (rid,)).fetchone()
            if not req:
                raise DomainError(404, f"需求 {rid} 不存在")
            cur = req["status"]
            if cur == st:
                return {"requirement": self.get_requirement(rid), "changed": False, "from": cur, "to": st}
            if cur == "已完成":
                raise DomainError(409, "已完成的需求不可再变更状态")
            if st == "待派发":
                raise DomainError(409, "需求不能退回待派发状态")
            if cur == "待派发" and st == "已派发":
                raise DomainError(409, "请通过派发操作指定负责人，再推进状态")
            if cur == "待派发" and st == "处理中":
                raise DomainError(409, "需求尚未派发，请先派发给成员")
            if cur == "待派发" and st == "已完成":
                raise DomainError(409, "需求尚未派发，请先派发并进入处理中")
            if cur == "已派发" and st == "已完成":
                raise DomainError(409, "请先标记为处理中，再标记完成")
            if cur == "处理中" and st == "已派发":
                raise DomainError(409, "需求已在处理中，不能退回已派发")
            now = now_iso()
            completed_at = now if st == "已完成" else None
            conn.execute(
                "UPDATE requirements SET status=?, updated_at=?, completed_at=COALESCE(?, completed_at) WHERE id=?",
                (st, now, completed_at, rid),
            )
            self._add_event(conn, "状态", f"{rid}「{req['title']}」从 {cur} 变为 {st}", rid, now)
        return {"requirement": self.get_requirement(rid), "changed": True, "from": cur, "to": st}

    # ---------- members ----------

    def _member_rows(self, conn: sqlite3.Connection) -> list[sqlite3.Row]:
        return conn.execute(
            "SELECT m.*, "
            "COALESCE(SUM(CASE WHEN r.status IN ('已派发','处理中') THEN 1 ELSE 0 END), 0) AS active, "
            "COALESCE(SUM(CASE WHEN r.status = '已完成' THEN 1 ELSE 0 END), 0) AS done "
            "FROM members m LEFT JOIN requirements r ON r.assignee_id = m.id "
            "GROUP BY m.id ORDER BY m.seq ASC"
        ).fetchall()

    def _member_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        capacity = int(row["capacity"])
        active = int(row["active"] or 0)
        done = int(row["done"] or 0)
        return {
            "id": row["id"],
            "name": row["name"],
            "role": row["role"] or "",
            "capacity": capacity,
            "active": active,
            "done": done,
            "remaining": max(capacity - active, 0),
            "overloaded": active >= capacity,
            "createdAt": row["created_at"],
        }

    def list_members(self) -> dict[str, Any]:
        with self._lock:
            rows = self._member_rows(self.conn)
        return {"items": [self._member_to_dict(r) for r in rows], "total": len(rows)}

    def get_member(self, member_id: str) -> dict[str, Any]:
        with self._lock:
            for r in self._member_rows(self.conn):
                if r["id"] == member_id:
                    return self._member_to_dict(r)
        raise DomainError(404, f"成员 {member_id} 不存在")

    def add_member(self, name: Any, role: Any = None, capacity: Any = None) -> dict[str, Any]:
        raw_name = name
        if raw_name is not None and not isinstance(raw_name, str):
            raise DomainError(400, "成员姓名需为文本")
        nm = _clean_text(raw_name, 30, "成员姓名")
        if not nm:
            raise DomainError(400, "成员姓名不能为空")
        rl = _clean_text(role, 50, "专长")
        cap = parse_capacity(capacity)
        with self._tx() as conn:
            dup = conn.execute("SELECT id FROM members WHERE name=?", (nm,)).fetchone()
            if dup:
                raise DomainError(409, f"已存在同名成员「{nm}」")
            seq = self._next_counter(conn, "member")
            mid = f"M-{seq:04d}"
            now = now_iso()
            conn.execute(
                "INSERT INTO members(id, seq, name, role, capacity, created_at) VALUES(?,?,?,?,?,?)",
                (mid, seq, nm, rl, cap, now),
            )
            self._add_event(conn, "成员", f"新增成员 {nm}" + (f"（{rl}）" if rl else ""), None, now)
        return self.get_member(mid)

    def delete_member(self, member_id: str) -> dict[str, Any]:
        mid = _clean_text(member_id, 20, "成员编号")
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM members WHERE id=?", (mid,)).fetchone()
            if not row:
                raise DomainError(404, f"成员 {mid} 不存在")
            active = conn.execute(
                "SELECT COUNT(*) AS c FROM requirements WHERE assignee_id=? AND status IN ('已派发','处理中')",
                (mid,),
            ).fetchone()["c"]
            if active > 0:
                raise DomainError(409, f"成员「{row['name']}」还有 {active} 条在办需求，请先改派后再移除")
            conn.execute("UPDATE requirements SET assignee_id=NULL WHERE assignee_id=?", (mid,))
            conn.execute("DELETE FROM members WHERE id=?", (mid,))
            self._add_event(conn, "成员", f"移除成员 {row['name']}", None, now_iso())
        return {"removed": mid}

    # ---------- plans ----------

    def _plan_to_dict(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        items = conn.execute(
            "SELECT i.*, r.title AS requirement_title, r.status AS requirement_status, "
            "m.name AS assignee_name, m.role AS assignee_role "
            "FROM dispatch_plan_items i "
            "LEFT JOIN requirements r ON r.id = i.requirement_id "
            "LEFT JOIN members m ON m.id = i.assignee_id "
            "WHERE i.plan_id=? ORDER BY i.seq ASC",
            (row["id"],),
        ).fetchall()
        item_list = [
            {
                "id": it["id"],
                "requirementId": it["requirement_id"],
                "requirementTitle": it["requirement_title"] or "",
                "requirementStatus": it["requirement_status"] or "",
                "assigneeId": it["assignee_id"],
                "assigneeName": it["assignee_name"] or "已移除成员",
                "assigneeRole": it["assignee_role"] or "",
                "priority": it["priority"],
                "reason": it["reason"],
                "status": it["status"],
                "skipReason": it["skip_reason"] or "",
            }
            for it in items
        ]
        return {
            "id": row["id"],
            "summary": row["summary"],
            "status": row["status"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "itemCount": len(item_list),
            "pendingCount": sum(1 for i in item_list if i["status"] == "待确认"),
            "items": item_list,
        }

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        with self._lock:
            row = self.conn.execute("SELECT * FROM dispatch_plans WHERE id=?", (plan_id,)).fetchone()
            if not row:
                raise DomainError(404, f"派发方案 {plan_id} 不存在")
            return self._plan_to_dict(self.conn, row)

    def latest_plan(self) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM dispatch_plans ORDER BY seq DESC LIMIT 1").fetchone()
            if not row:
                return None
            return self._plan_to_dict(self.conn, row)

    def list_plans(self, limit: int = 10) -> dict[str, Any]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM dispatch_plans ORDER BY seq DESC LIMIT ?", (max(1, min(int(limit), 50)),)).fetchall()
            items = [self._plan_to_dict(self.conn, r) for r in rows]
        return {"items": items, "total": len(items)}

    def save_dispatch_plan(self, summary: Any, suggestions: Any) -> dict[str, Any]:
        text = _clean_text(summary, 500, "方案说明")
        if not text:
            raise DomainError(400, "方案说明不能为空")
        if not isinstance(suggestions, list) or not suggestions:
            raise DomainError(400, "派发方案至少需要一条建议")
        if len(suggestions) > 50:
            raise DomainError(400, "单个派发方案最多 50 条建议")
        normalized: list[tuple[str, str, str, str, str, str]] = []
        seen: set[str] = set()
        with self._tx() as conn:
            for item in suggestions:
                if not isinstance(item, dict):
                    raise DomainError(400, "每条派发建议需为对象")
                rid = _clean_text(item.get("requirementId"), 20, "需求编号")
                aid = _clean_text(item.get("assigneeId"), 20, "成员编号")
                pr = _clean_text(item.get("priority"), 10, "优先级").upper() or "P2"
                rs = _clean_text(item.get("reason"), 500, "派发理由")
                if not rid:
                    raise DomainError(400, "派发建议缺少需求编号")
                if not aid:
                    raise DomainError(400, f"需求 {rid} 的建议缺少负责人编号")
                if pr not in PRIORITIES:
                    raise DomainError(400, "优先级只能是：P0、P1、P2、P3")
                if not rs:
                    raise DomainError(400, f"需求 {rid} 的建议缺少派发理由")
                if rid in seen:
                    raise DomainError(400, f"需求 {rid} 在方案中重复出现")
                seen.add(rid)
                req = conn.execute("SELECT * FROM requirements WHERE id=?", (rid,)).fetchone()
                if not req:
                    raise DomainError(404, f"需求 {rid} 不存在")
                if req["status"] != "待派发":
                    raise DomainError(409, f"需求 {rid} 当前状态为「{req['status']}」，不能纳入派发方案")
                mem = conn.execute("SELECT * FROM members WHERE id=?", (aid,)).fetchone()
                if not mem:
                    raise DomainError(404, f"成员 {aid} 不存在")
                normalized.append((rid, req["title"], aid, mem["name"], pr, rs))
            now = now_iso()
            conn.execute("UPDATE dispatch_plans SET status='已替代', updated_at=? WHERE status='待确认'", (now,))
            seq = self._next_counter(conn, "plan")
            plan_id = f"PLAN-{seq:04d}"
            conn.execute(
                "INSERT INTO dispatch_plans(id, seq, summary, status, created_at, updated_at) VALUES(?,?,?,?,?,?)",
                (plan_id, seq, text, "待确认", now, now),
            )
            for idx, (rid, _title, aid, _mname, pr, rs) in enumerate(normalized, start=1):
                conn.execute(
                    "INSERT INTO dispatch_plan_items(id, plan_id, seq, requirement_id, assignee_id, priority, reason, status, skip_reason) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (f"{plan_id}-{idx:02d}", plan_id, idx, rid, aid, pr, rs, "待确认", ""),
                )
            self._add_event(conn, "方案", f"生成派发方案 {plan_id}，包含 {len(normalized)} 条建议", None, now)
        return {"plan": self.get_plan(plan_id)}

    def apply_dispatch_plan(self, plan_id: Any = None, requirement_ids: Any = None) -> dict[str, Any]:
        pid = _clean_text(plan_id, 20, "方案编号")
        if requirement_ids is not None and not isinstance(requirement_ids, list):
            raise DomainError(400, "requirementIds 需为需求编号数组")
        wanted: list[str] | None = None
        if requirement_ids is not None:
            wanted = []
            for value in requirement_ids:
                text = _clean_text(value, 20, "需求编号")
                if text and text not in wanted:
                    wanted.append(text)
            if not wanted:
                raise DomainError(400, "请至少选择一条派发建议")
        with self._tx() as conn:
            if pid:
                plan = conn.execute("SELECT * FROM dispatch_plans WHERE id=?", (pid,)).fetchone()
                if not plan:
                    raise DomainError(404, f"派发方案 {pid} 不存在")
            else:
                plan = conn.execute("SELECT * FROM dispatch_plans WHERE status='待确认' ORDER BY seq DESC LIMIT 1").fetchone()
                if not plan:
                    raise DomainError(404, "当前没有待确认的派发方案")
            plan_pk = plan["id"]
            items = conn.execute("SELECT * FROM dispatch_plan_items WHERE plan_id=? ORDER BY seq ASC", (plan_pk,)).fetchall()
            if plan["status"] == "已替代":
                raise DomainError(409, "该方案已被新方案替代，请使用最新方案")
            selected = list(items)
            if wanted is not None:
                known = {it["requirement_id"]: it for it in items}
                missing = [w for w in wanted if w not in known]
                if missing:
                    raise DomainError(400, f"需求 {missing[0]} 不在该方案中")
                selected = [known[w] for w in wanted]
            if plan["status"] == "已采纳":
                return {"planId": plan_pk, "applied": 0, "skipped": [], "alreadyApplied": True, "plan": self._plan_to_dict(conn, plan)}
            now = now_iso()
            applied = 0
            skipped: list[dict[str, str]] = []
            for it in selected:
                if it["status"] != "待确认":
                    skipped.append({"requirementId": it["requirement_id"], "reason": it["skip_reason"] or "该条目此前已处理"})
                    continue
                req = conn.execute("SELECT * FROM requirements WHERE id=?", (it["requirement_id"],)).fetchone()
                reason = ""
                member = None
                if not req:
                    reason = "需求已不存在"
                elif req["status"] != "待派发":
                    reason = f"需求当前状态为「{req['status']}」，已被派发或推进"
                else:
                    member = conn.execute("SELECT * FROM members WHERE id=?", (it["assignee_id"],)).fetchone()
                    if not member:
                        reason = "负责人已被移除"
                if reason:
                    conn.execute("UPDATE dispatch_plan_items SET status='已跳过', skip_reason=? WHERE id=?", (reason, it["id"]))
                    self._add_event(conn, "跳过", f"方案 {plan_pk} 中 {it['requirement_id']} 已跳过：{reason}", it["requirement_id"], now)
                    skipped.append({"requirementId": it["requirement_id"], "reason": reason})
                    continue
                conn.execute(
                    "UPDATE requirements SET assignee_id=?, priority=?, dispatch_reason=?, status='已派发', dispatched_at=?, updated_at=? WHERE id=?",
                    (it["assignee_id"], it["priority"], it["reason"], now, now, it["requirement_id"]),
                )
                conn.execute("UPDATE dispatch_plan_items SET status='已采纳', skip_reason='' WHERE id=?", (it["id"],))
                self._add_event(
                    conn,
                    "派发",
                    f"{req['id']}「{req['title']}」派发给 {member['name']}（采纳方案 {plan_pk}）：{it['reason']}",
                    req["id"],
                    now,
                )
                applied += 1
            remaining = conn.execute(
                "SELECT COUNT(*) AS c FROM dispatch_plan_items WHERE plan_id=? AND status='待确认'", (plan_pk,)
            ).fetchone()["c"]
            if remaining == 0:
                conn.execute("UPDATE dispatch_plans SET status='已采纳', updated_at=? WHERE id=?", (now, plan_pk))
            else:
                conn.execute("UPDATE dispatch_plans SET updated_at=? WHERE id=?", (now, plan_pk))
            self._add_event(conn, "方案", f"采纳方案 {plan_pk}：派发 {applied} 条，跳过 {len(skipped)} 条", None, now)
            updated = conn.execute("SELECT * FROM dispatch_plans WHERE id=?", (plan_pk,)).fetchone()
            plan_dict = self._plan_to_dict(conn, updated)
        return {"planId": plan_pk, "applied": applied, "skipped": skipped, "alreadyApplied": False, "plan": plan_dict}

    # ---------- stats & events ----------

    def stats(self) -> dict[str, Any]:
        today = datetime.now(timezone.utc).date()
        days = [(today - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]
        created_map = {d: 0 for d in days}
        completed_map = {d: 0 for d in days}
        with self._lock:
            rows = self.conn.execute("SELECT status, priority, category, estimated_hours, created_at, completed_at FROM requirements").fetchall()
            member_rows = self._member_rows(self.conn)
        by_status = {s: 0 for s in STATUSES}
        by_priority = {p: 0 for p in PRIORITIES}
        by_category = {c: 0 for c in CATEGORIES}
        total_hours = 0.0
        for r in rows:
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
            by_priority[r["priority"]] = by_priority.get(r["priority"], 0) + 1
            by_category[r["category"]] = by_category.get(r["category"], 0) + 1
            total_hours += float(r["estimated_hours"] or 0)
            created_day = (r["created_at"] or "")[:10]
            if created_day in created_map:
                created_map[created_day] += 1
            completed_day = (r["completed_at"] or "")[:10]
            if completed_day in completed_map:
                completed_map[completed_day] += 1
        total = len(rows)
        completed = by_status["已完成"]
        in_progress = by_status["已派发"] + by_status["处理中"]
        return {
            "total": total,
            "byStatus": by_status,
            "byPriority": by_priority,
            "byCategory": by_category,
            "pending": by_status["待派发"],
            "inProgress": in_progress,
            "completed": completed,
            "completionRate": round(completed / total * 100, 1) if total else 0,
            "totalEstimatedHours": round(total_hours, 1),
            "members": [self._member_to_dict(m) for m in member_rows],
            "trend": [
                {"date": d, "created": created_map[d], "completed": completed_map[d]} for d in days
            ],
        }

    def events(self, limit: int = 30) -> dict[str, Any]:
        lim = max(1, min(int(limit or 30), 100))
        with self._lock:
            rows = self.conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (lim,)).fetchall()
        items = [
            {"id": r["id"], "kind": r["kind"], "message": r["message"], "requirementId": r["requirement_id"], "createdAt": r["created_at"]}
            for r in rows
        ]
        return {"items": items, "total": len(items)}
