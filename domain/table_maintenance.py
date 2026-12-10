"""南班桌位快查、保养双时段定段与保养单幂等派工。

命令分层：

* ``query-table-availability``：按桌区查询任意区间“从头到尾能腾出几张桌”；
* ``plan-table-maintenance``：评估师傅给的两个五分钟时段，够五张的才入选，
  两段都够则按给出顺序定第一段，并直接回报师傅到点时间；
* ``dispatch-maintenance-order``：开保养单并派工，订单码即自然幂等键，
  同单同条款重试只回查原单、不重复派工；
* ``recheck-maintenance-order``：晚到加课记录入账后按桌区回查原单，
  约好的时间照留，把“还差一张桌”写回单子；
* 另有桌台/占用台账的登记与浏览命令，供课表与加课记录落账。

高速计算本体在 :mod:`domain.table_board`，本模块负责 SQLite 持久化与命令契约。
"""
from __future__ import annotations

import json
from pathlib import Path

from domain import table_board as board
from runtime.errors import BusinessError
from runtime.records import expect, pick, read, require, rows

ZONE = board.ZONE
ZONE_CODE = board.ZONE_CODE
STATION_CODE = board.STATION_CODE
ORDER_CODE = board.ORDER_CODE

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "south_shift.json"


# ---------------------------------------------------------------------------
# 从 SQLite 装载台位板
# ---------------------------------------------------------------------------

def board_from_conn(conn, zone: str = ZONE) -> board.TableBoard:
    units = rows(
        conn,
        "SELECT code, zone, label, reserved, enabled FROM table_units "
        "WHERE withdrawn=0 AND enabled=1 AND zone=? ORDER BY ordinal, code",
        (zone,),
    )
    if not units:
        # 未播种的空库（例如直接 app call 而尚未 seed）：南班标准故事自带
        # 六桌与 32 堂课表，回退到进程内标准板，保证当场能报出结果。
        total = conn.execute("SELECT count(*) AS c FROM table_units").fetchone()["c"]
        if total == 0 and zone in (ZONE, ZONE_CODE):
            return board.canonical_board()
        raise BusinessError(f"Table zone {zone!r} has no active table units",
                            404, code="unknown_reference")
    codes = [item["code"] for item in units]
    placeholders = ",".join("?" for _ in codes)
    bookings = rows(
        conn,
        f"SELECT table_code, starts, ends, kind, ref_code FROM table_bookings "
        f"WHERE table_code IN ({placeholders})",
        codes,
    )
    tables = [
        board.Table(
            code=item["code"],
            zone=item["zone"],
            label=item["label"] or "",
            reserved=bool(item["reserved"]),
            enabled=bool(item["enabled"]),
        )
        for item in units
    ]
    booking_list = [
        board.Booking(
            table=item["table_code"],
            start=item["starts"],
            end=item["ends"],
            kind=item["kind"],
            ref=item["ref_code"],
        )
        for item in bookings
    ]
    return board.TableBoard(tables, booking_list)


def seed_south(conn) -> dict:
    """把南班六桌与 32 堂短课的逐桌占用写入台账（幂等，可重复调用）。"""
    done = conn.execute(
        "SELECT value FROM service_metadata WHERE name='south_shift'"
    ).fetchone()
    if done is not None:
        return {"tables": 6, "lesson_bookings": board.LESSON_COUNT * board.STUDENTS_PER_LESSON,
                "seeded": "existing"}
    for position, table in enumerate(board.canonical_tables(), start=1):
        conn.execute(
            "INSERT OR IGNORE INTO table_units"
            "(code, zone, label, ordinal, reserved, enabled, withdrawn, station_code) "
            "VALUES (?,?,?,?,?,?,0,?)",
            (table.code, ZONE, table.label, position, int(table.reserved),
             int(table.enabled), STATION_CODE),
        )
    lesson_bookings = 0
    for booking_item in board.canonical_bookings():
        cursor = conn.execute(
            "INSERT OR IGNORE INTO table_bookings"
            "(table_code, starts, ends, kind, ref_code, note) VALUES (?,?,?,?,?,?)",
            (booking_item.table, booking_item.start, booking_item.end,
             booking_item.kind, booking_item.ref, ""),
        )
        lesson_bookings += cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
    conn.execute(
        "INSERT INTO service_metadata(name, value) VALUES ('south_shift', 'ready')"
    )
    return {"tables": len(board.TABLE_CODES),
            "lesson_bookings": board.LESSON_COUNT * board.STUDENTS_PER_LESSON,
            "inserted_bookings": lesson_bookings, "seeded": "ready"}


