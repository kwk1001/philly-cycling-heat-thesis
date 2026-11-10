# 06 · Ride with GPS 2026 夏季轨迹验证

入口是 [06_rwgps_summer_2026.ipynb](06_rwgps_summer_2026.ipynb)，已执行并保存全部输出。数据由 [`scripts/rwgps_pipeline.py`](../../scripts/rwgps_pipeline.py) 抓取，存放在 `data/rwgps/`，不纳入 Git。本步骤只读取本地 parquet，不联网。

结论与限制见 [reports/findings_and_limitations.md](reports/findings_and_limitations.md)，主要数字汇总在 [reports/summary.json](reports/summary.json)。

| 内容 | 文件 |
|---|---|
| 漏斗、活动类型 | [funnel.csv](tables/funnel.csv)、[activity_types.csv](tables/activity_types.csv) |
| 质量检查与清洗标记 | [consistency_quantiles.csv](tables/consistency_quantiles.csv)、[quality_flags.csv](tables/quality_flags.csv)、`trip_quality_flags.parquet` |
| 与 Indego 的每日、小时对比 | [daily_rwgps_vs_indego.csv](tables/daily_rwgps_vs_indego.csv)、[daily_correlation.csv](tables/daily_correlation.csv)、[hourly_profiles.csv](tables/hourly_profiles.csv) |
| 覆盖率、站点相关、OD 重合 | [coverage.csv](tables/coverage.csv)、[station_rwgps_vs_indego.csv](tables/station_rwgps_vs_indego.csv)、[od_overlap.csv](tables/od_overlap.csv) |
| 绕行系数与速度 | [indego_like_detour_speed.csv](tables/indego_like_detour_speed.csv) |
| 代表性 | [representativeness.csv](tables/representativeness.csv)、[income_quartile_shares.csv](tables/income_quartile_shares.csv) |
| 100 m 网格热力（只含 ≥3 个用户的网格） | `tables/grid100_k3.parquet`、`maps/rwgps_summer_heatmap.html` |

**隐私处理：**
- 公开的表和图只以网格、站点或时段为单位聚合。网格必须至少有 3 个不同用户经过才会显示。
- 表中不含用户哈希和单条轨迹坐标。
- 原始轨迹首尾各裁掉了 200 m。

图件（`figures/`）、地图（`maps/`）和 parquet 文件按项目规则只保存在本地；notebook 中已经嵌入了图。使用 **Python (Indego thesis)** 内核从头运行即可重建全部输出，用时约 2 分钟。
