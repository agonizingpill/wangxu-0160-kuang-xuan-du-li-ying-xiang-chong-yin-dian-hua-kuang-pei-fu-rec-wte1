# 框选 · 独立影像冲印店画框配幅推荐

石堤冲印社给顾客实测相纸和画框槽口。尾台量尺确认后，接单员标记人脸或题名等不可裁区域，系统在当前可售框批里给出裁边和卡纸宽度，装框员复核凭证后领用库存。

## 工作台命令

| 操作 | HTTP / CLI 命令 | 主输入 | 结果字段 |
|---|---|---|---|
| 实际冲印成品 | `finished-print` | order_ref, actual_width_mm, actual_height_mm, coated_surface, measure_station | orientation, area_sq_mm |
| 不可覆盖和裁除区域 | `keep-zone` | left_bp, top_bp, right_bp, bottom_bp, subject | zone_width_mm, zone_height_mm |
| 画框规格与内槽 | `frame-profile` | sku, visible_width_mm, visible_height_mm, bed_width_mm, bed_height_mm, finish, allow_turn, price_cents | rebate_width_mm, rebate_height_mm, sku_mark |
| 库存批与验收损耗 | `frame-stock` | lot_sku, bin_code, counted, damaged, on_sale | usable_units, storage_lane |
| 客订配幅留边确认 | `fitting-brief` | margin_mm, mat_limit_mm, crop_limit_bp, copies, allow_rotation | required_opening_width, required_opening_height |

首次启动需要 Python 3.11.2，无需安装依赖。数据库默认写到 `data/service.sqlite3`。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app commands --role operator
python3 -m app call inspect-fitting-brief --body '{"ref": "fit-coast"}' 
python3 -m unittest
pytest -q
docker compose up -d --build --wait
```

HTTP 的 `POST /session` 接收 `role` 与 `password`，业务指令由 `POST /commands/<命令>` 执行。观测、操作、管理角色的本地开发密码依次为 `viewer-demo`、`operator-demo`、`admin-demo`。

每个业务命令都有 `inspect-`、`history-`、`withdraw-` 和 `list-` 对应入口。首次登记使用 0 版；更新携带 `expected_revision`。查询会逐层核对发布或撤回记录。只有管理角色可撤回记录，历史读取限于操作和管理角色。

运行说明见 [HTTP 命令](docs/http.md)、[持久化](docs/persistence.md)、[业务操作](docs/workflow.md)。采用 MIT 许可证。


## 在线接口

计算实测成品/内槽/可见开窗在整数毫米下的可行裁边。保留区坐标向外取整，裁切和遮盖各算一份，支持可转框及卡纸限宽。按有效损失、加卡纸总宽、比例差和价格排序。

```sh
python3 -m app call recommend-frame-fit --body '{"fitting": "fit-coast", "finish": "oak"}'
```

确认数据的在线传播时，查询 `inspect-fitting` 可读取持久化回执。

## 四联照套框

一套四联照占用四只同款框。柜台整箱一箱四只，库房散箱一箱一只，铺底共 260 只、65 套可订；下单逐只记录来源箱，柜台整箱优先，取库房散框按套腾退货位。晚到报损凭原单定位原箱与替补箱，重试不重复占框。

```sh
python3 -m app call recommend-frame-set --body '{"fitting": "fit-coast", "finish": "oak"}'
python3 -m app call hold-frame-set --role operator --body '{"fitting": "fit-coast", "profile": "profile-timber", "request": "order-001", "revisions": [1, 1, 1, 1]}'
```

箱级库存、报损补框、幂等重试与 40 次 ≤3ms 的性能契约见 [四联照套框](docs/frame-sets.md)。
