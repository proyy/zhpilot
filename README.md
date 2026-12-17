# zhpilot

**长城 GWM 车型的 openpilot / sunnypilot 独立适配分支** —— 坦克 500、哈弗猛龙、大狗、H6 PHEV 系列全链路适配；支持 comma C3X、macOS（Apple Silicon）与小米 Pad 5。

**项目主页**：[zhpilot.cn](https://zhpilot.cn) ｜ **GitHub**：[proyy/zhpilot](https://github.com/proyy/zhpilot) ｜ **GitHub Pages**：[proyy.github.io/zhpilot](https://proyy.github.io/zhpilot/)

[![GitHub stars](https://img.shields.io/github/stars/proyy/zhpilot?style=social)](https://github.com/proyy/zhpilot/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/proyy/zhpilot?style=social)](https://github.com/proyy/zhpilot/forks)
[![GitHub issues](https://img.shields.io/github/issues/proyy/zhpilot)](https://github.com/proyy/zhpilot/issues)
[![License](https://img.shields.io/github/license/proyy/zhpilot)](LICENSE.md)

> ## ⚠️ 免责声明（务必先读）
> **长城哈弗 openpilot 适配共创开源版本 —— 仅供台架测试、学习与交流。**
>
> - 本项目为**社区共创、非官方、非商用**的开源适配，**不是量产产品，不构成任何驾驶辅助功能承诺**。
> - **仅限台架（bench）测试、技术学习与交流**，**请勿用于实际道路驾驶**。任何上车/道路使用行为及其后果由使用者**自行承担全部责任**。
> - 下载、编译、刷写或使用本仓库，即表示你已阅读并同意**自行承担风险与合规责任**，并遵守所在国家/地区的法律法规与车辆管理规定。
> - 固件为**开发签名**，原车对开发签名的接受情况、以及整车执行效果**均未经验证**；因刷写/使用导致的任何设备、车辆或人身损害，项目与贡献者**概不负责**。
> - 本项目与长城汽车（GWM）、comma.ai、openpilot / sunnypilot 官方**无隶属或授权关系**；相关商标归各自所有者。

---

## 目录

- [适配车型](#适配车型)
- [平台支持](#平台支持)
- [快速开始](#快速开始)
- [首次启动自动构建](#首次启动自动构建)
- [驾驶模型](#驾驶模型)
- [软件更新](#软件更新)
- [环境变量与配置](#环境变量与配置)
- [全链路适配](#全链路适配)
- [验证与测试](#验证与测试)
- [目录结构](#目录结构)
- [参与贡献](#参与贡献)
- [许可](#许可)

## 适配车型

| 车型 | 年款 | DBC | 横向 | 纵向 | 状态 |
|---|:---:|:---:|:---:|:---:|---|
| GWM 坦克 500（Tank 500） | 2022–26 | ✅ | ✅ 已测 | ✅ 已测 | **全链路适配，台架测试通过** |
| GWM 哈弗猛龙（Haval Raptor） | 2023–24 | ✅ | ✅ 已测 | ✅ 已测 | **全链路适配，台架测试通过** |
| GWM 哈弗大狗（Haval Big Dog / DG） | 2020–26 | ✅ | ✅ 适配 | ✅ 适配 | 全链路适配（雷达/BSM/safety），离线测试通过，待实车验证 |
| GWM 哈弗 H6 三代 / H6 PHEV | 2024（MK3） | ✅ | ✅ 适配 | ✅ 适配 | 全链路适配（扭矩转向），离线测试通过，待实车验证 |
| GWM 哈弗 H6 PHEV19 | 2026（MK4） | ✅ | ✅ 适配（角度） | ✅ 适配 | 全链路适配（角度转向），离线测试通过，待实车验证 |
| 其它 GWM 车型（坦克 300/400/700、哈弗 H9/M6 等） | — | — | — | — | 欢迎贡献者认领 |

> 坦克 500 与猛龙的横向（转向）与纵向（制动/油门）已在台架/日志回放测试通过——转向指令整帧逐字节对齐实发 EPS 帧、坦克纵向标定 0 回归、panda 安全校验全过。大狗、H6 PHEV（MK3）与 H6 PHEV19（MK4）已通过离线测试（DBC 校验 / 指纹 / 编码器 / 安全模型），**尚未实车验证**。

**测试说明**：以上「已测 / 通过」均指台架与离线日志回放测试，**不等于道路实车验证**。道路执行效果仍需在安全合规条件下由实车验证，请勿直接上路。支持车型列表见 [docs/CARS.md](docs/CARS.md)。

## 平台支持

| 平台 | 启动脚本 | 状态 | 说明 |
|---|---|---|---|
| comma C3X（tizi） | `./start_zhpilot.sh` | 既有适配，台架验证 | 内置 panda；原启动链不变；`./install_default_startup.sh` 可设开机启动 |
| macOS（Apple Silicon） | `./launch_macos.sh` | **已验证**：首次构建、manager 启动、Metal 模型编译/推理、大屏 UI | 主机 webcam + 外置 USB panda |
| 小米 Pad 5（Linux aarch64，非 AGNOS） | `./launch_pad5.sh` | 代码路径已就绪，**待真机验证** | weston 大屏 UI + CL 模型 + USB 摄像头/panda |

- 平台公共逻辑：`common/zhpilot_platform.py` 与 `scripts/zhpilot_platform_*`；三个平台共用独立 `OPENPILOT_PREFIX=zhpilot` 参数/数据目录，不影响设备上其它 openpilot / sunnypilot 安装。
- macOS / Pad5 的配置文件：`~/.config/zhpilot/environment`（`KEY=VALUE`，可用环境变量覆盖）。
- 摄像头：`ROAD_CAM=usb:imx678`（默认，严格按设备名匹配 IMX678）；macOS 自适应 4K@20，Pad5 1080p@20。`ROAD_CAM=auto` / 数字 index 会使用其它 AVFoundation / V4L2 设备。
- **没有插摄像头也能启动**：manager 不会因摄像头 import 失败而中止，`webcamerad` 会等待摄像头插入后自动接管。`ROAD_CAM=0` 可改用内置摄像头。
- 外置 USB CAN：非 C3X 启动器默认 `ZHPILOT_ALLOW_USB_PANDA=1`，无内置 panda 时接受单个外置 USB panda；C3X 行为不变。
- macOS 窗口关闭 = 退出整套进程（不会自动重启）；macOS 的 CoreFoundation fork 安全与 `BIG=1`（2160×1080 大屏 UI）已在 env 中配好。
- Pad5：bootstrap 会安装 `third_party/raylib_weston` 的 weston raylib wheel，并设 `RAYLIB_BACKEND=weston`、CL 模型配置（`MODELD_TINYGRAD_BACKEND=cl` / `DEV=CL` 等）。

## 快速开始

### macOS（Apple Silicon）

```bash
git clone https://github.com/proyy/zhpilot.git
cd zhpilot
./launch_macos.sh
```

首次启动会自动安装 `uv`、同步 Python 依赖并编译本机原生组件（见下节）。需要 Xcode Command Line Tools（`clang`）与网络。需要 `arm-none-eabi-gcc` 才能编译 panda 固件（已装则自动编译/刷入，否则跳过固件编译）。
默认摄像头 `ROAD_CAM=usb:imx678`；没有插摄像头时照常进入 manager，等摄像头插入。

### 小米 Pad 5（Linux aarch64）

```bash
git clone https://github.com/proyy/zhpilot.git
cd zhpilot
./launch_pad5.sh
```

需要 Pad5 上的 Weston 显示会话（Wayland）与 USB 摄像头 / 外置 USB CAN。**Pad5 的真机验证仍待完成**（见平台支持）。

### comma C3X

```bash
# 将本仓库放到 /data/zhpilot
cd /data/zhpilot
./install_default_startup.sh    # 可选：设开机启动（会备份原 continue.sh）
./start_zhpilot.sh
```

`start_zhpilot.sh` 的常用参数：`--setup-only`（仅装环境）、`--rebuild`（强制重编）、`--no-launch`（不启动）、`--no-clean`（不清理其它进程）。
C3X 上的 AGNOS 12 启动脚本会做 Raylib 5.5.0.2 兼容与 Weston 准备，详见 [ZHPILOT_STARTUP.md](ZHPILOT_STARTUP.md)。

## 首次启动自动构建

`launch_macos.sh` / `launch_pad5.sh` 会先执行 `scripts/zhpilot_platform_bootstrap.sh`（幂等，已就绪时秒级跳过）：

1. 无 `uv` 时自动安装；`uv sync --frozen --extra dev --extra testing` 安装 Python 依赖（含 webcam 的 opencv）。
2. `scons` 编译：`msgq`（ipc_pyx / visionipc_pyx）、`rednose` EKF、`common/params_pyx`、panda 固件（根 `SConstruct`）。
3. macOS 额外编译：`loggerd` / `encoderd` / `bootlog`（Darwin 版）、acados MPC（longitudinal / lateral）、`pandad`（Darwin USB 版）。
4. 编译驾驶模型：`selfdrive/modeld/models/driving_supercombo.onnx` → 本机 tinygrad 后端的 pickle（macOS=METAL，Pad5=CL）。
5. Pad5 额外安装：`third_party/raylib_weston` 的 weston raylib wheel。

可跳过某一步：`ZHPILOT_PLATFORM_SKIP_DEPS=1`、`ZHPILOT_PLATFORM_SKIP_BUILD=1`、`ZHPILOT_PLATFORM_SKIP_MODEL=1`。

## 驾驶模型

- 模型源：`selfdrive/modeld/models/driving_supercombo.onnx`（supercombo，模型输入 512×256）。
- 在本机按 tinygrad 后端重新编译，生成 `~/.comma<prefix>/media/0/models/driving_supercombo_<backend>.pkl`（macOS=`metal`，Pad5=`cl`），由环境变量 `COMBINED_MODEL_PKL` 指定；已存在则跳过。
- 手动编译：`.venv/bin/python scripts/zhpilot_platform_model_build.py`
- 该链路由 `sunnypilot/modeld_v2/compile_modeld.py` 驱动；`get_active_model_runner()` 在设置了 `COMBINED_MODEL_PKL` 时选择 tinygrad runner。
- 各设备的模型 pickle 是设备/后端相关的（Metal、CL、CPU 不可混用）；切换平台或后端后需要重新编译。

## 软件更新

UI：**设置 → 软件 → 检查更新 / 下载 / 安装**（Settings → Software）。

- 默认仓库：`origin` = `https://github.com/proyy/zhpilot.git`（bootstrap 会把仍指向 sunnypilot 的 origin 改回 zhpilot 仓库）。
- 默认分支：当前 checkout 的分支（`release-tizi-staging`）；「目标分支 / Target Branch」的选择列表来自 `git ls-remote --heads origin`，即 zhpilot 的远端分支。
- **CHECK**（SIGUSR1）→ `git ls-remote --heads origin` 列出分支并比较 HEAD 与远端；有更新时显示 `UpdaterFetchAvailable`。
- **DOWNLOAD**（SIGHUP）→ `git fetch origin <branch>` → `git reset --hard FETCH_HEAD`（在 macOS / Pad5 上就地更新），随后出现 **INSTALL**。
- **INSTALL**（DoReboot）→ manager 退出并重新执行 `launch_macos.sh` / `launch_pad5.sh`（会重新 bootstrap 编译，再以新版本启动）。
- 也可手动更新：`git fetch origin && git reset --hard origin/release-tizi-staging`，再运行启动脚本。

> 就地更新会 `git reset --hard` 丢弃工作区里的本地改动；有本地修改请先自行保存。

## 环境变量与配置

配置文件：`~/.config/zhpilot/environment`（`KEY=VALUE`）；运行时环境变量优先级更高。

| 变量 | 默认 | 说明 |
|---|---|---|
| `ROAD_CAM` | `usb:imx678` | 摄像头选择：`usb:imx678` / `auto` / 数字 index / 设备路径 |
| `CAMERA_WIDTH` / `CAMERA_HEIGHT` / `CAMERA_FPS` | mac 3840×2160@20，Pad 1920×1080@20 | IMX678 档位 |
| `CAMERA_FOURCC` | `MJPG` | 摄像头像素格式 |
| `BIG` | `1` | 大屏 UI（2160×1080），0 为 536×240 mici UI |
| `USE_WEBCAM` | `1` | 使用 host webcam（非 C3X 原生相机栈） |
| `USE_DRIVER` / `DISABLE_DRIVER` | driver 摄像头关闭 | `DISABLE_DRIVER=1` 无驾驶员监控摄像头 |
| `USE_IMU` / `USE_GPS` / `USE_LOCATION` / `USE_DM` | `0` | host 无对应硬件时关闭 |
| `ZHPILOT_ALLOW_USB_PANDA` | `1` | 允许外置 USB panda（非 C3X） |
| `DISABLE_DATA_UPLOADS` | `1` | 关闭遥测/上传；Firehose 页面离线、不轮询 |
| `ZHPILOT_PLATFORM_SKIP_DEPS` / `_BUILD` / `_MODEL` | `0` | 跳过 bootstrap 对应步骤 |
| `OPENPILOT_PREFIX` | `zhpilot` | 独立参数/数据/msgq 命名空间 |
| `MODELD_TINYGRAD_BACKEND` / `DEV` / `IMAGE` | macOS metal / Pad5 cl | 模型后端（env 自动设置） |
| `RAYLIB_BACKEND` | macOS desktop / Pad5 weston | UI 后端 |

## 全链路适配

DBC、状态（carstate）、控制（carcontroller）、执行（gwmcan）、panda 安全（`opendbc/safety/modes/gwm.h`）按车型分别适配：

- 执行器中性值 / 因子从各车 DBC 读取；制动、油门按各车实测标定。
- 转向指令含反向扭矩、方向位与校验；panda 侧做完整校验。
- 多车型差异通过 `CarControllerParams(CP)` 与 DBC 承载，对齐上游模式。
- GWM 安全模型编译进 panda 固件（`opendbc/safety/modes/gwm.h`），包括 DG / H6 MK3（197）/ H6 MK4（199）等安全 profile。
- 关键文件：`opendbc_repo/opendbc/car/gwm/*`、`opendbc_repo/opendbc/safety/modes/gwm.h`、`common/zhpilot_platform.py`、`scripts/zhpilot_platform_*`。

## 验证与测试

```bash
.venv/bin/python -m unittest \
  opendbc.safety.tests.test_gwm opendbc.safety.tests.test_gwm_dg \
  opendbc.safety.tests.test_gwm_mk4 opendbc.safety.tests.test_gwm_mk3 \
  opendbc.car.gwm.tests.test_gwm opendbc.car.gwm.tests.test_dg_checksum \
  opendbc.car.gwm.tests.test_dg_carstate opendbc.car.gwm.tests.test_dg_control \
  opendbc.car.gwm.tests.test_dg_radar opendbc.car.gwm.tests.test_h6_carstate \
  opendbc.car.gwm.tests.test_h6_phev_mk4 opendbc.car.gwm.tests.test_protocol \
  common.tests.test_zhpilot_platform
```

当前为 102 项 GWM + 平台测试，全部通过。macOS 本机还验证过：完整 bootstrap 构建、manager 启动、`ModelState` 加载 Metal 模型并完成一次前向推理。
**Pad5 的 CL 模型与 weston 大屏路径尚未真机验证**。

## 目录结构

| 路径 | 说明 |
|---|---|
| `launch_macos.sh` / `launch_pad5.sh` / `start_zhpilot.sh` | 三个平台的启动入口 |
| `scripts/zhpilot_platform_*` | 平台 env、bootstrap、原生构建（loggerd / acados MPC / 模型 / common） |
| `common/zhpilot_platform.py` | 摄像头 / 平台探测 |
| `opendbc_repo/opendbc/car/gwm/` | GWM CarState / CarController / 接口 / DBC 协议 |
| `opendbc_repo/opendbc/safety/modes/gwm.h` | GWM panda 安全模型（Tank/Raptor/DG/MK3/MK4 profile） |
| `selfdrive/modeld/models/driving_supercombo.onnx` | 驾驶模型源（ONNX） |
| `docs/` | 文档（[CARS.md](docs/CARS.md)、安全、开发说明等） |

## 参与贡献

本项目为**社区共创**，诚挚邀请更多贡献者参与 **GWM 全车型**适配：

- **提交 PR**：新车型 DBC、信号解码、执行器标定、panda 安全逻辑、UI/翻译改进等，均欢迎。
- **提交 Issue**：报告问题、分享 CAN 日志（rlog / SD dump）、车型年款与硬件信息。
- **认领车型**：上表「待启动/欢迎认领」的车型，可从提供 CAN 抓包与 DBC 开始。
- **贡献流程**：fork → 分支 → 改动附测试/回放证据 → PR。涉及安全的改动请附日志回放或台架验证结果。
- 新增车型请遵循上游模式：`PlatformConfig` + `CarControllerParams(CP)` + DBC 承载差异，避免散落车型特判。

> 贡献即表示同意以本仓库开源许可共享，并理解项目**仅供台架测试、学习与交流**。

## 许可

沿用上游 openpilot / sunnypilot 及各子模块许可，见 [LICENSE.md](LICENSE.md) 与各子目录 LICENSE。本适配部分的贡献以相同开源许可共享，**仅供学习与技术交流**。

## Star / Fork 趋势

[![Star History Chart](https://api.star-history.com/svg?repos=proyy/zhpilot&type=Date)](https://star-history.com/#proyy/zhpilot&Date)
