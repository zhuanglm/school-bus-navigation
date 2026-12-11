# Stitch 展示用合成数据

**下列组织、线路、地点和人员均为合成示例，不是真实路书或学生资料。地图用示意轨迹，无需真实地理编码。**

## 线路列表

运输局：Demo Student Transport Authority；承运商：Demo Bus Company；学年：2026–2027。

| Run | 主线路 | 车型 | 状态 | 页面摘要 |
| --- | --- | --- | --- | --- |
| DEM.001 | D12 | Big Yellow | 当前生效 v2 | 7 站，已批准，打开路线 |
| DEM.101 | D12 | Big Yellow | 待确认草稿 v3 | 7 站，3 项待处理，继续审核 |
| DEM.005 | D08 | Minibus | 未生效 v2 | 2027-01-05 生效，查看/提前试跑 |
| DEM.105 | D08 | Mini van | 已保存草稿 v1 | 5 站，路线检查中，显示真实阶段而非百分比 |

## 上传比较

合成文件 `demo-route-update.pdf`：3 个 Run。

- DEM.001：与当前 v2 相同。操作“打开已有路线”。
- DEM.101：与本人草稿 v2 比较，第 3 站时间变更、第 6 站位置描述变更、学生名单有变化。操作“保留原版 / 使用更新”。名单详情仅授权后可见。
- DEM.005：新增未来批准候选的素材；拟生效日期 2027-01-05，先保存审核，不自动批准或启用。

## DEM.101 地图与审核

| 站号 | 清理后站名 | 时间 | 状态 |
| --- | --- | --- | --- |
| 01 | Demo School — Main Entrance | 15:10 | 已确认 |
| 02 | Example Road AT Sample Lane | 15:16 | 自动正常 |
| 03 | Sample Crescent AT Example Avenue (NW) | 15:20 | 两个交点候选待选择 |
| 04 | 120 Example Road | 15:24 | 自动正常 |
| 05 | Demo Park Entrance | 15:27 | 自动正常 |
| 06 | Example Loop AT Sample Street | 15:31 | 路书推算候选待确认 |
| 07 | 240 Sample Road | 15:35 | 自动正常 |

第三项问题：第 4→5 站长度待核对：路书 420m、地图 468m、差值 +48m。按钮“确认路书长度”，备注可不填。另准备正常段：路书 300m、地图 312m、差值 +12m，不进入待处理。

候选样例：第 3 站 NW/SE 是同一对街道的两个交点，不是同一路口两个角。候选一“西北交点（路书 NW）”，候选二“东南交点”。

## 学生详情占位

明确显示“合成演示数据”：Demo Student A，JK；Demo Student B，Grade 3；Demo Student C，SK。特殊备注只写“演示接送备注，请停车后查看”，不使用真实医疗信息。设计展示普通行、JK/SK 醒目行和备注醒目行即可。

## 导航探索屏

下一步：400m 后右转进入 Example Road。下一站：03 Sample Crescent AT Example Avenue (NW)。距下一站：1.2km。剩余：5 站。

另做 GPS 弱、定位拒绝、断网、暂停四个状态；所有数值是静态合成数据，不能标成真实导航计算。

## 多语言文案样例

| 意图 | English | 中文 | Français |
| --- | --- | --- | --- |
| 待处理 | 3 items need attention | 3 项待处理 | 3 éléments à vérifier |
| 继续审核 | Continue review | 继续审核 | Continuer la vérification |
| 确认位置 | Confirm this location | 确认此位置 | Confirmer cet emplacement |
| 草稿 | Save draft | 保存草稿 | Enregistrer le brouillon |
| 批准 | Approve route | 批准路线 | Approuver le parcours |
| 未来版本 | Not yet effective | 尚未生效 | Pas encore en vigueur |

法语为设计占位文案，交付前仍需校对。站名、Run 编号不自动翻译。
