from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

try:
    from . import schemas as S
    from .parsing import parse_import_text
    from .store import DomainError, Store
except ImportError:  # pragma: no cover
    import schemas as S
    from parsing import parse_import_text
    from store import DomainError, Store


class RequirementCreateBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: Any = None
    detail: Any = None
    source: Any = None
    category: Any = None
    priority: Any = None
    estimatedHours: Any = None


class ImportBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    filename: Any = None
    content: Any = ""


class MemberCreateBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: Any = None
    role: Any = None
    capacity: Any = None


class DispatchBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    assigneeId: Any = None
    note: Any = None


class StatusBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: Any = None


class ApplyBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    planId: Any = None
    requirementIds: Any = None


def _envelope(data: Any, model_result: Any = None, title: str = "", summary: str = "") -> dict[str, Any]:
    return {
        "envelopeVersion": 1,
        "data": data,
        "modelResult": data if model_result is None else model_result,
        "presentation": {"title": title, "summary": summary},
        "citationSources": [],
    }


def create_app(store: Store | None = None) -> FastAPI:
    app = FastAPI(title="需求派发台")
    state: dict[str, Any] = {"store": store, "box": None}

    async def get_store() -> Store:
        if state["store"] is None:
            try:
                if state["box"] is None:
                    from alayabox_partner_sdk import BoxPartner

                    state["box"] = BoxPartner.from_env()
                data_dir = await state["box"].storage().data_dir()
                state["store"] = Store(Path(data_dir) / "requirements.sqlite3")
            except DomainError:
                raise
            except Exception:
                raise DomainError(503, "存储暂不可用，请稍后重试")
        return state["store"]

    @app.exception_handler(DomainError)
    async def domain_error_handler(_request, exc: DomainError):
        payload: dict[str, Any] = {"detail": exc.message, "error": exc.message}
        payload.update(exc.extra)
        return JSONResponse(status_code=exc.status_code, content=payload)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    # ---------- REST ----------

    @app.get("/members")
    async def get_members():
        return (await get_store()).list_members()

    @app.post("/members")
    async def create_member(body: MemberCreateBody):
        member = (await get_store()).add_member(body.name, body.role, body.capacity)
        return {"member": member}

    @app.delete("/members/{member_id}")
    async def remove_member(member_id: str):
        return (await get_store()).delete_member(member_id)

    @app.get("/requirements")
    async def get_requirements(status: str | None = None, priority: str | None = None, category: str | None = None, q: str | None = None, limit: int | None = None):
        return (await get_store()).list_requirements(status, priority, category, q, limit)

    @app.post("/requirements")
    async def create_requirement(body: RequirementCreateBody):
        draft = {
            "title": body.title,
            "detail": body.detail,
            "source": body.source,
            "category": body.category,
            "priority": body.priority,
            "estimatedHours": body.estimatedHours,
        }
        result = (await get_store()).add_requirements([draft])
        return {"requirement": result["created"][0]}

    @app.post("/requirements/import")
    async def import_requirements(body: ImportBody):
        store_ = await get_store()
        filename = body.filename if isinstance(body.filename, str) else ""
        parsed = parse_import_text(filename, body.content)
        if not parsed["drafts"]:
            raise DomainError(
                400,
                "没有可导入的有效需求，请修正失败行后重试",
                extra={"failed": parsed["failed"], "failedCount": len(parsed["failed"]), "created": [], "createdCount": 0, "total": parsed["total"]},
            )
        created = store_.insert_import(parsed["drafts"], filename or "粘贴文本")
        return {
            "created": created,
            "createdCount": len(created),
            "failed": parsed["failed"],
            "failedCount": len(parsed["failed"]),
            "total": parsed["total"],
        }

    @app.get("/requirements/{requirement_id}")
    async def get_requirement(requirement_id: str):
        return (await get_store()).get_requirement_detail(requirement_id)

    @app.post("/requirements/{requirement_id}/dispatch")
    async def dispatch_requirement(requirement_id: str, body: DispatchBody):
        return (await get_store()).dispatch_requirement(requirement_id, body.assigneeId, body.note)

    @app.patch("/requirements/{requirement_id}/status")
    async def update_status(requirement_id: str, body: StatusBody):
        return (await get_store()).update_requirement_status(requirement_id, body.status)

    @app.get("/stats")
    async def get_stats():
        return (await get_store()).stats()

    @app.get("/events")
    async def get_events(limit: int = 30):
        return (await get_store()).events(limit)

    @app.get("/dispatch-plans/latest")
    async def get_latest_plan():
        return {"plan": (await get_store()).latest_plan()}

    @app.get("/dispatch-plans")
    async def get_plans(limit: int = 10):
        return (await get_store()).list_plans(limit)

    @app.post("/dispatch-plans/{plan_id}/apply")
    async def apply_plan(plan_id: str, body: ApplyBody | None = None):
        requirement_ids = body.requirementIds if body else None
        return (await get_store()).apply_dispatch_plan(plan_id, requirement_ids)

    # ---------- Agent tools ----------

    @app.post("/agent/tools/add_requirements")
    async def tool_add_requirements(request: S.AddRequirementsRequest):
        drafts = [d.model_dump() for d in request.input.requirements]
        result = (await get_store()).add_requirements(drafts)
        created = result["created"]
        return _envelope(
            {"created": created, "count": len(created)},
            None,
            "登记需求",
            f"已登记 {len(created)} 条需求：{', '.join(r['id'] for r in created[:10])}",
        )

    @app.post("/agent/tools/list_requirements")
    async def tool_list_requirements(request: S.ListRequirementsRequest):
        inp = request.input
        result = (await get_store()).list_requirements(inp.status, inp.priority, inp.category, inp.keyword, inp.limit)
        items = result["items"]
        return _envelope(
            {"items": items, "total": result["total"]},
            None,
            "需求列表",
            f"共 {result['total']} 条需求，返回 {min(len(items), 20)} 条",
        )

    @app.post("/agent/tools/get_requirement_stats")
    async def tool_get_stats(request: S.GetRequirementStatsRequest):
        stats = (await get_store()).stats()
        return _envelope(stats, stats, "需求统计", f"共 {stats['total']} 条需求，待派发 {stats['pending']} 条，已完成 {stats['completed']} 条")

    @app.post("/agent/tools/list_team_members")
    async def tool_list_members(request: S.ListTeamMembersRequest):
        result = (await get_store()).list_members()
        items = result["items"]
        return _envelope(
            {"items": items, "total": result["total"]},
            None,
            "团队成员",
            f"共 {result['total']} 位成员",
        )

    @app.post("/agent/tools/add_team_member")
    async def tool_add_member(request: S.AddTeamMemberRequest):
        inp = request.input
        member = (await get_store()).add_member(inp.name, inp.role, inp.capacity)
        return _envelope(
            {"member": member},
            {"member": member},
            "新增成员",
            f"已添加成员 {member['name']}（{member['role'] or '未填写专长'}），每周可承接 {member['capacity']} 条",
        )

    @app.post("/agent/tools/dispatch_requirement")
    async def tool_dispatch(request: S.DispatchRequirementRequest):
        inp = request.input
        result = (await get_store()).dispatch_requirement(inp.requirementId, inp.assigneeId, inp.note)
        req = result["requirement"]
        action_text = {"dispatched": "已派发", "reassigned": "已改派", "unchanged": "负责人未变化"}[result["action"]]
        return _envelope(
            result,
            None,
            "派发需求",
            f"{req['id']}「{req['title']}」{action_text}给 {req['assigneeName']}，状态：{req['status']}",
        )

    @app.post("/agent/tools/update_requirement_status")
    async def tool_update_status(request: S.UpdateRequirementStatusRequest):
        inp = request.input
        result = (await get_store()).update_requirement_status(inp.requirementId, inp.status)
        req = result["requirement"]
        return _envelope(
            result,
            None,
            "推进状态",
            f"{req['id']}「{req['title']}」状态：{result['from']} → {result['to']}" if result["changed"] else f"{req['id']} 已是「{req['status']}」",
        )

    @app.post("/agent/tools/save_dispatch_plan")
    async def tool_save_plan(request: S.SaveDispatchPlanRequest):
        inp = request.input
        suggestions = [s.model_dump() for s in inp.suggestions]
        result = (await get_store()).save_dispatch_plan(inp.summary, suggestions)
        plan = result["plan"]
        return _envelope(
            {"plan": plan},
            {"plan": plan},
            "保存派发方案",
            f"已保存方案 {plan['id']}（待确认），包含 {plan['itemCount']} 条建议",
        )

    @app.post("/agent/tools/apply_dispatch_plan")
    async def tool_apply_plan(request: S.ApplyDispatchPlanRequest):
        inp = request.input
        result = (await get_store()).apply_dispatch_plan(inp.planId, inp.requirementIds)
        plan = result["plan"]
        result = {**result, "planStatus": plan["status"]}
        if result["alreadyApplied"]:
            summary = f"方案 {result['planId']} 此前已采纳，未重复派发"
        else:
            summary = f"方案 {result['planId']}：已派发 {result['applied']} 条，跳过 {len(result['skipped'])} 条"
        return _envelope(
            result,
            None,
            "采纳派发方案",
            summary,
        )

    return app


app = create_app()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--no-access-log", action="store_true")
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, access_log=not args.no_access_log)
