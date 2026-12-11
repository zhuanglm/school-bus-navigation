# PDF 上传解析预览（Oracle）

当前云端开放真实英文 Voyago 文本型 PDF：`https://zlm-oracle.duckdns.org:5050/school-nav/upload/`。
需通过页面表单登录（支持密码管理器和记住设备）；临时密码只保存在服务器私有环境文件中，不进入仓库。当前使用 Let’s Encrypt 可信域名证书，通过 DNS-01 自动续期。使用上方域名访问；原 IP 地址不是新证书适用的名称。

真实模式需要 `REAL_UPLOADS=1`、`UPLOAD_USER`、至少 20 字符的 `UPLOAD_PASSWORD`；每次请求检查 HTTPS 和安全会话；API 兼容 Basic 登录。设置稳定的 `SESSION_SECRET`，会话 Cookie 启用 Secure、HttpOnly、SameSite=Lax；登录表单验证 CSRF，登录后的写请求核对 Origin。Nginx 流代理在现有 5050 端口区分 HTTP/HTTPS，原动态班车 HTTP 保留；HTTPS 后端只监听回环。代理必须覆盖 `X-Forwarded-Proto`。部署脚本见 `deploy/enable_real_upload.py` 和 `deploy/enable_shared_tls.py`，后者依赖 `libnginx-mod-stream`。

上限 5 MB / 15 页，单进程子解析超时 30 秒。PDF 临时文件处理后删除；结果在单 worker 内存中保存，30 分钟后接口不可访问，在下次上传时清理，服务重启后丢失。任务另需随机令牌读取。当前是个人使用的共享密码预览，不包含正式账号、公司隔离、数据库、完整地图校准或批准发布功能。解析结果必须人工核对。

未配置真实模式时保持精确样本校验模式。可选虚构样本下载接口仍保留，真实上传无需先下载样本。

**改匹配或检查逻辑时必须升级重检版本号：** 凡是会改变站点候选、路段路线或检查结论的改动（`backend/map_builder.py`、`prototype/road_geometry.py`、`backend/recheck.py` 等），都要同时把 `backend/recheck.py` 里的 `ALGORITHM`（如 `recheck-9` → `recheck-10`）加一，并在旁边注释写明改了什么。已保存的路线只在版本号变化后才会把旧结果标为“不是当前输入的结果”；不升级时，部署前保存的草稿会一直显示旧结果，直到手动“重新检查”。

运行与验证：

```sh
python -m pip install -r backend/requirements.txt
gunicorn --workers 1 --threads 4 --bind 127.0.0.1:15051 backend.wsgi:app
python -m unittest discover -s tests -v
node tests/test_map_interactions.cjs
node tests/test_login_ui.cjs
```

API 前缀 `/school-nav/api/`：`GET health`、`POST uploads`、`GET jobs/<id>`（`X-Job-Token`）、`GET demo.pdf`。页面位于 `/school-nav/upload/`，不要直接打开本地 HTML。

地图、候选路线和学生弹窗操作见 [UC-002](../docs/use-cases/UC-002-route-map.md)。`MAP_DATA_DIR` 指向服务器私有 OSM 地图缓存；不要将地址、入口参考或学生结果提交仓库。地图为本地道路矢量示意，不依赖远程底图瓦片。

部署地图时，将公开 OSM 区域 JSON 放为 `MAP_DATA_DIR/osm-area.json`（Overpass `out body` 道路节点，地址与学校可用 `out center`）；可选 `corridor.graphml` 扩展道路，`reference-route.json` 继承此前未批准候选。所有这些文件保留在私有数据目录。

原型与上传解析共用 `prototype/road_geometry.py` 的有序道路搜索和实际几何切分方法。底图保留无名通道，并合并原论证快照与区域数据。缺失门牌可从前后原始锚点按路书距离和 DIR 生成待确认候选；当前不连续串联未经独立核对的推算锚点。候选以棕色虚线圆点区分，点开可查看推算步骤。学校旧原型点仅用于限定通道搜索范围，不直接继承为停靠位置；无法按当前路书确认时标为待处理，不默认采用停车场、建筑中心或教学楼入口。可还原的校外部分以独立的部分路线展示，不能视为已到达校内停靠点。

