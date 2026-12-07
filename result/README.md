# Indego 2016 Q1—2026 Q3 历史分析

**新的首选入口：[00_key_results.ipynb](00_key_results.ipynb)**。这份顶层 notebook 保存六步关键结果、计算代码、周粒度系统曲线、逐月网络动画、交互站点/OD 地图，以及考虑整分钟取整的 2025 高频 OD 拟合。

新总览保留 **1—12 月全部已发布数据**：2016—2025 为完整年份，2026 仅 1—9 月。各月多年份平均明确列出参与年份，不将 2026 年末的未发布月份视为零。站点图支持多选年份、月滑条、周区间滑条（最右为整月且默认关闭周筛选）与固定色标；OD 图支持多选年份、月滑条和 Top N。位置随历史月份变化，多年份采用同月最新可靠位置并提供旧位置图层。

配套文件在 `00_key_results/`：`tables/` 为可复核聚合与拟合参数，`figures/` 为静态图，`maps/` 为可独立打开的交互 HTML，`assets/` 为内嵌地图组件及开源许可。底图使用联网的 OpenStreetMap；地图引擎与数据内嵌。旧步骤 03 中明确标为 Jan–Sep 的年际比较仍保留其原口径，**新总览不使用这些表作为全年输入**。

各步骤分别存放在下列文件夹；**业务代码和方法说明均在 Jupyter notebook 内**。每份 notebook 同时保存执行输出，`reports` 为中文结果解读，`tables` 为可复核数据，`figures` / `maps` 为图件。

**新增步骤 05：[气象夏季 OD 异常](05_summer_od_anomalies/05_summer_od_anomalies.ipynb)**。这一独立研究严格限于每年 **6 月 1 日至 8 月 31 日**，包含完整的 2026 夏季；按车型、有向 OD 和历史位置段分别建模，活动证据不足的站点日不补零。采用早期训练、2023 验证和 2024–2026 评价，提供负二项基线、周热图、历史地理交互图、异常排序和两种需求分母的敏感性结果。解释与限制见[05 报告](05_summer_od_anomalies/reports/findings_and_limitations.md)，复现设定见[模型配置](05_summer_od_anomalies/reports/model_config.json)。

本次交付覆盖43个季度，原始10,402,979条记录，移出105,462条完全重复后，标准历史表保留**10,297,517条**；站点字典包含**394个有效ID**。流量分析去除同站还取并按质量规则筛选，保留9,390,029条。两天没有发布记录（2016-01-23、2016-01-24），未插补；6个疑似技术站未擅自确认为虚拟，其计数影响单列。

已完成129个月站点地图、129帧扩张动画、全时期时序与OD分析，以及6条OD×6种样本量×25次重复×4模型的3,600次时长实验。通过**38项交付物一致性校验**。

| 步骤 | Notebook | 主要输出 |
|---|---|---|
| 1 历史数据与质量 | [01_historical_dataset.ipynb](01_historical_dataset/01_historical_dataset.ipynb) | 标准历史骑行表、站点字典、月位置/名称证据、重复及质量审计 |
| 2 网络时空演变 | [02_network_evolution.ipynb](02_network_evolution/02_network_evolution.ipynb) | 129月站点流量面板、逐月地图/GIF、增长和覆盖、ACS人口/收入分组可达性 |
| 3 时间与OD结构 | [03_temporal_od.ipynb](03_temporal_od/03_temporal_od.ipynb) | 系统/单站/OD时间分布、流量地图、OD网络图、低频与集中度、年际结构变化 |
| 4 时长与稀疏推断实验 | [04_duration_sparse_experiment.ipynb](04_duration_sparse_experiment/04_duration_sparse_experiment.ipynb) | 高频OD分布、下采样误差、混合成分稳定性、层级收缩、时间外推、热暴露假设敏感性 |
| 5 气象夏季 OD 异常 | [05_summer_od_anomalies.ipynb](05_summer_od_anomalies/05_summer_od_anomalies.ipynb) | 日风险集、负二项时间验证、异常与持续性排序、周热图、历史地理交互图、基线敏感性 |
| 6 RWGPS 夏季轨迹验证 | [06_rwgps_summer_2026.ipynb](06_rwgps_summer_2026/06_rwgps_summer_2026.ipynb) | 公开骑行 GPS 轨迹质量、与 Indego 每日/站点/OD 对比、100 m 热力图、绕行系数与速度、代表性 |
| 7 OD 面板可行性诊断 | [07_od_panel_feasibility.ipynb](07_od_panel_feasibility/07_od_panel_feasibility.ipynb) | 网络扩张、OD 稀疏与零值随粒度变化、KPHL 高温日、高温/正常日最小可检测效应、RWGPS 路线覆盖、OD 构成持续性 |

## 阅读入口

- [数据质量报告](01_historical_dataset/reports/data_quality_report.md)
- [网络演变与空间公平性报告](02_network_evolution/reports/network_evolution_report.md)
- [时间、OD与低频联系报告](03_temporal_od/reports/temporal_od_and_low_frequency_report.md)
- [稀疏OD实验报告](04_duration_sparse_experiment/reports/duration_sparse_experiment_report.md)
- [气象夏季OD异常与限制](05_summer_od_anomalies/reports/findings_and_limitations.md)
- [05 夏季数据审计](05_summer_od_anomalies/reports/data_audit.md)
- [06 RWGPS 轨迹验证与限制](06_rwgps_summer_2026/reports/findings_and_limitations.md)
- [07 OD 面板可行性诊断：结果与建议](07_od_panel_feasibility/reports/findings_and_recommendations.md)
- [08 全部年份 RWGPS 路线对 Indego OD 的覆盖与跨年变化](08_rwgps_route_coverage_all_years/README.md)

