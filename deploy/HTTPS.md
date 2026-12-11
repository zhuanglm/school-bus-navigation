# 可信 HTTPS（Oracle）

入口：**https://zlm-oracle.duckdns.org:5050/school-nav/upload/**。

2026-12-05 已签发并启用 Let’s Encrypt 证书，首次到期时间为 2027-03-05 UTC。使用域名访问；原 IP 的 HTTPS 地址不在证书名称中。动态班车原有 HTTP 入口和既有 443 服务保持不变，没有新增开放 80 或 5051。

## 验证与自动续期

- DNS 由用户的 DuckDNS 账号管理，通过 TXT 记录执行 DNS-01 验证，无需临时开放入站验证端口。
- `duckdns_certbot_hook.py` 安装到 `/usr/local/libexec/school-nav-duckdns-hook.py`；凭据保存在 `/etc/letsencrypt/duckdns-school-nav.json`，root 所有、权限 0600。
- 私有凭据对象包含 `domain` 与 `token`；凭据、私钥、证书副本、ACME 账号文件都不提交仓库。钩子不打印带 Token 的 URL 或服务器响应。
- 证书谱系：`/etc/letsencrypt/live/school-nav-zlm-oracle/`；由 Ubuntu 官方包的 `certbot.timer` 定期执行续期。
- `/etc/letsencrypt/renewal-hooks/deploy/school-nav-nginx` 在成功续期后检查 Nginx 配置并重载。DNS 续期模拟与重载脚本已验证。

复核命令（不输出凭据）：

```sh
sudo certbot certificates
sudo systemctl list-timers certbot.timer
sudo certbot renew --cert-name school-nav-zlm-oracle --dry-run
curl -fL https://zlm-oracle.duckdns.org:5050/school-nav/upload/
```

## 激活及回滚

`activate_trusted_https.py` 只激活已存在的上述证书谱系，备份当前 Nginx 文件后更新域名和证书路径，校验、重载并验证 TLS；失败则恢复原配置。Oracle 的公网 IP 回环访问可能受限，本机检查通过 loopback 连接，但仍使用域名 SNI 和系统信任库校验证书，不关闭证书验证。公网还应从服务器外验证。

实际共享路由：公网 5050 的 stream 代理按 TLS 协议区分流量；明文流量到 `127.0.0.1:15052`，TLS 流量到 `127.0.0.1:5051`。TLS Nginx 再代理上传后端 `127.0.0.1:15051`。本次没有更改 stream 分流、应用代码、学生数据或 443 服务。

`enable_real_upload.py`、`enable_shared_tls.py` 属于此前自签名阶段的历史 bootstrap，不能重复执行覆盖当前可信证书配置。

## 浏览器

标准信任链已通过公网检查。用户首次在新域名登录时，浏览器可能提供保存密码；是否保存及同步由用户的浏览器设置决定。无需安装自签名证书或跳过证书警告。
