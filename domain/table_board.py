"""南班操作桌：逐桌占用台账与“整段可腾桌数”高速查询。

故事中的南班共有六张操作桌，其中一张常年留给老师，真正可调度的是其余
五张。32 堂短课每堂五分钟、堂间空五分钟；每堂报四个人、一人一张桌，
因此上课时段五张服务桌中恰有四张被占、只剩一张空桌，空档时段五张全空。

查询语义是“那段时间从头到尾能腾出几张桌”：一张桌只有在查询区间
``[start, end)`` 内没有任何占用时才计入，即对逐桌占用区间取交集，而不是
取区间内某个时刻的瞬时空桌数。

实现用分钟位掩码记录每张桌的占用（第 m 位对应一天中的第 m 分钟），
一次查询只做若干次大整数按位与，热路径为常数级，支撑
“交替查上课和空档共 100 次、至少 95 次在 0.08 毫秒内报出空桌数”。
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import statistics
import time
from typing import Iterable, Sequence

# ---- 南班标准课表常量（时间单位：一天中的分钟数，与 station_blocks 一致）----
ZONE = "南班桌列"
ZONE_CODE = "ZONE-NANBAN"
STATION_CODE = "K-BLOCK"

DAY_START = 480          # 08:00，与种子台位 K-BLOCK.opens 对齐
DAY_END = 800            # 13:20，与 K-BLOCK.closes 对齐
LESSON_MINUTES = 5
GAP_MINUTES = 5
LESSON_COUNT = 32

TABLE_COUNT = 6
TEACHER_RESERVED = 1
SERVICE_TABLE_COUNT = TABLE_COUNT - TEACHER_RESERVED  # 五张可调度操作桌
STUDENTS_PER_LESSON = 4

MAINTENANCE_TABLES = 5   # 师傅要给五张桌一起保养
MAINTENANCE_MINUTES = 5  # 占用整整五分钟

TEACHER_TABLE = "NB-T6"  # 常年留给老师的那张
SERVICE_TABLES: tuple[str, ...] = ("NB-T1", "NB-T2", "NB-T3", "NB-T4", "NB-T5")
TABLE_CODES: tuple[str, ...] = SERVICE_TABLES + (TEACHER_TABLE,)

# 师傅给出的两个时段（按故事叙述顺序：早段在前、晚段在后），均为堂间五分钟空档。
EARLY_SLOT = {"code": "NB-SLOT-EARLY", "start": 515, "end": 520}   # 第 4 堂后的空档 08:35-08:40
LATE_SLOT = {"code": "NB-SLOT-LATE", "start": 765, "end": 770}     # 第 29 堂后的空档 12:45-12:50
CANDIDATE_SLOTS: tuple[dict[str, int | str], ...] = (EARLY_SLOT, LATE_SLOT)

# 晚到的加课记录（学员补练）：落在已约定的早段保养窗口内，占其中一张桌。
LATE_ADDED_BOOKING = {
    "table": "NB-T3",
    "start": EARLY_SLOT["start"],
    "end": EARLY_SLOT["end"],
    "kind": "added-lesson",
    "ref": "NB-ADD-01",
    "note": "晚到的加课记录，学员补练",
}
ORDER_CODE = "MO-NAN-0150"

# 验收性能门槛。
PERF_QUERIES = 100
PERF_LIMIT_MS = 0.08
PERF_MIN_FAST = 95


def clock(minute: int) -> str:
    """把一天中的分钟数格式化为 ``HH:MM``。"""
    return f"{int(minute) // 60:02d}:{int(minute) % 60:02d}"


@lru_cache(maxsize=256)
def interval_mask(start: int, end: int) -> int:
    """返回覆盖半开区间 ``[start, end)`` 的分钟位掩码（相同区间复用）。"""
    if not isinstance(start, int) or not isinstance(end, int) or end <= start:
        raise ValueError("interval requires integer start < end")
    return ((1 << (end - start)) - 1) << start


def lesson_start(index: int) -> int:
    """第 ``index`` 堂（从 1 起）的开始分钟：每堂 5 分钟、堂间空 5 分钟。"""
    if not 1 <= index <= LESSON_COUNT:
        raise ValueError(f"lesson index must be in 1..{LESSON_COUNT}")
    return DAY_START + (index - 1) * (LESSON_MINUTES + GAP_MINUTES)


def lesson_window(index: int) -> tuple[int, int]:
    start = lesson_start(index)
    return start, start + LESSON_MINUTES


def gap_window(index: int) -> tuple[int, int]:
    """第 ``index`` 堂与第 ``index+1`` 堂之间的五分钟空档，index 取 1..31。"""
    if not 1 <= index <= LESSON_COUNT - 1:
        raise ValueError(f"gap index must be in 1..{LESSON_COUNT - 1}")
    start = lesson_start(index) + LESSON_MINUTES
    return start, start + GAP_MINUTES


def lesson_busy_tables(index: int) -> tuple[str, ...]:
    """第 ``index`` 堂四张学员桌的固定轮换分配。

    每堂四人各用一张桌，因此恰有四张服务桌被占；未被使用的那张按堂次
    在五张桌间轮换，使任意单堂查询的空桌数恒为 1，而跨堂区间的交集
    语义仍可被精确计算。
    """
    free_index = (index - 1) % SERVICE_TABLE_COUNT
    return tuple(code for pos, code in enumerate(SERVICE_TABLES) if pos != free_index)


@dataclass(frozen=True)
class Table:
    code: str
    zone: str = ZONE
    label: str = ""
    reserved: bool = False   # 常年留给老师
    enabled: bool = True


@dataclass(frozen=True)
class Booking:
    table: str
    start: int
    end: int
    kind: str = "lesson"
    ref: str = ""


class TableBoard:
    """逐桌占用位掩码构成的台位板，回答整段区间的可腾桌集合。"""

    __slots__ = ("tables", "all_codes", "service_codes", "reserved_codes", "_masks")

    def __init__(self, tables: Sequence[Table], bookings: Iterable[Booking] = ()):
        self.tables = tuple(tables)
        self.all_codes: tuple[str, ...] = tuple(t.code for t in self.tables)
        self.service_codes: tuple[str, ...] = tuple(
            t.code for t in self.tables if t.enabled and not t.reserved
        )
        self.reserved_codes: tuple[str, ...] = tuple(
            t.code for t in self.tables if t.reserved or not t.enabled
        )
        masks = {code: 0 for code in self.all_codes}
        for booking in bookings:
            if booking.table not in masks:
                raise KeyError(f"Unknown table {booking.table}")
            if booking.end <= booking.start:
                raise ValueError(f"Bad booking interval for {booking.table}")
            masks[booking.table] |= interval_mask(booking.start, booking.end)
        self._masks = masks

    def free_tables(self, start: int, end: int, *, include_reserved: bool = False) -> list[str]:
        """返回在 ``[start, end)`` 全程空闲的桌码（默认不含老师专桌）。"""
        span = interval_mask(start, end)
        pool = self.all_codes if include_reserved else self.service_codes
        masks = self._masks
        return [code for code in pool if (masks[code] & span) == 0]

    def free_count(self, start: int, end: int) -> int:
        """热路径：整段时间从头到尾能腾出的服务桌数。"""
        span = interval_mask(start, end)
        masks = self._masks
        return sum(1 for code in self.service_codes if (masks[code] & span) == 0)

    def busy_tables(self, start: int, end: int) -> list[str]:
        span = interval_mask(start, end)
        masks = self._masks
        return [code for code in self.service_codes if masks[code] & span]

    def is_free(self, code: str, start: int, end: int) -> bool:
        return (self._masks[code] & interval_mask(start, end)) == 0


# 便于测试与外部调用使用的别名。
TableSchedule = TableBoard
SouthTableBoard = TableBoard
AvailabilityIndex = TableBoard


def canonical_tables() -> list[Table]:
    """南班六张操作桌：五张服务桌 + 一张常年留给老师的专桌。"""
    tables = [
        Table(code=code, zone=ZONE, label=f"南班操作桌 {pos}", reserved=False)
        for pos, code in enumerate(SERVICE_TABLES, start=1)
    ]
    tables.append(Table(code=TEACHER_TABLE, zone=ZONE, label="老师专桌（常年预留）", reserved=True))
    return tables


def canonical_bookings(*, include_late_extra: bool = False, include_lessons: bool = True) -> list[Booking]:
    """32 堂短课的逐桌占用；可选追加晚到的加课记录。"""
    bookings: list[Booking] = []
    if include_lessons:
        for index in range(1, LESSON_COUNT + 1):
            start, end = lesson_window(index)
            for table in lesson_busy_tables(index):
                bookings.append(Booking(table, start, end, "lesson", f"NB-L{index:02d}"))
    if include_late_extra:
        extra = LATE_ADDED_BOOKING
        bookings.append(
            Booking(extra["table"], extra["start"], extra["end"], extra["kind"], extra["ref"])
        )
    return bookings


@lru_cache(maxsize=4)
def canonical_board(*, include_late_extra: bool = False) -> TableBoard:
    """标准南班课表对应的不可变台位板（进程内缓存，供高频查询复用）。"""
    return TableBoard(canonical_tables(), canonical_bookings(include_late_extra=include_late_extra))


# 更直观的别名。
build_canonical_schedule = canonical_board
canonical_schedule = canonical_board


def alternating_queries(count: int = PERF_QUERIES) -> Iterable[tuple[str, int, int, int]]:
    """交替产生“上课 / 空档”查询：(kind, 序号, start, end)，共 ``count`` 次。

    偶数位查一堂课（32 堂循环），奇数位查堂间空档（31 个循环），相邻查询
    正好首尾相接，复刻值班员在已打开课表上的交替查台位动作。
    """
    for n in range(count):
        if n % 2 == 0:
            index = n // 2 % LESSON_COUNT + 1
            start, end = lesson_window(index)
            yield "class", index, start, end
        else:
            index = n // 2 % (LESSON_COUNT - 1) + 1
            start, end = gap_window(index)
            yield "gap", index, start, end


def evaluate_slot(board: TableBoard, slot: dict, *,
                  required: int = MAINTENANCE_TABLES,
                  maintenance_minutes: int = MAINTENANCE_MINUTES) -> dict:
    """评估师傅给的一个时段：整段是否凑得齐保养所需桌数且时长正好五分钟。"""
    start = int(slot["start"])
    end = int(slot["end"])
    free_codes = board.free_tables(start, end)
    duration = end - start
    duration_ok = duration == maintenance_minutes
    enough = len(free_codes) >= required
    if not duration_ok:
        reason = "duration_mismatch"
    elif not enough:
        reason = "insufficient_tables"
    else:
        reason = None
    return {
        "code": slot.get("code"),
        "start": start,
        "end": end,
        "arrival_clock": clock(start),
        "duration": duration,
        "duration_ok": duration_ok,
        "required": required,
        "free": len(free_codes),
        "free_tables": free_codes,
        "eligible": bool(duration_ok and enough),
        "reason": reason,
    }


def choose_maintenance_slot(board: TableBoard, slots: Sequence[dict], *,
                            required: int = MAINTENANCE_TABLES,
                            maintenance_minutes: int = MAINTENANCE_MINUTES) -> dict:
    """筛选师傅给的时段：够五张的才能排进保养单；两段都够就按给出顺序定第一段。"""
    evaluations = [
        evaluate_slot(board, slot, required=required, maintenance_minutes=maintenance_minutes)
        for slot in slots
    ]
    eligible = [item for item in evaluations if item["eligible"]]
    chosen = eligible[0] if eligible else None
    return {
        "required": required,
        "maintenance_minutes": maintenance_minutes,
        "evaluations": evaluations,
        "eligible_codes": [item["code"] for item in eligible],
        "chosen": chosen,
        "arrival_at": chosen["start"] if chosen else None,
        "arrival_clock": chosen["arrival_clock"] if chosen else None,
        "status": "selected" if chosen else "no_eligible_slot",
        "selection_rule": "first_eligible_in_given_order",
    }


# 规划函数的别名。
plan_maintenance_slots = choose_maintenance_slot
select_maintenance_slot = choose_maintenance_slot


def run_performance_check(count: int = PERF_QUERIES,
                          limit_ms: float = PERF_LIMIT_MS,
                          min_fast: int = PERF_MIN_FAST,
                          board: TableBoard | None = None) -> dict:
    """按故事口径跑 100 次交替查询并统计 0.08ms 内完成的次数。"""
    board = board or canonical_board()
    timings_ms: list[float] = []
    class_answers: list[int] = []
    gap_answers: list[int] = []
    for n, (kind, _index, start, end) in enumerate(alternating_queries(count)):
        started = time.perf_counter_ns()
        answer = board.free_count(start, end)
        elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000.0
        timings_ms.append(elapsed_ms)
        if kind == "class":
            class_answers.append(answer)
        else:
            gap_answers.append(answer)
    fast = sum(1 for elapsed in timings_ms if elapsed < limit_ms)
    ordered = sorted(timings_ms)
    return {
        "queries": count,
        "limit_ms": limit_ms,
        "min_fast": min_fast,
        "fast": fast,
        "passed": fast >= min_fast,
        "max_ms": max(timings_ms),
        "median_ms": statistics.median(timings_ms),
        "p95_ms": ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))],
        "class_free_values": sorted(set(class_answers)),
        "gap_free_values": sorted(set(gap_answers)),
        "timings_ms": [round(value, 6) for value in timings_ms],
    }


def main() -> int:
    report = run_performance_check()
    import json
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
