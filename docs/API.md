# HTTP 接口

| 方法 | 路径 | 响应 |
| --- | --- | --- |
| GET | /health | 数据库就绪状态与 WAL 模式 |
| GET | /v1/actions | 可执行的业务动作名 |
| POST | /v1/actions/{action} | 执行 JSON 对象并返回 result 及 replayed |
| GET | /v1/audit?limit=25 | 最近已提交动作，limit 可取 1–100 |

POST 请求使用 application/json 和固定 Content-Length，最多 256 KiB。错误返回
`{"error":{"code":"…","message":"…"}}`。400 表示请求格式错误，404 表示路由或动作
不存在，409 表示状态冲突，422 表示业务参数非法，503 表示暂时不可用。

只有明确声明可重放的动作才使用 Idempotency-Key。业务读取始终重新读取状态或权限。
审计接口只返回动作、时间和输入摘要。

## 门牌解析

`lookup-advisories`、`build-address-briefing` 等的 `query` 还可带 `bill_date`
（账单日期）与 `meter`（已核实水表号）。两者都缺省时，历史上拥有该门牌的所有用水点
都会被检查；结论或引文不一致时 `report.status` 为 `conflict`，并清空引用。
`resident-bulletin` 渠道及任何渠道都拒收 `conflict` 状态的简报（409）。

| 动作 | 用途 |
| --- | --- |
| `register-service-point` | 登记用水点、水表号与起始门牌 |
| `move-service-point` | 按生效时间登记用水点换址 |
| `renumber-address` | 补登改号更正，可带 `former` 记录原用水点新址 |
| `resolve-address` | 只列出候选用水点，不做通告检索 |
| `service-point-history` | 某用水点的门牌区间，含生效与登记时间 |
