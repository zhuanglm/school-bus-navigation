# GPX 独立验证脚本与开发交接

状态：验证脚本，已按最新简化范围改造（2026-12-10），**不是正式导出功能，不可直接部署为用户接口或分发输出文件**。

规范以 [GPX-EXPORT.md](../../docs/GPX-EXPORT.md) 为准，特别是最后确认的规则：**整条路线批准后完整导出，包含导航补齐段，不二次审批；主文件只含 wpt + trk，不含 rte。**

## 当前脚本做了什么

`export_run.py` 仅用 Python 标准库，使用 SQLite `mode=ro` 和 `query_only` 读取指定版本，检查批准状态、站序和基本几何，输出 GPX 到 stdout；没有 HTTP 接口，不写数据库，不调用地图或外部 AI，不读学生表和备注表。

改造前的旧版曾通过官方 GPX XSD 和 gpxpy 读取；改造后的输出尚未重新做 XSD 校验。仓库不包含真实路线、数据库、GPX 文件或个人路径和凭证。

命令格式（只用于授权的私有测试环境；输出含住宅地址，禁止公开）：

```sh
umask 077
python3 tools/gpx-export/export_run.py \
  --database /private/path/nav.sqlite3 \
  --version-id APPROVED_VERSION_UUID > /private/path/proof.gpx
```

stdout 是 GPX，诊断走 stderr；服务账号级数据库读取不能替代正式功能的用户权限检查。

## 当前状态（2026-12-10 按简化范围改造后）

已完成（合成数据测试：`tests/test_gpx_export.py`）：

1. 只输出标准 metadata、每站一个 wpt、一条 trk（一个 trkseg）；无 rte/rtept，无自定义 extensions，无车型、轮椅、时刻、指令、补齐来源等字段。已批准的补齐段随轨迹原样输出。
2. 站名取 `version_stops.base_name`（解析时已按 `stop_name.load_regex` 分离人数和 (C)），再去掉末尾残留的 `(数字)`／`(C)`；门牌、道路号、NW/SE 保留。清理后为空则拒绝。站号宽度 `max(2, 站数位数)`。
3. 只读批准版本、同版本站点位置（确认位置，否则批准时的自动位置）和 `nav_ready_segments`；不读 version_moves、version_steps、edges_json、学生表或备注表。
4. 已批准的当前版本和未来版本都可导出；未来版本在 metadata/trk 名称和说明中写“NOT YET EFFECTIVE / 未生效”及生效日期，到日未启用写“NOT ACTIVATED / 待启用”。建议文件名写到 stderr，例如 `V35-ISA.001-v3-not-effective-2027-01-05-full.gpx`。
5. 7 位坐标；只合并连续重复顶点；缺站、缺段、重复段、相邻段断开超过 0.05 米（舍入前后都查）、少于两个不同顶点、非法坐标都拒绝，并写明哪两站之间。

未完成：

- 用户下载入口（现有登录和 Run 权限、HTTPS 附件、审计）。脚本不能直接暴露。
- 用官方 GPX 1.1 XSD 校验改造后的输出（开发环境无法访问 topografix.com，需在可访问的环境校验一次）。
- Android/iPhone 导入和沿轨迹导航实测。

## 请代码会话按此顺序接手

1. 对照最新技术文档审查脚本，列出遗漏与冲突；涉及已确认原则的改变先说明，普通实现细节自行补齐。
2. 仅按需补必要需求/架构说明，再实现和测试；保留现有已验证解析、定位和路书还原行为。
3. 将修改推到现有 PR 5，提供提交号、测试结果、数据读取及必要的兼容说明及部署步骤；**先不合并、不部署**，交回复核。
4. 复核后在 Oracle 备份、按需迁移、部署、重启服务、跑线上检查，再让用户下载到两种手机测试。实际导入与导航验收单独记录，不能以格式验证代替。

当前交接仅提交脚本与说明，没有部署 GPX 导出功能。