# ---------------------------------------------------------------------------
# 桌台与占用台账命令
# ---------------------------------------------------------------------------

UNIT_FIELDS = ("code", "zone", "label", "ordinal", "reserved", "enabled", "station_code")


def register_unit(conn, body, role):
    expect(body, UNIT_FIELDS)
    code = read(body, "code", "code")
    if pick(conn, "table_units", code):
        raise BusinessError("Existing table code keeps its own ledger", code="duplicate_code")
    values = {
        "zone": read(body, "zone", "text", default=ZONE),
        "label": read(body, "label", "text", default=""),
        "ordinal": read(body, "ordinal", "int:0:100", default=0),
        "reserved": read(body, "reserved", "flag", default=0),
        "enabled": read(body, "enabled", "flag", default=1),
        "station_code": read(body, "station_code", "code", default=STATION_CODE),
    }
    if values["station_code"] and pick(conn, "station_blocks", values["station_code"]) is None:
        raise BusinessError("Unknown station block reference", 404, code="unknown_reference")
    conn.execute(
        "INSERT INTO table_units(code, zone, label, ordinal, reserved, enabled, withdrawn, station_code) "
        "VALUES (?,?,?,?,?,?,0,?)",
        (code, values["zone"], values["label"], values["ordinal"],
         values["reserved"], values["enabled"], values["station_code"]),
    )
    return pick(conn, "table_units", code)


def browse_units(conn, body, role):
    expect(body, ("zone", "limit"))
    limit = read(body, "limit", "int:1:200", default=100)
    zone = read(body, "zone", "text", default=None)
    where = ["withdrawn=0"]
    params: list = []
    if zone is not None:
        where.append("zone=?")
        params.append(zone)
    items = rows(
        conn,
        f"SELECT * FROM table_units WHERE {' AND '.join(where)} ORDER BY ordinal, code LIMIT ?",
        (*params, limit),
    )
    return {"items": items, "count": len(items)}


BOOKING_FIELDS = ("table", "start", "end", "kind", "ref", "note")
BOOKING_KINDS = "choice:lesson:added-lesson:practice:maintenance:hold"


def register_booking(conn, body, role):
    expect(body, BOOKING_FIELDS)
    table_code = read(body, "table", "code")
    table = require(conn, "table_units", table_code)
    start = read(body, "start", "int:0:1000000")
    end = read(body, "end", "int:1:1000000")
    kind = read(body, "kind", BOOKING_KINDS, default="lesson")
    ref = read(body, "ref", "code")
    note = read(body, "note", "text", default="")
    if start >= end:
        raise BusinessError("Booking interval must have positive length")
    existing = conn.execute(
        "SELECT id FROM table_bookings WHERE table_code=? AND starts=? AND ends=? AND kind=? AND ref_code=?",
        (table_code, start, end, kind, ref),
    ).fetchone()
    if existing is not None:
        return {"id": existing["id"], "table": table_code, "start": start, "end": end,
                "kind": kind, "ref": ref, "note": note, "deduplicated": True}
    cursor = conn.execute(
        "INSERT INTO table_bookings(table_code, starts, ends, kind, ref_code, note) "
        "VALUES (?,?,?,?,?,?)",
        (table_code, start, end, kind, ref, note),
    )
    return {"id": cursor.lastrowid, "table": table_code, "zone": table["zone"],
            "start": start, "end": end, "kind": kind, "ref": ref, "note": note,
            "deduplicated": False}


def browse_bookings(conn, body, role):
    expect(body, ("zone", "table", "kind", "limit"))
    limit = read(body, "limit", "int:1:1000", default=200)
    where = ["1=1"]
    params: list = []
    zone = read(body, "zone", "text", default=None)
    if zone is not None:
        where.append("u.zone=?")
        params.append(zone)
    table_code = read(body, "table", "code", default=None)
    if table_code is not None:
        where.append("b.table_code=?")
        params.append(table_code)
    kind = read(body, "kind", BOOKING_KINDS, default=None)
    if kind is not None:
        where.append("b.kind=?")
        params.append(kind)
    items = rows(
        conn,
        'SELECT b.id, b.table_code AS "table", u.zone, b.starts AS "start", '
        'b.ends AS "end", b.kind, b.ref_code AS "ref", b.note '
        "FROM table_bookings b JOIN table_units u ON u.code=b.table_code "
        f"WHERE {' AND '.join(where)} ORDER BY b.starts, b.id LIMIT ?",
        (*params, limit),
    )
    return {"items": items, "count": len(items)}


