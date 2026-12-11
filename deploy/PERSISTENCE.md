# 持久化存储部署与恢复（存储地基 PR）

本文对应 [持久化实施方案](../docs/PERSISTENCE-PLAN.md) 的第 1 个 PR。它只建立数据库、密钥、发布目录和备份框架；按 Run 保存、点位确认和整条路线批准在后续 PR 实现。本 PR 合并或推送不等于已部署。

## 组成

| 项 | 位置 | 说明 |
| --- | --- | --- |
| 数据库 | `/var/lib/school-nav/db/nav.sqlite3` | SQLite，`journal_mode=DELETE`；外键开启，写事务 `BEGIN IMMEDIATE`，锁等待 5 秒 |
| 迁移 | `alembic.ini`、`backend/migrations/` | `0001` 建 32 张表和 89 个触发器（冻结、生命周期、未来生效、只追加、步骤连续、同版本引用） |
| 字段密钥 | `/etc/credstore/school-nav/field-key-vN`（root 0600） | 经 systemd `LoadCredential` 只注入本服务；不进仓库、数据库或备份 |
| 代码 | `/opt/school-nav/releases/<commit>`，`current` 链接 | root:schoolnav，目录 0750／文件 0640，可执行文件保留执行位；venv 在 release 内重建 |
| 地图 | `/srv/school-nav/maps` | 私有 OSM 数据只读副本；不放宽 `/home/ubuntu` |
| 配置 | `/etc/school-nav/upload.env`（root 0600）、`backup.env`、`backup-recipients.txt` | recipients 只含 age 公钥 |
| 备份 | `/var/backups/school-nav`（schoolnav 0700） | 每晚 03:30 左右；默认保留 7 天，可设 1–14 天 |
| 重检 | `school-nav-recheck.service` | 点位保存后排队的路线重检任务存在数据库里；worker 只读地图，不需要字段密钥。重启后从数据库继续，运行中超过 10 分钟的任务会被重新执行 |

服务账号 `schoolnav` 无登录 shell；只有 `StateDirectory` 和备份目录可写。

## SQLite 运行库

