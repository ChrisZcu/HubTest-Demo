from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

CategoryLiteral = Literal["功能", "缺陷", "优化", "数据", "其他"]
PriorityLiteral = Literal["P0", "P1", "P2", "P3"]
StatusLiteral = Literal["待派发", "已派发", "处理中", "已完成"]
ReqId = Annotated[str, Field(min_length=1, max_length=20)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RequirementDraft(_Input):
    title: str = Field(min_length=1, max_length=200)
    detail: str | None = Field(default=None, max_length=2000)
    source: str | None = Field(default=None, max_length=100)
    category: CategoryLiteral | None = None
    priority: PriorityLiteral | None = None
    estimatedHours: float | None = Field(default=None, ge=0, le=200)


class AddRequirementsInput(_Input):
    requirements: list[RequirementDraft] = Field(min_length=1, max_length=50)


class AddRequirementsRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    input: AddRequirementsInput


class ListRequirementsInput(_Input):
    status: StatusLiteral | None = None
    priority: PriorityLiteral | None = None
    category: CategoryLiteral | None = None
    keyword: str | None = Field(default=None, max_length=100)
    limit: int | None = Field(default=None, ge=1, le=200)


class ListRequirementsRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    input: ListRequirementsInput


class GetRequirementStatsInput(_Input):
    pass


class GetRequirementStatsRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    input: GetRequirementStatsInput


class ListTeamMembersInput(_Input):
    pass


class ListTeamMembersRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    input: ListTeamMembersInput


class AddTeamMemberInput(_Input):
    name: str = Field(min_length=1, max_length=30)
    role: str | None = Field(default=None, max_length=50)
    capacity: int | None = Field(default=None, ge=1, le=20)


class AddTeamMemberRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    input: AddTeamMemberInput


class DispatchRequirementInput(_Input):
    requirementId: ReqId
    assigneeId: ReqId
    note: str | None = Field(default=None, max_length=500)


class DispatchRequirementRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    input: DispatchRequirementInput


class UpdateRequirementStatusInput(_Input):
    requirementId: ReqId
    status: StatusLiteral


class UpdateRequirementStatusRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    input: UpdateRequirementStatusInput


class DispatchSuggestion(_Input):
    requirementId: ReqId
    assigneeId: ReqId
    priority: PriorityLiteral
    reason: str = Field(min_length=1, max_length=500)


class SaveDispatchPlanInput(_Input):
    summary: str = Field(min_length=1, max_length=500)
    suggestions: list[DispatchSuggestion] = Field(min_length=1, max_length=50)


class SaveDispatchPlanRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    input: SaveDispatchPlanInput


class ApplyDispatchPlanInput(_Input):
    planId: str | None = Field(default=None, min_length=1, max_length=20)
    requirementIds: list[ReqId] | None = None


class ApplyDispatchPlanRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    input: ApplyDispatchPlanInput