# ---------------------------------------------------------------------------
# 区间空桌查询与保养时段规划
# ---------------------------------------------------------------------------

QUERY_FIELDS = ("zone", "start", "end")


def availability(conn, body, role):
    """查询某段时间从头到尾能腾出的服务桌数与桌码。"""
    expect(body, QUERY_FIELDS)
    zone = read(body, "zone", "text", default=ZONE)
    start = read(body, "start", "int:0:1000000")
    end = read(body, "end", "int:1:1000000")
    if start >= end:
        raise BusinessError("Query interval must have positive length")
    current = board_from_conn(conn, zone)
    free_tables = current.free_tables(start, end)
    return {
        "zone": zone,
        "zone_code": ZONE_CODE if zone == ZONE else None,
        "start": start,
        "end": end,
        "start_clock": board.clock(start),
        "end_clock": board.clock(end),
        "free": len(free_tables),
        "free_tables": free_tables,
        "busy_tables": current.busy_tables(start, end),
        "service_tables": list(current.service_codes),
        "reserved_tables": list(current.reserved_codes),
        "semantics": "tables_free_for_the_whole_interval",
    }


PLAN_FIELDS = ("zone", "slots", "required", "maintenance_minutes")


def _normalize_slots(raw) -> list[dict]:
    if not isinstance(raw, list) or not raw:
        raise BusinessError("slots must be a non-empty list of time windows",
                            400, code="invalid_field")
    normalized: list[dict] = []
    for position, slot in enumerate(raw, start=1):
        if not isinstance(slot, dict):
            raise BusinessError("Each slot must be an object", 400, code="invalid_field")
        start = read(slot, "start", "int:0:1000000")
        end = read(slot, "end", "int:1:1000000")
        if start >= end:
            raise BusinessError(f"Slot {position} interval must have positive length")
        code = read(slot, "code", "code", default=f"SLOT-{position:02d}")
        normalized.append({"code": code, "start": start, "end": end})
    return normalized


def plan(conn, body, role):
    """评估两个候选时段并定段；当场给出师傅到点时间。"""
    expect(body, PLAN_FIELDS)
    zone = read(body, "zone", "text", default=ZONE)
    slots = _normalize_slots(body.get("slots"))
    required = read(body, "required", "int:1:10", default=board.MAINTENANCE_TABLES)
    minutes = read(body, "maintenance_minutes", "int:1:600", default=board.MAINTENANCE_MINUTES)
    current = board_from_conn(conn, zone)
    result = board.choose_maintenance_slot(
        current, slots, required=required, maintenance_minutes=minutes
    )
    result["zone"] = zone
    return result


# ---------------------------------------------------------------------------
# 保养单与幂等派工、按桌区回查
# ---------------------------------------------------------------------------

ORDER_FIELDS = ("code", "zone", "slot_code", "start", "end",
                "required", "master", "note")


def _order_dict(row) -> dict:
    return dict(row)


def _dispatch_count(conn, code: str) -> int:
    return conn.execute(
        "SELECT count(*) AS c FROM maintenance_dispatches WHERE order_code=?", (code,)
    ).fetchone()["c"]


