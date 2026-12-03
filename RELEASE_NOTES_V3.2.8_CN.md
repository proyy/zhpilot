# zhpilot GWM C3X V3.2.8 安全一致性候选

## 本版定位

基于 V3.2.7 的离线候选，适配长城坦克 500 和 2023–2024 款哈弗猛龙。本版重点是让已声明的 openpilot 纵向授权、AP 启用路径和 Panda 安全校验保持一致，不是实车验证版，也不宣称已经达到最佳调校。

## 已修复

- `alpha_long` 现在真正设置 `openpilotLongitudinalControl`，并写入 `LONG_CONTROL | LONG_KEEP | LONG_STATE_OWNER` 安全标志；关闭 `alpha_long` 时不再误报 OP 纵向控制。
- Panda 新增 0xA1 转向/AP 拨杆 RxCheck（bus 0、8 字节、100 Hz、计数器上限 14）。AP 启用必须是一次干净的按下后释放；速度加减按钮和原车 ACC 上升沿不再作为启用源，cancel 或制动立即解除武装。
- 踏板 0x060 的第二个 CRC 块从重复检查块 8 改为检查块 16，避免只校验前半帧。
- OEM `ACC_CMD` 0x143 只有在全部 7 个 CRC 块和计数器一致时才可改变“原车保持控制”状态，损坏帧不能抢走纵向授权。
- GWM 在 OP 已启用时不再每个控制周期向相机发送 cancel，减少相机 ACC 状态机被反复打断；OP 退出后仍会取消原车 ACC。
- 油门只撤销纵向请求，不再连带解除横向；制动仍同时解除纵横向。
- 修复 Windows 下接口指纹测试的路径分隔符问题，确保测试与打包可重复。
- 同步更新车辆层与安全层 GWM 测试。

## 验证结果

- 车辆层：`opendbc/car/gwm/tests/test_gwm.py` 通过，24 passed，13 subtests passed。
- Python：所有改动文件通过 `py_compile`。
- 安全层：`opendbc/safety/tests/test_gwm.py` 已更新，但本机没有 `cc`、`gcc`、`clang` 或 MSVC，`libsafety_py` 无法编译，测试未执行。
- 未进行 C3X 台架、CAN 波形、执行器响应或实车验证。

## 使用边界

- 保留 CAN2 健康检查、`interruptRateCan2` 阈值、故障锁存和所有执行器限幅；不得通过提高阈值或绕过故障保护继续使用。
- 首次上车前先驻车验证：Panda 进入 GWM 安全模式、CAN0 与相机 CAN2 正常收发、CAN2 REC/错误计数稳定、`interruptRateCan2` 无异常、踩制动或按 cancel 能立即退出。
- 未完成上述验证前不得道路测试；任何 CAN2 错误增长、转向/制动异常或执行器不响应都应停止使用并检查线束、收发器和总线波形。
- 盲区灯左右位定义因缺少原始日志证据未改动；不把未验证的猜测当作修复。