## 标准化数据

主骑行表在 `../data/indego/trips.parquet`，是一张完整逻辑表，采用 ZSTD 压缩及100,000行 row group。源字段保留，另含统一时长、当地/UTC时间、车型、站点ID、原始/修正坐标、时序字段、源文件/行号及质量标记。按需读取列，避免一次加载不必要的原文列。

```python
import pandas as pd
trips = pd.read_parquet(
    '../data/indego/trips.parquet',
    columns=['trip_id','start_time_local','start_station_id','end_station_id',
             'bike_type','duration_minutes','eligible_flow','flag_same_station'],
    filters=[('year','=',2025)],
)
od_trips = trips.loc[trips.eligible_flow & ~trips.flag_same_station]
```

以上路径假设工作目录是 `result`，从其他位置运行时请改成对应项目路径。

站点交付物均在 `data/indego`：

- `station_dictionary.csv`：所有官方或骑行中出现的站点ID；最新官方名称/状态、官方上线日期、首次/最后观测骑行、位置变化候选、坐标来源月份、删失与未匹配标记。
- `station_name_history.csv`：2021-07-01、2021-10-01、2026-10-15的官方名录快照，保留来源。观察到的名称变化只能定位到快照区间。
- `station_history_monthly.csv/parquet`：站点月代表位置、众数占比、可靠性及位置版本；不跨无观测月份插值。
- `station_location_versions.csv`：观测位置版本的首末月份摘要；不是正式迁址档案。
- `station_coordinate_observations.parquet`：分站/月/端点/坐标配对的原始证据与频数。

全字段字典：[trip_schema.csv](01_historical_dataset/tables/trip_schema.csv)。原始43个ZIP统一命名为 `indego_trips_YYYY_Qn.zip`，ZIP内部CSV不改写；[raw_file_manifest.csv](01_historical_dataset/tables/raw_file_manifest.csv) 保存旧名、内部文件名、大小及SHA-256，原始数据不纳入Git以避免大型二进制提交。

## 重要口径

1. 研究窗口2016-01-01至2026-10-01，纽约当地时间。早期duration实际为秒，后期为分钟；按文件与时间戳差实证核对。DST歧义不猜测UTC。
2. 2021 Q4源文件包含9月行程；按出发日期归月，全局按ID与内容去重，冲突单列。历史总表保留同站还取和异常标记，03、04显式排除同站还取。
3. 部分季度到达坐标疑似复制出发坐标。优先使用可靠的同月出发坐标众数建立历史站点位置，保留全部原始坐标及修正动作。地图使用历史月份位置。
4. 未发布车型记为unknown，不能自动归为standard。electric/standard/unknown分别统计。
5. 2026仅1—9月，跨年OD结构与年度流量地图统一比较各年1—9月。全量月曲线仍涵盖所有129个月。
6. 站点活跃、首现和连续无活动是骑行数据中的观测，不等于正式上线/撤站。2016起点左删失、2026终点右删失均明确说明。
7. 空间覆盖使用EPSG:26918圆形300/500/1000m服务区，未包含真实步行障碍或库存。人口公平性固定采用ACS2024 5-year人口及2024 tract，面积比例近似tract内部人口分布；不是逐年人口还原，也未传播ACS抽样误差。
8. 第4步是实验：六条高频OD下采样、四种分布估计、25次重复，另做时间外推。模型成分不等于已识别路线。热暴露仅为显式假设下的°C·min代理敏感性，没有真实路径或温度测量支撑实证结论。
9. 新增ID与新增物理站位分别统计。接近历史站位50m以内的新增ID列为旧址/身份更换候选，不直接当作增加密度。以固定tract至少5%面积进入500m服务区衡量持续进入新地理分区，不把tract等同于命名社区。
10. 季节按出发公历年汇总；DJF包含同一年1、2、12月，并非跨年连续冬季。12月没有移动到下一年。

## 复现

项目独立环境 `.venv` 使用Python 3.11；`requirements.txt` 为本次实际安装的完整版本锁定。未修改全局Python依赖。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m ipykernel install --prefix .venv --name indego-thesis --display-name "Python (Indego thesis)"
```

在支持Jupyter的编辑器中选项目 `.venv`，按01→02→03→04逐个运行全部单元格。根目录由notebook自动向上寻找 `data/indego_raw`，不依赖绝对机器路径。随机种子20261025。第一次01处理原始ZIP并写中间Parquet；后续步骤只读标准表。01的 `staging` 是可再生中间结果，不是第二套权威数据。

外部参考副本在 `data/reference`；[reference_sources.csv](reference_sources.csv) 记录URL、用途和校验信息。除更新参考资料外，四份分析notebook不需要联网。来源包括 [Indego](https://www.rideindego.com/about/data/)、[US Census cartographic boundaries](https://www.census.gov/geographies/mapping-files/time-series/geo/carto-boundary-file.html)、[Census Reporter](https://censusreporter.org/)、[参考论文](https://arxiv.org/abs/2512.15257)。

Git按实现与验证里程碑提交notebook、报告和汇总表；原始数据、环境、较大的Parquet和图件留在本地。最终执行及结果校验见 [validation_summary.json](validation_summary.json)。