def dispatch_order(conn, body, role):
    """开单/派工。订单码是自然幂等键：同单同条款重试返回原单，不重复派工。"""
    expect(body, ORDER_FIELDS)
    code = read(body, "code", "code")
    zone = read(body, "zone", "text", default=ZONE)
    slot_code = read(body, "slot_code", "code", default="")
    start = read(body, "start", "int:0:1000000")
    end = read(body, "end", "int:1:1000000")
    required = read(body, "required", "int:1:10", default=board.MAINTENANCE_TABLES)
    master = read(body, "master", "text", default="保养师傅")
    note = read(body, "note", "text", default="")
    if start >= end:
        raise BusinessError("Maintenance window must have positive length")

    existing = pick(conn, "maintenance_orders", code)
    terms = (zone, slot_code, start, end, required, master, note)
    if existing is not None:
        existing_terms = (
            existing["zone"], existing["slot_code"], existing["starts"], existing["ends"],
            existing["required_tables"], existing["master"], existing["note"],
        )
        if existing_terms != terms:
            raise BusinessError(
                "Maintenance order code already exists with different terms",
                code="duplicate_code",
            )
        order = require(conn, "maintenance_orders", code)
        result = _order_dict(order)
        result.update({
            "deduplicated": True,
            "dispatch_count": _dispatch_count(conn, code),
            "message": "原单已存在，重试未重复派工",
        })
        return result

    current = board_from_conn(conn, zone)
    free_tables = current.free_tables(start, end)
    available = len(free_tables)
    shortage = max(0, required - available)
    status = "short" if shortage else "accepted"
    conn.execute(
        "INSERT INTO maintenance_orders"
        "(code, zone, slot_code, starts, ends, required_tables, master, status, "
        "available_tables, shortage, time_kept, note, revision) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,1,?,1)",
        (code, zone, slot_code, start, end, required, master, status,
         available, shortage, note),
    )
    # 每张订单只写一条派工回执；dispatch_key 唯一兜底。
    conn.execute(
        "INSERT INTO maintenance_dispatches(order_code, dispatch_key, actor_role, attempt) "
        "VALUES (?,?,?,1)",
        (code, code, role if role in ("admin", "operator", "viewer") else "operator"),
    )
    order = require(conn, "maintenance_orders", code)
    result = _order_dict(order)
    result.update({
        "deduplicated": False,
        "dispatch_count": 1,
        "free_tables": free_tables,
        "arrival_clock": board.clock(start),
        "message": ("保养单已派出，五张桌整段均可腾出" if shortage == 0
                    else f"保养单已派出，但当前还差 {shortage} 张桌"),
    })
    return result


def get_order(conn, body, role):
    expect(body, ("code",))
    code = read(body, "code", "code")
    order = require(conn, "maintenance_orders", code)
    result = _order_dict(order)
    result["dispatch_count"] = _dispatch_count(conn, code)
    result["arrival_clock"] = board.clock(order["starts"])
    return result


def browse_orders(conn, body, role):
    expect(body, ("zone", "status", "limit"))
    limit = read(body, "limit", "int:1:200", default=50)
    where = ["1=1"]
    params: list = []
    zone = read(body, "zone", "text", default=None)
    if zone is not None:
        where.append("zone=?")
        params.append(zone)
    status = read(body, "status", "choice:accepted:dispatched:short:completed:cancelled",
                  default=None)
    if status is not None:
        where.append("status=?")
        params.append(status)
    items = rows(
        conn,
        f"SELECT * FROM maintenance_orders WHERE {' AND '.join(where)} "
        "ORDER BY code LIMIT ?",
        (*params, limit),
    )
    for item in items:
        item["dispatch_count"] = _dispatch_count(conn, item["code"])
        item["arrival_clock"] = board.clock(item["starts"])
    return {"items": items, "count": len(items)}


def recheck_order(conn, body, role):
    """按桌区回查原单：用最新占用重算差桌，但约好的时间一律照留。"""
    expect(body, ("code", "zone"))
    code = read(body, "code", "code")
    zone_filter = read(body, "zone", "text", default=None)
    order = require(conn, "maintenance_orders", code)
    if zone_filter is not None and order["zone"] != zone_filter:
        raise BusinessError("Order is held by another table zone",
                            404, code="unknown_reference")
    current = board_from_conn(conn, order["zone"])
    free_tables = current.free_tables(order["starts"], order["ends"])
    available = len(free_tables)
    shortage = max(0, order["required_tables"] - available)
    # 已完结/取消的单子不改状态；在途单子按回查结果标注差桌。
    if order["status"] in ("accepted", "dispatched", "short"):
        status = "short" if shortage else "accepted"
    else:
        status = order["status"]
    conn.execute(
        "UPDATE maintenance_orders SET available_tables=?, shortage=?, status=?, "
        "time_kept=1, updated_at=CURRENT_TIMESTAMP WHERE code=?",
        (available, shortage, status, code),
    )
    refreshed = require(conn, "maintenance_orders", code)
    result = _order_dict(refreshed)
    result.update({
        "rechecked": True,
        "time_kept": True,
        "agreed_start": refreshed["starts"],
        "agreed_end": refreshed["ends"],
        "arrival_clock": board.clock(refreshed["starts"]),
        "free_tables": free_tables,
        "dispatch_count": _dispatch_count(conn, code),
        "message": ("约好的时间照留；单上写清还差 "
                    f"{shortage} 张桌" if shortage else "约好的时间照留；五张桌仍可整段腾出"),
    })
    return result


# ---------------------------------------------------------------------------
# 端到端故事回放（CLI 与测试共用）
# ---------------------------------------------------------------------------

