import sys
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from store import DomainError, Store


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self._tmp.name) / "requirements.sqlite3")

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def make_req(self, title="需求A", **kw):
        draft = {"title": title}
        draft.update(kw)
        return self.store.add_requirements([draft])["created"][0]

    def expect_domain_error(self, fn, status=None):
        with self.assertRaises(DomainError) as ctx:
            fn()
        if status is not None:
            self.assertEqual(ctx.exception.status_code, status)
        return ctx.exception

    def test_create_defaults(self):
        req = self.make_req()
        self.assertEqual(req["id"], "REQ-0001")
        self.assertEqual(req["status"], "待派发")
        self.assertEqual(req["priority"], "P2")
        self.assertEqual(req["category"], "其他")
        self.assertEqual(req["estimatedHours"], 0)
        self.assertIsNone(req["assigneeId"])
        batch = self.store.add_requirements([{"title": "需求B", "priority": "p1", "estimatedHours": "3.5"}, {"title": "需求C"}])
        self.assertEqual([r["id"] for r in batch["created"]], ["REQ-0002", "REQ-0003"])
        self.assertEqual(batch["created"][0]["priority"], "P1")
        self.assertEqual(batch["created"][0]["estimatedHours"], 3.5)
        events = self.store.events()["items"]
        self.assertTrue(any(e["kind"] == "登记" for e in events))

    def test_blank_title_rejected(self):
        self.expect_domain_error(lambda: self.store.add_requirements([{"title": "   "}]), 400)
        self.expect_domain_error(lambda: self.make_req(title="x" * 201))
        self.expect_domain_error(lambda: self.make_req(category="不存在"))
        self.expect_domain_error(lambda: self.make_req(priority="P9"))
        self.expect_domain_error(lambda: self.make_req(estimatedHours="不是数字"))
        self.expect_domain_error(lambda: self.make_req(estimatedHours=999))
        self.assertEqual(self.store.list_requirements()["total"], 0)

    def test_list_filters_and_keyword(self):
        self.make_req("导出报表", category="数据", priority="P1", detail="每周导出")
        self.make_req("登录超时修复", category="缺陷", priority="P0", source="线上问题")
        self.make_req("快捷键说明", category="优化", priority="P3")
        self.assertEqual(self.store.list_requirements()["total"], 3)
        self.assertEqual(self.store.list_requirements(priority="P0")["total"], 1)
        self.assertEqual(self.store.list_requirements(category="数据")["items"][0]["title"], "导出报表")
        self.assertEqual(self.store.list_requirements(status="待派发")["total"], 3)
        self.assertEqual(self.store.list_requirements(status="已完成")["total"], 0)
        self.assertEqual(self.store.list_requirements(keyword="登录")["items"][0]["id"], "REQ-0002")
        self.assertEqual(self.store.list_requirements(keyword="线上问题")["total"], 1)
        self.assertEqual(len(self.store.list_requirements(limit=2)["items"]), 2)
        self.expect_domain_error(lambda: self.store.list_requirements(status="未知"))

    def test_stats_distribution_and_workload(self):
        m1 = self.store.add_member("林晓", "后端开发", 2)
        m2 = self.store.add_member("周宁", "前端开发")
        self.assertEqual(m2["capacity"], 5)
        self.store.add_requirements([
            {"title": "A", "category": "功能", "priority": "P0", "estimatedHours": 4},
            {"title": "B", "category": "缺陷", "priority": "P1", "estimatedHours": 2.5},
            {"title": "C", "category": "功能", "priority": "P2", "estimatedHours": 3},
        ])
        self.store.dispatch_requirement("REQ-0001", m1["id"], "后端匹配")
        self.store.update_requirement_status("REQ-0001", "处理中")
        self.store.dispatch_requirement("REQ-0002", m1["id"])
        self.store.dispatch_requirement("REQ-0003", m2["id"])
        self.store.update_requirement_status("REQ-0003", "处理中")
        self.store.update_requirement_status("REQ-0003", "已完成")
        stats = self.store.stats()
        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["byStatus"], {"待派发": 0, "已派发": 1, "处理中": 1, "已完成": 1})
        self.assertEqual(stats["pending"], 0)
        self.assertEqual(stats["inProgress"], 2)
        self.assertEqual(stats["completed"], 1)
        self.assertEqual(stats["completionRate"], 33.3)
        self.assertEqual(stats["byPriority"]["P0"], 1)
        self.assertEqual(stats["byCategory"]["功能"], 2)
        self.assertEqual(stats["totalEstimatedHours"], 9.5)
        self.assertEqual(len(stats["trend"]), 7)
        self.assertEqual(stats["trend"][-1]["created"], 3)
        self.assertEqual(stats["trend"][-1]["completed"], 1)
        m1s = next(m for m in stats["members"] if m["id"] == m1["id"])
        self.assertEqual(m1s["active"], 2)
        self.assertEqual(m1s["remaining"], 0)
        self.assertTrue(m1s["overloaded"])
        m2s = next(m for m in stats["members"] if m["id"] == m2["id"])
        self.assertEqual(m2s["active"], 0)
        self.assertEqual(m2s["done"], 1)
        self.assertEqual(m2s["remaining"], 5)

    def test_member_add_duplicate(self):
        m = self.store.add_member("林晓", "后端开发", 4)
        self.assertEqual(m["id"], "M-0001")
        self.assertEqual(m["capacity"], 4)
        self.assertEqual(m["remaining"], 4)
        self.expect_domain_error(lambda: self.store.add_member("林晓", "前端"), 409)
        self.expect_domain_error(lambda: self.store.add_member("  "))
        self.expect_domain_error(lambda: self.store.add_member("周宁", capacity=0))
        self.expect_domain_error(lambda: self.store.add_member("周宁", capacity=21))

    def test_member_workload_and_delete_guard(self):
        m = self.store.add_member("林晓", "后端开发", 2)
        self.make_req("需求A")
        self.make_req("需求B")
        self.store.dispatch_requirement("REQ-0001", m["id"])
        roster = self.store.list_members()
        self.assertEqual(roster["total"], 1)
        self.assertEqual(roster["items"][0]["active"], 1)
        self.assertEqual(roster["items"][0]["remaining"], 1)
        self.expect_domain_error(lambda: self.store.delete_member(m["id"]), 409)
        self.store.update_requirement_status("REQ-0001", "处理中")
        self.store.update_requirement_status("REQ-0001", "已完成")
        self.assertEqual(self.store.delete_member(m["id"])["removed"], m["id"])
        self.assertEqual(self.store.list_members()["total"], 0)

    def test_save_plan_validations(self):
        m = self.store.add_member("林晓", "后端开发", 5)
        self.make_req("需求A")
        self.make_req("需求B")
        self.expect_domain_error(
            lambda: self.store.save_dispatch_plan("说明", [{"requirementId": "REQ-9999", "assigneeId": m["id"], "priority": "P1", "reason": "理由"}]),
            404,
        )
        self.expect_domain_error(
            lambda: self.store.save_dispatch_plan("说明", [{"requirementId": "REQ-0001", "assigneeId": "M-9999", "priority": "P1", "reason": "理由"}])
        )
        self.expect_domain_error(
            lambda: self.store.save_dispatch_plan("说明", [
                {"requirementId": "REQ-0001", "assigneeId": m["id"], "priority": "P1", "reason": "理由"},
                {"requirementId": "REQ-0001", "assigneeId": m["id"], "priority": "P1", "reason": "重复"},
            ]),
            400,
        )
        self.expect_domain_error(
            lambda: self.store.save_dispatch_plan("", [{"requirementId": "REQ-0001", "assigneeId": m["id"], "priority": "P1", "reason": "理由"}])
        )
        self.expect_domain_error(
            lambda: self.store.save_dispatch_plan("说明", [{"requirementId": "REQ-0001", "assigneeId": m["id"], "priority": "P9", "reason": "理由"}])
        )
        self.expect_domain_error(
            lambda: self.store.save_dispatch_plan("说明", [{"requirementId": "REQ-0001", "assigneeId": m["id"], "priority": "P1", "reason": ""}])
        )
        self.assertIsNone(self.store.latest_plan())
        plan = self.store.save_dispatch_plan("整体说明", [
            {"requirementId": "REQ-0001", "assigneeId": m["id"], "priority": "P1", "reason": "专注后端"},
            {"requirementId": "REQ-0002", "assigneeId": m["id"], "priority": "P2", "reason": "负载充足"},
        ])["plan"]
        self.assertEqual(plan["id"], "PLAN-0001")
        self.assertEqual(plan["status"], "待确认")
        self.assertEqual(plan["itemCount"], 2)
        self.assertEqual(plan["pendingCount"], 2)
        self.assertEqual(plan["items"][0]["requirementTitle"], "需求A")
        self.assertEqual(plan["items"][0]["assigneeName"], "林晓")
        self.assertEqual(self.store.list_requirements(status="待派发")["total"], 2)
        self.store.dispatch_requirement("REQ-0001", m["id"])
        self.expect_domain_error(
            lambda: self.store.save_dispatch_plan("新说明", [{"requirementId": "REQ-0001", "assigneeId": m["id"], "priority": "P1", "reason": "理由"}]),
            409,
        )
        plan2 = self.store.save_dispatch_plan("新说明", [{"requirementId": "REQ-0002", "assigneeId": m["id"], "priority": "P1", "reason": "理由"}])["plan"]
        self.assertEqual(plan2["id"], "PLAN-0002")
        self.assertEqual(self.store.get_plan("PLAN-0001")["status"], "已替代")
        self.expect_domain_error(lambda: self.store.apply_dispatch_plan("PLAN-0001"), 409)

    def test_apply_plan_idempotent_and_skip(self):
        m1 = self.store.add_member("林晓", "后端开发", 5)
        m2 = self.store.add_member("周宁", "前端开发", 5)
        self.make_req("需求A", category="功能")
        self.make_req("需求B", category="缺陷")
        plan = self.store.save_dispatch_plan("说明", [
            {"requirementId": "REQ-0001", "assigneeId": m1["id"], "priority": "P1", "reason": "后端专长"},
            {"requirementId": "REQ-0002", "assigneeId": m2["id"], "priority": "P0", "reason": "前端专长"},
        ])["plan"]
        self.store.dispatch_requirement("REQ-0001", m2["id"], "手动先派")
        res = self.store.apply_dispatch_plan(plan["id"])
        self.assertEqual(res["applied"], 1)
        self.assertEqual([s["requirementId"] for s in res["skipped"]], ["REQ-0001"])
        r2 = self.store.get_requirement("REQ-0002")
        self.assertEqual(r2["status"], "已派发")
        self.assertEqual(r2["assigneeId"], m2["id"])
        self.assertEqual(r2["priority"], "P0")
        self.assertEqual(r2["dispatchReason"], "前端专长")
        self.assertTrue(r2["dispatchedAt"])
        detail = self.store.get_requirement_detail("REQ-0002")
        self.assertTrue(any(e["kind"] == "派发" and "PLAN-0001" in e["message"] for e in detail["events"]))
        self.assertEqual(res["plan"]["status"], "已采纳")
        again = self.store.apply_dispatch_plan(plan["id"])
        self.assertTrue(again["alreadyApplied"])
        self.assertEqual(again["applied"], 0)
        self.make_req("需求C")
        plan2 = self.store.save_dispatch_plan("说明2", [{"requirementId": "REQ-0003", "assigneeId": m1["id"], "priority": "P2", "reason": "理由"}])["plan"]
        self.expect_domain_error(lambda: self.store.apply_dispatch_plan(plan2["id"], ["REQ-0001"]), 400)
        self.make_req("需求D")
        plan3 = self.store.save_dispatch_plan("说明3", [
            {"requirementId": "REQ-0003", "assigneeId": m1["id"], "priority": "P2", "reason": "理由"},
            {"requirementId": "REQ-0004", "assigneeId": m1["id"], "priority": "P2", "reason": "理由"},
        ])["plan"]
        partial = self.store.apply_dispatch_plan(plan3["id"], ["REQ-0003"])
        self.assertEqual(partial["applied"], 1)
        self.assertEqual(partial["plan"]["status"], "待确认")
        self.assertEqual(self.store.get_requirement("REQ-0004")["status"], "待派发")
        self.expect_domain_error(lambda: self.store.apply_dispatch_plan("PLAN-9999"), 404)

    def test_dispatch_reassign_and_completed_guard(self):
        m1 = self.store.add_member("林晓", "后端开发", 5)
        m2 = self.store.add_member("周宁", "前端开发", 5)
        self.make_req("需求A")
        res = self.store.dispatch_requirement("REQ-0001", m1["id"], "后端专长")
        self.assertEqual(res["action"], "dispatched")
        self.assertTrue(res["changed"])
        self.assertEqual(res["requirement"]["status"], "已派发")
        self.assertEqual(res["requirement"]["dispatchReason"], "后端专长")
        same = self.store.dispatch_requirement("REQ-0001", m1["id"])
        self.assertEqual(same["action"], "unchanged")
        self.assertFalse(same["changed"])
        self.store.update_requirement_status("REQ-0001", "处理中")
        re = self.store.dispatch_requirement("REQ-0001", m2["id"], "改由前端")
        self.assertEqual(re["action"], "reassigned")
        self.assertTrue(re["changed"])
        self.assertEqual(re["requirement"]["status"], "已派发")
        self.assertEqual(re["requirement"]["assigneeId"], m2["id"])
        detail = self.store.get_requirement_detail("REQ-0001")
        self.assertTrue(any(e["kind"] == "改派" for e in detail["events"]))
        self.store.update_requirement_status("REQ-0001", "处理中")
        self.store.update_requirement_status("REQ-0001", "已完成")
        self.expect_domain_error(lambda: self.store.dispatch_requirement("REQ-0001", m1["id"]), 409)
        self.expect_domain_error(lambda: self.store.dispatch_requirement("REQ-9999", m1["id"]), 404)
        self.expect_domain_error(lambda: self.store.dispatch_requirement("REQ-0001", "M-9999"), 404)

    def test_status_transitions(self):
        m = self.store.add_member("林晓", "后端开发", 5)
        self.make_req("需求A")
        self.expect_domain_error(lambda: self.store.update_requirement_status("REQ-0001", "处理中"), 409)
        self.expect_domain_error(lambda: self.store.update_requirement_status("REQ-0001", "已派发"), 409)
        self.expect_domain_error(lambda: self.store.update_requirement_status("REQ-0001", "已完成"), 409)
        self.expect_domain_error(lambda: self.store.update_requirement_status("REQ-0001", "神秘状态"))
        self.store.dispatch_requirement("REQ-0001", m["id"])
        self.expect_domain_error(lambda: self.store.update_requirement_status("REQ-0001", "已完成"), 409)
        r = self.store.update_requirement_status("REQ-0001", "处理中")
        self.assertTrue(r["changed"])
        self.assertEqual(r["from"], "已派发")
        self.assertEqual(r["to"], "处理中")
        same = self.store.update_requirement_status("REQ-0001", "处理中")
        self.assertFalse(same["changed"])
        self.expect_domain_error(lambda: self.store.update_requirement_status("REQ-0001", "已派发"), 409)
        done = self.store.update_requirement_status("REQ-0001", "已完成")
        self.assertTrue(done["requirement"]["completedAt"])
        self.expect_domain_error(lambda: self.store.update_requirement_status("REQ-0001", "处理中"), 409)
        self.expect_domain_error(lambda: self.store.update_requirement_status("REQ-0001", "待派发"), 409)
        self.expect_domain_error(lambda: self.store.update_requirement_status("REQ-9999", "处理中"), 404)


if __name__ == "__main__":
    unittest.main()
