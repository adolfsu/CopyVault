# CopyVault · 文案知识库

面向电商运营的 Windows 本地文案库。按商品、类目和卖点整理图片原文，快速检索、复制、审核和导出。通过 MCP 连接支持图片分析的 AI Agent，可从商品图直接导入文案。

[下载 Windows x64 安装程序](https://github.com/adolfsu/CopyVault/releases/latest) · [使用说明](docs/usage.md) · [更新记录](CHANGELOG.md) · [开发与发布](docs/release.md)

## 开始使用

1. 从 Release 下载以 windows-x64-setup.exe 结尾的安装程序，运行后打开「设置 → 商品档案」。
2. 新建商品，输入或选择主类目。在文案库手动新增、导入 JSON 批次，或在「本地 Agent 调用」中复制 MCP 配置并安装 [market-claims-import](skills/market-claims-import/SKILL.md)。
3. 按 Ctrl+K 搜索。紧凑视图适合找词，列表视图可以查看标签与商品。组内多选匹配任一值，跨组条件同时生效。
4. 在审核页确认文案，导出已通过内容为 JSONL。相同原文再次入库时补充关联并保留审核结果。

## 数据和更新

桌面端数据保存在 Windows 用户的 %APPDATA%/app.copyvault.desktop 目录。使用外部 Agent 时，图片分析由选用的 Agent 处理。首次从 V1.7 或更早版本升级需运行安装程序。V1.8 起可以在「设置 → 关于软件」检查更新，管理启动检测。确认安装后客户端验证更新签名，备份数据库与配置并启动安装程序。

## 项目结构

| 目录 | 内容 |
| --- | --- |
| app | Python SQLite 核心、CLI、MCP 和离线审核页 |
| desktop-v2 | Tauri 2、React、TypeScript 客户端及本地服务入口 |
| skills | 商品图片分析与入库规则 |
| tests | 使用临时数据库的回归测试 |
| scripts | Windows 发布工具 |
| updates | 客户端更新清单 |

[GitHub](https://github.com/adolfsu/CopyVault) · [CNB](https://cnb.cool/adolfsu/CopyVault)
