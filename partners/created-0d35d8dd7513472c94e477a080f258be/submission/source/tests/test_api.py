import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient

from main import create_app
from store import Store


def tool(client, name, payload):
    return client.post(f"/agent/tools/{name}", json={"input": payload})


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self._tmp.name) / "requirements.sqlite3")
        app = create_app(store=self.store)
        self._client_ctx = TestClient(app)
        self.client = self._client_ctx.__enter__()

    def tearDown(self):
        self._client_ctx.__exit__(None, None, None)
        self.store.close()
        self._tmp.cleanup()

    def assert_envelope(self, resp, status=200):
        self.assertEqual(resp.status_code, status, resp.text)
        body = resp.json()
        self.assertEqual(set(body.keys()), {"envelopeVersion", "data", "modelResult", "presentation", "citationSources"})
        self.assertEqual(body["envelopeVersion"], 1)
        self.assertEqual(body["data"], body["modelResult"])
        self.assertIsInstance(body["presentation"]["title"], str)
        self.assertTrue(body["presentation"]["summary"])
        self.assertIsInstance(body["citationSources"], list)
        return body

    def test_health_and_empty_state(self):
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})
        self.assertEqual(self.client.get("/requirements").json(), {"items": [], "total": 0})
        self.assertEqual(self.client.get("/members").json(), {"items": [], "total": 0})
        self.assertEqual(self.client.get("/dispatch-plans/latest").json(), {"plan": None})
        stats = self.client.get("/stats").json()
        self.assertEqual(stats["total"], 0)
        self.assertEqual(stats["completionRate"], 0)
        self.assertEqual(stats["members"], [])

    def test_import_txt_route(self):
        resp = self.client.post("/requirements/import", json={"filename": "需求.txt", "content": "考核页支持导出个人成绩\n修复审批流重复提醒\n\n帮助中心增加快捷键说明\n"})
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["createdCount"], 3)
        self.assertEqual(body["failedCount"], 0)
        self.assertEqual(body["failed"], [])
        self.assertEqual([r["id"] for r in body["created"]], ["REQ-0001", "REQ-0002", "REQ-0003"])
        self.assertTrue(all(r["status"] == "待派发" for r in body["created"]))
        self.assertEqual(self.client.get("/requirements").json()["total"], 3)
        events = self.client.get("/events").json()["items"]
        self.assertTrue(any(e["kind"] == "导入" and "3" in e["message"] for e in events))

    def test_import_csv_partial_route(self):
        csv_text = (
            "\ufeff标题,描述,来源,类别,优先级,预估工时\n"
            "评价页支持按标签筛选,按评价标签快速筛选,客户反馈,功能,P2,5\n"
            "不是有效优先级的,用来演示逐行校验失败,内部改进,功能,P9,2\n"
            "导出 CSV 中文乱码,Excel 打开出现乱码,线上问题,缺陷,P1,3\n"
        )
        resp = self.client.post("/requirements/import", json={"filename": "需求清单.csv", "content": csv_text})
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["createdCount"], 2)
        self.assertEqual(body["total"], 3)
        self.assertEqual(body["failedCount"], 1)
        self.assertEqual(body["failed"][0]["row"], 3)
        self.assertIn("优先级", body["failed"][0]["message"])
        created = {r["title"]: r for r in body["created"]}
        self.assertEqual(created["评价页支持按标签筛选"]["category"], "功能")
        self.assertEqual(created["评价页支持按标签筛选"]["priority"], "P2")
        self.assertEqual(created["评价页支持按标签筛选"]["estimatedHours"], 5)
        self.assertEqual(created["导出 CSV 中文乱码"]["source"], "线上问题")
        self.assertEqual(self.client.get("/requirements").json()["total"], 2)

    def test_import_json_route(self):
        payload = [
            {"title": "JSON 需求一", "category": "数据", "priority": "P1", "estimatedHours": 4, "detail": "来自 JSON"},
            {"title": "   ", "category": "功能"},
        ]
        resp = self.client.post("/requirements/import", json={"filename": "list.json", "content": json.dumps(payload, ensure_ascii=False)})
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["createdCount"], 1)
        self.assertEqual(body["failedCount"], 1)
        self.assertEqual(body["failed"][0]["row"], 2)
        self.assertEqual(body["created"][0]["title"], "JSON 需求一")
        self.assertEqual(body["created"][0]["estimatedHours"], 4)
        wrapped = {"items": [{"title": "包装对象里的需求"}]}
        resp2 = self.client.post("/requirements/import", json={"filename": "wrapped.json", "content": json.dumps(wrapped, ensure_ascii=False)})
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json()["createdCount"], 1)
        resp3 = self.client.post("/requirements/import", json={"content": json.dumps([{"title": "猜测格式"}], ensure_ascii=False)})
        self.assertEqual(resp3.status_code, 200)
        self.assertEqual(resp3.json()["createdCount"], 1)
        self.assertEqual(self.client.get("/requirements").json()["total"], 3)

    def test_import_rejects_bad_files(self):
        cases = [
            ({"filename": "a.txt", "content": "   \n"}, "为空"),
            ({"filename": "a.csv", "content": "名称,描述\nx,y\n"}, "标题"),
            ({"filename": "a.csv", "content": "标题,优先级\n"}, "表头"),
            ({"filename": "a.json", "content": "[{bad json"}, "JSON"),
            ({"filename": "a.json", "content": "{\"foo\": 1}"}, "数组"),
            ({"filename": "a.json", "content": "[]"}, "没有需求数据"),
        ]
        for payload, keyword in cases:
            resp = self.client.post("/requirements/import", json=payload)
            self.assertEqual(resp.status_code, 400, (payload, resp.text))
            self.assertIn(keyword, resp.json()["detail"])
        resp = self.client.post("/requirements/import", json={"filename": "a.css", "content": "", "filename2": "x"})
        self.assertEqual(resp.status_code, 400)
        all_bad = "标题,优先级\n需求A,P9\n,P2\n"
        resp = self.client.post("/requirements/import", json={"filename": "bad.csv", "content": all_bad})
        self.assertEqual(resp.status_code, 400)
        body = resp.json()
        self.assertEqual(body["failedCount"], 2)
        self.assertEqual([f["row"] for f in body["failed"]], [2, 3])
        self.assertEqual(self.client.get("/requirements").json()["total"], 0)

    def test_rest_validation_errors(self):
        resp = self.client.post("/requirements", json={"title": "   "})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("标题", resp.json()["detail"])
        resp = self.client.post("/requirements", json={"title": "合法", "priority": "P9"})
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/requirements", json={"title": "合法", "estimatedHours": "abc"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.client.post("/members", json={"name": "林晓", "role": "后端开发", "capacity": 5}).status_code, 200)
        resp = self.client.post("/members", json={"name": "林晓"})
        self.assertEqual(resp.status_code, 409)
        resp = self.client.post("/requirements", json={"title": "合法需求"})
        rid = resp.json()["requirement"]["id"]
        self.assertEqual(rid, "REQ-0001")
        resp = self.client.patch(f"/requirements/{rid}/status", json={"status": "处理中"})
        self.assertEqual(resp.status_code, 409)
        resp = self.client.patch("/requirements/REQ-9999/status", json={"status": "处理中"})
        self.assertEqual(resp.status_code, 404)
        resp = self.client.post(f"/requirements/{rid}/dispatch", json={"assigneeId": "M-9999"})
        self.assertEqual(resp.status_code, 404)

    def test_tool_envelopes_full_flow(self):
        body = self.assert_envelope(tool(self.client, "add_team_member", {"name": "林晓", "role": "后端开发", "capacity": 5}))
        self.assertEqual(body["data"]["member"]["id"], "M-0001")
        body = self.assert_envelope(tool(self.client, "add_team_member", {"name": "周宁", "role": "前端开发"}))
        self.assertEqual(body["data"]["member"]["capacity"], 5)
        resp = tool(self.client, "add_team_member", {"name": "林晓"})
        self.assertEqual(resp.status_code, 409)

        body = self.assert_envelope(tool(self.client, "add_requirements", {"requirements": [
            {"title": "导出需求明细报表", "category": "数据", "priority": "P1", "estimatedHours": 6},
            {"title": "登录页偶发超时修复", "detail": "高峰超时", "source": "线上问题", "category": "缺陷", "priority": "P0", "estimatedHours": 4},
        ]}))
        self.assertEqual(body["data"]["count"], 2)
        created_ids = [r["id"] for r in body["data"]["created"]]
        self.assertEqual(created_ids, ["REQ-0001", "REQ-0002"])
        self.assertEqual(tool(self.client, "add_requirements", {"requirements": [{"title": "x", "priority": "P9"}]}).status_code, 422)
        self.assertEqual(tool(self.client, "add_requirements", {"requirements": [{"title": ""}]}).status_code, 422)
        self.assertEqual(tool(self.client, "add_requirements", {"requirements": []}).status_code, 422)

        body = self.assert_envelope(tool(self.client, "list_requirements", {"status": "待派发", "priority": "P0"}))
        self.assertEqual(body["data"]["total"], 1)
        self.assertEqual(body["data"]["items"][0]["id"], "REQ-0002")
        body = self.assert_envelope(tool(self.client, "list_requirements", {"keyword": "报表"}))
        self.assertEqual(body["data"]["total"], 1)
        self.assertEqual(body["data"]["items"][0]["title"], "导出需求明细报表")

        body = self.assert_envelope(tool(self.client, "get_requirement_stats", {}))
        stats = body["data"]
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["pending"], 2)
        self.assertEqual(stats["byPriority"]["P0"], 1)
        self.assertEqual(len(stats["members"]), 2)
        self.assertEqual(len(stats["trend"]), 7)

        body = self.assert_envelope(tool(self.client, "list_team_members", {}))
        self.assertEqual(body["data"]["total"], 2)
        self.assertEqual(body["data"]["items"][0]["name"], "林晓")
        self.assertEqual(body["data"]["items"][0]["remaining"], 5)

        body = self.assert_envelope(tool(self.client, "save_dispatch_plan", {
            "summary": "按专长与负载给出派发建议",
            "suggestions": [
                {"requirementId": "REQ-0001", "assigneeId": "M-0001", "priority": "P1", "reason": "报表导出涉及数据查询，林晓当前在办 0 条、容量 5 条。"},
                {"requirementId": "REQ-0002", "assigneeId": "M-0002", "priority": "P0", "reason": "登录页属于前端交互，周宁在办 0 条、余量充足。"},
            ],
        }))
        plan = body["data"]["plan"]
        self.assertEqual(plan["id"], "PLAN-0001")
        self.assertEqual(plan["status"], "待确认")
        self.assertEqual(plan["itemCount"], 2)
        self.assertEqual(self.client.get("/requirements").json()["total"], 2)
        self.assertTrue(all(r["status"] == "待派发" for r in self.client.get("/requirements").json()["items"]))
        latest = self.client.get("/dispatch-plans/latest").json()["plan"]
        self.assertEqual(latest["id"], plan["id"])
        self.assertEqual(len(latest["items"]), 2)

        resp = tool(self.client, "save_dispatch_plan", {"summary": "x", "suggestions": [{"requirementId": "REQ-9999", "assigneeId": "M-0001", "priority": "P1", "reason": "r"}]})
        self.assertEqual(resp.status_code, 404)
        resp = tool(self.client, "save_dispatch_plan", {"summary": "x", "suggestions": [{"requirementId": "REQ-0001", "assigneeId": "M-0001", "priority": "P1", "reason": ""}]})
        self.assertEqual(resp.status_code, 422)

        body = self.assert_envelope(tool(self.client, "apply_dispatch_plan", {"planId": plan["id"]}))
        self.assertEqual(body["data"]["applied"], 2)
        self.assertEqual(body["data"]["skipped"], [])
        self.assertEqual(body["data"]["planStatus"], "已采纳")
        req1 = self.client.get("/requirements/REQ-0001").json()["requirement"]
        self.assertEqual(req1["status"], "已派发")
        self.assertEqual(req1["assigneeName"], "林晓")
        self.assertIn("林晓", req1["dispatchReason"])
        again = self.assert_envelope(tool(self.client, "apply_dispatch_plan", {"planId": plan["id"]}))
        self.assertTrue(again["data"]["alreadyApplied"])
        self.assertEqual(again["data"]["applied"], 0)
        self.assertEqual(tool(self.client, "apply_dispatch_plan", {"planId": "PLAN-9999"}).status_code, 404)

        body = self.assert_envelope(tool(self.client, "update_requirement_status", {"requirementId": "REQ-0001", "status": "处理中"}))
        self.assertTrue(body["data"]["changed"])
        self.assertEqual(body["data"]["to"], "处理中")
        resp = tool(self.client, "update_requirement_status", {"requirementId": "REQ-0001", "status": "已完成"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(tool(self.client, "update_requirement_status", {"requirementId": "REQ-0001", "status": "已派发"}).status_code, 409)

        body = self.assert_envelope(tool(self.client, "dispatch_requirement", {"requirementId": "REQ-0002", "assigneeId": "M-0001", "note": "后端更合适"}))
        self.assertEqual(body["data"]["action"], "reassigned")
        self.assertTrue(body["data"]["changed"])
        self.assertEqual(body["data"]["requirement"]["assigneeId"], "M-0001")
        same = self.assert_envelope(tool(self.client, "dispatch_requirement", {"requirementId": "REQ-0002", "assigneeId": "M-0001"}))
        self.assertEqual(same["data"]["action"], "unchanged")
        resp = tool(self.client, "dispatch_requirement", {"requirementId": "REQ-0001", "assigneeId": "M-0002"})
        self.assertEqual(resp.status_code, 409)

        events = self.client.get("/events").json()["items"]
        kinds = {e["kind"] for e in events}
        self.assertTrue({"成员", "登记", "方案", "派发", "状态", "改派"}.issubset(kinds))


if __name__ == "__main__":
    unittest.main()
