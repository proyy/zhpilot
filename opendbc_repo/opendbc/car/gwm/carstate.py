from opendbc.can import CANParser
from opendbc.car import Bus, structs, create_button_events
from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.gwm.radar_interface import TARGET_CARS, TargetTracker, dg_wheel_speeds, message_time
from opendbc.car.gwm.values import CAR, DBC, CanBus, CarControllerParams, GEAR_MAP, RAPTOR_GEAR_MAP, GwmFlags
from opendbc.car.interfaces import CarStateBase

GearShifter = structs.CarState.GearShifter
ButtonType = structs.CarState.ButtonEvent.Type

H6_GEAR_MAP = {0: GearShifter.park, 1: GearShifter.drive, 2: GearShifter.neutral, 3: GearShifter.reverse}
DG_GEAR_MAP = {0: GearShifter.park, 5: GearShifter.drive, 6: GearShifter.neutral, 7: GearShifter.reverse, 8: GearShifter.manumatic}
GEAR_SIGNALS = {
  CAR.GWM_TANK_500: (0x236, "GEAR_POSITION", GEAR_MAP),
  CAR.GWM_HAVAL_RAPTOR_23_24: (0x12F, "DRIVE_MODE", RAPTOR_GEAR_MAP),
  CAR.GWM_HAVAL_DG: (0x221, "GEAR_POSITION_RAW", DG_GEAR_MAP),
  CAR.GWM_HAVAL_H6_PHEV_2024: (0x12F, "DRIVE_MODE", H6_GEAR_MAP),
  CAR.GWM_HAVAL_H6_PHEV19_MK4: (0x221, "GEAR_REAL", H6_GEAR_MAP),
}

STALK_BUTTONS = {
  "AP_INCREASE_SPEED_COMMAND": ButtonType.accelCruise,
  "AP_DECREASE_SPEED_COMMAND": ButtonType.decelCruise,
  "AP_INCREASE_DISTANCE_COMMAND": ButtonType.gapAdjustCruise,
  "AP_REDUCE_DISTANCE_COMMAND": ButtonType.gapAdjustCruise,
}


