# 手页 · 手语教学片段检索影子门禁

虚构的茴邻手语课堂每周为常用词加一轮短片，教师按不同地区的用法标词。原来只在英语转写版查全榜，标签过期、误播被撤授权片段或某地区全失准不一定被发现。手页接收已授权片段和人工分区标注，从影子候选中核对排名差，再向课堂发布。

查询围绕手语教材的地区词汇测试请求及已授权镜头段，交付可切换当前候选索引的分区评测裁决及在线检索返回。总 nDCG 高也不能覆盖一个地区方言失守，撤回的授权段参与任何结果即拒绝切换。

## 启动和复盘

需要 Python 3.11.2。以下命令在仓库根目录运行。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app call gloss-query-terms --role viewer --body '{"code":"Q-N"}'
python3 -m unittest
docker compose up -d --build --wait
curl http://127.0.0.1:19818/health
```

服务 HTTP 的 `POST /session` 接受 `role` 和 `password` 并发放短期令牌。以 `Authorization: Bearer` 提交到 `POST /commands/<命令>`。`GET /commands` 列出当前权限范围。演示账号为 `admin`、`operator`、`viewer`，默认密码分别为 `admin-demo`、`operator-demo`、`viewer-demo`。

## 业务命令

| 模块 | 命令 | 用途 |
|---|---|---|
| 手语教学片段 | `clip-location` | 只显示仍授权的区间定位；方言范围不符合时仍保留解释。 |
| 方言标注查询 | `gloss-query-terms` | 从方言课上归档词查询提取词项、覆盖标注工位。 |
| 已复核教学标注 | `ready-dialect-labels` | 只由当前版次且授权的教材参与评测理想序列。 |
| 候选排序影子样本 | `compare-shadow-query` | 去重并复查候选授权，按真实排序位置计算每个词的 nDCG 差值。 |
| 词库影子发布阀 | `resolve-live-gloss` | 逐方言和有效样本重验候选发布阀，失败时线上使用经版权筛过的基线。 |

在线算法采用分方言 nDCG、违规片段约束和线上影子请求的配对排名差。有效记录、修订证据和操作回执经 SQLite WAL 持久化；命令执行和审计提交在同一事务。接口可用相应 `get-*`、`browse-*` 和 `revisions-*` 命令复核旧值与修订来源。

`fixtures/day.json` 包含虚构业务样例、操作和预期响应。第二次运行 `seed` 保留在线修订。`demo` 使用独立临时数据库并逐步输出 JSON。

容器包含 API、HTTP 网关、后台检查、SQLite 一致性备份与审计处理。默认数据库为 `data/service.sqlite3`。本地操作与容器的配置方法见 [运行手册](docs/operating.md)。项目采用 [MIT License](LICENSE)。
