# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

"""GWM Tank 500 and Haval Raptor CarState.

Signal mappings verified against stock rlog + carState:
  - wheel speeds (0x13B) -> vEgo (corr 1.000)
  - steering angle and rate (0x0A1, separate magnitude and direction)
  - driver torque (0x147, 11-bit signed) -> steeringTorque (corr 0.999)
  - brake pressed (0x060 bit) -> brakePressed (match 1.000)
  - gas position (0x060) > 0 -> gasPressed (match 0.999)
  - cruise state (0x2AB) -> cruiseState (enabled match 0.998)
"""
from opendbc.can import CANParser
from opendbc.car import Bus, structs, create_button_events
from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.gwm.values import CAR, DBC, CanBus, CarControllerParams, GEAR_MAP, RAPTOR_GEAR_MAP
from opendbc.car.interfaces import CarStateBase
from opendbc.car.gwm.signal_pattern import SignalPattern

GearShifter = structs.CarState.GearShifter
ButtonType = structs.CarState.ButtonEvent.Type

# ACC CRUISE_STATE_2 values: 1=off, 2=standby, 3=active, 5=override/hold
CRUISE_ENABLED = (3, 5)
CRUISE_AVAILABLE = (2, 3, 5)

# Haval DG (zpilot DG port): 0x221 selector map and 0x2AB ACC_MODE_STATE.
DG_GEAR_MAP = {0: GearShifter.park, 5: GearShifter.drive, 6: GearShifter.neutral,
               7: GearShifter.reverse, 8: GearShifter.manumatic}
DG_CRUISE_STATE_STANDBY = 4
DG_CRUISE_STATE_ACTIVE = 8
# 0x162 DRIVER_STEERING_TORQUE is a signed 12-bit column torque; openpilot's
# established coarse scale is value / 16 (same as zpilot driver_torque_coarse).
DG_DRIVER_TORQUE_COARSE = 16
DG_STEER_PRESSED_THRESHOLD = 5


# Haval H6 PHEV19 MK4 (Sato port 310fc59d5): gear + steering semantics.
MK4_GEAR_MAP = {0: GearShifter.park, 1: GearShifter.drive, 2: GearShifter.neutral, 3: GearShifter.reverse}
MK4_STEER_DRIVER_ALLOWANCE = 120
MK4_EPS_FAULT_FRAMES = 100
MK4_DISENGAGE_TORQUE = 400
MK4_DISENGAGE_FRAMES = 5