class CarState(CarStateBase):
  def __init__(self, CP):
    super().__init__(CP)
    self.params = CarControllerParams(CP)
    self.dg = self.car_fingerprint == CAR.GWM_HAVAL_DG
    self.mk3 = self.car_fingerprint == CAR.GWM_HAVAL_H6_PHEV_2024
    self.mk4 = self.car_fingerprint == CAR.GWM_HAVAL_H6_PHEV19_MK4

    self.acc_stock_data: bytes | None = None
    self.steer_stock_data: bytes | None = None
    self.stalk_stock_data: bytes | None = None
    self.eps_stock_data: bytes | None = None
    self.acc_stock_timestamp = self.steer_stock_timestamp = 0
    self.stalk_stock_timestamp = self.eps_stock_timestamp = self.can_input_timestamp = 0
    self.cruise_timestamp = 0

    self.buttons: dict[str, int] = {}
    self.cancel_requested = False
    self.armed = False
    self.enable_request = False
    self.lever_prev = 0
    self.pcm_seen_off = False
    self.last_button_ts = 0
    self.last_button_counter = None
    self.eps_fault_since = 0
    self.tracker = TargetTracker(self.car_fingerprint) if self.car_fingerprint in TARGET_CARS else None
    self.oem_healthy = self.tracker is None
    self.accel_hold_until_ns = 0

  def _update_templates(self, pt, cam):
    # Only CANParser-accepted packets may refresh the controller's templates.
    eps_addr = 0x162 if self.dg else 0x147
    self.can_input_timestamp = max(pt._last_update_nanos, cam._last_update_nanos)
    self.acc_stock_data = cam.message_states[0x143].last_data
    self.steer_stock_data = cam.message_states[0x12B].last_data
    self.stalk_stock_data = pt.message_states[0xA1].last_data
    self.eps_stock_data = pt.message_states[eps_addr].last_data
    self.acc_stock_timestamp = message_time(cam, 0x143)
    self.steer_stock_timestamp = message_time(cam, 0x12B)
    self.stalk_stock_timestamp = message_time(pt, 0xA1)
    self.eps_stock_timestamp = message_time(pt, eps_addr)
    self.cruise_timestamp = message_time(cam, 0x2AB)

  def _update_chassis(self, ret, pt):
    # A drain can contain a press and release. Preserve any intervention
    # for this control cycle, including when the last sample is released.
    def pressed(addr, key, threshold=0):
      return pt.vl[addr][key] > threshold or any(v > threshold for v in pt.vl_all[addr][key])

    if self.dg:
      wheels = dg_wheel_speeds(pt)
      ret.gasPressed = pressed(0x102, "DRIVER_GAS_ACTIVE")
      ret.brakePressed = pressed(0x149, "BRAKE_PEDAL_STATE_RAW", 5)
      epb = pt.vl_all[0x16B]["EPB_STATE_RAW"] or [pt.vl[0x16B]["EPB_STATE_RAW"]]
      ret.parkingBrake = any(state in (0x15, 0x19) for state in epb)
      epb_time = message_time(pt, 0x16B)
      ret.vehicleSensorsInvalid = (not epb_time or not 0 <= self.can_input_timestamp - epb_time <= 200_000_000 or
                                   any(state not in (4, 0x14, 0x24, 0x15, 0x19) for state in epb))
      ret.carNotReady = any(state in (0x14, 0x24) for state in epb)
      dynamics = pt.vl["DG_VEHICLE_DYNAMICS_245"]
      if dynamics["YAW_RATE_VALID"] and 0 <= self.can_input_timestamp - message_time(pt, 0x245) <= 100_000_000:
        ret.yawRate = dynamics["VEHICLE_YAW_RATE"]
    elif self.mk4:
      ws = pt.vl["WHEEL_SPEEDS"]
      wheels = (ws["WHEEL_SPEED_FL"], ws["WHEEL_SPEED_FR"], ws["WHEEL_SPEED_RL"], ws["WHEEL_SPEED_RR"])
      ret.gasPressed = pressed(0xB5, "GAS_USER")
      ret.brakePressed = pressed(0x120, "BRAKE_PRESSED")
    else:
      ws = pt.vl["WHEEL_SPEEDS"]
      wheels = (ws["FRONT_LEFT_WHEEL_SPEED"], ws["FRONT_RIGHT_WHEEL_SPEED"], ws["REAR_LEFT_WHEEL_SPEED"], ws["REAR_RIGHT_WHEEL_SPEED"])
      ret.gasPressed = pressed(0x60, "GAS_POSITION")
      ret.brakePressed = pressed(0x120, "PEDAL_BRAKE_PRESSED") if self.mk3 else pressed(0x60, "BRAKE_PRESSED")

    self.parse_wheel_speeds(ret, *wheels)
    ret.wheelSpeeds.fl, ret.wheelSpeeds.fr, ret.wheelSpeeds.rl, ret.wheelSpeeds.rr = (v * CV.KPH_TO_MS for v in wheels)
    ret.standstill = not any(wheels)
    addr, signal, gears = GEAR_SIGNALS[self.car_fingerprint]
    if message_time(pt, addr):
      ret.gearShifter = gears.get(int(pt.vl[addr][signal]), GearShifter.unknown)

  def _update_steering(self, ret, pt):
    stalk = pt.vl[0xA1]
    ret.steeringAngleDeg = stalk["STEERING_ANGLE"] * (-1 if stalk["STEERING_DIRECTION"] else 1)
    ret.steeringRateDeg = stalk["STEERING_RATE"] * (-1 if stalk["RATE_DIRECTION"] else 1)
    if self.dg:
      eps = pt.vl["DG_BODY_STEER_162"]
      # Match the coarse column torque in Panda. The unasserted driver
      # torque validity bit is separate from the EPS delivery validity.
      ret.steeringTorque = int(eps["DRIVER_STEERING_TORQUE"]) // 16
      status = eps["EPS_LKA_TORQUE_DELIVERED_STATUS"] if eps["EPS_LKA_TORQUE_DELIVERED_VALID"] else 0
      sensor = stalk["STEERING_ANGLE_SENSOR_STATUS"]
      # Panda revokes permission immediately on *every* valid 2/3 or sensor
      # inhibit. Preserve an edge even when the drain also contains recovery.
      batch = pt.vl_all[0x162]
      states = {s for s, v in zip(batch["EPS_LKA_TORQUE_DELIVERED_STATUS"],
                                  batch["EPS_LKA_TORQUE_DELIVERED_VALID"], strict=True) if v}
      states.add(status)
      sensors = {sensor, *pt.vl_all[0xA1]["STEERING_ANGLE_SENSOR_STATUS"]}
      ret.steerFaultPermanent = 3 in states or 3 in sensors
      inhibit = 2 in states or bool(sensors & {1, 2})
      if not inhibit:
        self.eps_fault_since = 0
      elif not self.eps_fault_since:
        self.eps_fault_since = self.eps_stock_timestamp
      ret.steerFaultTemporary = bool(self.eps_fault_since and
                                     self.eps_stock_timestamp - self.eps_fault_since >= 1_000_000_000)
      # Debounce only the diagnostic. Never continue sending torque while inhibited.
      ret.steeringDisengage = inhibit or ret.steerFaultPermanent
      pressed = abs(ret.steeringTorque) >= self.params.STEER_THRESHOLD
    elif self.mk4:
      eps = pt.vl["STEER_TORQUE"]
      ret.steeringTorque = eps["DRIVER_TORQUE"]
      pressed = abs(ret.steeringTorque) > self.params.STEER_DRIVER_ALLOWANCE
      ret.steeringDisengage = abs(ret.steeringTorque) > self.params.DISENGAGE_TORQUE
      # MK4 DBC: this bit toggles during normal operation. Only a sustained
      # indication, measured on fresh EPS samples, is a temporary inhibit.
      if not eps["EPS_FAULT_PERMANENT"]:
        self.eps_fault_since = 0
      elif not self.eps_fault_since:
        self.eps_fault_since = self.eps_stock_timestamp
      ret.steerFaultTemporary = bool(self.eps_fault_since and self.eps_stock_timestamp - self.eps_fault_since >= 1_000_000_000)
    else:
      eps = pt.vl["RX_STEER_RELATED"]
      ret.steeringTorque = eps["B_RX_DRIVER_TORQUE"]
      ret.steeringTorqueEps = eps["B_RX_EPS_TORQUE"]
      ret.steerFaultPermanent = bool(eps["EPS_FAULT_PERMANENT"])
      pressed = abs(ret.steeringTorque) > self.params.STEER_DRIVER_ALLOWANCE if self.mk3 else abs(ret.steeringTorque) >= self.params.STEER_THRESHOLD
    ret.steeringPressed = self.update_steering_pressed(pressed, 5)

  def _update_body(self, ret, pt):
    lights = pt.vl["LIGHTS"]
    if self.mk4:
      left, right = lights["LEFT_TURN"], lights["RIGHT_TURN"]
      ret.doorOpen = bool(pt.vl["DOORS"]["DRIVER_DOOR"])
      ret.seatbeltUnlatched = bool(pt.vl["SEATBELT"]["DRIVER_SEATBELT"])
    else:
      left, right = lights["LEFT_TURN_SIGNAL"], lights["RIGHT_TURN_SIGNAL"]
      doors = pt.vl["DOOR_DRIVER"]
      ret.doorOpen = any(doors[d] for d in ("DOOR_DRIVER_OPEN", "DOOR_FRONT_RIGHT_OPEN", "DOOR_REAR_LEFT_OPEN", "DOOR_REAR_RIGHT_OPEN"))
      ret.seatbeltUnlatched = bool(pt.vl["SEATBELT"]["SEAT_BELT_DRIVER_STATE"])
    ret.leftBlinker, ret.rightBlinker = self.update_blinker_from_lamp(50, bool(left), bool(right))

    if self.CP.flags & GwmFlags.BSM:
      bsm = pt.vl[0x16F]
      timestamp = message_time(pt, 0x16F)
      stale = not timestamp or not 0 <= self.can_input_timestamp - timestamp <= 500_000_000
      # Missing or unknown warning states never mean an adjacent lane is clear.
      ret.leftBlindspot = stale or bool(bsm["BSM_LEFT"])
      ret.rightBlindspot = stale or bool(bsm["BSM_RIGHT"])

  def _update_cruise(self, ret, pt, cam):
    acc = cam.vl["ACC"]
    drive = ret.gearShifter in (GearShifter.drive, GearShifter.manumatic)
    if self.dg:
      ret.cruiseState.enabled = acc["ACC_MODE_STATE"] == 8
      available = acc["ACC_MODE_STATE"] in (4, 8)
    elif self.mk4:
      ret.cruiseState.enabled = bool(acc["CRUISE_ENGAGED"])
      available = acc["CRUISE_STATE"] == 2 or ret.cruiseState.enabled
    else:
      ret.cruiseState.enabled = acc["CRUISE_STATE_2"] in (3, 5)
      available = acc["CRUISE_STATE_2"] in (2, 3, 5)
      if self.mk3 and message_time(cam, 0x2AB):
        ret.accFaulted = acc["CRUISE_STATE_2"] == 0

    if self.CP.pcmCruise:
      if self.dg and ret.steeringDisengage:
        self.pcm_seen_off = False
      elif self.cruise_timestamp and not ret.cruiseState.enabled:
        self.pcm_seen_off = True
      ret.blockPcmEnable = not self.pcm_seen_off
    ret.cruiseState.available = drive and (available or not self.CP.pcmCruise)
    speed = acc["ACC_SPEED_SELECTION"]
    ret.cruiseState.speed = -1.0 if speed == 255 else speed * CV.KPH_TO_MS
    ret.cruiseState.standstill = ret.standstill and ret.cruiseState.enabled

    stalk = pt.vl[0xA1]
    cancel = bool(stalk["AP_CANCEL_COMMAND"] or any(pt.vl_all[0xA1]["AP_CANCEL_COMMAND"]))
    # MK4 hard-down is exclusively a stock-ACC gesture. With OP longitudinal
    # there is no validated cancel TX on MK4, so relinquish control instead.
    if self.mk4:
      position = int(pt.vl["GEAR_STALK"]["GEAR_STALK_POSITION"])
      positions = pt.vl_all["GEAR_STALK"]["GEAR_STALK_POSITION"] or [position]
      cancel |= any(pos in (45, 60) for pos in positions)
      if not self.CP.pcmCruise:
        cancel |= 90 in positions or ret.cruiseState.enabled or any(cam.vl_all["ACC"]["CRUISE_ENGAGED"])
    self.cancel_requested = cancel
    allowed = (not self.CP.pcmCruise and drive and not cancel and not ret.brakePressed and not ret.accFaulted and
               not ret.parkingBrake and not ret.carNotReady and not ret.vehicleSensorsInvalid and
               not ret.steerFaultPermanent and not ret.steerFaultTemporary and not ret.steeringDisengage)

    buttons = {"cancel": int(cancel)}
    events = create_button_events(int(cancel), self.buttons.get("cancel", 0), {1: ButtonType.cancel})
    timestamp = message_time(pt, 0xC7) if self.mk4 else self.stalk_stock_timestamp
    contiguous = self.last_button_ts > 0 and 0 <= timestamp - self.last_button_ts <= 100_000_000
    modulus = 16 if self.mk4 else 15
    for count in pt.vl_all[0xC7 if self.mk4 else 0xA1]["COUNTER"]:
      contiguous &= self.last_button_counter is not None and count == (self.last_button_counter + 1) % modulus
      self.last_button_counter = int(count)
    allowed &= contiguous and 0 <= self.can_input_timestamp - timestamp <= 100_000_000
    self.enable_request = False
    if self.mk4:
      # Down can pass through 75 on its way to the OEM hard detent.
      # Only a continuous 15 -> 75 -> 15 completed without 90 is ours.
      allowed &= self.out.gearShifter == GearShifter.drive and ret.vEgoRaw > 0.5
      if not allowed:
        self.armed = False
      for pos in positions:
        if pos != self.lever_prev:
          self.enable_request = self.armed and self.lever_prev == 75 and pos == 15
          self.armed = allowed and self.lever_prev == 15 and pos == 75
        self.lever_prev = pos
      buttons["enable"] = int(position == 75)
      events.extend(create_button_events(buttons["enable"], self.buttons.get("enable", 0), {1: ButtonType.mainCruise}))
    else:
      # Panda sees every frame, even when one drain contains both edges.
      # A second gesture in the same drain must not leave a pending request.
      key = "AP_ACTIVATE_COMMAND" if self.dg else "AP_ENABLE_COMMAND"
      prev = self.buttons.get("enable", 0)
      if not allowed:
        self.armed = False
      released = False
      for sample in pt.vl_all[0xA1][key]:
        enable = int(sample)
        if enable != prev:
          events.extend(create_button_events(enable, prev, {1: ButtonType.mainCruise}))
          if enable:
            self.enable_request = False
            self.armed = allowed and not released
          else:
            self.enable_request = self.armed
            self.armed = False
            released = True
          prev = enable
      buttons["enable"] = prev
      for signal, kind in STALK_BUTTONS.items():
        buttons[signal] = int(stalk[signal])
        events.extend(create_button_events(buttons[signal], self.buttons.get(signal, 0), {1: kind}))

    ret.buttonEvents = events
    self.buttons = buttons
    self.last_button_ts = timestamp

  def update(self, can_parsers) -> structs.CarState:
    pt, cam = can_parsers[Bus.pt], can_parsers[Bus.cam]
    ret = structs.CarState()
    self._update_templates(pt, cam)
    self._update_chassis(ret, pt)
    self._update_steering(ret, pt)
    self._update_body(ret, pt)
    self._update_cruise(ret, pt, cam)
    # Keep the instrument display separate from the selector and OP personality.
    if self.dg and ret.gearShifter in (GearShifter.drive, GearShifter.manumatic):
      if (ts := message_time(pt, 0x221)) and 0 <= self.can_input_timestamp - ts < 100_000_000:
        number = int(pt.vl[0x221]["ACTUAL_GEAR_RAW"])
        ret.gwmGearNumber = number if 1 <= number <= 7 else 0
      if self.CP.pcmCruise and self.cruise_timestamp and 0 <= self.can_input_timestamp - self.cruise_timestamp < 200_000_000:
        gap = int(cam.vl[0x2AB]["CAR_DISTANCE_SELECTION"])
        ret.gwmCruiseGap = gap if 1 <= gap <= 4 else 0
    if self.tracker is not None:
      self.tracker.update(cam, pt)
      self.oem_healthy = self.tracker.healthy
      self.accel_hold_until_ns = self.tracker.accel_hold_until_ns
    return ret

  def update_button_enable(self, buttonEvents):
    # SET +/- adjust the local speed only. Engagement requires the dedicated stalk.
    return self.enable_request

  @staticmethod
  def get_can_parsers(CP):
    candidate = CP.carFingerprint
    dbc = DBC[candidate][Bus.pt]
    cam = [("ACC", 10), ("STEER_CMD", 50), ("ACC_CMD", 50)]
    pt = [("LIGHTS", 20), ("SEATBELT", 2)]
    if candidate == CAR.GWM_HAVAL_H6_PHEV19_MK4:
      pt += [("STEER_ANGLE", 100), ("STEER_TORQUE", 50), ("WHEEL_SPEEDS", 50), ("BRAKE", 50), ("GAS", 100),
             ("GEAR_STALK", 20), ("GEAR", 20), ("DOORS", 20)]
    else:
      pt += [("STEER_AND_AP_STALK", 100), ("DOOR_DRIVER", 20)]
      if candidate == CAR.GWM_HAVAL_DG:
        pt += [("DG_WHEEL_SPEED_FRONT", 50), ("DG_WHEEL_SPEED_REAR", 50), ("DG_BODY_STEER_162", 50),
               ("DG_BRAKE_149", 50), ("DG_POWERTRAIN_102", 50), ("DG_GEAR_221", 50), ("DG_RAW_16B", 50),
               ("DG_VEHICLE_DYNAMICS_245", float("nan"))]
      else:
        pt += [("WHEEL_SPEEDS", 50), ("RX_STEER_RELATED", 50), ("CAR_OVERALL_SIGNALS2", 100)]
        pt.append(("GWM_TANK500_GEAR_MAIN", 20) if candidate == CAR.GWM_TANK_500 else ("CAR_OVERALL_SIGNALS", 50))
        if candidate == CAR.GWM_HAVAL_H6_PHEV_2024:
          pt.append(("BRAKE2", 50))
    if CP.flags & GwmFlags.BSM:
      pt.append(("DG_ADAS_16F" if candidate == CAR.GWM_HAVAL_DG else "RADAR_BEHIND", float("nan")))
    if candidate in TARGET_CARS:
      # Radar stream validity is checked independently of the chassis buses.
      cam.append(("DG_ADAS_2B8" if candidate == CAR.GWM_HAVAL_DG else "CAM_2B8", float("nan")))
    return {Bus.pt: CANParser(dbc, pt, CanBus.main), Bus.cam: CANParser(dbc, cam, CanBus.camera)}
