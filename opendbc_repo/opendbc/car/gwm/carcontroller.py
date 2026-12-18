# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

"""GWM longitudinal, lateral and cruise button control."""
import math
import numpy as np
from opendbc.can import CANPacker
from opendbc.can.parser import get_raw_value
from opendbc.car import ACCELERATION_DUE_TO_GRAVITY, Bus, structs
from opendbc.car.gwm import gwmcan
from opendbc.car.gwm.grade_request import grade_extra_pct
from opendbc.car.gwm.protocol import ProtocolRecorder, TemplateFreshness, raptor_neutral_torque
from opendbc.car.gwm.values import CAR, CarControllerParams, CanBus, GwmSafetyFlags
from opendbc.car.interfaces import CarControllerBase
from opendbc.car.lateral import apply_driver_steer_torque_limits, apply_meas_steer_torque_limits, apply_steer_angle_limits_vm
from opendbc.car.vehicle_model import VehicleModel

LongCtrlState = structs.CarControl.Actuators.LongControlState


class CarController(CarControllerBase):
  def __init__(self, dbc_names, CP, CP_SP):
    super().__init__(dbc_names, CP, CP_SP)
    self.packer = CANPacker(dbc_names[Bus.pt])
    self.params = CarControllerParams(CP)
    self.CAN = CanBus
    self.is_dg = CP.carFingerprint == CAR.GWM_HAVAL_DG
    self.is_mk4 = CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV19_MK4
    self.is_mk3 = CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV_2024
    self.mk3_accel = 0.0
    if self.is_mk3:
      # Refuse to keep composing from a stale camera template after camera loss.
      self.mk3_steer_template_guard = TemplateFreshness()
      self.mk3_acc_template_guard = TemplateFreshness()
    if self.is_mk4:
      from opendbc.car.gwm.interface import CarInterface
      self.VM = VehicleModel(CarInterface.get_non_essential_params("GWM_HAVAL_H6_PHEV19_MK4"))
      self.apply_angle_last = 0.0
      self.mk4_override_active = False
      self.mk4_override_counter = 0
      self.mk4_override_hold = 0
      self.mk4_braking = False
      # Refuse to re-send a stale camera template after the camera bus goes
      # silent (same 100 ms boundary the Tank/Raptor/DG path uses).
      self.mk4_steer_template_guard = TemplateFreshness()
      self.mk4_acc_template_guard = TemplateFreshness()
    self.long_state_owner = bool(CP.openpilotLongitudinalControl and CP.safetyConfigs and
                                 (CP.safetyConfigs[-1].safetyParam & GwmSafetyFlags.LONG_STATE_OWNER.value))

    self.long_counter = 0
    self.long_was_active = False
    self.steer_counter = 0
    self.steer_counter_x34 = 0
    self.dg_brake_mode = False
    self.steer_was_active = False
    self.apply_torque_last = 0
    self.accel_last = 0.0
    self.gas_last = 0.0
    self.brake_last = 0.0
    self.protocol_recorder = ProtocolRecorder()
    self.last_sent_acc = b''
    self.last_sent_steer = b''
    self.acc_template_guard = TemplateFreshness()
    self.steer_template_guard = TemplateFreshness()
    # DG's EPS/steer feedback frame (0x162 DG_BODY_STEER_162) is 8 bytes;
    # Tank/Raptor used the 64-byte RX_STEER_RELATED template.
    self.eps_template_guard = TemplateFreshness(8 if self.is_dg else 64)

  def update(self, CC: structs.CarControl, CC_SP: structs.CarControlSP, CS, now_nanos: int):
    if self.is_mk3:
      return self._update_mk3(CC, CC_SP, CS, now_nanos)
    if self.is_mk4:
      return self._update_mk4(CC, CC_SP, CS, now_nanos)
    can_sends = []

    # stock camera frames to preserve LIVE_TAIL / pass-through bytes
    stock_acc = dict(getattr(CS, "acc_stock_values", {}))
    stock_steer = dict(getattr(CS, "steer_stock_values", {}))

    actuators = CC.actuators
    stock_holds_control = (stock_acc.get("BRAKE_OR_GAS_REQ"), stock_acc.get("LONG_STATE")) in self.params.STOCK_LONG_STATES
    # The AP stalk engages host control independently of factory ACC. Accelerator
    # input overrides longitudinal control only; braking still releases both axes.
    controls_available = not CS.out.brakePressed and CS.out.canValid
    engaged = CC.enabled and controls_available
    acc_fresh = self.acc_template_guard.update(CS.acc_stock_data, CS.acc_stock_timestamp, CS.can_input_timestamp, now_nanos)
    steer_fresh = self.steer_template_guard.update(CS.steer_stock_data, CS.steer_stock_timestamp, CS.can_input_timestamp, now_nanos)
    eps_fresh = self.eps_template_guard.update(CS.eps_stock_data, CS.eps_stock_timestamp, CS.can_input_timestamp, now_nanos)
    # V3.2.6 test mode: when Panda is configured for host state ownership, OP
    # remains the longitudinal authority through OEM launch/hold state codes.
    # Panda still validates the command, pedals, limits, and control permission.
    long_active = (self.CP.openpilotLongitudinalControl and engaged and CC.longActive and
                   not CS.out.gasPressed and not CS.out.steerFaultPermanent and acc_fresh and
                   (self.long_state_owner or not stock_holds_control))
    # card can see the new CAN fault before controlsd's next carControl update.
    # Do not actuate an older latActive request through that race window.
    # DG's EPS accepts torque at zero speed (steerAtStandstill=True, zpilot
    # parity) so it must not be locked out in creep/stop-and-go; Tank/Raptor
    # keep the low-speed lockout.
    steer_speed_ok = self.is_dg or (not CS.out.standstill and math.isfinite(CS.out.vEgo) and CS.out.vEgo > .3001)
    lat_active = (engaged and CC.latActive and steer_fresh and eps_fresh and
                  not CS.out.steerFaultPermanent and not CS.out.steerFaultTemporary and steer_speed_ok)
    raptor_longitudinal = self.packer.dbc.name == gwmcan.RAPTOR_DBC_NAME

    # ---- longitudinal (ACC_CMD, 50 Hz) ----
    if self.frame % self.params.STEER_STEP == 0:
      accel = float(actuators.accel) if long_active else 0.0
      accel = max(self.params.ACCEL_MIN, min(self.params.ACCEL_MAX, accel))
      stopping = actuators.longControlState == LongCtrlState.stopping
      release_long = (self.long_was_active and controls_available and
                      not stock_holds_control and not raptor_longitudinal)
      if acc_fresh and (long_active or release_long):
        if not self.long_was_active and "COUNTER_BRAKE" in stock_acc:
          self.long_counter = (int(stock_acc["COUNTER_BRAKE"]) + 1) % gwmcan.COUNTER_MOD
        if self.is_dg:
          if long_active:
            self.dg_brake_mode = gwmcan.dg_brake_mode_for_accel(accel, CS.out.vEgo, self.dg_brake_mode)
            standstill_hold = bool(stopping and CS.out.standstill)
            approach_stop_hold = bool(stopping and not CS.out.standstill)
          else:
            self.dg_brake_mode = False
            standstill_hold = approach_stop_hold = False
          command = gwmcan.create_dg_acc_command(
            self.packer, self.CAN, stock_acc, accel, long_active, self.long_counter,
            brake_mode=self.dg_brake_mode, standstill_hold=standstill_hold,
            approach_stop_hold=approach_stop_hold, v_ego=CS.out.vEgo)
          self.last_sent_acc = command[1]
          self.gas_last = max(0.0, accel) if long_active else 0.0
          self.brake_last = max(0.0, -accel) if long_active else 0.0
        else:
          command = gwmcan.create_longitudinal_command(
            self.packer, self.CAN, stock_acc, self.long_counter,
            accel, long_active, stopping and long_active, self.params, base=CS.acc_stock_data,
            gas_extra_pct=grade_extra_pct(CC_SP,now_nanos,active=long_active and raptor_longitudinal and not CS.out.standstill,
              speed=CS.out.vEgo,accel=accel,stopping=stopping))
          self.last_sent_acc = command[1]
          signals = self.packer.dbc.addr_to_msg[command[0]].sigs
          gas, brake = signals["GAS_CMD"], signals["BRAKE_CMD"]
          self.gas_last = max(0.0, (get_raw_value(command[1], gas) * gas.factor + gas.offset) / 100)
          self.brake_last = max(0.0, -(get_raw_value(command[1], brake) * brake.factor + brake.offset) / 100)
        can_sends.append(command)
        self.long_counter = (self.long_counter + 1) % gwmcan.COUNTER_MOD
      else:
        self.gas_last = self.brake_last = 0.0
      self.long_was_active = long_active
      self.accel_last = accel

    # ---- lateral (STEER_CMD, 50 Hz) ----
    if self.frame % self.params.STEER_STEP == 0:
      if lat_active:
        apply_torque = int(round(float(actuators.torque) * self.params.STEER_MAX))
        apply_torque = apply_driver_steer_torque_limits(
          apply_torque, self.apply_torque_last, CS.out.steeringTorque, self.params)
        if raptor_longitudinal:
          apply_torque = raptor_neutral_torque(apply_torque, self.apply_torque_last, self.params)
      else:
        apply_torque = 0
      if steer_fresh and (lat_active or (self.steer_was_active and controls_available)):
        if not self.steer_was_active and "COUNTER" in stock_steer:
          self.steer_counter = (int(stock_steer["COUNTER"]) + 1) % gwmcan.COUNTER_MOD
        if self.is_dg:
          if not self.steer_was_active and "COUNTER_X34" in stock_steer:
            self.steer_counter_x34 = (int(stock_steer["COUNTER_X34"]) + 1) % gwmcan.COUNTER_MOD
          command = gwmcan.create_dg_steer_command(
            self.packer, self.CAN, stock_steer, self.steer_counter, self.steer_counter_x34,
            apply_torque, lat_active)
          self.steer_counter_x34 = (self.steer_counter_x34 + 1) % gwmcan.COUNTER_MOD
        else:
          command = gwmcan.create_steer_command(
            self.packer, self.CAN, stock_steer, self.steer_counter,
            apply_torque, lat_active, base=CS.steer_stock_data)
        can_sends.append(command)
        self.last_sent_steer = command[1]
        self.steer_counter = (self.steer_counter + 1) % gwmcan.COUNTER_MOD
      self.steer_was_active = lat_active
      self.apply_torque_last = apply_torque

    # ---- cruise stalk buttons (20 Hz) ----
    if self.frame % self.params.BUTTONS_STEP == 0:
      stock_stalk = dict(getattr(CS, "stalk_stock_values", {}))
      cancel = CC.cruiseControl.cancel
      # In host-owner mode, OP's longitudinal controller issues the launch
      # request. Do not ask the factory camera to resume its ACC state machine.
      resume = CC.cruiseControl.resume and not self.long_state_owner
      if (cancel or resume) and stock_stalk:
        counter = (int(stock_stalk["COUNTER"]) + 1) % gwmcan.COUNTER_MOD
        if self.is_dg:
          can_sends.append(gwmcan.create_dg_buttons_command(
            self.packer, self.CAN, stock_stalk, counter,
            cancel=cancel, resume=resume, base=CS.stalk_stock_data))
        else:
          can_sends.append(gwmcan.create_buttons_command(
            self.packer, self.CAN, stock_stalk, counter,
            cancel=cancel, resume=resume, base=CS.stalk_stock_data))

    self.protocol_recorder.update(dict(
      mono_ns=now_nanos, host_enabled=bool(CC.enabled), factory_acc=bool(CS.out.cruiseState.enabled),
      eps_fault=bool(CS.out.steerFaultPermanent), eps_temporary=bool(CS.out.steerFaultTemporary),
      lat_requested=bool(CC.latActive), long_requested=bool(CC.longActive),
      lat_output_active=bool(lat_active), long_output_active=bool(long_active),
      input_inhibited=not controls_available or not acc_fresh or not steer_fresh or not eps_fresh,
      can_valid=bool(CS.out.canValid), brake=bool(CS.out.brakePressed), gas=bool(CS.out.gasPressed),
      speed=float(CS.out.vEgo), driver_torque=float(CS.out.steeringTorque), torque=self.apply_torque_last,
      acc_timestamp=CS.acc_stock_timestamp, steer_timestamp=CS.steer_stock_timestamp,
      eps_timestamp=CS.eps_stock_timestamp, can_input_timestamp=CS.can_input_timestamp,
      eps=(CS.eps_stock_data or b'').hex(), factory_acc_frame=(CS.acc_state_stock_data or b'').hex(),
      camera_acc=(CS.acc_stock_data or b'').hex(), camera_steer=(CS.steer_stock_data or b'').hex(),
      last_tx_acc=self.last_sent_acc.hex(), last_tx_steer=self.last_sent_steer.hex()))
    self.frame += 1

    new_actuators = structs.CarControl.Actuators()
    new_actuators.accel = self.accel_last
    new_actuators.gas = self.gas_last
    new_actuators.brake = self.brake_last
    new_actuators.torque = self.apply_torque_last / float(self.params.STEER_MAX)
    new_actuators.torqueOutputCan = self.apply_torque_last
    new_actuators.longControlState = actuators.longControlState
    return new_actuators, can_sends

  def _update_mk4(self, CC, CC_SP, CS, now_nanos):
    """Haval H6 PHEV19 MK4: angle steering via STEER_CMD patch (Sato 310fc59d5)."""
    can_sends = []
    P = self.params

    # Driver override: STOP COMMANDING on sustained driver torque (Tesla-like).
    tq = abs(CS.out.steeringTorque)
    if tq > P.OVERRIDE_TORQUE:
      self.mk4_override_counter = min(P.OVERRIDE_FRAMES, self.mk4_override_counter + 1)
    else:
      self.mk4_override_counter = max(0, self.mk4_override_counter - 1)
    if self.mk4_override_active:
      self.mk4_override_hold = max(0, self.mk4_override_hold - 1)
      if self.mk4_override_counter <= 0 and self.mk4_override_hold <= 0:
        self.mk4_override_active = False
    elif self.mk4_override_counter >= P.OVERRIDE_FRAMES:
      self.mk4_override_active = True
      self.mk4_override_hold = P.OVERRIDE_HOLD_FRAMES

    lat_active = CC.latActive and not self.mk4_override_active

    # Camera-template freshness: never patch/re-send a stale stock frame.
    steer_fresh = self.mk4_steer_template_guard.update(
      CS.mk4_stock_steer_cmd, CS.mk4_stock_steer_ts, CS.can_input_timestamp, now_nanos)
    acc_fresh = self.mk4_acc_template_guard.update(
      CS.mk4_stock_acc_cmd, CS.mk4_stock_acc_ts, CS.can_input_timestamp, now_nanos)
    lat_active = lat_active and steer_fresh

    if self.frame % P.STEER_STEP == 0:
      apply_angle = apply_steer_angle_limits_vm(
        CC.actuators.steeringAngleDeg, self.apply_angle_last, CS.out.vEgoRaw,
        CS.out.steeringAngleDeg, lat_active, P, self.VM)
      if lat_active:
        apply_angle = float(np.clip(apply_angle,
                                    CS.out.steeringAngleDeg - P.MAX_ANGLE_ERROR,
                                    CS.out.steeringAngleDeg + P.MAX_ANGLE_ERROR))
      if steer_fresh and CS.mk4_stock_steer_cmd is not None:
        frame = gwmcan.create_mk4_steer_command(CS.mk4_stock_steer_cmd, apply_angle, lat_active)
        can_sends.append((0x12B, frame, self.CAN.main))
      self.apply_angle_last = apply_angle

    if self.CP.openpilotLongitudinalControl and self.frame % P.STEER_STEP == 0:
      accel = float(np.clip(CC.actuators.accel, P.ACCEL_MIN, P.ACCEL_MAX))
      grade_accel = 0.0
      if len(CC.orientationNED) == 3:
        grade_accel = math.sin(CC.orientationNED[1]) * ACCELERATION_DUE_TO_GRAVITY
      demand = accel + grade_accel

      if self.mk4_braking and demand > P.RESUME_GAS_ACCEL:
        self.mk4_braking = False
      elif not self.mk4_braking and demand < P.LIFT_OFF_ACCEL:
        self.mk4_braking = True

      if not CC.longActive:
        gas_raw, brake_mag, self.mk4_braking = 0, 0, False
      elif self.mk4_braking:
        gas_raw = 0
        brake_mag = int(round(P.BRAKE_BASE - P.BRAKE_PER_ACCEL * accel - P.BRAKE_PER_SPEED * CS.out.vEgo))
        brake_mag = max(0, min(P.BRAKE_MAG_MAX, brake_mag))
      else:
        brake_mag = 0
        gas_raw = int(round(P.GAS_BASE + P.GAS_PER_ACCEL * demand + P.GAS_PER_SPEED * CS.out.vEgo))
        gas_raw = max(0, min(P.GAS_RAW_MAX, gas_raw))

      if acc_fresh and CS.mk4_stock_acc_cmd is not None:
        frame = gwmcan.create_mk4_longitudinal_command(
          CS.mk4_stock_acc_cmd, gas_raw, brake_mag, self.mk4_braking, CC.longActive)
        can_sends.append((0x143, frame, self.CAN.main))

    # capnp structs here are builders without as_builder(); build an Actuators.
    new_actuators = structs.CarControl.Actuators()
    new_actuators.steeringAngleDeg = self.apply_angle_last
    new_actuators.accel = float(CC.actuators.accel)
    new_actuators.longControlState = CC.actuators.longControlState
    self.frame += 1
    return new_actuators, can_sends

  def _update_mk3(self, CC, CC_SP, CS, now_nanos):
    """Haval H6 PHEV 2024 MK3 torque-steering port (Sato pre-MK4 43002b0d^)."""
    can_sends = []
    actuators = CC.actuators
    # Camera-template freshness: never keep composing from a stale template.
    steer_fresh = self.mk3_steer_template_guard.update(
      CS.mk3_steer_stock_data, CS.mk3_steer_stock_ts, CS.can_input_timestamp, now_nanos)
    acc_fresh = self.mk3_acc_template_guard.update(
      CS.mk3_acc_stock_data, CS.mk3_acc_stock_ts, CS.can_input_timestamp, now_nanos)
    lat_active = CC.latActive and abs(CS.out.steeringTorque) < self.params.OVERRIDE_TORQUE and steer_fresh

    if CC.cruiseControl.cancel:
      counter = (CS.mk3_steer_and_ap_stalk_msg["COUNTER"] + 1) % gwmcan.MK3_COUNTER_MOD
      can_sends.append(gwmcan.create_mk3_buttons_command(
        self.packer, self.CAN, counter, CS.mk3_steer_and_ap_stalk_msg, cancel_command=True))

    if self.frame % 2 == 0:  # 50 Hz
      new_torque = int(round(actuators.torque * self.params.STEER_MAX))
      apply_torque = apply_meas_steer_torque_limits(
        new_torque, self.apply_torque_last, CS.out.steeringTorqueEps, self.params)
      # MK3 EPS refuses a sustained +/-1-count command (observed on the Sato
      # capture); step over it to +/-2. Kept within the limiter envelope above.
      if abs(apply_torque) == 1:
        apply_torque = apply_torque * 2
      if not lat_active:
        apply_torque = 0
      if steer_fresh:
        can_sends.append(gwmcan.create_mk3_steer_command(
          self.packer, self.CAN, CS.mk3_camera_stock_values, apply_torque, lat_active))
      self.apply_torque_last = apply_torque

      # Simulated driver torque for the EPS "wheel touch" frame: the MK3 EPS
      # expects roughly twice the commanded assist torque (Sato calibration).
      ea_simulated_torque = float(np.clip(apply_torque * 2, -self.params.STEER_MAX, self.params.STEER_MAX))
      if abs(CS.out.steeringTorque) > abs(ea_simulated_torque):
        ea_simulated_torque = CS.out.steeringTorque
      if steer_fresh:
        can_sends.append(gwmcan.create_mk3_wheel_touch(
          self.packer, self.CAN, CS.mk3_eps_stock_values, ea_simulated_torque))

      if self.CP.openpilotLongitudinalControl and acc_fresh:
        standstill = actuators.longControlState == LongCtrlState.stopping
        self.mk3_accel = float(np.clip(actuators.accel, self.params.ACCEL_MIN, self.params.ACCEL_MAX))
        if self.mk3_accel < 0:
          accel = -abs(self.mk3_accel / self.params.ACCEL_MIN)
        else:
          accel = self.mk3_accel / self.params.ACCEL_MAX
        can_sends.append(gwmcan.create_mk3_longitudinal_command(
          self.packer, self.CAN, CS.mk3_longitudinal_stock_values, accel, CC.longActive, standstill))

    if self.frame % 5 == 0 and steer_fresh:  # 20 Hz
      can_sends.append(gwmcan.create_mk3_hud_command(
        self.packer, self.CAN, CS.mk3_hud_stock_values, lat_active))

    new_actuators = structs.CarControl.Actuators()
    new_actuators.torque = self.apply_torque_last / self.params.STEER_MAX
    new_actuators.torqueOutputCan = self.apply_torque_last
    new_actuators.accel = self.mk3_accel
    self.frame += 1
    return new_actuators, can_sends

