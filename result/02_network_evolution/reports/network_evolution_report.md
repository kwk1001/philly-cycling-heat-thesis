# 站点网络时空演变报告

共129个月；观测活跃站从73变为320，累计出现390。基线是左删失观测，不能视作2016年全部新上线站。

500m服务区并集从27.30增加到93.02 km²；凸包从23.87变为129.07 km²。两者不能互换：凸包包含未被站点覆盖的空白。

基线后的首次出现站中，距前月网络>1000m的比例为10.0%；因此按该操作定义，旧网络附近新增ID占多数（其中含ID更换，见下文物理站位修正）。500m与1000m阈值均在new_station_expansion_classification.csv，不能据此直接声称进入特定命名社区。新增定义基于ID，位置迁移候选另见01。

固定ACS2024人口的500m估计覆盖率从15.9%变为42.0%。低收入tract减高收入tract覆盖差从-26.9变为-14.4个百分点；贫困减非贫困差从-2.4变为1.9个百分点。收入分组是有效收入tract数量四分位，组内覆盖以人口加权。

面积加权假设tract内部人口均匀，不能识别街区内差异；300/1000m与代表点覆盖是敏感性指标。ACS2020—2024固定用于2016—2026比较，不能解释成逐年实际人口变化。MOE保留但未传播，不宣称组间差异具有统计显著性。地图圆形服务范围不含真实步行路网障碍或车辆可用性。

station_inactivity_candidates.csv记录连续无活动，confirmed_permanent_closure始终False。右删失期间只报告可观测空档，不断言正式撤站。

## 交付物

tables/station_month_panel.csv/parquet：完整站点×129月出发、到达及坐标面板；monthly_network_metrics.csv：全指标；tract_month_access_500m.csv：tract层访问估计；new_station_expansion_classification.csv：新增分类；station_inactivity_candidates.csv：无活动事件；tract_reference_acs2024.csv：人口和MOE。maps下129幅固定视域地图；figures下增长/公平性曲线及129帧扩张GIF。


## 物理站位修正：新增ID不等于新增站位

- new_site_infill_50_to1000m: 236个，比例76.1%。
- existing_site_or_id_change_candidate: 43个，比例13.9%。
- new_site_expansion_gt1000m: 31个，比例10.0%。

近旧站位50m的ID单列为已有站位/身份更换候选，不把它们直接计为新增密度；新站位的填密和外扩另列。见new_station_site_aware_classification.csv与site_aware_expansion_and_infill.png。候选没有被自动合并；可能还包含近邻独立站、坐标更新或重新开放。


## 固定tract分区的持续进入

至少5%区域进入500m服务区的tract从97增加到219；研究期累计达到阈值219个。基线后有46个月进入了此前未达阈值的tract，说明填密占多数时仍有持续进入新地理分区的现象。tract是固定地理代理，不直接对应命名社区；5%阈值是操作定义。50m聚类的ID-物理站位差异每月提供，仅用于计数敏感性。
