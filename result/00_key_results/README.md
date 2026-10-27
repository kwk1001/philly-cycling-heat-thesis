# 顶层关键结果 notebook 配套文件

主入口：[`../00_key_results.ipynb`](../00_key_results.ipynb)。全部计算方法、交互 JavaScript 和执行结果保存在该 notebook 中。

阅读时按“准备 → 步骤 1—6 → 校验”顺序即可。每个小节依次说明输入、做法和输出；筛选、统计、绘图和结果解读分开写。主流程直接读取已完成的 Parquet/汇总表；站点月/周表重建放在附录 A，默认不执行。地图底层代码和技术验证放在附录 B/C，默认折叠。

- `tables/`：全年覆盖清单、周粒度系统日均量、站点月内周区间聚合、2025 时长精度审计与拟合参数、验证记录。
- `figures/`：网络增长与覆盖、周粒度系统曲线、六个 2025 高频 OD 的半分钟显示分箱及局部放大。
- `maps/network_evolution.html`：129 个月滑条与播放动画。
- `maps/station_flow_interactive.html`：多选年平均、月/周筛选、固定色标、单站小时/星期/季节曲线。
- `maps/od_flow_interactive.html`：完整月度 OD 输入、多选年平均、Top 1—500、历史站点位置。
- `maps/duration_od_locations_2025.html`：六个目标 OD 的街道底图、方向与历史位置。
- `assets/`：由 notebook 导出的组件源码和 Leaflet 1.9.4 开源文件。

周区间为每月 1—7、8—14、15—21、22—28、29—月底，最右为整月。站点日均量先逐年归一化，再等权平均；OD 为有效年份的月次数平均。未发布年月不作零，已覆盖年月中未出现的站点/OD 作零。早期车型未知单列。

默认年份选择为 2025＋2026；2026 未发布的月份自动排除。网络动画沿用覆盖指标的全部月候选位置，灰色表示低证据位置，数量另列；`tables/network_animation_coordinate_audit.csv` 保存每月可靠/低证据位置计数。流量与 OD 图只用可靠位置，未绘流量仍计入状态栏总数。

`tables/notebook_validation.json` 为 Python 聚合与模型检查，`tables/javascript_filter_validation.json` 为地图原生筛选函数与 Python 结果的数值对照。Node.js 仅用于可选验证，不是地图或分析运行依赖。

地图内嵌聚合数据，可直接在 Chrome / Edge 打开，不依赖服务器或在线地图代码库；OpenStreetMap 街道瓦片仍需联网。不支持 JavaScript 的 notebook 预览器请改用这些 HTML。地图与图件可由 notebook 重建，沿用项目的 Git 忽略规则，不重复纳入版本控制；执行后 notebook 内已保存关键图件和交互地图输出。
