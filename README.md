# 校车导航

本项目面向校车驾驶员与车队调度员，将 PDF 路书转换为可人工审核、版本化保存和地图查看的结构化线路数据。

当前产品阶段为 **V1.0 数据准备与审核闭环**。GPS 跟随、语音播报与偏航提醒属于后续独立阶段。现有固定样本原型仅用于可行性论证，不作为正式产品实现或验收依据。

## 文档

- [产品需求文档 PRD V2.2](docs/PRD.md)：产品范围、注册与公司 Group、权限预留、PDF 持有授权、共享行程更新、日期审查、临时代班及验收要求。
- [需求变更记录](docs/CHANGELOG.md)：相对 PRD V2.0 的调整及尚待细化事项。

需求文档版本 V2.2 与产品开发阶段 V1.0 是两个独立编号。

## 当前交付

本仓库先管理需求文档。正式产品代码、数据库及完整技术架构尚未提交。本仓库不包含原始学生路书、学生个人信息、服务器密钥或账号凭据。

## 部署约束

正式项目部署在用户已有的 Oracle Cloud 服务器，与动态班车项目保持独立代码和数据，通过已开放的 5050 端口按路径访问 `/school-nav/`。不以用户 Mac 作为线上运行环境，不新增开放 80 端口。敏感文件上传与账号功能上线前须完成 HTTPS 和访问控制方案。

## 其他 AI agent 读取入口

仓库按用户要求公开，仅包含项目说明及需求文档。其他 agent 可直接读取：

- [当前 PRD](https://github.com/zhuanglm/school-bus-navigation/blob/main/docs/PRD.md)
- [PRD 原始 Markdown](https://raw.githubusercontent.com/zhuanglm/school-bus-navigation/main/docs/PRD.md)

也可以执行 `git clone https://github.com/zhuanglm/school-bus-navigation.git`。公开只提供读取能力；提交修改仍需仓库写权限或通过 Pull Request 提交。仓库公开不代表运行系统中的线路、学生资料或服务器账号公开。
