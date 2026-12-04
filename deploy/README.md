# Oracle Cloud 部署配置

当前为 Nginx 静态论证原型，不依赖独立校车导航后端进程。

## 已使用的入口

- 公网 `5050`：由 Nginx 提供入口。
- `/school-nav/`：静态目录 `/var/www/school-nav/`。
- 其他路径：反向代理原动态班车 `127.0.0.1:15050`。
- 动态班车源码与数据仍在 `/home/ubuntu/shuttle-web`。
- 校车原型源码及私有输入位于 `/home/ubuntu/school-nav`。

没有为本项目新增开放 80 或 5051。正式账户、上传及学生信息功能上线前，仍需单独完成 HTTPS 与访问控制；当前 HTTP 论证展示不能作为正式敏感数据服务。

## 配置文件

- `school-nav-5050.conf`：与实际已启用配置一致，对应 `/etc/nginx/sites-enabled/school-nav-5050.conf`。
- `shuttle-web-proxy.conf`：Gunicorn 改为仅本机监听的 systemd 覆盖，对应 `/etc/systemd/system/shuttle-web.service.d/school-nav-proxy.conf`。
- `share_5050.py`：首次从 Gunicorn 公网 5050 切换到 Nginx 共享入口时使用的迁移脚本，包含配置备份、健康检查及失败回滚；公开版本仅将结果提示中的主机地址改为占位。

迁移脚本会重启原动态班车并重载 Nginx，依赖原部署路径及可用的静态文件，是特定环境的历史迁移工具，不能作为任意服务器一键安装器。已完成迁移的主机不需要为更新静态页面重复运行。

静态更新流程是先在私有目录构建并验证，再发布经过确认的文件；学生信息和原 PDF 不能放入 Nginx 静态公开目录。不要把私有输入、数据库或 `/deploy/backups` 纳入发布包。正式后端和数据库的部署方式待对应功能开发时增加。
