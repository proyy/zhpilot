# ZHPilot Reality View 大屏设计与技术链路

在 **设置 → 显示 → Reality View** 选择新界面。选择会保存到本机，下次启动继续使用。首次安装仍为经典前视。点选“经典前视”即可切回。视图切换只影响显示，方向盘按键、辅助驾驶开关和车辆控制沿用原有逻辑。

## 参考界面和技术资料

| 可核对的资料 | 观察与设计取舍 |
|---|---|
| [Tesla V15 发布演示](https://www.youtube.com/watch?v=eNBqkc7V1nU) | 在车后上方观察车辆与周围道路，视点独立于物理摄像头。重点是自车、行驶意图及实际环境的相对位置。 |
| [Tesla Model Y 车辆状态手册](https://www.tesla.com/ownersmanual/modely/en_us/GUID-80B80D48-E3A9-4857-864B-F4CC9B56FD7E.html) | 速度、档位和驾驶状态持续可见。虚拟视角可以随场景调整，实际功能因车型及软件版本而异。 |
| [V15 实车布局切换](https://physicalailab.io/en/how-to-turn-on-tesla-reality-view/) | 左下角提供不同信息密度的视图入口。ZHPilot 将同一区域用于跟车、分屏、前视。 |
| [V15.1.1 画面变化](https://www.notateslaapp.com/news/5196/new-features-in-tesla-fsd-v1511-santa-mode-reality-view-home-garage-parking-mini-map-more) | 导航小地图与分屏配合。ZHPilot 只使用本机已有的有效导航、地图帧和定位。 |
| [侧后摄像头与主画面的实车演示](https://www.youtube.com/watch?v=q9d4_FUKLrg) | 上方的侧后摄像头画面来自实际传感器。双前摄的广角镜头仍然面向前方。 |
| [Tesla 辅助驾驶可视化说明](https://www.tesla.com/ownersmanual/modely/en_us/GUID-2CB60804-9CEA-4F4B-8B04-09B991368DC5.html)和[车主停车场景记录](https://www.notateslaapp.com/news/5211/teslas-reality-view-is-great-for-parking-but-it-doesnt-see-everything) | 屏幕可能遗漏物体。生成画面、原始视频、感知结果和实际控制状态需要分别理解。 |

### Tesla 已公开到什么程度

据[技术说明原帖](https://x.com/elonmusk/status/2124458557525397780)及[中文报道与原文摘录](https://www.kocpc.com.tw/archives/704492)，车载视觉编码器 UVE 把连续的摄像头输入编码为时序特征。驾驶动作和画面生成共用输入特征，各自有独立的处理分支。可视化分支采用条件 Mean Flow 模型，将前一段画面加噪后，结合新视觉特征去噪，生成后续短视频。车机合成时再显示仪表与交互信息。

该说明提到当时的驾驶模型约 30 亿参数，视频生成分支约 10 亿参数，视觉特征更新频率 18 Hz，每段 8 帧，显示节奏为 36 帧每秒。分块生成需要考虑历史信息、计算调度和画面延迟。这些数字来自公开的实现说明，不能作为端到端延迟测量结果，也不能换算成 ZHPilot 的算力或帧率。资料没有提供可直接集成的 Tesla 权重、训练集、渲染器或全套摄像头标定。

## 本仓库的实时链路

```text
前摄或广角 ── camerad ── VisionIPC NV12 ────────────────┐
                    └── modeld ── modelV2 ──┐          │
                  extrinsicsCalibration ────┼─ 透视投影 ├─ Raylib 大屏
                            radarState ────┘          │
           carState / carControl / selfdriveState ── 仪表 ┤
        可选 mapsd / navInstruction / GPS ────── 小地图 ┤
              driverStateV2 / 系统告警 ───────── 顶层 ┘
```

1. [相机](../../openpilot/selfdrive/ui/onroad/cameraview.py)沿用单个 VisionIPC 消费者，非阻塞读取，保留缓冲区步幅和色度偏移。仅前向单摄也能工作。已有双摄切换策略在支持纵向控制且有广角流时，低于 5 m/s 请求广角，高于 10 m/s 请求窄角，区间内保持当前流。目标收到第一帧才切换。
2. [投影](../../openpilot/selfdrive/ui/onroad/reality_scene.py)使用前向为正的纵坐标、向右为正的横坐标和向下为正的高度。跟车和分屏共用一个固定的虚拟透视。实拍小窗单独使用相机内参和安装标定。详见[行车视图设计、预览与回放](REALITY_VIEW_REDESIGN.md)。
3. [感知层](../../openpilot/selfdrive/ui/onroad/reality_view.py)读取四条候选车道线、两条道路边缘和模型预测路径。过滤低置信度及异常点，遇纵坐标回退截断。前车向左为正的 yRel 转成向右为正，合并相近假设。路径在主目标或预测走廊内更近的第二目标前收尾。停稳时隐藏预测路径，保留有效的车道、道路边缘与前车。蓝色表示横向控制处于激活状态，灰色仅作感知参考。线带表示模型预测，不能解读为车辆将严格执行的轨迹。
4. [自车](../../openpilot/selfdrive/ui/onroad/reality_car.py)和前车分别使用本地轿车与 SUV 三维网格，车身样式仅作示意。刹车灯代表制动踏板信号，闪烁代表转向信号，侧后方的琥珀色提示来自原车盲区信号，前摄检测不推断后车。主档位来自 gearShifter，D 和 M 分开显示。gwmGearNumber 有效时独立显示 1 至 7 挡。车速与设定值随公英制切换。驾驶风格取自 selfdriveState.personality，横纵向标记来自 carControl.latActive 和 longActive，不能证明 EPS 或制动器的物理响应。
5. [待机页](../../openpilot/selfdrive/ui/layouts/home.py)显示本地时间、车身和隐私状态。侧栏保留网络、温度、Panda、设置和行车标记。更新与故障页保留原操作。[显示设置](../../openpilot/selfdrive/ui/layouts/settings/display.py)只持久化 RealityView 布尔值。行车时点左下角更改本次布局，点实拍小窗放大前摄，点空白区域展开侧栏。无驾驶员摄像头不绘制人脸图标，也不弹 openpilot 分心／摸方向盘告警（驾驶员监控交由原车 DMS）。
6. [小地图](../../openpilot/selfdrive/ui/onroad/reality_navigation.py)是可选的本地输入。默认隐私配置关闭云端导航服务，普通安装不会凭空出现小地图。界面不会为此开启网络请求、上传行驶数据或启动导航进程。

### 跟车与分屏中的多车和路侧

停车熄火后在 **设置 → 显示 → 下载模型** 安装约 65 MB 的本地模型。已装好 AI 360° 模型的设备可直接使用。行车中不下载权重，不上传图像。缺少模型时保留原有融合前车、车道和告警，补充车辆不显示。

- [多车检测](../../openpilot/selfdrive/ui/onroad/reality_traffic.py)在标定有效时用同一帧的全宽画面和远处放大区域识别车辆。连续两次匹配后显示，每辆车按最近一次观测单独计时，图像时间或接收时间达到 300 毫秒即丢弃。相邻车可能被遮挡、漏检或重复识别。单目相机估计的位置、车身大小和类别有误差。只有原有融合目标决定跟车距离和路径截断，额外车模只在 UI 内使用。
- 融合目标的显示距离取自 radarState。仅在关联的驾驶模型与雷达时间相差不超过 75 毫秒、距离相符且前摄中只有一个匹配目标时，用模型横向坐标放置车模。判断路径终点仍使用原始融合目标。大巴和厢式货车连续识别两次后才切换专用外形，车模颜色不表示实车颜色。
- [路侧绘制](../../openpilot/selfdrive/ui/onroad/render_backend.py)用道路边缘和前摄亮度生成起伏网格，按行驶距离对齐最近的轮廓。离开画面的采样最多保留一秒，未测得路缘时不画这一侧。轮廓不能识别护栏、树木、建筑或其真实高度。
- 使用相同前向距离的连续模型点平滑车道和路径。跟车小窗和分屏实拍在标定有效时固定放大约 3.5%，根据地平线附近的光流补偿轻微振动。点小窗进入前视可查看未经此次防抖处理的画面。原始帧、标定及驾驶模型输入保持不变。

### AI 360° 实验视图

停车熄火后在 **设置 → 显示** 下载约 65 MB 的两个模型。选择 Reality View，在左下角点 **AI 360°** 启用本次重建。左侧保留前摄，右侧分别为高位跟车视角和水平全景展开图。展开图中央朝前，两端朝后。黄色斜纹标出生成区域。底部显示历史投影占比、生成占比和从 UI 接收输入到绘制的时间，剩余占比来自当前帧投影。比例按合成图像像素计算，不能衡量场景准确度。

1. [后台任务](../../openpilot/selfdrive/ui/panorama/live.py)按步幅复制当前 NV12 帧，只保留一帧待处理数据。车速、横摆角速度、相机内参和标定高度用于推算帧间相对位置。无需 GPS、座舱摄像头或独立 IMU。
2. [YOLOX-S](https://github.com/Megvii-BaseDetection/YOLOX/blob/main/demo/ONNXRuntime/README.md)检测前景，剔除历史帧中行人和车辆等区域。地面和道路两侧用简化表面近似，最多缓存 34 帧、2.8 秒、40 米。当前帧目标按估计接地点放回跟车图。
3. [重建器](../../openpilot/selfdrive/ui/panorama/reconstruction.py)将两幅投影和可见性掩码交给 [MI-GAN](https://github.com/picsart-ai-research/mi-gan) 补全遮挡及未覆盖区域。仅在生成区域做时间平滑。缓存仅保留相机采集的输入，生成结果不送入感知、规划、控制或 CAN。
4. 行进积累不足 6 米、遮挡过大、生成区域超过 55%、输入失效或合成结果超过 650 ms 时，显示前视。切换镜头、倒车、时间回退或退出视图会清除历史。图像可能存在错位、拉伸、重影和虚构物体，尤其在侧后方、雨天及急转时。**不能用于驾驶决策或泊车测距。**

模型按需从 Hugging Face 和 GitHub 下载，[安装器](../../openpilot/selfdrive/ui/panorama/weights.py)校验大小及 SHA-256 后原子替换。视频和车况保留在本机。离线时也可用 `python -m openpilot.selfdrive.ui.panorama.weights --source /path/to/models` 导入 `migan.onnx` 与 `yolox_s.onnx`。Mac、Pad 默认使用用户缓存目录下的 zhpilot，AGNOS 使用 `/data/zhpilot`，可用 `ZHPILOT_PANORAMA_DIR` 指定位置。

用平台构建环境执行 `python -m scripts.zhpilot_panorama /path/to/DG-segment /tmp/dg-views --start 280 --count 60 --step 2`。输入为同段 `fcamera.hevc` 和 `rlog.zst`，按编码序号和曝光开始时间配对。输出前摄、重建图和来源图，绿色代表当前投影，蓝色代表历史，橙色代表生成。此脚本按 DG 样本使用 58° 水平视场角，可用 `--hfov` 调整。启动器的摄像头参数使用对角视场角。DG 另外采集的分时环视画面没有同步标定，不能作为同时刻的侧后方真值。

### 画面失效与退回

| 条件 | 界面行为 |
|---|---|
| 相机断开，或超过 400 ms 没有新视频 | 清除画面并显示前视不可用。 |
| 模型失效、当前行程没有新数据、视频与模型时间偏差达到 350 ms 或路径无效 | 停止合成，保留可用的前视。 |
| 缺少标定或广角外参 | 跟车视角改用独立分屏，不把模型线画在未对齐的实拍上。 |
| 雷达过期或与模型发布时刻相差达到 250 ms | 撤下融合前车标识与跟车距离。独立前摄检测可以继续显示普通车模。 |
| 倒车、驻车、空档或 CAN 无效 | 撤下前进轨迹。倒车时明确标注仅有前视。 |
| 全屏或紧急接管告警 | 主布局返回行车页并收起侧栏，原告警覆盖最上层。 |

时间门限用于显示层丢弃过期输入，不能作为系统实测延迟。关闭界面或切换模式都不写入 CAN，不切换控制策略，不改变 Panda 安全配置。画面无法覆盖车身周边全部障碍物，不能用于判断倒车间距。

## 离线验证与设备验收

- 用 `./launch_macos.sh --ui-smoke` 检查编译、模型和 UI 进程。使用平台构建环境运行 `python -m unittest openpilot.selfdrive.ui.tests.test_reality_view openpilot.selfdrive.ui.tests.test_reality_traffic openpilot.selfdrive.ui.tests.test_translations` 检查几何、过期输入、档位、相机切换条件及翻译。
- 在 Mac 上使用同帧前摄缩略图和猛龙日志中的模型、车况、前车及标定数据做原生绘制回放。该检查验证合成和布局，缩略图清晰度与实时摄像头不同。另用本地模拟流检查双前摄、左右舵、侧方提示、紧急告警及可选地图。
- C3X 与 Pad 上还需实际核对摄像头视场、热稳定性、触控范围、断连恢复和显示时延。新摄像头应先完成安装与标定。单摄、双摄、无定位、无座舱摄像头分别复核。
