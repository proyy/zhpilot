# Reality View 行车视图

在 **设置 → 显示 → Reality View** 启用。点右上实拍小窗放大前摄，点左下角切换跟车、分屏、前视或 AI 360°。停车熄火后可以打开 **3D SR 预览**，轻触即退出。点火或进入行车状态也会关闭预览。

## 公开画面与本版设计

| 参考 | 观察和应用 |
| --- | --- |
| [小米 SU7 实车中控体验](https://www.xchuxing.com/article/117725) | SR 卡片可分屏和全屏显示。这里把实拍保留为可放大的小窗，同时提供大幅前摄分屏。 |
| [小鹏 SR 和导航](https://www.xiaopeng.com/news/company_news/3753.html)及[天玑 AIOS 6.0](https://www.xiaopeng.com/news/company_news/5541.html) | 把车辆状态、周围环境、导航放在同一画面里。这里只在已有地图、定位和有效路线时叠加导航。 |
| [Tesla FSD V14.1 界面记录](https://www.notateslaapp.com/news/3209/the-new-features-in-tesla-fsd-v141-sloth-mode-parking-at-destination-ui-improvements) | 高频状态持续可见。车速、设定值、D/M 与独立挡位、横向和纵向开关分开呈现。原车跟距与 openpilot 驾驶风格按实际控制模式分别显示。 |
| [Tesla V15 演示](https://www.youtube.com/watch?v=eNBqkc7V1nU)及[Reality View](https://www.tesla.com/en_ca/fsd) | 用车后上方的独立视点观察行驶意图。这里用固定透视绘制模型几何，实拍和实验性生成全景各自标识。 |
| [千里智驾官网六秒演示](https://www.afari.com/_nuxt/id-home.D9k0KWVC.mp4) | 从接近路口、通过斑马线到驶离，画面有远近车流、随距离移动的路面标记、亮色轨迹和空气透视。模拟预览展示街区、箭头、斑马线和信号灯倒计时。行车中只显示有输入依据的车道、道路边缘和前车。 |

## 实时渲染

1. 从当前 VisionIPC 帧读取亮度。已有广角照度时优先使用，单摄用亮度中位数估计，滤波并设置两个切换门限，避免反复明暗跳变。标定有效时，将前摄明暗轮廓投影到两侧路缘的立体网格上，远景带有装饰性山脊。这些轮廓没有物体分类和测距含义。
2. 将 modelV2 和 radarState 变换到同一个虚拟相机，零距离位于自车前方。直线保持共线。近端道路边缘和车道线可以沿最近一段的切线淡出，预测路径不向后延长。车道反光和路外点阵按车速积分，停车即停止，不从材质推测虚实线。蓝色代表当前横向辅助请求，灰色表示预测。主目标或进入预测走廊的近目标会截短光带。
3. [两套本地网格](../../openpilot/selfdrive/assets/reality/README.md)共 39,710 个三角面。原生深度缓冲绘制玻璃、漆面、轮组、刹车、转向灯、接地阴影。自车使用轿车，融合目标用深色 SUV 示意，前摄补充车辆用灰色轿车或浅色高顶车示意。连续识别到大巴或厢式货车时，使用原生代码构建的独立车身、轮组、玻璃或货厢，图形不表示已识别车型。原车盲区信号触发对应侧的琥珀色提示。没有感知到的车辆、行人、灯态、倒计时不会进入行车场景。
4. 保留原有接管提示与驾驶员监控层。过期输入、相机断线、倒车和未标定的处理见[退回规则](REALITY_VIEW.md#画面失效与退回)。仅在主机熄火、停止行车、已有状态通过检查并且没有刷写 Panda 时，正常关闭窗口才会触发管理进程退出。
5. [多车显示](REALITY_VIEW.md#跟车与分屏中的多车和路侧)使用已有的 YOLOX-S 权重和独立的本地推理线程，只保留一个待处理帧。渲染不会发起下载、保存临时图片、写入车辆控制或调用云端服务。AI 360° 继续使用独立的本地重建器和来源标记。单前摄无法直接观测车后环境。单目视图不提供多摄全景、精确车型或车道级地图。

## 复查

在已构建的 macOS 环境中，从源码根目录执行下列命令。每次指定新输出目录。第二条导出指定分段中通过有效性检查的感知帧，使用日志中的模型与车辆状态，不需要连接相机或 Panda。日志导出不包含视频小窗，也不构成道路验证。

```sh
python -m scripts.zhpilot_reality3d /tmp/sr-demo --start 20 --count 60
python -m scripts.zhpilot_reality3d /tmp/sr-drive --segment /path/to/segment --start 300 --count 60
python -m unittest openpilot.selfdrive.ui.tests.test_reality_view openpilot.selfdrive.ui.tests.test_panorama openpilot.selfdrive.ui.tests.test_translations openpilot.system.manager.test.test_manager_exit openpilot.system.manager.test.test_ui_restart
```

macOS 启动器可在仓库根目录运行 `ZHPILOT_GWM_REPLAY=1 ./launch_macos.sh --ui-smoke` 做合成输入检查。Pad 和 C3X 的持续帧率、功耗、触控和强光可读性需要对应硬件验收。