def load_fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def run_story(conn) -> dict:
    """按故事时间线在给定连接上完整走一遍，返回逐幕记录与最终答案。"""
    transcript: list[dict] = []

    def stage(label: str, command: str, body: dict, handler):
        result = handler(conn, body, "operator")
        transcript.append({"stage": label, "command": command,
                           "request": body, "result": result})
        return result

    perf = board.run_performance_check()

    class_first = board.lesson_window(1)
    gap_first = board.gap_window(1)
    q_class = stage(
        "上课时段报空桌（第 1 堂）", "query-table-availability",
        {"zone": ZONE, "start": class_first[0], "end": class_first[1]},
        availability,
    )
    q_gap = stage(
        "堂间空档报空桌（第 1 个空档）", "query-table-availability",
        {"zone": ZONE, "start": gap_first[0], "end": gap_first[1]},
        availability,
    )

    slots = [dict(board.EARLY_SLOT), dict(board.LATE_SLOT)]
    planned = stage(
        "师傅给两个时段，按整段五桌筛选并定段", "plan-table-maintenance",
        {"zone": ZONE, "slots": slots, "required": board.MAINTENANCE_TABLES,
         "maintenance_minutes": board.MAINTENANCE_MINUTES},
        plan,
    )
    chosen = planned["chosen"]
    if chosen is None:
        raise RuntimeError("Canonical South-shift slots should select one segment")

    order_body = {
        "code": ORDER_CODE,
        "zone": ZONE,
        "slot_code": chosen["code"],
        "start": chosen["start"],
        "end": chosen["end"],
        "required": board.MAINTENANCE_TABLES,
        "master": "保养师傅",
        "note": "南班五张操作桌一起保养，整整五分钟",
    }
    order = stage("师傅已经接单：开出保养单并派工", "dispatch-maintenance-order",
                  order_body, dispatch_order)

    extra = board.LATE_ADDED_BOOKING
    booked = stage(
        "晚到的加课记录落账，占了单上一张桌", "register-table-booking",
        {"table": extra["table"], "start": extra["start"], "end": extra["end"],
         "kind": extra["kind"], "ref": extra["ref"], "note": extra["note"]},
        register_booking,
    )

    rechecked = stage(
        "值班员按桌区回查原单，约好时间照留并写明差桌", "recheck-maintenance-order",
        {"code": ORDER_CODE, "zone": ZONE}, recheck_order,
    )
    retried = stage(
        "同一保养单重试派工", "dispatch-maintenance-order",
        order_body, dispatch_order,
    )
    by_zone = stage(
        "按桌区浏览原单", "browse-maintenance-orders",
        {"zone": ZONE}, browse_orders,
    )

    dispatch_count = _dispatch_count(conn, ORDER_CODE)
    answer = {
        "zone": ZONE,
        "master_arrival_at": chosen["start"],
        "master_arrival_clock": chosen["arrival_clock"],
        "selected_slot": chosen["code"],
        "selection_status": planned["status"],
        "class_free": q_class["free"],
        "gap_free": q_gap["free"],
        "performance": {
            "queries": perf["queries"], "fast": perf["fast"],
            "limit_ms": perf["limit_ms"], "passed": perf["passed"],
            "median_ms": perf["median_ms"], "max_ms": perf["max_ms"],
        },
        "order_code": ORDER_CODE,
        "order_status": rechecked["status"],
        "agreed_start": rechecked["agreed_start"],
        "agreed_end": rechecked["agreed_end"],
        "shortage": rechecked["shortage"],
        "available_tables": rechecked["available_tables"],
        "late_booking_ref": booked["ref"],
        "dispatch_count": dispatch_count,
        "retry_deduplicated": bool(retried.get("deduplicated")),
        "orders_in_zone": by_zone["count"],
        "order": order["code"],
    }
    return {"transcript": transcript, "performance": perf, "answer": answer}


def main() -> int:
    """``python3 -m domain.table_maintenance``：在临时库回放完整故事。"""
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from app import seed
    from runtime import storage
    from runtime.dispatch import canonical

    with TemporaryDirectory(prefix="south-story-") as directory:
        path = Path(directory) / "south.sqlite3"
        seed(path)
        with storage.transaction(path) as conn:
            report = run_story(conn)
    print(canonical(report))
    return 0 if report["answer"]["shortage"] == 1 and report["answer"]["dispatch_count"] == 1 \
        and report["answer"]["performance"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
