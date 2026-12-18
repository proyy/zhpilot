# GWM 全链路多车型代码审查（v3.6.0）

范围：Tank 500、哈弗猛龙 23-24、哈弗大狗 DG、H6 PHEV MK3、H6 PHEV19 MK4。
链路：fingerprint → DBC → CarState → CarInterface/Params → CarController → gwmcan/checksum → panda safety → radar/BSM → 平台层。

## 验证
- 103 项 GWM safety/car + zhpilot_platform 单测通过；全量 `compileall` 通过。
- 复核了 0x16F/0x23D/0x2AB 等 DG 多块计数器的真实 rlog；`counter_fail=0`。
- 直接调用 libsafety 验证：controls_allowed=false 时 MK3 steer/long tx 被拒。
- v3.6.0 tarball：sha256 OK、build.json commit=5a17803c8、version.h=3.6.0。

## 本轮已修复（均已在 v3.6.0）
| # | 问题 | 影响 | 提交 |
|---|---|---|---|
| 1 | GWM panda safety 无 controls_allowed_lateral；MADS 取消主 ACC 后仍保持 lateral → 200 帧后 Controls Mismatch: Lateral | 激活后强制退出且 NO_ENTRY | d3c2fef3c（GWM 强制关 MADS） |
| 2 | DG 0x16F/0x23D/0x2AB 多块计数器被当成独立 COUNTER | 5 帧后 canValid=false，全部服务 invalid | ff5a45624 + 84cb9e79f（DG_SYNCED_COUNTERS） |
| 3 | macOS 上 CLOCK_MONOTONIC 与 Python monotonic_ns 基准差 ~24h | sendcan too old，控制失效 | 552e69994（CLOCK_UPTIME_RAW） |
| 4 | macOS 100Hz 循环 ~83Hz 触发 selfdrivedLagging 阈值 11.1ms | 校准完成后无法激活 | 87ba5e46a（PC 放宽至 15ms） |
| 5 | driverAssistance.valid 依赖 liveParameters（USE_LOCATION=0 不存在） | Communication Issue Between Processes | 9ed7aa916 |
| 6 | USE_IMU/USE_GPS/USE_LOCATION=0 未生效，误报 sensorDataInvalid/posenetInvalid | 告警常驻 | 84cb9e79f / aca26330c |
| 7 | macOS 摄像头选成全尺寸 1552x1552 MacBook 摄像头；sensor=unknown，用错 1928x1208 intrinsics | 4K 模型输入错误、无法校准 | 84cb9e79f / aca26330c |
| 8 | 4K NV12 与 warp 的 VENUS padding 尺寸不符（12441600 vs 14667776）；Metal from_blob 段错误 | modeld 崩溃 | 0eae32a25 / 2e4f5c753 |
| 9 | 旧版 supercombo 输出（plan 990/lead 144）被 MHP parser 解析 | KeyError/ValueError | 2e4f5c753 |
| 10 | PC 4K BIG_BOX_LOSSLESS 包超出 10MB roadEncodeData 队列 | encoderd assert | 2e4f5c753（PC 录 1080p） |
| 11 | imx678 不在 ImageSensor enum，webcamerad 抛 TypeError | 画面卡住 | e04a41d49 |
| 12 | CAMERA_FLIP 继承 180° | USB 画面倒立 | 0eae32a25 / 2e4f5c753 |

## 仍存风险（未在 v3.6.0 修）
1. **MK3/MK4永久转向故障未透传**：CarState 把 `steerFaultPermanent` 恒置 False（MK3/MK4）。EPS_FAULT_PERMANENT 被当成 temporary 或直接忽略。建议把 permanent 恢复为真永久故障、保留临时故障的 1s 去抖。
2. **MADS 功能对 GWM 实质不可用**：panda 无 controls_allowed_lateral；当前仅靠软开关禁用。设置页面仍可打开 MADS，但会被忽略。
3. **MK3/MK4 CANParser 以空列表惰性学习频率**：第一次 timeout 阈值固定 10s，丢帧检测启动较慢；建议显式给定各消息频率（同 Tank/DG 写法）。
4. **BSM 处理非对称**：Tank/Raptor `BSM_LEFT & 1` / `BSM_RIGHT & 2` 的位掩码与 DG（布尔）不同，需实车确认源信号语义；DG 的 BSM stale 时 fail-closed=true 的方向是对的。
5. **Safety 覆盖**：没有 MADS/controls_allowed_lateral 的 GWM 安全测试；MK3/MK4 的 tx 拒绝只靠通用 helper，没有“未允许时发送”专项用例。
6. 仍无任何实车闭环验证；实车日志只证明解析/退出事件路径，不代表 safety 正确性认证。
