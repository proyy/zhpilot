# zhpilot

**长城 GWM 车型的 openpilot / sunnypilot 独立适配分支**  
坦克 500 · 哈弗猛龙 · 哈弗大狗 · H6 PHEV 系列全链路适配 · comma C3X / macOS / 小米 Pad 5

[GitHub 仓库](https://github.com/proyy/zhpilot) ｜ [完整 README](https://github.com/proyy/zhpilot/blob/release-tizi-staging/README.md) ｜ [车型列表](CARS.md) ｜ [zhpilot.cn](https://zhpilot.cn)

> **⚠️ 仅供台架测试、学习与交流，请勿用于实际道路驾驶。**
> 本项目为社区共创、非官方、非商用，与 GWM、comma.ai、openpilot / sunnypilot 官方无隶属或授权关系；
> 使用风险由使用者自行承担，详见 README 的完整免责声明。

## 适配车型

| 车型 | 年款 | 状态 |
|---|---|---|
| GWM 坦克 500（Tank 500） | 2022–26 | 全链路适配，台架测试通过 |
| GWM 哈弗猛龙（Haval Raptor） | 2023–24 | 全链路适配，台架测试通过 |
| GWM 哈弗大狗（Haval Big Dog / DG） | 2020–26 | 全链路适配，离线测试通过，待实车验证 |
| GWM 哈弗 H6 三代 / H6 PHEV（MK3） | 2024 | 全链路适配（扭矩转向），待实车验证 |
| GWM 哈弗 H6 PHEV19（MK4） | 2026 | 全链路适配（角度转向），待实车验证 |

## 平台

| 平台 | 启动 |
|---|---|
| comma C3X | `./start_zhpilot.sh` |
| macOS（Apple Silicon） | `./launch_macos.sh` |
| 小米 Pad 5（Linux aarch64） | `./launch_pad5.sh` |

## 快速开始（macOS）

```bash
git clone https://github.com/proyy/zhpilot.git
cd zhpilot
./launch_macos.sh
```

首次启动会自动安装依赖并编译本机原生组件与 Metal 驾驶模型。没有插摄像头也能启动，`webcamerad` 会等待摄像头接入。

## 项目特点

- **全链路 GWM 适配**：DBC / CarState / CarController / panda safety 按车型分别适配
- **多平台**：comma C3X、macOS、小米 Pad 5（USB 摄像头 + 外置 USB CAN）
- **本机模型编译**：ONNX → 本机 tinygrad 后端（macOS Metal / Pad5 CL）
- **大屏 UI**、zhpilot 品牌化、软件页直接检查更新与安装更新
- **离线默认**：遥测/上传关闭（`DISABLE_DATA_UPLOADS=1`），Firehose 页面显示离线
- **独立命名空间**：`OPENPILOT_PREFIX=zhpilot`，不影响其它 openpilot / sunnypilot 安装

## 文档

- [README（完整）](https://github.com/proyy/zhpilot/blob/release-tizi-staging/README.md)
- [支持车型](CARS.md)
- [安全 / 限制](SAFETY.md) · [LIMITATIONS.md](LIMITATIONS.md)
- [开发 / 集成](DEVELOPMENT.md) · [INTEGRATION.md](INTEGRATION.md)

## 参与贡献

欢迎提交 PR / Issue。新增车型请附 DBC、CAN 日志与台架/回放验证结果。
本项目仅供学习与技术交流，按上游 openpilot / sunnypilot 同等开源许可共享。
