"""南班故事的验收测试：

* 六张操作桌、一张常年留给老师，五张服务桌；
* 32 堂五分钟短课、堂间五分钟，交替查上课/空档 100 次，
  上课报 1 张空桌、空档报 5 张，且至少 95 次在 0.08 毫秒内；
* 区间查询语义是“从头到尾整段可腾出的桌数”（逐桌交集）；
* 师傅两个时段只有整段够五张的能进保养单，两段都够按顺序定第一段；
* 晚到加课占一桌后按桌区回查原单，约好时间照留、写明还差一张；
* 同单重试幂等，不重复派工。
"""
import json
import time
import unittest
from pathlib import Path

from app import south_demo, south_perf
from domain import table_board as tb
from domain import table_maintenance as tm
from runtime import storage
from runtime.dispatch import invoke
from tests.setup_case import Scenario

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "south_shift.json"


class SouthGridAndPerformanceTests(unittest.TestCase):
    """纯内存高速引擎与性能口径。"""

    def test_world_constants_match_the_story(self):
        self.assertEqual(tb.TABLE_COUNT, 6)
        self.assertEqual(tb.TEACHER_RESERVED, 1)
        self.assertEqual(tb.SERVICE_TABLE_COUNT, 5)
        self.assertEqual(len(tb.SERVICE_TABLES), 5)
        self.assertEqual(tb.LESSON_COUNT, 32)
        self.assertEqual((tb.LESSON_MINUTES, tb.GAP_MINUTES), (5, 5))
        self.assertEqual(tb.STUDENTS_PER_LESSON, 4)
        self.assertEqual(tb.MAINTENANCE_TABLES, 5)
        self.assertEqual(tb.MAINTENANCE_MINUTES, 5)

        # 课表时间网格：第 1 堂 08:00-08:05，第 32 堂 13:10-13:15。
        self.assertEqual(tb.lesson_window(1), (480, 485))
        self.assertEqual(tb.gap_window(1), (485, 490))
        self.assertEqual(tb.lesson_window(32), (790, 795))
        self.assertEqual(tb.gap_window(31), (785, 790))
        # 每堂四人各占一桌，恰好留下一张空桌（轮换）。
        for index in range(1, 33):
            busy = tb.lesson_busy_tables(index)
            self.assertEqual(len(busy), 4)
            self.assertEqual(len(set(busy)), 4)
            self.assertEqual(set(busy) | {tb.SERVICE_TABLES[(index - 1) % 5]},
                             set(tb.SERVICE_TABLES))

    def test_alternating_queries_report_one_in_class_and_five_in_gap(self):
        board = tb.canonical_board()
        sequence = list(tb.alternating_queries(100))
        self.assertEqual(len(sequence), 100)
        self.assertEqual([kind for kind, *_ in sequence][:6],
                         ["class", "gap", "class", "gap", "class", "gap"])
        class_answers = {board.free_count(s, e) for kind, _i, s, e in sequence if kind == "class"}
        gap_answers = {board.free_count(s, e) for kind, _i, s, e in sequence if kind == "gap"}
        self.assertEqual(class_answers, {1})   # 四人上课，五张服务桌剩一张
        self.assertEqual(gap_answers, {5})     # 课间无人，五张全空
        # 第 1 堂唯一空桌是轮换到的 NB-T1；第 1 个空档五张全空。
        self.assertEqual(board.free_tables(480, 485), ["NB-T1"])
        self.assertEqual(board.free_tables(485, 490), list(tb.SERVICE_TABLES))

    def test_at_least_95_of_100_queries_under_0_08_milliseconds(self):
        board = tb.canonical_board()
        # 课表已打开：缓存与位掩码先预热，但不计入被测的 100 次。
        for _kind, _i, start, end in tb.alternating_queries(16):
            board.free_count(start, end)
        timings_ms = []
        for _kind, _i, start, end in tb.alternating_queries(100):
            started = time.perf_counter_ns()
            board.free_count(start, end)
            timings_ms.append((time.perf_counter_ns() - started) / 1_000_000.0)
        fast = sum(elapsed < 0.08 for elapsed in timings_ms)
        self.assertGreaterEqual(fast, 95, msg=f"only {fast}/100 queries were under 0.08ms")
        report = tb.run_performance_check()
        self.assertTrue(report["passed"])
        self.assertGreaterEqual(report["fast"], 95)
        self.assertEqual(report["class_free_values"], [1])
        self.assertEqual(report["gap_free_values"], [5])

    def test_query_counts_tables_free_for_the_whole_interval(self):
        board = tb.canonical_board()
        # [480,495) 覆盖第 1 堂、第 1 个空档、第 2 堂：
        # 第 1 堂只空 NB-T1，第 2 堂只空 NB-T2，整段全程空闲的桌交集为空。
        self.assertEqual(board.free_count(480, 495), 0)
        self.assertEqual(board.free_tables(480, 495), [])
        # 只跨一个完整空档则五张全程可腾。
        self.assertEqual(board.free_count(485, 490), 5)
        # 跨第 1 堂与第 1 空档 [480,490)：NB-T1 在第 1 堂空闲、空档也空闲。
        self.assertEqual(board.free_tables(480, 490), ["NB-T1"])

    def test_two_candidate_slots_both_qualify_and_first_is_chosen(self):
        board = tb.canonical_board()
        early = tb.evaluate_slot(board, tb.EARLY_SLOT)
        late = tb.evaluate_slot(board, tb.LATE_SLOT)
        self.assertTrue(early["eligible"], early)
        self.assertTrue(late["eligible"], late)
        self.assertEqual((early["free"], late["free"]), (5, 5))
        plan = tb.choose_maintenance_slot(board, [tb.EARLY_SLOT, tb.LATE_SLOT])
        self.assertEqual(plan["status"], "selected")
        self.assertEqual(plan["chosen"]["code"], "NB-SLOT-EARLY")
        self.assertEqual(plan["arrival_at"], 515)
        self.assertEqual(plan["arrival_clock"], "08:35")
        self.assertEqual(plan["eligible_codes"], ["NB-SLOT-EARLY", "NB-SLOT-LATE"])

    def test_late_added_lesson_blocks_one_table_in_early_slot(self):
        board = tb.canonical_board(include_late_extra=True)
        early = tb.evaluate_slot(board, tb.EARLY_SLOT)
        late = tb.evaluate_slot(board, tb.LATE_SLOT)
        self.assertFalse(early["eligible"])
        self.assertEqual(early["free"], 4)
        self.assertEqual(early["reason"], "insufficient_tables")
        self.assertNotIn("NB-T3", early["free_tables"])
        self.assertTrue(late["eligible"])
        # 两个时段一起评估时，早段被加课占桌后，定晚段。
        plan = tb.choose_maintenance_slot(board, [tb.EARLY_SLOT, tb.LATE_SLOT])
        self.assertEqual(plan["chosen"]["code"], "NB-SLOT-LATE")
        self.assertEqual(plan["arrival_at"], 765)

    def test_no_slot_qualifies_when_all_windows_are_class_time(self):
        board = tb.canonical_board()
        class_slot = {"code": "CLASS-1", "start": 480, "end": 485}
        plan = tb.choose_maintenance_slot(board, [class_slot])
        self.assertEqual(plan["status"], "no_eligible_slot")
        self.assertIsNone(plan["chosen"])
        self.assertIsNone(plan["arrival_at"])

    def test_fixture_documents_same_contract(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(data["zone"]["table_count"], tb.TABLE_COUNT)
        self.assertEqual(data["zone"]["teacher_reserved"], tb.TEACHER_RESERVED)
        self.assertEqual(data["counts"]["class_empty_service_tables"], 1)
        self.assertEqual(data["counts"]["gap_empty_service_tables"], 5)
        self.assertEqual(data["counts"]["shortage"], 1)
        self.assertEqual(data["selection"]["chosen"], "NB-SLOT-EARLY")
        self.assertEqual(data["selection"]["master_arrival_at"], 515)
        self.assertEqual(data["performance"]["min_fast"], 95)
        self.assertEqual(data["performance"]["limit_ms"], 0.08)


class SouthCommandTests(Scenario):
    """通过真实 dispatcher + SQLite 的命令契约与幂等派工。"""

    def test_seed_contains_six_tables_and_128_lesson_bookings(self):
        units = self.call("browse-table-units")["items"]
        self.assertEqual(len(units), 6)
        reserved = [u["code"] for u in units if u["reserved"]]
        self.assertEqual(reserved, ["NB-T6"])
        self.assertTrue(all(u["zone"] == "南班桌列" for u in units))
        bookings = self.call("browse-table-bookings", {"limit": 500})["items"]
        self.assertEqual(len(bookings), 32 * 4)
        self.assertTrue(all(b["kind"] == "lesson" for b in bookings))

    def test_command_query_reports_correct_counts_and_alias(self):
        in_class = self.call("query-table-availability",
                             {"start": 480, "end": 485})
        self.assertEqual(in_class["free"], 1)
        self.assertEqual(in_class["free_tables"], ["NB-T1"])
        in_gap = self.call("south-table-availability",
                            {"start": 485, "end": 490}, role="viewer")
        self.assertEqual(in_gap["free"], 5)
        self.assertEqual(in_gap["free_tables"], list(tb.SERVICE_TABLES))

    def test_command_query_uses_whole_interval_intersection(self):
        result = self.call("table-availability", {"start": 480, "end": 495})
        self.assertEqual(result["free"], 0)
        self.assertEqual(result["semantics"], "tables_free_for_the_whole_interval")

    def test_plan_command_returns_on_spot_arrival_result(self):
        result = self.call("table-maintenance-plan", {
            "slots": [dict(tb.EARLY_SLOT), dict(tb.LATE_SLOT)],
        }, role="operator")
        self.assertEqual(result["status"], "selected")
        self.assertEqual(result["chosen"]["code"], "NB-SLOT-EARLY")
        self.assertEqual(result["arrival_at"], 515)
        self.assertEqual(result["arrival_clock"], "08:35")
        self.assertEqual([e["code"] for e in result["evaluations"]],
                         ["NB-SLOT-EARLY", "NB-SLOT-LATE"])

    def test_plan_after_late_booking_selects_remaining_slot(self):
        self.call("register-table-booking", {
            "table": "NB-T3", "start": 515, "end": 520,
            "kind": "added-lesson", "ref": "NB-ADD-01",
        })
        result = self.call("plan-table-maintenance",
                           {"slots": [dict(tb.EARLY_SLOT), dict(tb.LATE_SLOT)]})
        early = result["evaluations"][0]
        self.assertEqual(early["free"], 4)
        self.assertFalse(early["eligible"])
        self.assertEqual(result["chosen"]["code"], "NB-SLOT-LATE")

    def test_dispatch_retry_never_duplicates_work_order(self):
        body = {"code": tb.ORDER_CODE, "zone": "南班桌列",
                "slot_code": "NB-SLOT-EARLY", "start": 515, "end": 520,
                "required": 5, "master": "保养师傅"}
        first = self.call("dispatch-maintenance-order", body)
        self.assertFalse(first["deduplicated"])
        self.assertEqual(first["status"], "accepted")
        self.assertEqual(first["shortage"], 0)
        self.assertEqual(first["dispatch_count"], 1)

        retry = self.call("create-maintenance-order", body)
        self.assertTrue(retry["deduplicated"])
        self.assertEqual(retry["code"], tb.ORDER_CODE)
        self.assertEqual(retry["dispatch_count"], 1)

        with storage.connect(self.path) as conn:
            orders = conn.execute("SELECT count(*) c FROM maintenance_orders").fetchone()["c"]
            dispatches = conn.execute(
                "SELECT count(*) c FROM maintenance_dispatches"
            ).fetchone()["c"]
        self.assertEqual(orders, 1)
        self.assertEqual(dispatches, 1)

    def test_retry_with_transport_key_also_does_not_duplicate(self):
        body = {"code": "MO-KEY-1", "start": 515, "end": 520}
        first = invoke("dispatch-maintenance-order", body, "operator",
                       self.path, request_key="south-retry-key-1")
        second = invoke("dispatch-maintenance-order", body, "operator",
                        self.path, request_key="south-retry-key-1")
        self.assertFalse(first["deduplicated"])
        self.assertTrue(second["deduplicated"])
        with storage.connect(self.path) as conn:
            count = conn.execute(
                "SELECT count(*) c FROM maintenance_dispatches WHERE order_code='MO-KEY-1'"
            ).fetchone()["c"]
        self.assertEqual(count, 1)

    def test_same_order_code_different_terms_is_rejected(self):
        body = {"code": "MO-CONFLICT", "start": 515, "end": 520, "note": "初版约定"}
        self.call("dispatch-maintenance-order", body)
        changed = dict(body, note="改了时间之外的条款")
        self.rejected("dispatch-maintenance-order", changed, "duplicate_code")

    def test_viewer_cannot_dispatch_but_can_read_results(self):
        self.call("query-table-availability", {"start": 485, "end": 490}, role="viewer")
        self.call("plan-table-maintenance",
                  {"slots": [dict(tb.EARLY_SLOT)]}, role="viewer")
        self.call("browse-maintenance-orders", role="viewer")
        self.rejected("dispatch-maintenance-order",
                      {"code": "MO-V", "start": 515, "end": 520},
                      "forbidden", role="viewer")

    def test_zone_recheck_keeps_time_and_records_one_table_shortage(self):
        body = {"code": tb.ORDER_CODE, "zone": "南班桌列",
                "slot_code": "NB-SLOT-EARLY", "start": 515, "end": 520,
                "required": 5}
        self.call("dispatch-maintenance-order", body)
        # 晚到的加课记录占了早段窗口里的 NB-T3。
        self.call("register-table-booking", {
            "table": "NB-T3", "start": 515, "end": 520,
            "kind": "added-lesson", "ref": "NB-ADD-01",
            "note": "晚到的加课记录占了单上的一张桌",
        })
        rechecked = self.call("recheck-maintenance-order",
                              {"code": tb.ORDER_CODE, "zone": "南班桌列"},
                              role="operator")
        self.assertTrue(rechecked["time_kept"])
        self.assertEqual((rechecked["agreed_start"], rechecked["agreed_end"]), (515, 520))
        self.assertEqual(rechecked["starts"], 515)
        self.assertEqual(rechecked["ends"], 520)
        self.assertEqual(rechecked["available_tables"], 4)
        self.assertEqual(rechecked["shortage"], 1)
        self.assertEqual(rechecked["status"], "short")
        self.assertNotIn("NB-T3", rechecked["free_tables"])

        order = self.call("get-maintenance-order", {"code": tb.ORDER_CODE}, role="viewer")
        self.assertEqual((order["starts"], order["ends"]), (515, 520))
        self.assertEqual(order["shortage"], 1)
        self.assertEqual(order["dispatch_count"], 1)

        in_zone = self.call("browse-maintenance-orders", {"zone": "南班桌列"})
        self.assertEqual([item["code"] for item in in_zone["items"]], [tb.ORDER_CODE])

        # 再重试派工：返回写清差桌的原单，派工仍只有一条。
        retry = self.call("dispatch-maintenance-order", body)
        self.assertTrue(retry["deduplicated"])
        self.assertEqual(retry["shortage"], 1)
        self.assertEqual(retry["dispatch_count"], 1)
        with storage.connect(self.path) as conn:
            self.assertEqual(conn.execute(
                "SELECT count(*) c FROM maintenance_dispatches").fetchone()["c"], 1)

    def test_recheck_rejects_order_from_other_zone(self):
        self.call("dispatch-maintenance-order",
                  {"code": "MO-Z", "zone": "南班桌列", "start": 515, "end": 520})
        self.rejected("recheck-maintenance-order",
                      {"code": "MO-Z", "zone": "北班桌列"},
                      "unknown_reference")

    def test_story_runner_produces_the_final_answer(self):
        with storage.transaction(self.path) as conn:
            report = tm.run_story(conn)
        answer = report["answer"]
        self.assertEqual(answer["class_free"], 1)
        self.assertEqual(answer["gap_free"], 5)
        self.assertEqual(answer["selected_slot"], "NB-SLOT-EARLY")
        self.assertEqual(answer["master_arrival_at"], 515)
        self.assertTrue(answer["performance"]["passed"])
        self.assertGreaterEqual(answer["performance"]["fast"], 95)
        self.assertEqual(answer["shortage"], 1)
        self.assertEqual(answer["agreed_start"], 515)
        self.assertEqual(answer["dispatch_count"], 1)
        self.assertTrue(answer["retry_deduplicated"])

    def test_cli_perf_action_passes(self):
        report = south_perf()
        self.assertTrue(report["passed"])

    def test_cli_south_demo_replays_full_story(self):
        report = south_demo()
        answer = report["answer"]
        self.assertEqual(answer["master_arrival_clock"], "08:35")
        self.assertEqual(answer["shortage"], 1)
        self.assertEqual(answer["dispatch_count"], 1)
        self.assertTrue(answer["retry_deduplicated"])


if __name__ == "__main__":
    unittest.main()
