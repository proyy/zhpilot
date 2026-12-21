# GWM 1.0 平台构建与台架验证

| 平台 | 启动入口 | 推理 | 相机与 Panda |
|---|---|---|---|
| C3X，AGNOS | `./launch_c3x.sh` | QCOM，沿用该分支的六份模型与图像变换文件 | 原厂 camerad 和内置 SPI Panda |
| Apple Silicon Mac | `./launch_macos.sh` | Metal | AVFoundation 单摄或双摄和 USB Red Panda |
| 小米 Pad 5，Linux aarch64 | `./launch_pad5.sh` | Adreno OpenCL，可用 `MODELD_DEVICE=CPU:CLANG` 对照 | V4L2 单摄或双摄和 USB Red Panda |

## 构建和运行

从根目录执行。需要 uv、Python 3.12、clang、make 和 ARM 裸机工具链 arm-none-eabi。C3X 还需要与 AGNOS 配套的相机驱动头文件。Pad 需要可用的 OpenCL 驱动及 X11 或 XWayland 桌面会话。本入口适用于 Linux，不能直接在 Android 中运行。

```sh
./launch_openpilot.sh --build-only
./launch_openpilot.sh --devices
./launch_openpilot.sh --ui-smoke
./launch_openpilot.sh --run-only
```

通用入口自动选择平台。默认先构建再启动 manager。`--setup-only` 只准备依赖，`--devices` 列出相机与 USB Panda，`--smoke` 免界面联测，`--ui-smoke` 同时检查界面消息。两种联测都使用独立参数和消息目录，阻止 pandad 启动，不打开真实摄像头。Mac 和 Pad 使用合成图像与车况检查双路帧号、轨迹、里程计和驾驶员监控策略。

在 Git 工作区中，每个平台在 `build/zhpilot/<平台>/src` 独立编译。仅复制 Git 跟踪的源码，新增文件先加入 Git 索引。原生程序与 H7 固件均从本分支构建。主机首次构建会按大小和 SHA-256 校验 1.0 的 ONNX 文件。可把 `MODELD_ONNX_DIR` 设为存放 `driving_supercombo.onnx` 和 `dmonitoring_model.onnx` 的绝对目录。

