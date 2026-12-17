# zhpilot — 长城 GWM 车型 openpilot 适配（坦克 500 / 猛龙 / 大狗 / H6 系列已适配，共创招募中）

项目地址：https://github.com/proyy/zhpilot ｜ 开源许可见 [LICENSE.md](LICENSE.md) ｜ 风险声明见下方免责声明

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

zhpilot 是 GWM 全车型基于 openpilot / sunnypilot 的独立适配分支，使用独立参数与数据目录，不影响设备上的其它 openpilot / sunnypilot 安装。

## 上游基线（详细说明）
本仓库基于上游 **sunnypilot** 的如下版本构建：

| 项 | 值 |
|---|---|
| 上游仓库 | `https://github.com/sunnypilot/sunnypilot.git` |
| 上游分支 | `release-tizi-staging` |
| 基线提交 | `9d3f6be9bf5870b5acac6ba5b55daf4fa88619fb` |
| 上游版本 | sunnypilot **v2026.002.004 (staging)** |
| 上游日期 | 2026-11-30 |
| 对应 master 提交 | `79c398db94e7ee34698654faaf475bf432b93c3e` |

本发行版为**单提交快照**（不含上游完整提交历史），并在其上做 GWM 适配。tag `v3.2.3` 的注释中同样声明了上述基线。子模块（opendbc / panda / msgq / tinygrad 等）各自遵循其上游许可。

## 适配车型与进度
| 车型 | 年款 | DBC | 横向 | 纵向 | 状态 |
|---|---|:---:|:---:|:---:|---|
| GWM 坦克 500（Tank 500） | 2022–26 | ✅ | ✅ 已测 | ✅ 已测 | **全链路适配，台架测试通过** |
| GWM 哈弗猛龙（Haval Raptor） | 2023–24 | ✅ | ✅ 已测 | ✅ 已测 | **全链路适配，台架测试通过** |
| GWM 哈弗大狗（Haval Big Dog / DG） | 2020–26 | ✅ | ✅ 适配 | ✅ 适配 | **全链路适配（雷达/BSM/safety），待实车验证** |
| GWM 哈弗 H6 三代 / H6 PHEV | 2024（MK3） | ✅ | ✅ 适配 | ✅ 适配 | **全链路适配（扭矩转向），待实车验证** |
| GWM 哈弗 H6 PHEV19 | 2026（MK4） | ✅ | ✅ 适配（角度） | ✅ 适配 | **全链路适配（角度转向），待实车验证** |
| 其它 GWM 车型（坦克 300/400/700、哈弗 H9/M6 等） | — | — | — | — | 欢迎贡献者认领 |

> **测试说明**：坦克 500 与猛龙的**横向（转向）与纵向（制动/油门）已在台架/日志回放测试通过**——转向指令整帧逐字节对齐实发 EPS 帧、坦克 61 点纵向标定 0 回归、panda 安全校验全过。大狗、H6 PHEV（MK3）与 H6 PHEV19（MK4）已通过离线测试（DBC 校验/指纹/编码器/安全模型），尚未实车验证。**道路执行效果仍需实车在安全合规条件下验证**，请勿直接上路。

支持车型列表见 [docs/CARS.md](docs/CARS.md)。

## 参与贡献（欢迎 PR）
本项目为**社区共创**，诚挚邀请更多贡献者参与 **GWM 全车型**适配：
- **提交 PR**：新车型 DBC、信号解码、执行器标定、panda 安全逻辑、UI/翻译改进等，均欢迎。
- **提交 Issue**：报告问题、分享 CAN 日志（rlog / SD dump）、车型年款与硬件信息。
- **认领车型**：上表"待启动/欢迎认领"的车型，可从提供 CAN 抓包与 DBC 开始。
- **贡献流程**：fork → 分支 → 改动附测试/回放证据 → PR。涉及安全的改动请附日志回放或台架验证结果。
- 新增车型请遵循上游模式：`PlatformConfig` + `CarControllerParams(CP)` + DBC 承载差异，避免散落车型特判。

> 贡献即表示同意以本仓库开源许可共享，并理解项目**仅供台架测试、学习与交流**。

## C3X 默认开机启动
在 C3X 上将本包解压到 `/data/zhpilot` 后，首次执行一次：
```bash
cd /data/zhpilot
./install_default_startup.sh
```
安装脚本会先备份原 `/data/continue.sh`，再让设备开机通过 `start_zhpilot.sh` 启动本程序。重启后自动启动；需要恢复原入口时运行 `./restore_default_startup.sh`。

AGNOS 12 上，启动脚本会把随包 Raylib 6 替换为设备自带的 Raylib 5.5.0.2，并在启动 UI 前准备 Weston。该兼容路径避免已复现的 Raylib 6 UI 崩溃；触屏继续使用 C3X 原生触摸事件。