服务器的 SQLite 3.45.1 在官方 [WAL-reset 问题](https://www.sqlite.org/wal.html#walreset) 影响范围内，发行版是否回补未确认。因此不开 WAL。应用启动前 `manage check` 读取版本和日志模式：WAL 且运行库不含修复（3.51.3+、3.50.7、3.44.6）或外键关闭时拒绝启动。

## 首次安装

前提：已有 PR 3 版本的服务在运行；`age`、`rsync` 已安装；Ray 在 Mac 上用 `age-keygen` 生成备份密钥对，只把公钥文件带到服务器。

```sh
# 在服务器上，解包要部署的 commit 源码后
python3 deploy/install_release.py --source /tmp/school-nav-src --commit <sha> \
  --maps-from <现有私有地图目录> --backup-recipients /tmp/backup-recipients.txt
```

脚本顺序：建账号 → 建 release 和 venv → 复制地图 → 迁移配置（从 `~/.school-nav-upload.env` 复制到 `/etc/school-nav/upload.env`）→ 无密钥时生成 `field-key-v1` → 保存旧 unit → 安装新 unit → 以 schoolnav 运行 `migrate`、`seed` → 通过真实 `systemd-run` 验证 schoolnav 能读代码、地图和密钥 → 切换 `current` → 重启并检查 `/api/health` 的 `storage.enabled` → 启用备份 timer 并立即备份一次。任一步失败自动恢复旧 unit、drop-in 和 `current`，重启旧服务。

**生成的字段密钥要立即离线保存一份**（例如 Ray 的密码管理器）。丢失密钥等于丢失全部学生字段，备份里没有密钥。

## 日常命令

均以 schoolnav 身份在 `/opt/school-nav/current` 下运行，环境同 unit：

| 命令 | 作用 |
| --- | --- |
| `python -m backend.manage check` | 版本、日志模式、外键、schema 是否最新、可用密钥版本；不满足时返回非零 |
| `python -m backend.manage migrate` | 已有数据库时先做一次备份集，再 `alembic upgrade head` |
| `python -m backend.manage backup` | 备份并按保留期清理；失败写 `backup-status.json` 并返回非零 |
| `python -m backend.manage rotate-keys N` | 新密钥 `field-key-vN` 放入 credstore 后，把全部密文重加密到 vN；只有这条路径能改冻结行的密文，并逐行核对明文不变、写审计 |
| `python -m backend.manage verify-backup <set> <identity>` | 在私有临时目录解密并校验一个备份集，结束删除 |
| `python -m backend.manage recheck-once` | 立即处理排队的重检任务后退出（worker 停止时排查用） |
| `python -m backend.manage build-location-library` | 从所有人工确认过的站点建位置库，并把库中位置作为候选加到未确认的草稿站点上（只作候选，不自动确认），为这些草稿排队重检。可重复运行。迁移 `0003` 部署后执行一次 |
| `python -m backend.manage recheck-drafts` | 审核规则或地图变化后，为所有草稿重新排队自动检查；人工决定保留，冻结版本不变。迁移 `0002` 部署后执行一次 |
| `python -m backend.manage import-runs <json> [Run ...]` | 从结构化解析结果（上传任务返回的 JSON，不是 PDF）按 Run 存为草稿；地图候选用 `MAP_DATA_DIR` 生成。文件只读一次、不入库，重复执行返回同一草稿 |

### 用结构化数据验证重检（不上传 PDF）

服务器上没有测试 Run 时，在私有环境把解析结果导出为 JSON，复制到服务器私有临时目录（不放 Nginx 目录、不进仓库），然后：

1. `import-runs <json> <Run>` 存为草稿，记下返回的 `version_id`，随后删除 JSON。
2. 在草稿页逐点确认位置（或用点位 API），保存后重检自动排队。
3. `recheck-once` 处理队列；在草稿页“路线检查”或 `GET versions/<id>/checks` 核对每段结果和问题。

数据库只保存所选 Run 的路线、路点和加密学生资料；不保存 PDF，也不保存整份解析结果。

## Google 登录（迁移 0006）

部署顺序：备份 → `manage migrate`（到 `0006_sign_in`）→ 在 `/etc/school-nav/upload.env` 加下列变量 → 重启 `school-nav-upload` 和 `school-nav-recheck`。

| 变量 | 说明 |
| --- | --- |
| `GOOGLE_CLIENT_ID` | Google Cloud Console 的 Web OAuth 客户端 ID |
| `GOOGLE_CLIENT_SECRET` | 客户端密钥，只放这个私有环境文件 |
| `PUBLIC_BASE_URL` | 固定外部基址，例如 `https://zlm-oracle.duckdns.org:5050/school-nav` |
| `PASSWORD_LOGIN` | 默认开启临时管理员密码登录；设 `0` 关闭（同时关闭 Basic） |

控制台“已获授权的重定向 URI”填 `<PUBLIC_BASE_URL>/auth/google/callback`，必须与服务端完全一致。三个 Google 变量缺任一项时，登录页显示“Google 登录暂不可用”，管理员密码登录照常。服务器需能访问 `accounts.google.com`、`oauth2.googleapis.com` 和 `www.googleapis.com`。


每个备份集是 `<UTC 时间>.sqlite3.age`、`.manifest.age` 和最后写入的 `.complete` 标记。数据库为在线备份 API 生成的全量快照，经 `integrity_check`；清单含 schema 版本、快照 SHA-256、所需密钥版本，且声明不含原 PDF。上传后重新读取核对校验值，通过后才写 `.complete`。每个集可独立恢复，没有增量链。清理删除超过保留期的集和超过一天仍未完成的集，删除失败即报错。

**尚未异地：** 目前只实现本机目录目标。OCI 私有桶尚未确认，`BACKUP_TARGET=oci:…` 会直接报 `target_not_configured`，健康接口的 `backup_offsite` 为 false。本机目录与数据库同盘，不能防整机或磁盘故障。

**告警：** 备份或清理失败时 `school-nav-backup-failed.service` 写一条 err 日志；`/api/health` 的 `storage.backup_stale` 在最近成功超过 36 小时后为 true。没有接入外部心跳，所以发现不了整机失联。

## 恢复演练

1. 把一个备份集复制到有 age 私钥的机器（或临时把私钥带到服务器私有目录，用后删除）。
2. `BACKUP_TARGET=dir:<目录> python -m backend.manage verify-backup <set> <identity>`：核对校验值 → 解密 → 再核对快照 SHA-256 → `integrity_check` → schema 版本 → 所需密钥版本可用 → 解密一条学生记录。
3. 真正恢复：停服务 → 保留当前库副本 → 把解密后的快照放到 `db/nav.sqlite3`（schoolnav 0600）→ `manage check` → 启动。恢复较早快照前须核对其后的删除决定，不能复活已删除的学生资料；删除功能在后续 PR 实现时会附删除记录及回放步骤。

## 回滚

安装脚本把旧 unit 和 drop-in 存在 `/home/ubuntu/school-nav-upload/units-before-<时间>/`，旧代码与 venv 仍在 `/home/ubuntu/school-nav-upload`。手动回滚：恢复这些 unit 文件 → `systemctl daemon-reload` → `systemctl restart school-nav-upload`。数据库迁移的回滚方式是恢复迁移前自动生成的备份集，不在生产上运行 `alembic downgrade`。

## 页面 URL（2026-12-10）

登录 `/school-nav/login`；首次注册 `/school-nav/register`；已保存 Run `/school-nav/runs`；上传 `/school-nav/upload`；路线详情 `/school-nav/version?id=...`；格式管理 `/school-nav/formats`；静态资源 `/school-nav/assets/`。API 保持 `/school-nav/api/`。项目根入口和登录成功默认进入 runs。

旧 `/school-nav/upload/` 及其下 login/register/library/version/formats 链接按白名单跳转，保留查询参数；旧表单使用 307 保留 POST。Google 控制台增加新回调 `/school-nav/auth/google/callback`，暂保留原 `/school-nav/upload/auth/google/callback`：正在完成的旧授权码仍以原 redirect_uri 交换。客户端 ID/密钥和 PUBLIC_BASE_URL 不变，浏览器 Cookie 路径仍是 `/school-nav/`，不要求数据库迁移。

发布时先备份 Nginx 配置，使用本仓库 secure/5050 模板调整校车前缀代理（保留动态班车 `/` 代理），`nginx -t` 成功后 reload。应用与代理均须回归登录、旧链接、静态资源、API 和新旧 Google 回调；不能只修改导航文字。
