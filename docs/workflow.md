# 业务操作路径

石堤冲印社给顾客实测相纸和画框槽口。尾台量尺确认后，接单员标记人脸或题名等不可裁区域，系统在当前可售框批里给出裁边和卡纸宽度，装框员复核凭证后领用库存。

| 接续来源 | 操作 | 可核验结果 |
|---|---|---|
| 上游登记 | `finished-print` | `{"orientation": "portrait", "area_sq_mm": 60000}` |
| print_runs | `keep-zone` | `{"zone_width_mm": 140, "zone_height_mm": 195}` |
| 上游登记 | `frame-profile` | `{"rebate_width_mm": 6, "rebate_height_mm": 10, "sku_mark": "TIMBER-2030"}` |
| frames | `frame-stock` | `{"usable_units": 2, "storage_lane": "B"}` |
| protect_zones | `fitting-brief` | `{"required_opening_width": 150, "required_opening_height": 205}` |

先执行 `python3 -m app demo`。示例会在临时数据库内重放当前结果、传入脏输入、撤回源记录、重新读取下游结果。`fixtures/desk.json` 可作为真实输入格式示例。


## 领用前复核

`hold-frame-fit` 接收 `request`、`fitting`、`lot` 和推荐返回的 `revisions`。每个凭证占用约定件数。用 `inspect-frame-hold` 重验 `ticket`；当开窗、实物尺寸、库存批或客订裁边参数改变时，重算配幅并释放旧凭证。`release-frame-hold` 幂等释放。

`layout` 的 `keep_start/end` 表示不被遮盖的相纸毫米坐标，`trim_before/after` 表示为装入内槽必须物理裁除的左右或上下毫米，`mat_before/after` 表示需要用卡纸填补的毫米。`visible_loss_bp` 向上取整，范围用半开区间。
