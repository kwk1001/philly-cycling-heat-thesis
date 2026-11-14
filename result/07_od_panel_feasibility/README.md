# 07 · OD 面板可行性诊断

入口是 [07_od_panel_feasibility.ipynb](07_od_panel_feasibility.ipynb)，已执行并保存全部输出。结论和建议见 [reports/findings_and_recommendations.md](reports/findings_and_recommendations.md)，主要数字在 [reports/summary.json](reports/summary.json)。

目的：在确定高温需求模型之前，用数据决定分析粒度、时间窗口和三个样本层级（全系统 / 可比较 OD / 路线验证）的结论边界。本步骤不做效应估计。

| 内容 | 文件 |
|---|---|
| 输入审计 | [input_audit.csv](tables/input_audit.csv) |
| 各年站点 ID、物理站位、有向 OD | [network_scale.csv](tables/network_scale.csv) |
| OD 频次分档（全年 / 1–9 月 / 夏季，物理 OD 与站点 ID） | [od_frequency_bins.csv](tables/od_frequency_bins.csv)、[summer_od_concentration.csv](tables/summer_od_concentration.csv) |
| 零值比例随时空粒度变化 | [zero_share_by_grain.csv](tables/zero_share_by_grain.csv) |
| 每日天气与骑行、各年高温日 | [summer_daily_weather_trips.csv](tables/summer_daily_weather_trips.csv)、[heat_days_by_year.csv](tables/heat_days_by_year.csv)、[hot_hour_trips_by_year.csv](tables/hot_hour_trips_by_year.csv) |
| 高温 / 正常日最小可检测效应（单元 × 窗口 × 车型） | [identifiability.csv](tables/identifiability.csv)、`od_mde_2022_2026.parquet` |
| RWGPS 路线覆盖与层级交叉 | [rwgps_coverage_by_year.csv](tables/rwgps_coverage_by_year.csv)、[rwgps_coverage_2026_breakdown.csv](tables/rwgps_coverage_2026_breakdown.csv)、[tier2_tier3_overlap_2026.csv](tables/tier2_tier3_overlap_2026.csv) |
| OD 构成持续性、迁移月份 | [od_persistence_matrix.csv](tables/od_persistence_matrix.csv)、[transition_month_trips.csv](tables/transition_month_trips.csv) |
| 三层级覆盖汇总 | [tier_coverage_2026.csv](tables/tier_coverage_2026.csv) |

**天气数据**：KPHL（费城国际机场）。日最高气温和降水来自 GHCN-Daily；逐时气温和露点在 2016–2024 年来自 ISD，2025–2026 年来自 GHCNh（KPHL 的 ISD 在 2025-08-27 中断）。文件在 `data/reference/weather/`，来源和 SHA-256 记录在 [../reference_sources.csv](../reference_sources.csv)。

**依赖**：读取 `data/indego/trips.parquet`、`station_history_monthly.parquet` 和 RWGPS 路线集 `data/rwgps/routes/v5_a75/od_summary_2026.parquet`。使用 **Python (Indego thesis)** 内核从头运行约需 5 分钟。图件只保存在本地（`figures/`），notebook 中已嵌入。
