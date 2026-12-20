from opendbc.can import CANPacker
from opendbc.car import Bus
from opendbc.car.gwm.interface import CarInterface
from opendbc.car.gwm.values import CAR, DBC

DG = CAR.GWM_HAVAL_DG
MK3 = CAR.GWM_HAVAL_H6_PHEV_2024
MK4 = CAR.GWM_HAVAL_H6_PHEV19_MK4
RAPTOR = CAR.GWM_HAVAL_RAPTOR_23_24
TANK = CAR.GWM_TANK_500


class Chassis:
  def __init__(self, car, alpha=True, ci=None):
    self.car = car
    self.ci = ci or CarInterface(CarInterface.get_params(car, {0: {0x16F: 64}}, [], alpha, False, False))
    self.packer = CANPacker(DBC[car][Bus.pt])
    self.now = 1_000_000_000
    self.tick = 0

  def step(self, extra=None, skip=(), dt=10_000_000):
    self.now += dt
    self.tick += 1
    values = {0xA1: {"STEERING_ANGLE": 20, "STEERING_DIRECTION": 1, "STEERING_RATE": 8, "RATE_DIRECTION": 1},
              0x2AB: {"ACC_SPEED_SELECTION": 72}}
    if self.car == MK4:
      values[0x13B] = {f"WHEEL_SPEED_{side}": 54 for side in ("FL", "FR", "RL", "RR")}
      values[0x147] = {"DRIVER_TORQUE": -80}
      values[0x221] = {"GEAR_REAL": 1}
      values[0xC7] = {"GEAR_STALK_POSITION": 15}
      values[0x2AB]["CRUISE_STATE"] = 2
    else:
      front, rear = (0x231, 0x246) if self.car == DG else (0x13B, 0x13B)
      values[front] = {"FRONT_LEFT_WHEEL_SPEED": 54, "FRONT_RIGHT_WHEEL_SPEED": 54}
      values.setdefault(rear, {}).update({"REAR_LEFT_WHEEL_SPEED": 54, "REAR_RIGHT_WHEEL_SPEED": 54})
      if self.car == DG:
        values[0x162] = {"DRIVER_STEERING_TORQUE": -320}
        values[0x16B] = {"EPB_STATE_RAW": 4}
        values[0x221] = {"GEAR_POSITION_RAW": 5}
        values[0x2AB]["ACC_MODE_STATE"] = 4
      else:
        values[0x147] = {"B_RX_DRIVER_TORQUE": -80, "B_RX_EPS_TORQUE": 10}
        values[0x2AB]["CRUISE_STATE_2"] = 2
        if self.car == TANK:
          values[0x236] = {"GEAR_POSITION": 3}
        else:
          values[0x12F] = {"DRIVE_MODE": 1}
        if self.car == RAPTOR:
          values[0x2AB].update({"COUNTER": self.tick % 15, "OEM_TARGET_COUNTER": self.tick % 15})
    for addr, updates in (extra or {}).items():
      values.setdefault(addr, {}).update(updates)
    self.frames = [self.packer.make_can_msg(addr, cp.bus, values.get(addr, {}))
                   for cp in self.ci.can_parsers.values() for addr in cp.addresses if addr not in skip]
    return self.ci.update([(self.now, self.frames)])


def engagement(car, alpha, tick):
  if not alpha:
    if tick < 6:
      return {}
    if car == MK4:
      return {0x2AB: {"CRUISE_ENGAGED": 1}}
    return {0x2AB: {"ACC_MODE_STATE": 8} if car == DG else {"CRUISE_STATE_2": 3}}
  if car == MK4:
    return {0xC7: {"GEAR_STALK_POSITION": 75 if tick == 5 else 15}}
  return {0xA1: {"AP_ACTIVATE_COMMAND" if car == DG else "AP_ENABLE_COMMAND": int(tick == 5)}}