地理编码已返回建筑物中心时也执行路书位置比较；弹窗显示地图参考点、路书候选点和相距米数。红色空心点是参考位置，不参与默认选定计划停靠点；多个路书候选以小写编号显示，保持待核对。地图覆盖可追加 `osm-north.json`，保留来源快照信息；`CIR` / `PKY` 分别规范为 `CIRCLE` / `PARKWAY`。

手机操作支持双指缩放、单指平移，放大范围提高到基准视图的 65536 倍。匹配容差为 ≤30 m，30–100 m 提示核对，>100 m 重点标红；仅比较来源，不自动批准。邻接道路与路书距离可排除错误候选；仍有歧义的路段以真实道路上的棕色虚线方案显示，不伪造确定路线。

登录包含显示／隐藏密码。标准表单不能强制浏览器在证书错误页面保存密码；现已使用用户的 DuckDNS 域名与可信证书；保存密码仍由浏览器设置决定。域名账号归用户所有，Token 只在服务器 root 私有文件中，不进入仓库。

可信 HTTPS 的部署、自动续期与回滚见 [部署说明](../deploy/HTTPS.md)。


学校接近段逐段定位失败时，可进一步核对完整接近路线的道路顺序、DIR、显式转向和累计距离，在真实非停车场通道上按路书距离生成待审核候选；逐段距离差异不会消失，地图上方及站点弹窗均展示，不能据此自动批准。没有充分依据仍保持待处理。详见 UC-002 的学校接近路线章节。


2026-12-07 上传首页：正式页面取消示例下载，真实模式 `/api/demo.pdf` 返回 404。上传必填平台配置的 `authority`／`operator` 和 `vehicle_body_group`（BIG_YELLOW／MINIBUS／MINIVAN／UNKNOWN），`wheelchair_accessible` 为 true／false／unknown 的表单字符串；`GET /api/context` 返回当前可选组织。默认 OSTA／Voyago，`ORG_CONTEXT` 可由平台配置覆盖。解析后核对 PDF 运营方，每个 Run 继承上传车型默认值；在预览内修改 Run 车型尚不持久保存，也不重算路线。组织加载失败可重试，过期会话返回登录；原有 API 客户端上传时同样需要这些表单字段。


2026-12-07 存储地基：新增 SQLite 数据库、Alembic 迁移、字段加密与备份框架，见 [deploy/PERSISTENCE.md](../deploy/PERSISTENCE.md)。设置 `SCHOOL_NAV_DATABASE_URL` 后应用启动时检查运行库、schema 和密钥，`/api/health` 增加 `storage` 状态；未设置时行为与此前相同。测试：`python -m pytest -q tests`（备份测试需要 `age`，浏览器流程测试需要 Node 和 Playwright）。

2026-12-07 按 Run 保存：上传结果每个 Run 可单独保存为服务器草稿；`/school-nav/upload/library` 列出有权访问的 Run（无学生资料），`version?id=` 打开已保存版本。接口：`POST jobs/<id>/runs/<n>/save`（`X-Job-Token`、`Idempotency-Key`）、`GET library`、`GET versions/<id>`、`GET versions/<id>/stops/<stop>/students`（按站解密，`no-store`）、`PUT versions/<id>/vehicle`（`If-Match`、`Idempotency-Key`）。未配置数据库时这些接口返回 503 `storage_disabled`。

2026-12-07 逐点确认：`PATCH versions/<id>/points/<point>`（`If-Match`、`Idempotency-Key`；`action` 为 `SAVE_SELECTION`／`CONFIRM`／`REOPEN`，`candidate_id` 或 `manual_position` 二选一，`basis.text`，可选 `role`）、`POST versions/<id>/conflicts/<conflict>/accept`、`POST versions/<id>/recheck`、`GET versions/<id>/checks`。重检由 `python -m backend.manage recheck-worker` 处理（需要 `MAP_DATA_DIR`），开发时可用 `recheck-once`。服务器验证可用 `import-runs <json>` 从结构化解析结果存草稿，不需要 PDF。

2026-12-07 批准与生效：`GET versions/<id>/approval`（闸门清单）、`POST versions/<id>/approve`（`If-Match`、`Idempotency-Key`、`effective_from`、`expected_active_version_id`）、`POST versions/<id>/activate`（未来版本到日期后人工启用）、`POST versions/<id>/revisions`（从冻结版本建立本人修订草稿）。
