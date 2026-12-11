# Oracle Cloud 部署配置

当前包含 Nginx 静态论证原型及独立 PDF 上传预览后端。可信入口为 `https://zlm-oracle.duckdns.org:5050/school-nav/upload/`。

## 已使用的入口

- 公网 `5050`：Nginx stream 区分 HTTP 与 HTTPS；HTTP 转本机 `15052`，HTTPS 转本机 `5051`。
- HTTPS `/school-nav/upload/`、`/school-nav/api/`：代理独立后端 `127.0.0.1:15051`。
- `/school-nav/`：静态目录 `/var/www/school-nav/`。
- 其他路径：反向代理原动态班车 `127.0.0.1:15050`。
- 动态班车源码与数据仍在 `/home/ubuntu/shuttle-web`。
- 校车原型源码及私有输入位于 `/home/ubuntu/school-nav`。

没有为本项目新增开放 80 或 5051。上传预览现已使用可信 HTTPS 和登录保护；正式组织权限与数据库尚未完成。当前 HTTP 论证展示不能作为敏感数据服务。443 原有服务不变。

## 配置文件

- `school-nav-5050.conf`：共享 HTTP 后端配置，对应 `/etc/nginx/sites-enabled/school-nav-5050.conf`。
- `school-nav-secure.conf`：可信域名 HTTPS 配置，对应 `/etc/nginx/sites-enabled/school-nav-secure.conf`。
- [HTTPS.md](HTTPS.md)：Certbot DNS-01、root 私有凭据及续期重载说明。
- `shuttle-web-proxy.conf`：Gunicorn 改为仅本机监听的 systemd 覆盖，对应 `/etc/systemd/system/shuttle-web.service.d/school-nav-proxy.conf`。
- `share_5050.py`：首次从 Gunicorn 公网 5050 切换到 Nginx 共享入口时使用的迁移脚本，包含配置备份、健康检查及失败回滚；公开版本仅将结果提示中的主机地址改为占位。

迁移脚本会重启原动态班车并重载 Nginx，依赖原部署路径及可用的静态文件，是特定环境的历史迁移工具，不能作为任意服务器一键安装器。已完成迁移的主机不需要为更新静态页面重复运行。

静态更新流程是先在私有目录构建并验证，再发布经过确认的文件；学生信息和原 PDF 不能放入 Nginx 静态公开目录。不要把私有输入、数据库或 `/deploy/backups` 纳入发布包。上传后端详见 [backend/README.md](../backend/README.md)；正式数据库部署待对应功能开发时增加。自签名 bootstrap 脚本和 `share_5050.py` 都是历史迁移工具，不要在已启用可信证书的主机上重复运行。


## 功能更新交付顺序

本项目按以下顺序交付：本地必要测试 → 备份并更新 Oracle → 通过公网入口验证实际功能 → 验证通过后推送 GitHub。不能将“已推送 GitHub”表述为“线上已更新”。部署失败恢复备份；不把学生资料、凭据、证书或真实路线产物纳入代码提交。

路线算法更新后需要重新上传 PDF 生成结果，刷新旧解析结果不会重算；后端重启会清除当前内存任务，详见后端说明。普通功能更新仅替换必要文件，不重复运行历史入口迁移或证书脚本。

2026-12-05：环路方向修复（代码提交 `ff6ff48`）已更新到 Oracle，通过可信 HTTPS 上传真实参考 PDF 验证。目标相邻路段不再走错误短分支或到站折返；其他行程仍有方向／连通性待处理项，不能据此视作所有路线已验证。此次未修改端口、Nginx 或证书配置。


2026-12-05：学校停车场旧坐标修复按上述顺序完成 Oracle 部署与公网真实上传验证后再提交。服务器更新 `backend/map_builder.py` 和 `backend/web/map.js`；ISA.001 不再生成停车场终点，未确定的学校入口／停靠点明确待处理，保留有依据的校外部分。复核 WCR.005 环路修复未回退。34 项 Python 测试及地图／登录前端测试通过；未修改端口、证书或其他服务。


2026-12-05 后续修正：学校路线提前截断的处理已替换为完整接近路线候选核对。先更新 Oracle 两个文件，再通过公网真实上传复核 ISA.001 恢复全部站点候选及接近路线，分段距离差异仍显示并要求审核，未恢复旧停车场点；WCR.005 环路修复保持。37 项 Python 测试及地图／登录前端测试通过，完成线上验证后推送代码。其他行程仍有待处理路段，候选不代表已确认导航数据。


2026-12-07：PR #3 上传页经审查补齐组织加载重试及轮询登录过期处理后，先通过 40 项 Python 和三组 JS 测试，再部署 `backend/app.py`、`backend/web/app.js`、`index.html`、`style.css` 四个文件。公网真实 PDF 上传、组织匹配、各 Run 车型默认值、禁用示例下载、可信登录及原路线回归通过后推送补修。375px 页面无横向溢出；浏览器文件选择自动操作未完成，真实上传以公网 API 结果为证。未修改路线算法、证书、端口或其他服务，PR 未合并。