class CarState(CarStateBase):
  def __init__(self, CP, CP_SP):
    super().__init__(CP, CP_SP)
    # stalk button previous states for edge detection
    self.enable_btn_prev = 0
    self.cancel_btn_prev = 0
    self.speed_up_prev = 0
    self.speed_down_prev = 0
    self.gap_up_prev = 0
    self.gap_down_prev = 0
    self.ap_enable_armed = False
    self.ap_enable_release = False
    self.acc_stock_timestamp = 0
    self.steer_stock_timestamp = 0
    self.eps_stock_timestamp = 0
    self.eps_stock_data = None
    self.acc_state_stock_data = None
    self.can_input_timestamp = 0
    self.signal_pattern = SignalPattern()
    self.turn_signal_pattern = {}
    # Haval H6 PHEV19 MK4 (angle port) state.
    self.mk4_stock_steer_cmd = None
    self.mk4_stock_acc_cmd = None
    self.mk4_stock_steer_ts = 0
    self.mk4_stock_acc_ts = 0
    self.mk4_eps_fault_frames = 0
    self.mk4_disengage_frames = 0
    self.mk4_engage_request = False
    self.mk4_prev_cancel = 0
    self.mk4_prev_soft_down = False
    self.mk4_prev_gear_d = False
    self.mk4_engage_latch = False
    self.mk4_eps_lka_active = False
    # Haval H6 PHEV 2024 / MK3 (torque steering) state.
    self.mk3_steer_fault_counter = 0
    self.mk3_is_activation_lever_pulled = False
    self.mk3_prev_activation_lever_pulled = False
    self.mk3_main_on = False
    self.mk3_steer_and_ap_stalk_msg = {}
    self.mk3_eps_stock_values = {}
    self.mk3_camera_stock_values = {}
    self.mk3_longitudinal_stock_values = {}
    self.mk3_hud_stock_values = {}
    self.mk3_steer_stock_data = None
    self.mk3_steer_stock_ts = 0
    self.mk3_acc_stock_data = None
    self.mk3_acc_stock_ts = 0

  def update(self, can_parsers) -> tuple[structs.CarState, structs.CarStateSP]:
    cp = can_parsers[Bus.pt]
    cp_cam = can_parsers[Bus.cam]

    ret = structs.CarState()
    ret_sp = structs.CarStateSP()

    if self.CP.carFingerprint == CAR.GWM_HAVAL_DG:
      return self._update_dg(cp, cp_cam, ret, ret_sp)
    if self.CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV_2024:
      return self._update_h6(cp, cp_cam, ret, ret_sp)
    if self.CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV19_MK4:
      return self._update_mk4(cp, cp_cam, ret, ret_sp)

    # vehicle speed from the four wheel speeds (kph)
    ws = cp.vl["WHEEL_SPEEDS"]
    v_raw = (ws["FRONT_LEFT_WHEEL_SPEED"] + ws["FRONT_RIGHT_WHEEL_SPEED"] +
             ws["REAR_LEFT_WHEEL_SPEED"] + ws["REAR_RIGHT_WHEEL_SPEED"]) / 4.0
    ret.vEgoRaw = v_raw * CV.KPH_TO_MS
    ret.vEgo, ret.aEgo = self.update_speed_kf(ret.vEgoRaw)
    ret.standstill = v_raw == 0
    ret.wheelSpeeds.fl = ws["FRONT_LEFT_WHEEL_SPEED"] * CV.KPH_TO_MS
    ret.wheelSpeeds.fr = ws["FRONT_RIGHT_WHEEL_SPEED"] * CV.KPH_TO_MS
    ret.wheelSpeeds.rl = ws["REAR_LEFT_WHEEL_SPEED"] * CV.KPH_TO_MS
    ret.wheelSpeeds.rr = ws["REAR_RIGHT_WHEEL_SPEED"] * CV.KPH_TO_MS

    # steering
    stalk = cp.vl["STEER_AND_AP_STALK"]
    ret.steeringAngleDeg = stalk["STEERING_ANGLE"] * (-1 if stalk["STEERING_DIRECTION"] else 1)
    ret.steeringRateDeg = stalk["STEERING_RATE"] * (-1 if stalk["RATE_DIRECTION"] else 1)
    ret.steeringTorque = cp.vl["RX_STEER_RELATED"]["B_RX_DRIVER_TORQUE"]
    ret.steeringTorqueEps = cp.vl["RX_STEER_RELATED"]["B_RX_EPS_TORQUE"]
    ret.steeringPressed = self.update_steering_pressed(abs(ret.steeringTorque) >= CarControllerParams.STEER_THRESHOLD, 5)
    ret.steerFaultPermanent = cp.vl["RX_STEER_RELATED"]["EPS_FAULT_PERMANENT"] == 1

    # pedals
    overall = cp.vl["CAR_OVERALL_SIGNALS2"]
    ret.brakePressed = overall["BRAKE_PRESSED"] == 1
    ret.gasPressed = overall["GAS_POSITION"] > 0.0

    if self.CP.carFingerprint == CAR.GWM_HAVAL_RAPTOR_23_24:
      message, signal, gears = "CAR_OVERALL_SIGNALS", "DRIVE_MODE", RAPTOR_GEAR_MAP
    else:
      message, signal, gears = "GWM_TANK500_GEAR_MAIN", "GEAR_POSITION", GEAR_MAP
    ret.gearShifter = gears.get(cp.vl[message][signal], GearShifter.unknown) if cp.ts_nanos[message][signal] else GearShifter.unknown

    # cruise state (from the camera ACC message)
    acc = cp_cam.vl["ACC"]
    cruise_state = int(acc["CRUISE_STATE_2"])
    ret.cruiseState.enabled = cruise_state in CRUISE_ENABLED
    ret.cruiseState.available = ret.gearShifter == GearShifter.drive
    ret.cruiseState.speed = acc["ACC_SPEED_SELECTION"] * CV.KPH_TO_MS
    ret.cruiseState.standstill = ret.standstill and ret.cruiseState.enabled
    # NOTE: vCruise / vCruiseCluster (kph) are managed by card.py's VCruiseHelper
    # from cruiseState.speed (m/s); do not set them here.

    # body / lights (doorOpen considers all doors)
    lights = cp.vl["LIGHTS"]
    lamp_time=min(cp.ts_nanos['LIGHTS']['LEFT_TURN_SIGNAL'],cp.ts_nanos['LIGHTS']['RIGHT_TURN_SIGNAL'])
    lamp_now=cp._last_update_nanos
    self.turn_signal_pattern=self.signal_pattern.update(left=lights['LEFT_TURN_SIGNAL']==1,
      right=lights['RIGHT_TURN_SIGNAL']==1,now_ns=lamp_now,
      valid=lamp_time>0 and 0<=lamp_now-lamp_time<=300_000_000)
    ret.leftBlinker, ret.rightBlinker = self.update_blinker_from_lamp(
      50, lights["LEFT_TURN_SIGNAL"] == 1, lights["RIGHT_TURN_SIGNAL"] == 1)
    if self.CP.enableBsm:
      bsm = cp.vl["RADAR_BEHIND"]
      bsm_time = min(cp.ts_nanos["RADAR_BEHIND"]["BSM_LEFT"], cp.ts_nanos["RADAR_BEHIND"]["BSM_RIGHT"])
      chassis_time = cp.ts_nanos["WHEEL_SPEEDS"]["FRONT_LEFT_WHEEL_SPEED"]
      # Missing/stale optional BSM data must never be interpreted as clear.
      bsm_stale = bsm_time == 0 or chassis_time - bsm_time > 500_000_000
      ret.leftBlindspot = bsm_stale or bool(int(bsm["BSM_LEFT"]) & 1)
      ret.rightBlindspot = bsm_stale or bool(int(bsm["BSM_RIGHT"]) & 2)
    doors = cp.vl["DOOR_DRIVER"]
    ret.doorOpen = any(doors[k] == 1 for k in ("DOOR_DRIVER_OPEN", "DOOR_FRONT_RIGHT_OPEN",
                                               "DOOR_REAR_LEFT_OPEN", "DOOR_REAR_RIGHT_OPEN"))
    ret.seatbeltUnlatched = cp.vl["SEATBELT"]["SEAT_BELT_DRIVER_STATE"] == 1

    # cruise stalk buttons -> buttonEvents (engagement / set-speed / gap)
    enable_btn = int(stalk["AP_ENABLE_COMMAND"])
    cancel_btn = int(stalk["AP_CANCEL_COMMAND"])
    speed_up = int(stalk["AP_INCREASE_SPEED_COMMAND"])
    speed_down = int(stalk["AP_DECREASE_SPEED_COMMAND"])
    gap_up = int(stalk["AP_INCREASE_DISTANCE_COMMAND"])
    gap_down = int(stalk["AP_REDUCE_DISTANCE_COMMAND"])

    if cancel_btn or ret.brakePressed:
      self.ap_enable_armed = False
    elif enable_btn and not self.enable_btn_prev:
      self.ap_enable_armed = True

    # AP enable is momentary. Only a clean press/release may engage openpilot;
    # set-speed buttons remain speed adjustments and cannot arm control.
    self.ap_enable_release = bool(self.enable_btn_prev and not enable_btn and
                                  self.ap_enable_armed and not cancel_btn and not ret.brakePressed)
    if self.ap_enable_release:
      self.ap_enable_armed = False

    ret.buttonEvents = [
      *create_button_events(enable_btn, self.enable_btn_prev, {1: ButtonType.mainCruise}),
      *create_button_events(cancel_btn, self.cancel_btn_prev, {1: ButtonType.cancel}),
      *create_button_events(speed_up, self.speed_up_prev, {1: ButtonType.accelCruise}),
      *create_button_events(speed_down, self.speed_down_prev, {1: ButtonType.decelCruise}),
      *create_button_events(gap_up, self.gap_up_prev, {1: ButtonType.gapAdjustCruise}),
      *create_button_events(gap_down, self.gap_down_prev, {1: ButtonType.gapAdjustCruise}),
    ]
    self.enable_btn_prev = enable_btn
    self.cancel_btn_prev = cancel_btn
    self.speed_up_prev = speed_up
    self.speed_down_prev = speed_down
    self.gap_up_prev = gap_up
    self.gap_down_prev = gap_down

    ret.vehicleSensorsInvalid = False

    # stock camera / stalk samples preserved for the controller (LIVE_TAIL etc.)
    self.acc_stock_values = dict(cp_cam.vl["ACC_CMD"])
    self.steer_stock_values = dict(cp_cam.vl["STEER_CMD"])
    self.stalk_stock_values = dict(stalk) if cp.ts_nanos["STEER_AND_AP_STALK"]["COUNTER"] else {}
    self.acc_stock_data = cp_cam.message_states[0x143].last_data
    self.steer_stock_data = cp_cam.message_states[0x12B].last_data
    self.stalk_stock_data = cp.message_states[0x0A1].last_data
    self.acc_stock_timestamp = cp_cam.ts_nanos["ACC_CMD"]["COUNTER_BRAKE"]
    self.steer_stock_timestamp = cp_cam.ts_nanos["STEER_CMD"]["COUNTER"]
    self.eps_stock_timestamp = cp.ts_nanos["RX_STEER_RELATED"]["A_COUNTER"]
    self.eps_stock_data = cp.message_states[0x147].last_data
    self.acc_state_stock_data = cp_cam.message_states[0x2AB].last_data
    self.can_input_timestamp = max(cp._last_update_nanos, cp_cam._last_update_nanos)

    return ret, ret_sp

  def _update_dg(self, cp, cp_cam, ret, ret_sp):
    """Haval DG decode, fields from gwm_haval_dg.dbc (zgilot DG port)."""
    wf = cp.vl["DG_WHEEL_SPEED_FRONT"]
    wr = cp.vl["DG_WHEEL_SPEED_REAR"]
    v_raw = (wf["FRONT_LEFT_WHEEL_SPEED"] + wf["FRONT_RIGHT_WHEEL_SPEED"] +
             wr["REAR_LEFT_WHEEL_SPEED"] + wr["REAR_RIGHT_WHEEL_SPEED"]) / 4.0
    ret.vEgoRaw = v_raw * CV.KPH_TO_MS
    ret.vEgo, ret.aEgo = self.update_speed_kf(ret.vEgoRaw)
    ret.standstill = v_raw == 0
    ret.wheelSpeeds.fl = wf["FRONT_LEFT_WHEEL_SPEED"] * CV.KPH_TO_MS
    ret.wheelSpeeds.fr = wf["FRONT_RIGHT_WHEEL_SPEED"] * CV.KPH_TO_MS
    ret.wheelSpeeds.rl = wr["REAR_LEFT_WHEEL_SPEED"] * CV.KPH_TO_MS
    ret.wheelSpeeds.rr = wr["REAR_RIGHT_WHEEL_SPEED"] * CV.KPH_TO_MS

    stalk = cp.vl["STEER_AND_AP_STALK"]
    ret.steeringAngleDeg = stalk["STEERING_ANGLE"] * (-1 if stalk["STEERING_DIRECTION"] else 1)
    ret.steeringRateDeg = stalk["STEERING_RATE"] * (-1 if stalk["RATE_DIRECTION"] else 1)
    body = cp.vl["DG_BODY_STEER_162"]
    ret.steeringTorque = float(int(body["DRIVER_STEERING_TORQUE"]) // DG_DRIVER_TORQUE_COARSE)
    # DG has no separately verified EPS applied-torque feedback (0x245 is an
    # inertial dynamics frame, never republish it as motor torque).
    ret.steeringTorqueEps = 0.0
    ret.steeringPressed = self.update_steering_pressed(
      abs(ret.steeringTorque) >= DG_STEER_PRESSED_THRESHOLD, 5)

    # EPS LKA delivery status 2=inhibited, 3=permanently failed; steering angle
    # sensor status 1/2=temporary, 3=permanent (zpilot DG semantics). The
    # delivery status is only meaningful when EPS_LKA_TORQUE_DELIVERED_VALID is
    # set; startup frames carry VALID=0 with status bits 2/3 that must not latch
    # a fault (see DBC CM_ EPS_LKA_TORQUE_DELIVERED_VALID).
    delivered = int(body["EPS_LKA_TORQUE_DELIVERED_STATUS"])
    delivered_valid = bool(body["EPS_LKA_TORQUE_DELIVERED_VALID"])
    angle_status = int(stalk["STEERING_ANGLE_SENSOR_STATUS"])
    ret.steerFaultPermanent = (delivered_valid and delivered == 3) or angle_status == 3
    ret.steerFaultTemporary = (delivered_valid and delivered == 2) or angle_status in (1, 2)

    ret.brakePressed = int(cp.vl["DG_BRAKE_149"]["BRAKE_PEDAL_STATE_RAW"]) >= 6
    ret.gasPressed = bool(cp.vl["DG_POWERTRAIN_102"]["DRIVER_GAS_ACTIVE"])

    gear = int(cp.vl["DG_GEAR_221"]["GEAR_POSITION_RAW"])
    ret.gearShifter = (DG_GEAR_MAP.get(gear, GearShifter.unknown)
                       if cp.ts_nanos["DG_GEAR_221"]["GEAR_POSITION_RAW"] else GearShifter.unknown)

    acc = cp_cam.vl["ACC"]
    acc_mode = int(acc["ACC_MODE_STATE"])
    ret.cruiseState.enabled = acc_mode == DG_CRUISE_STATE_ACTIVE
    ret.cruiseState.available = ret.gearShifter in (GearShifter.drive, GearShifter.manumatic)
    # 0xFF is the OEM "no usable set speed" sentinel (see DBC comment); leaving
    # it as 255 kph would seed a ~70 m/s cruise target. Mirror zpilot: -1 = invalid.
    set_speed_kph = acc["ACC_SPEED_SELECTION"]
    ret.cruiseState.speed = -1.0 if set_speed_kph >= 255 else set_speed_kph * CV.KPH_TO_MS
    ret.cruiseState.standstill = ret.standstill and ret.cruiseState.enabled

    lights = cp.vl["LIGHTS"]
    lamp_time = min(cp.ts_nanos['LIGHTS']['LEFT_TURN_SIGNAL'], cp.ts_nanos['LIGHTS']['RIGHT_TURN_SIGNAL'])
    lamp_now = cp._last_update_nanos
    self.turn_signal_pattern = self.signal_pattern.update(left=lights['LEFT_TURN_SIGNAL'] == 1,
      right=lights['RIGHT_TURN_SIGNAL'] == 1, now_ns=lamp_now,
      valid=lamp_time > 0 and 0 <= lamp_now - lamp_time <= 300_000_000)
    ret.leftBlinker, ret.rightBlinker = self.update_blinker_from_lamp(
      50, lights["LEFT_TURN_SIGNAL"] == 1, lights["RIGHT_TURN_SIGNAL"] == 1)

    if self.CP.enableBsm:
      # DG 0x16F DG_ADAS_16F BSM fields; stale/missing data must never look clear.
      bsm = cp.vl["DG_ADAS_16F"]
      bsm_time = min(cp.ts_nanos["DG_ADAS_16F"]["BSM_LEFT"], cp.ts_nanos["DG_ADAS_16F"]["BSM_RIGHT"])
      chassis_time = cp.ts_nanos["DG_WHEEL_SPEED_FRONT"]["FRONT_LEFT_WHEEL_SPEED"]
      bsm_stale = bsm_time == 0 or chassis_time - bsm_time > 500_000_000
      ret.leftBlindspot = bsm_stale or bool(int(bsm["BSM_LEFT"]))
      ret.rightBlindspot = bsm_stale or bool(int(bsm["BSM_RIGHT"]))

    doors = cp.vl["DOOR_DRIVER"]
    ret.doorOpen = any(doors[k] == 1 for k in ("DOOR_DRIVER_OPEN", "DOOR_FRONT_RIGHT_OPEN",
                                               "DOOR_REAR_LEFT_OPEN", "DOOR_REAR_RIGHT_OPEN"))
    ret.seatbeltUnlatched = cp.vl["SEATBELT"]["SEAT_BELT_DRIVER_STATE"] == 1

    dynamics = cp.vl["DG_VEHICLE_DYNAMICS_245"]
    ret.yawRate = float(dynamics["VEHICLE_YAW_RATE"]) if dynamics["YAW_RATE_VALID"] else 0.0

    # DG names the AP enable press AP_ACTIVATE_COMMAND (same bit 47 as Tank's
    # AP_ENABLE_COMMAND), all other stalk fields share the Tank name.
    enable_btn = int(stalk["AP_ACTIVATE_COMMAND"])
    cancel_btn = int(stalk["AP_CANCEL_COMMAND"])
    speed_up = int(stalk["AP_INCREASE_SPEED_COMMAND"])
    speed_down = int(stalk["AP_DECREASE_SPEED_COMMAND"])
    gap_up = int(stalk["AP_INCREASE_DISTANCE_COMMAND"])
    gap_down = int(stalk["AP_REDUCE_DISTANCE_COMMAND"])

    if cancel_btn or ret.brakePressed:
      self.ap_enable_armed = False
    elif enable_btn and not self.enable_btn_prev:
      self.ap_enable_armed = True

    self.ap_enable_release = bool(self.enable_btn_prev and not enable_btn and
                                  self.ap_enable_armed and not cancel_btn and not ret.brakePressed)
    if self.ap_enable_release:
      self.ap_enable_armed = False

    ret.buttonEvents = [
      *create_button_events(enable_btn, self.enable_btn_prev, {1: ButtonType.mainCruise}),
      *create_button_events(cancel_btn, self.cancel_btn_prev, {1: ButtonType.cancel}),
      *create_button_events(speed_up, self.speed_up_prev, {1: ButtonType.accelCruise}),
      *create_button_events(speed_down, self.speed_down_prev, {1: ButtonType.decelCruise}),
      *create_button_events(gap_up, self.gap_up_prev, {1: ButtonType.gapAdjustCruise}),
      *create_button_events(gap_down, self.gap_down_prev, {1: ButtonType.gapAdjustCruise}),
    ]
    self.enable_btn_prev = enable_btn
    self.cancel_btn_prev = cancel_btn
    self.speed_up_prev = speed_up
    self.speed_down_prev = speed_down
    self.gap_up_prev = gap_up
    self.gap_down_prev = gap_down
    ret.vehicleSensorsInvalid = False

    self.acc_stock_values = dict(cp_cam.vl["ACC_CMD"])
    self.steer_stock_values = dict(cp_cam.vl["STEER_CMD"])
    self.stalk_stock_values = dict(stalk) if cp.ts_nanos["STEER_AND_AP_STALK"]["COUNTER"] else {}
    self.acc_stock_data = cp_cam.message_states[0x143].last_data
    self.steer_stock_data = cp_cam.message_states[0x12B].last_data
    self.stalk_stock_data = cp.message_states[0x0A1].last_data
    self.acc_stock_timestamp = cp_cam.ts_nanos["ACC_CMD"]["COUNTER_BRAKE"]
    self.steer_stock_timestamp = cp_cam.ts_nanos["STEER_CMD"]["COUNTER"]
    self.eps_stock_timestamp = cp.ts_nanos["DG_BODY_STEER_162"]["COUNTER"]
    self.eps_stock_data = cp.message_states[0x162].last_data
    self.acc_state_stock_data = cp_cam.message_states[0x2AB].last_data
    self.can_input_timestamp = max(cp._last_update_nanos, cp_cam._last_update_nanos)
    return ret, ret_sp

  def _update_h6(self, cp, cp_cam, ret, ret_sp):
    """Haval H6 PHEV 2024 on Sato's matured MK3 DBC (torque steering port)."""
    self.mk3_steer_and_ap_stalk_msg = dict(cp.vl["STEER_AND_AP_STALK"])
    self.mk3_eps_stock_values = dict(cp.vl["RX_STEER_RELATED"])
    self.mk3_camera_stock_values = dict(cp_cam.vl["STEER_CMD"])
    self.mk3_longitudinal_stock_values = dict(cp_cam.vl["ACC_CMD"])
    self.mk3_hud_stock_values = dict(cp_cam.vl["LATERAL_STATE"])
    # Raw camera templates + receive time so the controller can refuse to keep
    # composing from a stale template after the camera bus goes silent.
    self.mk3_steer_stock_data = cp_cam.message_states[0x12B].last_data
    self.mk3_steer_stock_ts = cp_cam.ts_nanos["STEER_CMD"]["COUNTER"]
    self.mk3_acc_stock_data = cp_cam.message_states[0x143].last_data
    self.mk3_acc_stock_ts = cp_cam.ts_nanos["ACC_CMD"]["COUNTER_BRAKE"]

    self.parse_wheel_speeds(ret,
      cp.vl["WHEEL_SPEEDS"]["FRONT_LEFT_WHEEL_SPEED"],
      cp.vl["WHEEL_SPEEDS"]["FRONT_RIGHT_WHEEL_SPEED"],
      cp.vl["WHEEL_SPEEDS"]["REAR_LEFT_WHEEL_SPEED"],
      cp.vl["WHEEL_SPEEDS"]["REAR_RIGHT_WHEEL_SPEED"],
    )
    ret.standstill = abs(ret.vEgoRaw) < 1e-3

    # ACC.CRUISE_STATE_2: 0=fault (only), 1=inactive, 2=available, 3=active.
    ret.accFaulted = bool(cp_cam.vl["ACC"]["CRUISE_STATE_2"] == 0)
    ret.cruiseState.speed = cp_cam.vl["ACC"]["ACC_SPEED_SELECTION"] * CV.KPH_TO_MS
    if not self.CP.openpilotLongitudinalControl:
      ret.cruiseState.speed = -1

    overall = cp.vl["CAR_OVERALL_SIGNALS2"]
    ret.gasPressed = overall["GAS_POSITION"] > 0
    ret.brakePressed = cp.vl["BRAKE2"]["PEDAL_BRAKE_PRESSED"] != 0

    drive_mode = int(cp.vl["CAR_OVERALL_SIGNALS"]["DRIVE_MODE"])
    ret.parkingBrake = drive_mode == 0
    ret.gearShifter = GearShifter.drive if drive_mode == 1 else \
                      GearShifter.neutral if drive_mode == 2 else \
                      GearShifter.reverse if drive_mode == 3 else \
                      GearShifter.park

    stalk = cp.vl["STEER_AND_AP_STALK"]
    ret.steeringAngleDeg = stalk["STEERING_ANGLE"] * (-1 if stalk["STEERING_DIRECTION"] else 1)
    ret.steeringRateDeg = stalk["STEERING_RATE"] * (-1 if (stalk["RATE_DIRECTION"] > 0) else 1)
    self.mk3_steer_fault_counter = (self.mk3_steer_fault_counter + 1) if \
      (cp.vl["RX_STEER_RELATED"]["EPS_FAULT_PERMANENT"] == 1) else 0
    # The MK3 EPS_FAULT_PERMANENT bit toggles spuriously; a sustained fault is
    # debounced into steerFaultTemporary, whose soft-disable still disengages
    # lateral control. We deliberately do not assert steerFaultPermanent from
    # this noisy bit (it would latch false permanent faults); revisit only with
    # a verified reliable permanent-fault indicator.
    ret.steerFaultTemporary = self.mk3_steer_fault_counter > 100
    ret.steerFaultPermanent = False

    ret.steeringTorque = cp.vl["RX_STEER_RELATED"]["B_RX_DRIVER_TORQUE"]
    ret.steeringTorqueEps = cp.vl["RX_STEER_RELATED"]["B_RX_EPS_TORQUE"]
    ret.steeringPressed = abs(ret.steeringTorque) > 50

    doors = cp.vl["DOOR_DRIVER"]
    ret.doorOpen = any([doors["DOOR_REAR_RIGHT_OPEN"], doors["DOOR_FRONT_RIGHT_OPEN"],
                        doors["DOOR_REAR_LEFT_OPEN"], doors["DOOR_DRIVER_OPEN"]])
    ret.seatbeltUnlatched = bool(cp.vl["SEATBELT"]["SEAT_BELT_DRIVER_STATE"])
    ret.leftBlinker, ret.rightBlinker = self.update_blinker_from_lamp(
      50, cp.vl["LIGHTS"]["LEFT_TURN_SIGNAL"], cp.vl["LIGHTS"]["RIGHT_TURN_SIGNAL"])
    if self.CP.enableBsm:
      ret.leftBlindspot = bool(cp.vl["RADAR_BEHIND"]["BSM_LEFT"] > 0)
      ret.rightBlindspot = bool(cp.vl["RADAR_BEHIND"]["BSM_RIGHT"] > 0)

    cancel = bool(stalk["AP_CANCEL_COMMAND"])
    if cancel or ret.brakePressed:
      self.mk3_main_on = False

    # MK3: pcmCruise=True, engage latch off AP_ENABLE's falling edge.
    self.mk3_is_activation_lever_pulled = bool(stalk["AP_ENABLE_COMMAND"])
    if not self.mk3_is_activation_lever_pulled and self.mk3_prev_activation_lever_pulled and not self.mk3_main_on:
      self.mk3_main_on = True
    self.mk3_prev_activation_lever_pulled = self.mk3_is_activation_lever_pulled
    ret.cruiseState.available = self.mk3_main_on
    ret.cruiseState.enabled = self.mk3_main_on
    self.can_input_timestamp = max(cp._last_update_nanos, cp_cam._last_update_nanos)
    return ret, ret_sp

  def _update_mk4(self, cp, cp_cam, ret, ret_sp):
    """Haval H6 PHEV19 MK4 angle-steering CarState (Sato 310fc59d5 port)."""
    self.parse_wheel_speeds(ret,
      cp.vl['WHEEL_SPEEDS']['WHEEL_SPEED_FL'],
      cp.vl['WHEEL_SPEEDS']['WHEEL_SPEED_FR'],
      cp.vl['WHEEL_SPEEDS']['WHEEL_SPEED_RL'],
      cp.vl['WHEEL_SPEEDS']['WHEEL_SPEED_RR'],
    )
    ret.standstill = ret.vEgoRaw < 0.01
    ret.wheelSpeeds.fl = cp.vl['WHEEL_SPEEDS']['WHEEL_SPEED_FL'] * CV.KPH_TO_MS
    ret.wheelSpeeds.fr = cp.vl['WHEEL_SPEEDS']['WHEEL_SPEED_FR'] * CV.KPH_TO_MS
    ret.wheelSpeeds.rl = cp.vl['WHEEL_SPEEDS']['WHEEL_SPEED_RL'] * CV.KPH_TO_MS
    ret.wheelSpeeds.rr = cp.vl['WHEEL_SPEEDS']['WHEEL_SPEED_RR'] * CV.KPH_TO_MS

    # angle/rate are magnitudes with separate direction bits (1=right/CW);
    # openpilot is positive-left.
    angle = cp.vl['STEER_ANGLE']['STEERING_ANGLE']
    ret.steeringAngleDeg = angle * (-1.0 if cp.vl['STEER_ANGLE']['STEERING_DIRECTION'] else 1.0)
    rate = cp.vl['STEER_ANGLE']['STEERING_RATE']
    ret.steeringRateDeg = rate * (-1.0 if cp.vl['STEER_ANGLE']['RATE_DIRECTION'] > 0 else 1.0)
    ret.steeringTorque = cp.vl['STEER_TORQUE']['DRIVER_TORQUE']
    ret.steeringTorqueEps = ret.steeringTorque
    ret.steeringPressed = self.update_steering_pressed(
      abs(ret.steeringTorque) > MK4_STEER_DRIVER_ALLOWANCE, 5)
    # EPS_FAULT_PERMANENT toggles spuriously on this platform: debounce ~1 s
    # into steerFaultTemporary (soft-disable still disengages). We deliberately
    # do not assert steerFaultPermanent from this noisy bit; revisit only with a
    # verified reliable permanent-fault indicator.
    self.mk4_eps_fault_frames = (self.mk4_eps_fault_frames + 1) if \
      cp.vl['STEER_TORQUE']['EPS_FAULT_PERMANENT'] else 0
    ret.steerFaultPermanent = False
    ret.steerFaultTemporary = self.mk4_eps_fault_frames > MK4_EPS_FAULT_FRAMES

    self.mk4_disengage_frames = (self.mk4_disengage_frames + 1) if \
      abs(ret.steeringTorque) > MK4_DISENGAGE_TORQUE else 0
    ret.steeringDisengage = self.mk4_disengage_frames >= MK4_DISENGAGE_FRAMES
    self.mk4_eps_lka_active = cp_cam.vl['LATERAL_STATE']['LKAS_STATE'] == 5

    ret.gearShifter = MK4_GEAR_MAP.get(int(cp.vl['GEAR']['GEAR_REAL']), GearShifter.unknown)
    ret.gasPressed = cp.vl['GAS']['GAS_USER'] > 0.
    ret.brakePressed = bool(cp.vl['BRAKE']['BRAKE_PRESSED'])

    ret.cruiseState.enabled = bool(cp_cam.vl['ACC']['CRUISE_ENGAGED'])
    ret.cruiseState.available = True

    # openpilot engagement: soft-down on the gear stalk (stock ACC ignores it).
    soft_down = bool(cp.vl['GEAR_STALK']['STALK_DOWN']) and not bool(cp.vl['GEAR_STALK']['STALK_FURTHER'])
    gear_d = ret.gearShifter == GearShifter.drive and self.mk4_prev_gear_d
    rising = soft_down and not self.mk4_prev_soft_down
    if rising:
      self.mk4_engage_latch = gear_d and abs(ret.vEgoRaw) > 0.5
    self.mk4_engage_request = bool(rising and self.mk4_engage_latch and not ret.brakePressed)
    self.mk4_prev_soft_down = soft_down
    self.mk4_prev_gear_d = ret.gearShifter == GearShifter.drive

    cancel = int(bool(cp.vl['STEER_ANGLE']['AP_CANCEL_COMMAND']))
    ret.buttonEvents = create_button_events(cancel, self.mk4_prev_cancel, {1: ButtonType.cancel})
    self.mk4_prev_cancel = cancel

    ret.cruiseState.standstill = ret.standstill and ret.cruiseState.enabled
    ret.cruiseState.speed = cp_cam.vl['ACC']['ACC_SPEED_SELECTION'] * CV.KPH_TO_MS

    ret.leftBlinker, ret.rightBlinker = self.update_blinker_from_lamp(
      50, cp.vl['LIGHTS']['LEFT_TURN'], cp.vl['LIGHTS']['RIGHT_TURN'])
    ret.seatbeltUnlatched = bool(cp.vl['SEATBELT']['DRIVER_SEATBELT'])
    ret.doorOpen = bool(cp.vl['DOORS']['DRIVER_DOOR'])
    self.can_input_timestamp = max(cp._last_update_nanos, cp_cam._last_update_nanos)
    return ret, ret_sp

  def update_button_enable(self, buttonEvents):
    if self.CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV19_MK4:
      return self.mk4_engage_request
    enabled = self.ap_enable_release
    self.ap_enable_release = False
    return enabled

  @staticmethod
  def get_can_parsers(CP, CP_SP):
    if CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV19_MK4:
      dbc = DBC[CP.carFingerprint][Bus.pt]
      return {
        Bus.pt: CANParser(dbc, [], CanBus.main),
        Bus.cam: CANParser(dbc, [], CanBus.camera),
      }
    if CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV_2024:
      # MK3 DBC (Sato): let the parser learn the measured rates (same as Sato).
      dbc = DBC[CP.carFingerprint][Bus.pt]
      return {
        Bus.pt: CANParser(dbc, [], CanBus.main),
        Bus.cam: CANParser(dbc, [], CanBus.camera),
      }
    if CP.carFingerprint == CAR.GWM_HAVAL_DG:
      pt_messages = [("STEER_AND_AP_STALK", 100), ("DG_WHEEL_SPEED_FRONT", 50), ("DG_WHEEL_SPEED_REAR", 50),
                     ("DG_BODY_STEER_162", 50), ("DG_BRAKE_149", 50), ("DG_POWERTRAIN_102", 50),
                     ("DG_GEAR_221", 50), ("DG_EPS_STATUS_168", 50),
                     ("DG_VEHICLE_DYNAMICS_245", float("nan")),
                     ("LIGHTS", float("nan")), ("DOOR_DRIVER", float("nan")), ("SEATBELT", float("nan"))]
      if CP.enableBsm:
        pt_messages.append(("DG_ADAS_16F", float("nan")))
      cam_messages = [("ACC", float("nan")), ("ACC_CMD", float("nan")),
                      ("STEER_CMD", float("nan")), ("LATERAL_STATE", float("nan"))]
      dbc = DBC[CP.carFingerprint][Bus.pt]
      return {
        Bus.pt: CANParser(dbc, pt_messages, CanBus.main),
        Bus.cam: CANParser(dbc, cam_messages, CanBus.camera),
      }
    pt_messages = [("CAR_OVERALL_SIGNALS2", 100), ("STEER_AND_AP_STALK", 100),
                   ("WHEEL_SPEEDS", 50), ("RX_STEER_RELATED", 50),
                   ("LIGHTS", 20), ("DOOR_DRIVER", 20), ("SEATBELT", 2)]
    if CP.carFingerprint == CAR.GWM_HAVAL_RAPTOR_23_24:
      pt_messages.append(("CAR_OVERALL_SIGNALS", 50))
    else:
      pt_messages.append(("GWM_TANK500_GEAR_MAIN", 20))
    if CP.enableBsm:
      # This optional body signal is independent of the chassis control streams.
      pt_messages.append(("RADAR_BEHIND", float("nan")))
    cam_messages = [("ACC", 10), ("ACC_CMD", 50), ("STEER_CMD", 50), ("LATERAL_STATE", 20)]
    dbc = DBC[CP.carFingerprint][Bus.pt]
    return {
      Bus.pt: CANParser(dbc, pt_messages, CanBus.main),
      Bus.cam: CANParser(dbc, cam_messages, CanBus.camera),
    }
