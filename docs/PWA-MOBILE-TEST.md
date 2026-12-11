# 手机 PWA 试装：登录页与“我的路线”

日期：2026-12-11。范围：按 [UI-DESIGN.md](UI-DESIGN.md) 做的前两页（Google 登录/首次设置、登录后的“我的路线”），以及让网站可以“安装到主屏幕”的 PWA 外壳。其他页面（上传、审核、路线详情）还是原来的网页样式，没有改。

## 这次改了什么

| 部分 | 内容 |
| --- | --- |
| 登录页 `/school-nav/login` | 手机布局：应用图标、两步进度（Google 登录 → 首次设置）、“使用 Google 继续”按钮、错误提示、折叠的管理员登录；中 / EN / FR 切换（记在本机）。 |
| 首次设置 `/school-nav/register` | 显示已验证的 Google 邮箱，选择运输局 · 公司，提示“加入公司不等于看到全部线路”。 |
| 我的路线 `/school-nav/runs` | 顶部栏（组织 · 学年、语言）、搜索、学校/排序、状态筛选、Run 卡片、空状态带“上传路书”；底部导航“线路 / 上传 / 我的”。“我的”面板显示登录邮箱、运输局 · 公司、学年、安装提示和退出登录。 |
| PWA 外壳 | `manifest.webmanifest`、图标（192/512/180/32，来自 Stitch 应用图标）、`sw.js`、离线页。 |
| 接口 | 新增 `GET /api/me`：只返回本人的邮箱、显示名和当前组织名称。 |

### Service worker 只缓存公开外壳

`sw.js` 只缓存样式、图标和离线页。页面和 `/api/` 返回的数据（线路、学生资料）**一律走网络、不缓存**，这保证 service worker 不把线路或学生资料写入离线缓存，并不表示已显示内容不会暂留在浏览器内存或任务预览中。更新时只清理 `school-nav-shell-` 前缀的旧缓存，不删除同域其他应用的缓存。断网时打开应用只会看到“没有网络连接”页。这是有意的：离线使用要等后续单独设计（UI-DESIGN 第二部分第 4 节）。

## 部署到服务器

PWA 必须走 HTTPS（现有 `https://zlm-oracle.duckdns.org:5050/school-nav/` 已是可信证书，满足要求），Nginx 配置不用改：`/school-nav/` 下的路径都已转给应用。

1. 合并这个 PR 后，按 [deploy/PERSISTENCE.md](../deploy/PERSISTENCE.md) 的方式安装新 commit：
   ```sh
   # 在服务器上，解包要部署的 commit 源码到 /tmp/school-nav-src 后
   python3 deploy/install_release.py --source /tmp/school-nav-src --commit <sha> --maps-from <现有私有地图目录>
   ```
   这次没有数据库迁移，也没有新依赖。
2. 在电脑浏览器检查这三个地址都能打开（不用登录）：
   - `https://zlm-oracle.duckdns.org:5050/school-nav/manifest.webmanifest`
   - `https://zlm-oracle.duckdns.org:5050/school-nav/sw.js`
   - `https://zlm-oracle.duckdns.org:5050/school-nav/assets/icon-512.png`
3. 可选：电脑 Chrome 打开登录页 → 开发者工具 → Application → Manifest，应该没有报错，Service workers 里能看到 `/school-nav/` 已激活。

## 在手机上安装和测试

### iPhone（Safari）

1. 用 **Safari** 打开 `https://zlm-oracle.duckdns.org:5050/school-nav/login`（其他浏览器在 iPhone 上加到主屏幕后不一定是独立窗口）。
2. 点底部“分享”按钮 → “添加到主屏幕” → “添加”。主屏幕上会出现黄色校车图标“校车导航”。
3. 从主屏幕图标打开，应该没有 Safari 地址栏。
4. 点“使用 Google 继续”完成登录。**这一步要重点看**：iOS 主屏幕应用跳到 Google 再跳回来时，有时会停在一个应用内浏览器里，或者回来后仍显示未登录。如果遇到，记下现象，先改用 Safari 里直接登录。
5. 登录后应进入“我的路线”。

### Android（Chrome）

1. 用 **Chrome** 打开同一个登录地址。
2. 一般会弹出“安装应用”或在菜单里看到“安装应用 / 添加到主屏幕”。登录后在“我的”面板里也会出现“安装到主屏幕”按钮（只有浏览器允许安装时才显示）。
3. 从桌面图标打开，应为独立窗口，并完成 Google 登录。

### 测试清单

- [ ] 主屏幕图标是黄色校车，名字是“校车导航”。
- [ ] 独立窗口打开，顶部状态栏和底部导航不挡内容（iPhone 有刘海/底部横条的机型重点看）。
- [ ] Google 登录：第一次登录进入“首次设置”，选运输局 · 公司后进入“我的路线”；再次打开不用重新登录（7 天内）。
- [ ] 取消 Google 登录后回到登录页并显示“已取消 Google 登录”。
- [ ] “我的路线”：有已保存 Run 时卡片正常；没有时显示“上传路书”。底部“上传”能打开上传页。
- [ ] “我的”面板：邮箱、运输局 · 公司、学年正确；“退出登录”后回到登录页。
- [ ] 切换中 / EN / FR，文字不挤出屏幕；关掉应用再开，语言保持。
- [ ] 打开飞行模式再从图标打开：显示“没有网络连接”页，不显示任何旧线路。关闭飞行模式点“重试”恢复。

## 已知限制

- iOS 主屏幕应用里的 Google 登录跳转尚未在真机验证（见上）。
- 登录后总是进入“我的路线”，还不会回到登录前想打开的页面。
- 登录页和设置页的服务器错误提示仍是中文。
- 上传、审核、路线详情等页面还没有按新设计改，从底部“上传”进入后会看到旧样式，也没有底部导航。
- 截图和本机测试用的是合成数据；`tests/test_saved_runs_browser.py` 的 6 个浏览器测试在 main 上已经失败（路径前缀问题），与本次修改无关。
