# V3.2.7 C3X Panda CAN2 启动修复

## 日志依据

分析输入包含本项目保留的 11 月 30 日和 12 月 1 日道路日志报告、Raptor 修改后纵向日志，以及 2026-12-02 的 `zhpilot-logs-1796194512957.zip`。

12 月 2 日路由 `00000025--4b92c8e4b1` 的首个 `interruptRateCan2` 出现在约 2.317 秒，Panda 当时为 `ELM327 / safetyParam=0`，也就是 OBD CAN2 复用模式；该样本 CAN2 `REC=127`、`totalRxCnt=0`、`totalErrorCnt=28,672`、核心复位 2 次。随后 CAN2 IRQ0 峰值达到 19,190 次/秒。此后记录切换为 GWM 安全模式（`safetyParam=2247`），但 Panda 故障仍锁存，`controlsAllowed=false`。Panda bus 0 与 bus 2（相机总线）持续收发；硬件 CAN2（Panda `canState1` / bus 1）没有有效接收。

源码追到 generic fingerprint 启动链：为读取 VIN，`car_helpers.fingerprint()` 会先无条件请求 OBD 复用；C3X Panda 因此把 CAN2 切到另一组 OBD 引脚。GWM 平台没有 FW 查询请求，且使用 CAN 指纹即可识别。日志与代码共同支持“启动期不必要的 CAN2 OBD 复用触发故障”的结论，但不能单凭软件日志排除 CAN2 线束、收发器或信号质量问题。

旧道路日志中的 EPS/LKAS 故障和 `steerFaultPermanent` 仍按原逻辑立即退出控制；此版没有屏蔽接管，也没有提高方向、油门或制动请求。Raptor 路测抽样已看到 `ACC_MODE=0 / LONG_STATE=0 / STANDSTILL_2=4` 状态格式，但抽样帧不足以证明所有工况的执行器响应。V3.2.6 的 OP 纵横向规划与 GWM Panda 安全约束保留。

## 代码改动

- 启动环境设置 `SKIP_FW_QUERY=1`，本 GWM 包直接进行 CAN 指纹识别，不做 VIN/UDS 查询或切换 OBD 复用。
- C3X 的 `panda_h7` 专用构建加入 `ZHPILOT_C3X_GWM`。Panda 收到 ELM327 参数 0 时保持普通 CAN 路由并记录提示，不把 CAN2 引脚切到 OBD 复用路径。通用其他 Panda 构建行为不变。
- `controls_allowed`、CAN CRC/计数器校验、转向/油门/制动限制、踏板覆盖、心跳/超时回退、故障锁存及 16,000 次/秒中断保护均未修改。
- 保留 V3.2.6 的 UI、默认启动入口、升级器和 Panda 自动构建/签名刷写流程。

## V3.2.8 安全一致性补充

V3.2.8 保留上述 CAN2 启动修复，并修正 AP 启用路径、alpha_long 安全标志、0xA1 拨杆 RxCheck、踏板第二 CRC 块、OEM ACC 保持帧完整性和 GWM cancel 刷屏问题。安全层测试已更新，但当前构建环境没有 C 编译器，未执行 `libsafety` 测试；版本仍属于离线候选，CAN2 健康验收和受控场地执行器验证通过前不得道路测试。

## 验收边界

此包是离线候选，当前环境无法连接 C3X、构建其 ARM Panda 二进制或验证车辆执行器。首次启动时按既有脚本在 C3X 上编译 Panda H7，`pandad` 再按签名自动刷入。安装后先驻车验证冷启动和热重启：UI 与原生 `pandad` 正常；Panda 为 GWM 安全模式；CAN2 REC/错误计数稳定，`interruptRateCan2` 不再出现，`controlsAllowed` 按安全条件变化；CAN0 和相机 CAN2 仍正常收发。以上全部通过后，再由驾驶员在受控场地验证纵向/横向响应。若 CAN2 错误继续增长，停止验车并检查线束、收发器和总线波形；不得通过提高阈值或绕过 Panda 故障保护继续使用。
