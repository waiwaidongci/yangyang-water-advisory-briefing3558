# 社区饮水通告操作演示

在新数据库中运行 `python3 -m service --db state/demo.sqlite3 demo`。输出包含逐步的动作名和结构化结果。下表按顺序列出动作与每步预期响应。

| 步骤 | 动作 | 预期响应字段 |
| --- | --- | --- |
| 1 | `grant-desk` | desk, revision |
| 2 | `desk-access` | audiences |
| 3 | `publish-source` | version, enabled, source |
| 4 | `publish-source` | HTTP 422 |
| 5 | `lookup-advisories` | policy_revision, source_generation |
| 6 | `build-address-briefing` | version, answer |
| 7 | `read-answer` | version, evidence_at |
| 8 | `queue-delivery` | state, channel |
| 9 | `preview-delivery` | status, answer_version |
| 10 | `explain-lookup-advisories` | decision |
| 11 | `publish-source` | version, source |
| 12 | `explain-lookup-advisories` | decision |
| 13 | `read-answer` | HTTP 410 |
| 14 | `reconcile-deliveries` | eligible, invalidated |
| 15 | `cancel-delivery` | state |
| 16 | `build-address-briefing` | version |
| 17 | `answer-diff` | changed |
| 18 | `block-desk` | blocked |
| 19 | `read-answer` | HTTP 403 |
