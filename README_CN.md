# 智驾远程管理 Android App

Android 8.0+。通过 SSH/SFTP 连接 C3X，可读取/写入 V3.2.5 的限定参数、上传源码升级包、生成设备 Git SSH 公钥并执行 Git clone/pull。

## 安全与使用

- 首次连接会显示 SSH 主机指纹；仅在确认是自己的 C3X 后点“信任并连接”。指纹保存在 App 私有目录；指纹变化时拒绝连接。
- 设备 SSH 密码和可选私钥不写入磁盘。Git 私钥在设备 `/data/zhpilot/.ssh/id_ed25519` 生成；App 只显示公钥，不会代替用户上传到 Git 托管网站。
- 升级、参数修改和 Git 操作都要求手动勾选“已停稳并挂入 P 档”。升级会保留设备 `.venv` 和 C3X Raylib 兼容目录，备份旧源码，不自动重启设备。
- APK 用 Gradle debug 签名。请仅在自己的手机和 C3X 上安装；源码包、参数取值范围和远程命令 helper 与固件候选一并归档。

## 构建

Android SDK Platform 35、Build Tools 34+、JDK 17、Gradle 9.6，执行 `gradle assembleDebug`。
