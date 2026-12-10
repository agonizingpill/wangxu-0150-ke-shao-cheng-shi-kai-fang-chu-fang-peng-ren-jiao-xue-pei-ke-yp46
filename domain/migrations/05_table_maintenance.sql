-- 南班操作桌台账、逐桌占用、保养派工单与派工回执。
-- 对应故事：六张操作桌一张常年留给老师；32 堂五分钟短课逐桌占用；
-- 师傅给两个五分钟时段，只有整段凑得齐五张桌的时段才能排进保养单；
-- 晚到的加课记录占一张桌后，原单保留约好时间并写明还差一张桌；
-- 同一保养单重试只回查原单，不重复派工。

CREATE TABLE IF NOT EXISTS table_units (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    zone TEXT NOT NULL
        CHECK (length(zone) BETWEEN 1 AND 500),
    label TEXT NOT NULL DEFAULT ''
        CHECK (length(label) <= 500),
    ordinal INTEGER NOT NULL DEFAULT 0
        CHECK (ordinal BETWEEN 0 AND 100),
    reserved INTEGER NOT NULL DEFAULT 0
        CHECK (reserved IN (0, 1)),
    enabled INTEGER NOT NULL DEFAULT 1
        CHECK (enabled IN (0, 1)),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    station_code TEXT REFERENCES station_blocks(code)
);
CREATE INDEX IF NOT EXISTS table_units_zone
    ON table_units (zone, withdrawn, code);

CREATE TABLE IF NOT EXISTS table_bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    table_code TEXT NOT NULL
        REFERENCES table_units(code),
    starts INTEGER NOT NULL CHECK (starts BETWEEN 0 AND 1000000),
    ends INTEGER NOT NULL CHECK (ends BETWEEN 1 AND 1000000),
    kind TEXT NOT NULL
        CHECK (kind IN ('lesson', 'added-lesson', 'practice', 'maintenance', 'hold')),
    ref_code TEXT NOT NULL CHECK (length(ref_code) BETWEEN 1 AND 60),
    note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 500),
    UNIQUE (table_code, starts, ends, kind, ref_code)
);
CREATE INDEX IF NOT EXISTS table_bookings_window
    ON table_bookings (starts, ends);
CREATE INDEX IF NOT EXISTS table_bookings_table
    ON table_bookings (table_code);

CREATE TABLE IF NOT EXISTS maintenance_orders (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    zone TEXT NOT NULL
        CHECK (length(zone) BETWEEN 1 AND 500),
    slot_code TEXT NOT NULL DEFAULT ''
        CHECK (length(slot_code) <= 60),
    starts INTEGER NOT NULL CHECK (starts BETWEEN 0 AND 1000000),
    ends INTEGER NOT NULL CHECK (ends BETWEEN 1 AND 1000000),
    required_tables INTEGER NOT NULL
        CHECK (required_tables BETWEEN 1 AND 10),
    master TEXT NOT NULL DEFAULT '保养师傅'
        CHECK (length(master) BETWEEN 1 AND 500),
    status TEXT NOT NULL
        CHECK (status IN ('accepted', 'dispatched', 'short', 'completed', 'cancelled')),
    available_tables INTEGER NOT NULL DEFAULT 0
        CHECK (available_tables BETWEEN 0 AND 10),
    shortage INTEGER NOT NULL DEFAULT 0
        CHECK (shortage BETWEEN 0 AND 10),
    time_kept INTEGER NOT NULL DEFAULT 1
        CHECK (time_kept IN (0, 1)),
    note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 500),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS maintenance_orders_zone
    ON maintenance_orders (zone, status, code);

-- 每张保养单恰好一条派工回执；dispatch_key 取订单码，
-- 因而同一订单的重试在数据库层也不可能产生第二次派工。
CREATE TABLE IF NOT EXISTS maintenance_dispatches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_code TEXT NOT NULL
        REFERENCES maintenance_orders(code),
    dispatch_key TEXT NOT NULL UNIQUE
        CHECK (length(dispatch_key) BETWEEN 1 AND 96),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin', 'operator', 'viewer')),
    attempt INTEGER NOT NULL DEFAULT 1
        CHECK (attempt >= 1),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS maintenance_dispatches_order
    ON maintenance_dispatches (order_code);
