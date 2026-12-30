# ZHPilot · openpilot 1.0 / GWM

基于 [commaai/openpilot 1.0](https://github.com/commaai/openpilot/tree/4cbaf87aa) 的独立开发分支，用于长城汽车 CAN-FD 协议研究与台架联测。[站点与信号查询](https://zhpilot.cn/) · [车型与协议](opendbc_repo/docs/GWM.md) · [构建与设备](opendbc_repo/docs/GWM_PLATFORMS.md) · [许可证](LICENSE)

覆盖坦克 500、哈弗猛龙 23–24、大狗 DG、H6 PHEV MK3 与 MK4。前四种使用扭矩控制，MK4 使用角度控制。五种配置均有原车 ACC 和实验纵向路径。MK3 只有公开参考记录，MK4 只有合成输入。年款和 ECU 版本不能按车型名推断。

**仅供离线和台架验证。** 仍需在目标硬件核对点火、线束、控制器响应、故障退出及接管。请勿将联测结果视作上路许可。参阅 [安全说明](docs/SAFETY.md)。

## 大屏视图

在 **设置 → 显示** 选择经典前视或 Reality View。新界面提供跟车、分屏、前视和实验性 **AI 360°**。熄火后在显示页下载模型，行车页点选 AI 360°，可从单个前摄的历史画面重建跟车视角和水平全景。黄色斜纹表示模型生成区域。侧后方没有实时实拍，不能据此判断障碍物或变道。详见[界面、技术链路与验证范围](opendbc_repo/docs/REALITY_VIEW.md)。

### 3D 行车视图与回放

跟车视角在本地实时绘制自车、前车、道路边缘和预测光带。点右上角实拍可放大前摄。停车熄火后进入 **设置 → 显示 → 3D SR 预览** 体验动态街区。预览里的街区、斑马线、灯态倒计时和邻车为模拟数据。参阅[设计参考、显示边界与本地回放](opendbc_repo/docs/REALITY_VIEW_REDESIGN.md)。

## 驾驶模型

熄火后进入 **设置 → 驾驶模型**。内置模型为 Scarab（openpilot 1.0）。本版目录有 21 个版本，含 Impala 的多个检查点、Springbock、Warthog、Fairy Tale、Behavior Conditioning、Cinque Terre 和 Smoked Cheddar。按版本号区分同名模型。N16 Nav 依赖当前分支缺少的地图和导航输入，仅展示。

- 打开页面时，每 24 小时最多自动检查一次 [comma 模型库](https://huggingface.co/commaai/openpilot_driving_models/commits/main)的更新。**刷新目录** 可立即检查。刷新只请求公开文件清单，不上传行车数据。离线时仍能查看本地目录。
- **安装并切换** 会下载指定版本的 ONNX，校验文件大小和 SHA-256，在设备上编译并检查输入、输出及 20 Hz 推理耗时。通过后下次启动感知时生效。取消、点火或测试失败都会保留原选择。未下载完的文件可续传。
- **已缓存** 可离线切换，**切回** 可恢复上一个已缓存的版本。P95 是本设备安装测试中 95% 的推理帧耗时不超过的值。加载或推理异常会回退到内置模型。软件更新后可能需要从本地 ONNX 重新编译。

目录收录不代表已在每台设备或车辆验证。大模型单个约 750–810 MB，另需编译和缓存空间。设备安装测试不能代替实车验证。

## 从源码开始

需要 Git、uv、Python 3.12、clang、make 和 arm-none-eabi 工具链。使用独立目录，保留现有系统。以下命令只编译。

```sh
git clone --single-branch --branch openpilot-1.0 https://github.com/proyy/zhpilot.git zhpilot-1.0
cd zhpilot-1.0
./launch_openpilot.sh --build-only
```

| 平台 | 入口 | 设备 |
|---|---|---|
| Apple Silicon macOS | `./launch_macos.sh` | Metal、AVFoundation、USB Red Panda |
| 小米 Pad 5 Linux aarch64 | `./launch_pad5.sh` | OpenCL、V4L2、X11 或 XWayland、USB Red Panda |
| C3X AGNOS | `./launch_c3x.sh` | QCOM、原厂相机、内置 SPI Panda，需匹配的驱动头文件 |

Mac 和 Pad 可运行 `./launch_openpilot.sh --gwm-smoke` 检查五套配置的十种组合。使用 `--devices` 枚举设备，`--camera-smoke` 检查真实 IMX678 与模型。单摄设置 `WIDE_CAM=''`，双摄建议分别固定设备标识和真实视场角。无座舱摄像头时使用方向盘交互策略，无法判断视线。缺少 IMU 或定位时仅提供有限的相对运动信息。

正常启动时，Mac 和 Pad 按序列号检查外置 H7 Red Panda，C3X 单独检查内置 SPI Panda。需要更新时自动刷写本次构建的固件，复核通过后才启动原生 pandad。首次升级请在熄火、供电稳定的隔离台架上完成。详见 [Panda 固件](opendbc_repo/docs/GWM_PLATFORMS.md#panda-固件)。项目保留上游公开开发签名测试材料。构建产物、设备密钥、私有行程及主机环境不随源码发布。关闭注册、上传、遥测、Firehose、远控、直播和自动更新，保留联网下载依赖及校验模型的能力。本地日志和前向录像仍可能包含敏感信息。

## 软件更新

使用平台启动器后，进入 **设置 → 软件 → 检查更新**。默认来源为 GitHub [proyy/zhpilot · openpilot-1.0](https://github.com/proyy/zhpilot/tree/openpilot-1.0)。熄火后可手动下载并编译，核对目标提交，再确认安装并重启 ZHPilot。不会自动检查或静默安装。参阅[升级与回退](opendbc_repo/docs/GWM_PLATFORMS.md#手动升级与回退)。
