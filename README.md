# 课勺 · 城市开放厨房烹饪教学配课

虚构的西塘开放厨房与成人夜校共用一排课堂操作桌。课程讲师维护技能图、排班和实际设备，报名组按已修清单提出本周学习方案。先前常将两个同时上课的单元推荐给同一个学员，设备关闭后仍发实操课单，并让无前置学习的学员直接进入衔接课。课勺对人工录入的技能台账和课堂资源进行配课。

查询围绕开放厨房自助学习者与烹饪技能教学环节，交付按已有技能和教学设备余量的个性化课次组合。先修缺失、厨房设备停用及课次冲突阻止组合发出。

## 启动和复盘

需要 Python 3.11.2。以下命令在仓库根目录运行。

```sh
python3 -m app seed
python3 -m app demo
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

在线算法采用技能前置图覆盖、设备课桌匹配和偏好递减。有效记录、修订证据和操作回执经 SQLite WAL 持久化；命令执行和审计提交在同一事务。接口可用相应 `get-*`、`browse-*` 和 `revisions-*` 命令复核旧值与修订来源。

`fixtures/day.json` 包含虚构业务样例、操作和预期响应。第二次运行 `seed` 保留在线修订。`demo` 使用独立临时数据库并逐步输出 JSON。

容器包含 API、HTTP 网关、后台检查、SQLite 一致性备份与审计处理。默认数据库为 `data/service.sqlite3`。本地操作与容器的配置方法见 [运行手册](docs/operating.md)。项目采用 [MIT License](LICENSE)。
