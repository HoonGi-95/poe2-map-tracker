"""통계 화면 목록에서 바로 지우기(web/edit.js, 사용자 결정 2026-12-11).

브라우저 없이 node와 아주 작은 가짜 DOM으로 edit.js를 돌린다(tests/edit_rows_node.js). 편집 서버 대신 가짜
TrackerAPI.editing이 받은 요청을 적어 둔다. 확인하는 것:
- 편집 서버가 아니면 줄 끝 칸을 더하지 않는다. 기록 중인 묶음, 맵 안의 판에는 [삭제]가 없다.
- 판 줄의 [삭제]는 한 번 묻고 run.delete를 보낸 뒤 그 화면을 다시 그린다(주소는 그대로).
- 묶음 줄의 [삭제]는 두 번 묻는다: 1/2에서 취소·Esc, 2/2에서 빈 칸·틀린 번호·취소, Enter 연타로는 지워지지 않고,
  번호를 넣어야 batch.delete가 한 번 간다. 알림 줄의 [되돌리기]가 undo를 보낸다.
- [묶음 고치기]의 [묶음 삭제]도 같은 두 단계다.
"""
import json
import os
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@unittest.skipUnless(shutil.which("node"), "node가 없음")
class EditRowsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        got = subprocess.run(["node", os.path.join(ROOT, "tests", "edit_rows_node.js"), os.path.join(ROOT, "web")],
                             capture_output=True, text=True, encoding="utf-8", timeout=30)
        if got.returncode != 0:
            raise AssertionError(got.stderr)
        cls.out = json.loads(got.stdout)

    def test_only_on_edit_server_and_closed(self):
        o = self.out
        self.assertIsNone(o["noEditing"])
        self.assertIsNone(o["openRow"])
        self.assertIsNone(o["openBatchRuns"])
        self.assertIsNone(o["activeRun"])
        self.assertEqual(o["button"]["label"], "묶음 5 삭제")
        self.assertIn("row-del", o["button"]["cls"])
        self.assertEqual(o["runButton"], "판 3 삭제")

    def test_run_delete_once_and_redraw(self):
        o = self.out
        self.assertEqual(o["runDialog"]["title"], "판 3 삭제")
        self.assertEqual(o["runDialog"]["focus"], "취소")
        self.assertIn("되돌릴 수 있습니다", o["runDialog"]["text"])
        self.assertEqual(o["runDeleted"]["calls"], [{"op": "run.delete", "args": {"run": 30}}])
        self.assertEqual(o["runDeleted"]["reloaded"], 1)
        self.assertEqual(o["runDeleted"]["hash"], "#/batch/5")
        self.assertEqual(o["runDeleted"]["dialogs"], 0)

    def test_batch_first_step_shows_what_goes(self):
        s = self.out["step1"]
        self.assertEqual(s["title"], "묶음 5 삭제 (1/2)")
        self.assertEqual((s["focus"], s["okText"]), ("취소", "다음"))
        for part in ("판10개", "통계에 든 판 8", "뺀 판 1", "아직 분석 안 된 판 1", "맵 시간62:05", "12.50 div", "1500 카오스", "서판1장",
                     "되돌릴 수 있습니다", "[편집 기록]"):
            self.assertIn(part, s["text"])

    def test_batch_cancel_at_each_step(self):
        o = self.out
        self.assertEqual(o["afterCancel1"], {"dialogs": 0, "calls": 0})
        self.assertEqual(o["afterEsc1"], {"dialogs": 0, "calls": 0})
        self.assertEqual(o["step2"]["title"], "묶음 5 삭제 (2/2)")
        self.assertTrue(o["step2"]["okDisabled"])
        self.assertTrue(o["step2"]["focusIsInput"])
        self.assertEqual(o["step2"]["dialogs"], 1)
        self.assertTrue(o["wrong"]["okDisabled"])
        self.assertEqual(o["afterWrong"], {"calls": 0, "open": True})
        self.assertEqual(o["afterCancel2"], {"dialogs": 0, "calls": 0})

    def test_batch_enter_spam_does_not_delete(self):
        self.assertEqual(self.out["enterSpam"], {"calls": 0, "title": "묶음 5 삭제 (2/2)"})

    def test_batch_delete_and_undo(self):
        o = self.out
        self.assertFalse(o["right"]["okDisabled"])
        self.assertEqual(o["deleted"]["calls"], [{"op": "batch.delete", "args": {"batch": 5}}])
        self.assertEqual((o["deleted"]["dialogs"], o["deleted"]["reloads"], o["deleted"]["hash"]), (0, 1, "#/batch/5"))
        self.assertIn("되돌리기", o["toast"])
        self.assertEqual(o["undone"], {"last": {"op": "undo", "id": 41}, "reloads": 2})

    def test_rename(self):
        o = self.out
        self.assertIsNone(o["noName"])
        r = o["rename"]
        self.assertEqual((r["button"], r["title"], r["value"], r["max"], r["focus"]),
                         ("이름 바꾸기", "묶음 6 이름 바꾸기", "가짜 이름", "40", True))
        self.assertEqual(r["quiet"], {"calls": 0, "dialogs": 0})
        self.assertEqual(r["calls"], [{"op": "batch.name", "args": {"batch": 6, "name": "새 이름"}},
                                      {"op": "batch.name", "args": {"batch": 6, "name": ""}}])
        self.assertEqual(r["del"], "가짜 이름 · 묶음 5 삭제 (1/2)")

    def test_detail_batch_delete_has_same_two_steps(self):
        o = self.out
        self.assertEqual(o["detail1"]["title"], "묶음 5 삭제 (1/2)")
        self.assertIn("판10개", o["detail1"]["text"])
        self.assertEqual(o["detail2"], {"title": "묶음 5 삭제 (2/2)", "okDisabled": True})
        self.assertEqual(o["detailDeleted"], {"calls": [{"op": "batch.delete", "args": {"batch": 5}}],
                                              "hash": "#/records/Standard"})


if __name__ == "__main__":
    unittest.main()
