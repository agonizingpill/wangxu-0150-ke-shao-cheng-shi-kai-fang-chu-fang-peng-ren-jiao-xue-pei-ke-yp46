# 课勺 · 城市开放厨房烹饪教学配课

虚构的西塘开放厨房与成人夜校共用一排课堂操作桌。课程讲师维护技能图、排班和实际设备，报名组按已修清单提出本周学习方案。先前常将两个同时上课的单元推荐给同一个学员，设备关闭后仍发实操课单，并让无前置学习的学员直接进入衔接课。课勺对人工录入的技能台账和课堂资源进行配课。

查询围绕开放厨房自助学习者与烹饪技能教学环节，交付按已有技能和教学设备余量的个性化课次组合。先修缺失、厨房设备停用及课次冲突阻止组合发出。

## 启动和复盘

需要 Python 3.11.2。以下命令在仓库根目录运行。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app south-demo
python3 -m app south-perf
python3 -m app call skill-prerequisite-closure --role viewer --body '{"code":"S-DUO"}'
python3 -m unittest
docker compose up -d --build --wait
curl http://127.0.0.1:19909/health
```

服务 HTTP 的 `POST /session` 接受 `role` 和 `password` 并发放短期令牌。以 `Authorization: Bearer` 提交到 `POST /commands/<命令>`。`GET /commands` 列出当前权限范围。演示账号为 `admin`、`operator`、`viewer`，默认密码分别为 `admin-demo`、`operator-demo`、`viewer-demo`。

## 业务命令

| 模块 | 命令 | 用途 |
|---|---|---|
| 课堂技能前置图 | `skill-prerequisite-closure` | 递归展开技能前置依赖，检测图中环和不存在的先修。 |
| 开放教具时段 | `teaching-station-slots` | 检查实操整个课次是否落在开放台位以及剩余设备。 |
| 课堂单元排班 | `lesson-resource-check` | 按课程技能、讲师排班、设备种类和有效余位释放候选课次。 |
| 个人技能及时间侧写 | `learner-curriculum-state` | 计算个人先修、可上课时段及现有偏好，不把已修课再次列为缺口。 |
| 厨房配课请求 | `recommend-kitchen-path` | 在有向先修图、设备余位、时间不冲突的前提下动态推荐个人组合，优先目标完成再选偏好。 |
| 南班桌位整段空桌 | `query-table-availability` | 按桌区查询区间从头到尾全程空闲的服务桌数与桌码（逐桌占用交集，不是瞬时点数）。 |
| 南班保养双时段定段 | `plan-table-maintenance` | 评估师傅给的两个五分钟时段，整段凑得齐五张桌才入选；两段都够按给出顺序定第一段，回报师傅到点时间。 |
| 保养单幂等派工 | `dispatch-maintenance-order` | 开保养单并派工；订单码即自然幂等键，同单同条款重试返回原单，不重复派工。 |
| 按桌区回查原单 | `recheck-maintenance-order` | 加课等新占用入账后按桌区重算差桌；约好的时间照留，把还差的桌数写回单子。 |
| 桌台与占用台账 | `register-table-unit` / `register-table-booking` / `browse-table-units` / `browse-table-bookings` / `browse-maintenance-orders` / `get-maintenance-order` | 维护南班六桌（一张常年留给老师）、逐桌课表/加课占用与保养单回执。 |

在线算法采用技能前置图覆盖、设备课桌匹配和偏好递减。有效记录、修订证据和操作回执经 SQLite WAL 持久化；命令执行和审计提交在同一事务。接口可用相应 `get-*`、`browse-*` 和 `revisions-*` 命令复核旧值与修订来源。

## 南班桌位保养排期

`fixtures/south_shift.json` 固化了南班故事的参数与预期：六张操作桌中一张（`NB-T6`）常年留给老师，五张服务桌为 `NB-T1`…`NB-T5`；32 堂短课每堂 5 分钟、堂间空 5 分钟，第 `i` 堂从 08:00 起按 `480+10*(i-1)` 分钟排开，每堂四人各占一桌（轮换留出一张空桌）。因此上课时段正确空桌数为 1，堂间空档为 5——旧的静态 `capacity-held` 口径会在两种时段都报 5。

`domain/table_board.py` 用逐桌分钟位掩码计算“区间从头到尾全程空闲”的桌集合，热路径为常数级；`python3 -m app south-perf` 按故事口径交替查询上课与空档共 100 次并统计 0.08ms 达标数（要求至少 95 次）。师傅的两个候选时段 `NB-SLOT-EARLY`（08:35–08:40，第 4 堂后空档）与 `NB-SLOT-LATE`（12:45–12:50，第 29 堂后空档）在基础课表上都能腾出五张，`plan-table-maintenance` 按“够五张才入单、两段都够定第一段”选早段，即师傅 08:35 到。晚到的加课 `NB-ADD-01` 在该窗口占用 `NB-T3` 后，`recheck-maintenance-order` 按桌区 `南班桌列` 回查原单 `MO-NAN-0150`：约定时间 515–520 不变，`available_tables=4`、`shortage=1`；`dispatch-maintenance-order` 的同单重试（含 `Idempotency-Key`/`--request-key` 或裸重试）只返回原单，`maintenance_dispatches` 中始终只有一条派工。`python3 -m app south-demo` 在独立临时库回放完整八幕并输出最终答案；验收见 `tests/test_table_maintenance.py`。

`fixtures/day.json` 包含虚构业务样例、操作和预期响应。第二次运行 `seed` 保留在线修订。`demo` 使用独立临时数据库并逐步输出 JSON。

容器包含 API、HTTP 网关、后台检查、SQLite 一致性备份与审计处理。默认数据库为 `data/service.sqlite3`。本地操作与容器的配置方法见 [运行手册](docs/operating.md)。项目采用 [MIT License](LICENSE)。