Mac 或 Pad 可用 `./launch_openpilot.sh --gwm-smoke` 运行[五款车的独立进程联测](GWM.md#离线检查)。`--run-only` 会先校验 H7 文件和构建版本，在 Git 工作区还要求构建对应当前提交。尚未提交的源码变更需要重新运行 `--build-only` 才会生效。

要在另一台设备上构建，可运行 `python3 scripts/zhpilot_stage.py pad5 --archive`。平台名也可填 `c3x` 或 `macos`。解压到新目录再执行上面的命令。导出包使用本目录的 `.venv`。更换设备、编译目标或后端时重新构建。启动器默认使用参数前缀 `zhpilot10`。C3X 保留内置 Panda 自动恢复流程，启动无需云端注册。

## 手动升级与回退

软件页固定查询 GitHub 的 `proyy/zhpilot` 仓库和 `openpilot-1.0` 分支，不跟随仓库默认分支、当前工作区的上游或其他远程源。使用平台启动器运行。需 Git、构建依赖以及容纳独立源码、环境和构建产物的可用空间。

1. 熄火后进入 **设置 → 软件**，选择 **检查更新**。主机只在手动检查时查询分支最新提交，与当前运行版本比较。
2. 选择 **下载并编译**。在独立目录获取代码，核对提交，按本机平台构建模型和 H7 固件。远程分支若在下载前变化，请重新检查。点火或进入行车状态会中止任务。
3. 状态变为已就绪后，核对提交并选择 **安装更新**，确认后切换启动目录并重启 ZHPilot。安装前会复核源码提交、工作区、推理后端与固件清单。重启后 pandad 按新版本的 H7 固件清单检查并更新板端。多板时先指定设备。
4. 以后仍从原目录启动。原 Git 检出、未提交文件和设备配置保持原样。升级记录和构建日志位于 `build/zhpilot/updates/<平台>/versions.json` 与 `update.log`。检查或编译失败时继续使用原版本。

程序停止后，从最初安装目录运行以下命令可切回上一个版本。回退命令只切换应用目录。再次启动后按所选版本的 Panda 策略核验固件。旧版可能只校验外置设备，需另行匹配。

```sh
./launch_openpilot.sh --rollback
./launch_openpilot.sh --run-only
```

只查询远端提交可运行 `./launch_openpilot.sh --check-update`。尚无此入口的旧版需首次获取包含更新功能的源码并重新构建。通过本地源码安装新版后不要直接修改已编译的更新目录。

## 数据与联网

三个平台均保留联网和模型下载。模型缺失或校验失败时，准备程序按文件哈希请求模型，并检查大小和 SHA-256。启动器不修改系统网络、代理或 VPN。

manager 启动时清空待上传队列并关闭座舱录像、录音和直播。行程日志、前向录像和本地诊断保留在设备上。此版本关闭注册、遥测、Firehose、数据上传、远程管理、直播、云通知及自动更新。为避免发送位置，也停用在线导航和联网辅助定位，保留本地定位能力。已上传到云端的历史数据不受影响。

## Pad 5 启动与性能

在小米 Pad 5 上，正常启动和联测会自动请求性能模式。nabu 的系统菜单只有省电与平衡两档。启动器临时退出省电档，将三个 CPU 集群设为 `performance`，把 GPU 最低频率请求设为当前系统上限。系统温控和最高频率限制保持不变。摄像头使用核心 4 到 6，模型使用核心 7。退出时独立进程恢复原电源设置。

系统设置需要已有的免交互权限，启动器只对电源设置使用 `sudo -n`。缺少权限时，启动日志会显示未应用的项目。要沿用系统调度和功耗设置，使用 `ZHPILOT_PERFORMANCE=0 ./launch_pad5.sh --run-only`。构建和设备枚举不会切换性能模式。

桌面入口 `scripts/zhpilot-pad5.desktop` 指向 `/data/zhpilot-1.0`，使用已编译版本。首次安装或更新源码后执行 `./launch_pad5.sh --build-only`。在启动终端按 Ctrl+C 可退出。

## 无座舱摄像头、IMU 和定位的 Mac 与 Pad

默认使用一路或两路前摄。未设置 `DRIVER_CAM`（Mac/Pad）或显式 `ZHPILOT_NO_DM=1`（C3X 启动器默认）时，不启动座舱模型，不生成面部数据，openpilot 发布中性驾驶员监控状态：不弹分心／摸方向盘告警、不锁定、不强制减速，驾驶员监控交由原车自带 DMS；接管、制动等安全互锁保留。配置座舱相机后要求该相机持续提供数据，断线不会自动切换策略。

没有 IMU 时，使用视觉里程计、相机外参和有效车况估计相对运动，保留 `sensorsOK=false`，不声明绝对姿态有效。没有定位时不启动导航或地图服务。若外部服务实际提供加速度计与陀螺仪，可设置 `ZHPILOT_IMU=1`，如提供定位可设置 `ZHPILOT_GPS=1`。这些设置在启动时生效，不根据运行中的断线自动切换。C3X 继续使用原厂流程。

## 外接设备

单台 IMX678 可直接启动。启动器默认 `WIDE_CAM=auto`，按相机进程启动时的设备数量选定单摄或双摄。单摄只发布主摄流，模型从同一帧按主摄内参生成两个输入，无法获得镜头之外的视野。更换单双摄配置后重启相机进程和模型。要求双摄时显式指定两台设备，避免启动时因连接延迟只选择一路。

```sh
./launch_macos.sh --camera-smoke
ZHPILOT_CAMERA_SECONDS=120 WIDE_CAM='' ./launch_pad5.sh --camera-smoke
```

`--camera-smoke` 只采集外接 IMX678 前摄，使用合成车况与零外参，不保存画面，不启动 Panda 或车控。默认测量 10 秒，输出实际协商格式、模型帧率、缺失帧号、推理耗时以及相机时间戳到模型输出的延迟。Pad 单摄协商到 20 Hz 时优先采用同一时钟域内的 V4L2 时间戳，无法获取时使用主机抓帧时间。无硬件时可用 `WIDE_CAM='' ./launch_macos.sh --smoke` 验证单摄消息链。

本机配置文件为 `~/.config/zhpilot-1.0/environment`，使用 shell 环境变量格式。建议先执行 `--devices`，再按实际安装位置分别填写。

| 设置 | 用途 |
|---|---|
| `ROAD_CAM`、`WIDE_CAM` | `WIDE_CAM=''` 固定单摄，`WIDE_CAM=usb:imx678` 要求双摄。多台设备建议用 `uid:…` 固定相机角色，Linux 上保持 USB 端口不变 |
| `CAMERA_DIAGONAL_FOV`、`WIDE_CAMERA_DIAGONAL_FOV` | 分别填真实镜头对角视场角，单位为度。默认 58° 只用于连通检查，广角模型可能出现边缘缺失 |
| `DRIVER_CAM`、`DRIVER_CAMERA_DIAGONAL_FOV` | 单独的驾驶员相机及 16∶9 镜头对角视场角。双前摄不提供驾驶员监控 |
| `ZHPILOT_NO_DM` | `1` 声明无座舱摄像头，关闭 openpilot DM 告警（依赖原车 DMS）。C3X 启动器默认 `1`，可在环境配置覆盖为 `0`；Mac/Pad 未设 `DRIVER_CAM` 时自动生效 |
| `ROAD_CAM_FLIP`、`WIDE_CAM_FLIP`、`DRIVER_CAM_FLIP` | 按安装方向填写 `none`、`0`、`1` 或 `-1` |
| `PANDA_SERIAL` | 多块 USB Panda 时必须指定单块设备的序列号，重连仍核对该序列号 |
| `PANDA_FW_PATH` | 一般留空。指定路径须指向与本次构建版本一致的 H7 应用。若文件与本机构建的字节不同，只能用于核对已刷入的固件，不会自动写入自定义文件。切换版本前清除旧路径 |

默认前摄输入为 1920×1080、20 Hz，缩放裁剪到 1344×760，按采集时间配对。摄像头断开、图像过期或配对超时会暂停双路输出。

### Panda 固件

**正常启动会按需写入固件。** 在熄火、供电稳定的隔离台架上操作，保持连接直至重新识别成功。仅编译、设备枚举、模拟联测和前摄测试不会刷写。首次安装、软件升级或回退后的正常启动会重新核对签名与协议，匹配的设备直接进入原生 pandad。

启动器构建 `panda/board/obj/zhpilot-h7.json`，记录源码提交以及引导程序和应用的 SHA-256。更新前核对文件长度、版本、清单、应用 CRC 和格式。引导程序负责验签。实际写入期间管理器延后常规重启与关机，暂停软件升级。

| 设备 | 升级与失败处理 |
|---|---|
| Mac 和小米 Pad 5 的外置 H7 Red Panda | 单板自动选择，多板必须给出 `PANDA_SERIAL`。校验型号与 MCU UID，运行中的应用需能识别健康报文且点火和控制均已关闭。签名不符时进入 bootstub 并写入 H7 应用。重新枚举时锁定同一序列号，签名和报文版本均通过后才连接 |
| USB 引导恢复 | 若写完后同一块板仍回到 bootstub，可进入一次 DFU 恢复。只接受由本次操作触发、在限定时间内返回且标识唯一匹配的 H7 设备。启动时已处于匿名 DFU、未知板型、传输短写或健康格式未知时停止自动写入 |
| C3X 内置 SPI Panda | 先检查 SPI 应用。未就绪时通过 GPIO 复位复查，仍失败时使用内置 SPI DFU 恢复引导和应用。各阶段限时等待并复核板型、UID、协议和签名，不扫描外置 USB。持续失败时停止重复擦除 |

旧版 zhpilot 的健康报文与 1.0 使用不同布局，两者分别读取点火和控制标志。无法识别或写入失败时，先检查版本、数据线、供电、USB 权限和串号选择，查看 pandad 日志。不要把普通 STM32 DFU 设备当作 Panda。模拟测试覆盖旧版迁移、断线重连、错误目标、短写、超时和重复恢复保护。USB、C3X 实体刷写以及断电后恢复仍需实物验证。

需要更新且点火或控制仍开时，首页和启动日志会列出阻塞信号。例：`ignitionLine=1  ignitionCan=0  controlsAllowed=0` 表示线束点火有效。停车熄火并保持供电，系统每秒复查，信号解除后自动更新。外置板在等待期间已绑定 UID，换板需重新启动。进程列表仅在变化时打印。

线束台架应检查 `pandaStates.ignitionLine` 随点火开关切换，并确认 `deviceState.started` 正常进入和退出行车状态。当前固件没有经五款 GWM 验证的纯 CAN 点火判断，USB 枚举成功不能证明点火输入有效。联测中的点火和设备状态由测试程序提供。

## 验证边界

五个已登记的 GWM 平台均走车型控制路径。驾驶员接管、制动、故障、已配置输入的健康检查、用户开关和 Panda 校验保持有效。合成测试不验证曝光同步、镜头几何、视觉运动估计精度、实车 CAN 收发或 EPS 和制动响应。20 Hz 的单帧预算为 50 毫秒，必须在目标设备上另测持续负载。
