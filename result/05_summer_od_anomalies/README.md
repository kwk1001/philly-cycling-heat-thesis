# 05 · 气象夏季 OD 异常

入口是 [05_summer_od_anomalies.ipynb](05_summer_od_anomalies.ipynb)，已执行并保存所有输出。按“数据审计 → 活动证据日面板 → 描述 → 负二项基线与时间验证 → 异常及稳健性 → 图和解释”阅读。统计代码都在 notebook；地图技术单元默认折叠。

研究日期严格为每年 **6 月 1 日—8 月 31 日**。2016–2026 保留描述；普通/电动车分别使用 2019–2022 训练、2023 验证、2024–2026 评价。同站还取排除，未知车型不推定为普通车。没有逐日营运日志，因此活动证据不足或位置变化过渡月不补零。

建议先读 [数据审计](reports/data_audit.md) 和 [结果及限制](reports/findings_and_limitations.md)。主推断限于有足够早期支持的历史位置段；新增和低频联系完整保留在描述表中。固定历史网络与全系统两种需求分母的结论有明显差异，应优先复核两者一致的联系，不能把全部主榜都当作稳健异常。

| 内容 | 文件 |
|---|---|
| 主榜，包含两套期望与支持标记 | [od_anomaly_ranking.csv](tables/od_anomaly_ranking.csv) |
| 两种分母同方向且均达到筛查幅度 | [two_denominator_consensus.csv](tables/two_denominator_consensus.csv) |
| 单独的全系统基线结果 | [whole_system_baseline_ranking.csv](tables/whole_system_baseline_ranking.csv) |
| 时间验证和区间覆盖 | [validation_model_comparison.csv](tables/validation_model_comparison.csv)、[weekly_interval_coverage.csv](tables/weekly_interval_coverage.csv) |
| 分母、日历和活动风险集敏感性 | [robustness_summary.csv](tables/robustness_summary.csv) |
| 复现设定和验证 | [model_config.json](reports/model_config.json)、[validation_summary.json](reports/validation_summary.json) |
| 历史坐标交互地图 | [interactive_summer_OD_anomalies.html](maps/interactive_summer_OD_anomalies.html) |

`tables/` 保存审计 CSV 和可复用 Parquet，`figures/` 保存图 A–D、补充热图及诊断图的 PNG/PDF，`assets/` 保存可读地图呈现代码与 Leaflet 许可。地图引擎和数据内嵌；街道底图需要网络。原始数据和既有步骤未改写。

使用项目 `.venv` 的 **Python (Indego thesis)** 内核，从头运行 notebook 即可重建。聚合缓存检查输入文件大小、修改时间与规则版本；输入 SHA-256 清单为 [input_inventory_sha256.csv](tables/input_inventory_sha256.csv)。模型每次运行重新拟合。Parquet、图件和地图 HTML 遵循项目原有规则留在本地，notebook 已嵌入图与地图结果。
