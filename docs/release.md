# 开发与发布

Windows x64 需要 Visual Studio C++ Build Tools、WebView2、Rust stable MSVC、Node.js 22.12+、Python 3.12 和 PowerShell 7。仓库根目录运行以下命令。

    py -3.12 -m venv .build-tools
    ./.build-tools/Scripts/python.exe -m pip install pyinstaller==6.22.3
    ./.build-tools/Scripts/python.exe -m unittest discover -s tests
    cd desktop-v2
    npm ci
    npm run tauri:dev

普通构建使用 npm run tauri:build。CLI 默认读取仓库根目录，可通过 MARKET_LIBRARY_HOME 指向独立测试目录并运行 python -m app.cli init 初始化。

## Windows 发布

1. 更新 app/contract.py、CLI、MCP、技能说明、npm 和 Cargo 清单及锁文件、Tauri 配置和窗口标题。在 CHANGELOG.md 顶部添加版本小节。
2. 与 tauri.conf.json 公钥配对的私钥保存在用户目录 .tauri/CopyVault/updater.key。独立发行需生成自己的密钥并替换公钥和更新地址。
3. 在 desktop-v2 执行 npm run build:core，然后在 PowerShell 7 中执行以下命令。

    $env:CARGO_ENCODED_RUSTFLAGS=@("--remap-path-prefix=$env:USERPROFILE=/build/user","--remap-path-prefix=$((Resolve-Path ..).Path)=/build/project") -join [char]31
    $env:TAURI_SIGNING_PRIVATE_KEY = Join-Path $env:USERPROFILE '.tauri/CopyVault/updater.key'
    npm run tauri -- build --ci --bundles nsis --config '{"bundle":{"createUpdaterArtifacts":true}}'
    ../.build-tools/Scripts/python.exe ../scripts/package_release.py

4. 上传版本标签和 release 下的附件，确认 GitHub Release 安装包与签名可下载，再将 latest.json 同步至两个仓库 main 分支的 updates/latest.json。更新清单依次尝试 CNB、GitHub Release 与 GitHub 原始文件，安装包由 GitHub Release 提供。
5. 用上一版客户端验证检查、跳过及手动更新。安装前备份数据库并执行 SQLite 完整性检查。

打包脚本递归检查 ZIP 和 NSIS 解压内容、受跟踪文件及常见私密路径。可通过 PRIVATE_RELEASE_MARKER 指定额外敏感标识。检查失败时停止发布。另行检查待推送的提交、作者邮箱、示例数据和截图。