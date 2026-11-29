# zhpilot — 长城 GWM 坦克 500 / 哈弗猛龙 openpilot 适配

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

基于 openpilot / sunnypilot 的独立适配分支，使用独立参数与数据目录，不影响设备上的其它 openpilot / sunnypilot 安装。

## 上游基线（详细说明）
本仓库基于上游 **sunnypilot** 的如下版本构建：

| 项 | 值 |
|---|---|
| 上游仓库 | `https://github.com/sunnypilot/sunnypilot.git` |
| 上游分支 | `release-tizi-staging` |
| 基线提交 | `40143b453c4170e9ad255ed98eed1ac1b576bcb4` |
| 上游版本 | sunnypilot **v2026.002.003 (staging)** |
| 上游日期 | 2026-11-20 |
| 对应 master 提交 | `9f1d6552c013100dc61fefb2bf4d2705a014a532` |

本发行版为**单提交快照**（不含上游完整提交历史），并在其上做 GWM 适配。tag `v3` 的注释中同样声明了上述基线。子模块（opendbc / panda / msgq / tinygrad 等）各自遵循其上游许可。

## 适配车型
| 车型 | 年款 | 说明 |
|---|---|---|
| GWM 坦克 500（Tank 500） | 2022–26 | 全链路适配 |
| GWM 哈弗猛龙（Haval Raptor） | 2023–24 | 全链路适配 |

支持车型列表见 [docs/CARS.md](docs/CARS.md)。

## 硬件
- comma C3X（`tizi`），前视 + 广角摄像头配置（`DISABLE_DRIVER=1`，无驾驶员监控摄像头）。
- 内置 panda（STM32H7），GWM 安全模型随固件编译并自动刷入。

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