# Oracle 论证原型源码

此目录来自已经部署到 Oracle Cloud 的七站路线论证原型，不是正式产品，也没有通用 PDF 上传解析器。它保留按指定道路顺序生成候选线、站点距离核对、地图缩放与逐站查看功能。

## 代码与数据分离

原部署的构建脚本内嵌样本路名、停靠描述、时刻及文件身份。公开版本把这些内容移到私有 `scenario.json`，并通过环境变量选择输入及输出目录。查看器中的具体样本文字改为从构建数据读取。路网算法和场景几何流程保留原型实现。

以下内容不提交 Git：

- 原始 PDF、学生姓名、医疗或接送备注。
- 私有 `scenario.json`、地址查询记录、学校位置及道路数据快照。
- 包含真实坐标的构建产物 `index.html`、JSON、GeoJSON 和 CSV。
- 数据库、配置备份、密钥与凭据。

`.gitignore` 提供误提交保护；并不替代服务器文件权限和身份认证。正式数据库尚未实现，后续数据只应保存在受保护的服务器端存储中。

## 文件

- `build.py`：读取私有七站场景与路网，按道路顺序计算候选几何并构建查看器及数据文件。
- `viewer.html`：构建模板，`/*ROUTE_DATA*/` 和 `/*MAP_CONTEXT*/` 由构建脚本填充。
- `verify.py`：检查站点分离、几何连续性、端点、距离及待审核状态。导入构建模块时会执行构建。
- `scenario.example.json`：字段示例，采用占位道路名，不能直接当成可运行地图样本。

## 私有输入与执行

Python 3 标准库即可执行。需在受控环境提供四个文件：

1. `scenario.json`：参照示例填写私有场景。
2. `osm-roads.json`：包含 `elements` 和 `osm3s.timestamp_osm_base` 的 OSM 道路快照。
3. `address.json`：原型使用的地址候选数组，首项含 `lat` 和 `lon`。
4. `school.json`：原型使用的学校候选数组，首项含 `lat` 和 `lon`。

已授权提供数据时，在服务器执行：

```sh
SCHOOL_NAV_DATA_DIR=/path/to/private-inputs SCHOOL_NAV_OUTPUT_DIR=/path/to/private-output python3 prototype/build.py
SCHOOL_NAV_DATA_DIR=/path/to/private-inputs SCHOOL_NAV_OUTPUT_DIR=/path/to/private-output python3 prototype/verify.py
```

不自动查询公共地理编码服务。输入数据须已有合法来源；遵守 OSM 署名及数据许可，见 https://www.openstreetmap.org/copyright 。

流程仍针对固定七站拓扑，部分距离和校内入口推算规则来自原论证。不能仅替换配置就宣称支持任意路线。实际停靠点、校内入口、完整转向限制和车辆通行条件未获验证；PRD 的生产功能需另行开发。

## Oracle 源码核对

2026-12-04 通过 SSH 只读核对 `/home/ubuntu/school-nav`，原始文件 SHA-256 与本地论证版本一致：

| 文件 | 原始部署 SHA-256 |
| --- | --- |
| build.py | 24de0761f697ba97657449747ef42b7b16c70b53d65c1956392762b83f990d7c |
| viewer.html | 6f8c2e07a817d828a63a0f633bfe1ef43c0b78458e232ac2c4dfff65b9e59da3 |
| verify.py | cb3ef3a04c51fc33c9f974f39675706bba4dd71f06450a58a9251701c824b84f |
| deploy/share_5050.py | 1ca25c89060aeeaa4bf69024fa039b3e1bc90684bd349d43851847f3e740d99f |

公开版本因抽离样本配置、参数化输入输出及移除主机地址，不与上述原始哈希相同。使用服务器原场景在隔离临时目录回归构建，分段检查和总候选长度与原始部署一致。没有把真实输入或产物上传仓库，也没有因本次提交重部署线上页面。

## 共用几何方法

`road_geometry.py` 从本原型提取有序道路阶段搜索、沿真实几何按累计距离切分等方法，供原型构建与上传地图共同调用。以私有原场景回归，提取前后七站坐标、六段轨迹及距离保持完全一致；参考输入与输出不进入仓库。此回归保持既有候选，不构成站点已经实测或批准的结论。
