# 四联照套框：逐箱逐框的可追溯占用

一套四联照固定占用 **四只同款画框**。库存按「箱 → 个体」两级建模，每只画框都有独立序号，任何凭证都能逐只说明框从哪个箱拿。

## 库存模型

| 位置 | 包装 | 箱数 | 每箱只数 | 可凑套数 |
|---|---|---|---|---|
| 柜台 `counter` | 整箱 | 1 | 4 | 1 |
| 库房 `warehouse` | 散箱 | 256 | 1 | 64 |

合计 260 只可用个体，`260 // 4 = 65` 套可订。`frame_boxes` 记录箱（区域、货位、容量、是否封箱），`frame_units` 记录每只框（序号、所属箱、`ok/held/damaged` 状态）。首次 `seed` 自动铺底，重复执行不重复铺。

## 命令

| 命令 | 角色 | 说明 |
|---|---|---|
| `recommend-frame-set` | 全部 | 返回各款框可订套数、柜台/库房可用只数、已腾空库房货位 |
| `hold-frame-set` | operator/admin | 订一套，逐只占框并返回四只框的来源箱 |
| `inspect-frame-set` | 全部 | 凭 `ticket` 复核当前有效的四只框（含报损后的替补） |
| `release-frame-set` | operator/admin | 幂等释放，受损框保持 `damaged` 不回库 |
| `frame-damage` | operator/admin | 晚到报损，原箱留损、自动补框并留痕 |
| `inspect-frame-damage` / `history-frame-damage` / `withdraw-frame-damage` / `list-frame-damage` | 按角色 | 报损单的修订链与撤回 |

`hold-frame-set` 请求体：

```json
{
  "fitting": "fit-coast",
  "profile": "profile-timber",
  "request": "order-2026-001",
  "revisions": [1, 1, 1, 1]
}
```

`revisions` 依次是 brief、protect-zone、print-run、frame-profile 四个上游当前修订号；任一过期返回 `stale_fitting`，需要重新 `recommend-frame-set` 取新向量。

## 取框顺序与货位腾退

1. **柜台整箱优先**：按区域（柜台先于库房）、箱号、箱内序号取框，第一套必然从 `box-counter-01` 一次取四只并拆封（`sealed=0`），省脚程。
2. **库房散箱兜底**：柜台取空后，每只框各占一个散箱；取满一套即腾空四个货位，回执的 `freed_warehouse_bins` 直接给出累计腾退货位数。
3. 回执 `frames` 数组按 `position` 1–4 列出每只框的 `serial`、`box`、`zone`、`bin`，订一套就能看见四只框各从哪箱拿。

## 幂等与并发

- 同一 `request` 重试 `hold-frame-set` 返回原 `ticket`，不新增占用；库内有效凭证数与 `held` 个体数不变。
- HTTP 层再叠加 `Idempotency-Key`：同键同体回放存档结果，同键异体返回 409。
- 占框使用 `UPDATE ... WHERE status='ok'` 条件更新，影响行数不为 1 即回滚并报 `stock_shortage`，写事务（`BEGIN IMMEDIATE`）串行化，不会双重占框。
- 库存不足四只时拒绝下单（`stock_shortage`），65 套订满后第 66 单失败。

## 晚到报损与补框

报损一只已占用框时（`frame-damage`，带框序号 `serial`）：

1. 受损个体留在**原箱**并置 `damaged` —— 原箱可查地少了一只可用框。
2. 按同样的柜台优先顺序从仍有 `ok` 个体的箱取一只补框，在 `frame_unit_replacements` 记录「原凭证、位置、受损序号与箱、替补序号与箱」。
3. `inspect-frame-set` 凭原 `ticket` 看到该位置已换成替补框；`frame-damage` 回执同时给出 `original_box` 与 `replacement_box`。
4. 同一报损单 `ref` + 同一 `serial` 重试只回放既有结果，不再取框、不新增修订；同一 `ref` 换另一序号报 `hold_conflict`。
5. 报损单沿用项目统一的修订链（`damage_reports_revisions`），支持 history 与 admin 撤回。

## 性能契约

拆箱后连续 40 次 `recommend-frame-set`，至少 38 次在 3 毫秒内完成。库存统计用单条分组聚合加两个覆盖索引计数（库房每箱一只，腾退货位 = 库房箱数 − 仍含可用框的箱数），避免对数百个散箱做相关子查询。测试见 `tests/test_frame_sets.py::test_recommend_is_fast_across_forty_repeated_calls`。