## 硬件
- comma C3X（`tizi`），前视 + 广角摄像头配置（`DISABLE_DRIVER=1`，无驾驶员监控摄像头）。
- 内置 panda（STM32H7），GWM 安全模型随固件编译并自动刷入。

## 平台与启动（C3X / macOS / 小米 Pad 5 / USB）
- C3X：`./start_zhpilot.sh`，原启动链不变。
- macOS：`./launch_macos.sh`；小米 Pad 5（Linux aarch64，非 AGNOS）：`./launch_pad5.sh`。
  共用 `scripts/zhpilot_platform_env.sh`，可用 `~/.config/zhpilot/environment` 覆盖环境变量。
- USB IMX678 摄像头：`ROAD_CAM=usb:imx678` 严格按设备名解析（自动跳过 UVC metadata 节点），
  自适应档位 macOS 4K@20 / Pad 1080p@20（`CAMERA_WIDTH/HEIGHT/FPS/FOURCC` 可覆盖），默认 `USE_WEBCAM=1`。
- 外部 USB CAN（红熊 USB / Red Panda）：非 C3X launcher 默认 `ZHPILOT_ALLOW_USB_PANDA=1`，
  无内置 panda 时接受单个外置 USB panda；C3X 行为不变。
- 首次启动自动准备依赖 + 编译：无 `uv` 时自动安装；`uv sync --frozen --extra dev --extra testing`
  装 Python 依赖（含 webcam 的 opencv）；`scons` 编译 msgq / rednose EKF / common params 绑定与
  panda 固件（已就绪则跳过）。`ZHPILOT_PLATFORM_SKIP_DEPS=1` / `ZHPILOT_PLATFORM_SKIP_BUILD=1` 可跳过。
- macOS 额外编译：loggerd / encoderd / bootlog（Darwin 版）、acados MPC（longitudinal / lateral）、
  并把 `selfdrive/modeld/models/driving_supercombo.onnx` 按本机 tinygrad 后端编译成模型 pickle
  （macOS=METAL，Pad5=CL）。产物 `~/.comma<prefix>/media/0/models/driving_supercombo_<backend>.pkl`
  经 `COMBINED_MODEL_PKL` 使用，已编译则跳过。`ZHPILOT_PLATFORM_SKIP_MODEL=1` 可跳过。
- 大屏 UI：`BIG=1`（2160×1080）。Pad5 的 bootstrap 会安装 `third_party/raylib_weston` 的 Weston
  raylib wheel 并设 `RAYLIB_BACKEND=weston`；macOS 用 `RAYLIB_BACKEND=desktop`。
- 没有插摄像头也能启动：manager 的 PythonProcess preimport 失败不再中断启动，webcamerad 会等待
  摄像头接入；插上后自动重试。
- 说明：macOS 已在本机验证启动与 Metal 模型编译/推理；Pad 5 的 CL 与 Weston 大屏路径仍需实机验证。
  平台新代码见 `common/zhpilot_platform.py` 与 `scripts/zhpilot_platform_*`。

## 全链路适配
DBC、状态（carstate）、控制（carcontroller）、执行（gwmcan）、panda 安全（`opendbc/safety/modes/gwm.h`）均按两车分别适配：
- 执行器中性值 / 因子从各车 DBC 读取；制动、油门按各车实测标定。
- 转向指令含反向扭矩、方向位与六位基本校验，panda 侧做完整校验。
- 多车型差异通过 `CarControllerParams(CP)` 与 DBC 承载，对齐上游模式。

## 启动与编译（台架）
一键启动：
```bash
./start_zhpilot.sh
```
- 自动安装项目内 Python 依赖（`uv`），激活独立环境。
- **启动时自动编译 panda 固件**（根 `SConstruct` → `panda/SConscript`，含当前 GWM 安全代码），随后 `pandad` 按固件签名自动刷入。固件已是最新时编译为秒级 no-op。
- 启动前清理其它 openpilot / sunnypilot 进程，释放 panda / 摄像头。

常用参数：`--setup-only`（仅装环境）、`--rebuild`（强制重编）、`--no-launch`（不启动）、`--no-clean`（不清理其它进程）。

> 固件交叉编译需要 `arm-none-eabi-gcc` 工具链。

## 隔离与离线
- `OPENPILOT_PREFIX=zhpilot`：参数存于独立目录，隔离 msgq IPC / 缓存。
- 独立行车日志目录（`LOG_ROOT`）与独立 staging 目录。
- 离线模式：禁用云端 / 自动更新 / modem，AGNOS 版本锁定，保护本地适配不被覆盖。

## Star / Fork 趋势
[![Star History Chart](https://api.star-history.com/svg?repos=proyy/zhpilot&type=Date)](https://star-history.com/#proyy/zhpilot&Date)

## 许可
沿用上游 openpilot / sunnypilot 及各子模块许可，见 [LICENSE.md](LICENSE.md) 与各子目录 LICENSE。本适配部分的贡献以相同开源许可共享，**仅供学习与技术交流**。
