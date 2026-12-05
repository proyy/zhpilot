# 智驾远程管理 Android App

Android 8.0 及以上。通过 SSH/SFTP 连接 C3X，管理 zhpilot 参数、源码升级包和设备 Git 公钥。

## v1.5.0 与 zhpilot v3.2.9 候选 4

协作者提供的安装包位于 [releases/](releases/zhpilot-remote-v3.2.9-1.5.0-debug.apk)，包名为 `cn.zhpilot.remote.tuning`，versionCode 为 6。[SHA-256 校验文件](releases/zhpilot-remote-v3.2.9-1.5.0-debug.apk.sha256)

本次提供了已签名 APK。此分支的 Android 工程对应 v1.0.2。v1.5.0 的 SSH 首次连接逻辑可能在用户确认之前保存主机密钥。

## v1.0.2 与 zhpilot v3.2.8

- 首次连接时，核对设备的 SSH 主机指纹并确认。之后应用按保存的指纹连接。密码与登录私钥只在内存中使用。
- 连接后，应用从设备的 zhpilot 参数库读取当前设置和允许范围。v3.2.8 审计修复版支持五项加速、制动和弯道标定。v3.2.5 继续只显示已注册的视觉弯道开关。保存时仅提交改动的值，成功后从设备回读。
- 在车辆停稳、挂入 P 档后，选择源码 `.tar.gz`。支持平铺包与带一层目录的发布包。手机及设备分别计算 SHA-256，设备以 `comma` 解包，保留本机 `.venv`、`.c3x-compat` 和 `.ssh`，再使用 APK 随附的 v3.2.5 开机安装脚本写入启动入口。上一版保留在 `/data/zhpilot.previous.*`。安装失败会恢复原目录和开机入口。完成后手动重启。
- 设备 Git 公钥由设备生成，请将显示的公钥添加到 Git 托管账户。已有 Git 工作区使用其当前分支快进拉取。压缩包安装的设备下载到独立目录，完成后显示实际路径。设备管理器负责填写运行版本的 `GitRemote`。

## 安装与签名

`releases/` 存放配套 APK。已装协作者 v1.0.0 的手机，使用带 `coexist` 的包，可同时保留旧应用和数据。新版名称为「智驾远程管理（新版）」，首次连接需重新核对设备指纹。全新安装可使用标准包。独立包名分别为 `cn.zhpilot.remote.companion` 和 `cn.zhpilot.remote`，后续覆盖安装使用与对应已安装版本相同的签名。

## 构建与回归

使用 Android SDK Platform 35、Build Tools 34+、JDK 17 或兼容 JDK、Gradle 8.9 或兼容版本。本次发布使用 Gradle 9.2.1。

```sh
gradle :app:assembleDebug
gradle -Pcoexist=true :app:assembleDebug
python3.12 -m unittest discover -s tests -v
```

两个 Gradle 命令的默认输出位置均为 `app/build/outputs/apk/debug/app-debug.apk`，归档每个构建后再切换包名。
