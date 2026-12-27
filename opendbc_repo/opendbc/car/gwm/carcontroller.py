import math

from opendbc.can import CANPacker
from opendbc.car import ACCELERATION_DUE_TO_GRAVITY, Bus, structs
from opendbc.car.gwm import gwmcan
from opendbc.car.gwm.protocol import TX_TIMEOUT_NS, TemplateFreshness
from opendbc.car.gwm.values import CAR, CarControllerParams, GearShifter
from opendbc.car.interfaces import CarControllerBase
from opendbc.car.lateral import apply_driver_steer_torque_limits, apply_meas_steer_torque_limits, apply_steer_angle_limits_vm, get_max_angle_delta_vm
from opendbc.car.vehicle_model import VehicleModel

LongCtrlState = structs.CarControl.Actuators.LongControlState


class CarController(CarControllerBase):
  def __init__(self, dbc_names, CP):
    super().__init__(dbc_names, CP)
    self.packer = CANPacker(dbc_names[Bus.pt])
    self.params = CarControllerParams(CP)
    self.car = CP.carFingerprint
    self.dg = self.car == CAR.GWM_HAVAL_DG
    self.mk3 = self.car == CAR.GWM_HAVAL_H6_PHEV_2024
    self.mk4 = self.car == CAR.GWM_HAVAL_H6_PHEV19_MK4
    self.raptor = self.car == CAR.GWM_HAVAL_RAPTOR_23_24
    if self.mk4:
      self.VM = VehicleModel(CP)

    self.eps = TemplateFreshness(8 if self.dg else 64)
    self.stalk = TemplateFreshness(8)
    self.steer = TemplateFreshness()
    self.acc = TemplateFreshness()
    self.override_counter = 0
    self.override_hold = 0
    self.torque = 0
    self.angle: float | None = None
    self.accel = self.gas = self.brake = 0.
    self.braking = False
    self.last_steer_ns = self.last_acc_ns = 0
    self.cancel_started_ns = self.last_cancel_ns = self.last_cancel_status = 0

  def _driver_override(self, driver: float) -> bool:
    p = self.params
    if self.mk4:
      if abs(driver) > p.OVERRIDE_TORQUE:
        self.override_counter = min(p.OVERRIDE_FRAMES, self.override_counter + 1)
      else:
        self.override_counter = max(0, self.override_counter - 1)
      if self.override_counter == p.OVERRIDE_FRAMES or abs(driver) > p.DISENGAGE_TORQUE:
        self.override_hold = p.OVERRIDE_HOLD_FRAMES
      elif self.override_counter == 0:
        self.override_hold = max(0, self.override_hold - 1)
      return self.override_hold > 0
    return self.mk3 and abs(driver) >= p.OVERRIDE_TORQUE

  def _steering_command(self, actuators, CS):
    p = self.params
    out = CS.out
    if self.mk4:
      # Acquire from the measured angle after every handoff. The EPS error
      # envelope cannot override rate or acceleration limits on a tight bend.
      previous = self.angle if self.angle is not None else out.steeringAngleDeg
      request = max(out.steeringAngleDeg - p.MAX_ANGLE_ERROR, min(out.steeringAngleDeg + p.MAX_ANGLE_ERROR, actuators.steeringAngleDeg))
      angle = apply_steer_angle_limits_vm(request, previous, out.vEgoRaw, out.steeringAngleDeg, True, p, self.VM)
      delta = min(p.ANGLE_LIMITS.MAX_ANGLE_RATE, get_max_angle_delta_vm(max(1., out.vEgoRaw), self.VM, p))
      if abs(angle - previous) > delta + 1e-6 or abs(angle - out.steeringAngleDeg) > p.MAX_ANGLE_ERROR:
        self.angle = None
        return None
      self.angle = angle
      return gwmcan.create_angle_command(self.packer, CS.steer_stock_data, angle)

    torque = round(actuators.torque * p.STEER_MAX)
    if self.mk3:
      # Avoid sustained +/-1 codes without stepping outside either limiter.
      if abs(torque) == 1:
        torque *= 2
      self.torque = apply_meas_steer_torque_limits(torque, self.torque, out.steeringTorqueEps, p)
    else:
      # Raptor EPS can reject sustained raw zero (physical +1). Move the
      # requested value before rate limiting so transitions stay bounded.
      if self.raptor and torque == 1:
        torque = 0
      self.torque = apply_driver_steer_torque_limits(torque, self.torque, out.steeringTorque, p)
    return gwmcan.create_torque_command(self.packer, self.car, CS.steer_stock_data, self.torque)

  def _acc_command(self, CC, CS, pitch: float):
    p = self.params
    base = CS.acc_stock_data
    speed = CS.out.vEgo
    stopping = CC.actuators.longControlState == LongCtrlState.stopping
    inhibit = stopping or ((self.raptor or self.dg) and CS.can_input_timestamp < CS.accel_hold_until_ns)
    self.accel = accel = max(p.ACCEL_MIN, min(0. if inhibit else p.ACCEL_MAX, CC.actuators.accel))
    if self.dg:
      command, self.braking = gwmcan.create_dg_acc_command(
        self.packer, base, accel, CS.out.vEgoRaw, self.braking, stopping, CS.out.standstill, inhibit)
      self.gas = max(0., (int.from_bytes(command[1][10:12], 'big') - 32767) / 32768)
      self.brake = (181 - command[1][13]) / 139.
    elif self.mk4:
      demand = accel + math.sin(pitch) * ACCELERATION_DUE_TO_GRAVITY
      self.braking = stopping or (CS.out.standstill and accel <= 0.) or demand < (p.RESUME_GAS_ACCEL if self.braking else p.LIFT_OFF_ACCEL)
      gas = 0 if self.braking else round(p.GAS_BASE + p.GAS_PER_ACCEL * demand + p.GAS_PER_SPEED * speed)
      brake = round(p.BRAKE_BASE - p.BRAKE_PER_ACCEL * accel - p.BRAKE_PER_SPEED * speed) if self.braking else 0
      gas = min(p.GAS_RAW_MAX, max(0, gas))
      brake = min(p.BRAKE_MAG_MAX, max(0, brake))
      command = gwmcan.create_mk4_acc_command(self.packer, base, gas, brake, self.braking)
      self.gas, self.brake = gas / p.GAS_RAW_MAX, brake / p.BRAKE_MAG_MAX
    elif self.mk3:
      command = gwmcan.create_mk3_acc_command(self.packer, base, p, accel, stopping)
      self.gas = ((int.from_bytes(command[1][27:29], 'big') & 0x1fff) - 192) / 4577.
      self.brake = (181 - command[1][13]) / 107.
    else:
      command = gwmcan.create_longitudinal_command(self.packer, self.car, base, p, accel, stopping)
      signals = self.packer.dbc.addr_to_msg[0x143].sigs
      gas_sig, brake_sig = signals["GAS_CMD"], signals["BRAKE_CMD"]
      self.gas = max(0., (gas_sig.get_raw_value(command[1]) * gas_sig.factor + gas_sig.offset) / 100)
      self.brake = max(0., -(brake_sig.get_raw_value(command[1]) * brake_sig.factor + brake_sig.offset) / 100)
    return command

  def update(self, CC, CS, now_nanos):
    out = CS.out
    can_sends = []
    can_now = CS.can_input_timestamp
    eps_ok = self.eps.update(CS.eps_stock_data, CS.eps_stock_timestamp, can_now, now_nanos)
    acc_ok = self.acc.update(CS.acc_stock_data, CS.acc_stock_timestamp, can_now, now_nanos)
    steer_ok = self.steer.update(CS.steer_stock_data, CS.steer_stock_timestamp, can_now, now_nanos)
    stalk_ok = self.stalk.update(CS.stalk_stock_data, CS.stalk_stock_timestamp, can_now, now_nanos)

    # Check the latest state even when controlsd is still on the previous tick.
    can_ok = out.canValid and not out.canTimeout and not (self.CP.dashcamOnly or self.CP.passive)
    in_drive = out.gearShifter == GearShifter.drive or (self.dg and out.gearShifter == GearShifter.manumatic)
    # A physical cancel takes precedence even if a previous command is queued.
    # The MK4 hard detent engages stock ACC and also cancels alpha control.
    cancelled = CS.cancel_requested or (stalk_ok and bool(CS.stalk_stock_data[5] & 0x40)) or any(
      event.type == structs.CarState.ButtonEvent.Type.cancel and event.pressed for event in out.buttonEvents)
    if self.mk4 and self.CP.openpilotLongitudinalControl and out.cruiseState.enabled:
      cancelled = True
    engaged = (CC.enabled and can_ok and in_drive and stalk_ok and not cancelled and not out.brakePressed and not out.parkingBrake and
               not out.carNotReady and not out.steeringDisengage and not out.steerFaultPermanent and not out.vehicleSensorsInvalid and not out.stockAeb and
               math.isfinite(out.vEgo) and math.isfinite(out.vEgoRaw) and
               (not self.CP.pcmCruise or (out.cruiseState.enabled and not (self.dg and out.blockPcmEnable))))
    override = self._driver_override(out.steeringTorque)
    steer_request = CC.actuators.steeringAngleDeg if self.mk4 else CC.actuators.torque
    lat_active = (engaged and CC.latActive and steer_ok and eps_ok and not override and not out.steerFaultTemporary and
                  (self.CP.steerAtStandstill or (not out.standstill and out.vEgo > .3)) and math.isfinite(steer_request) and
                  math.isfinite(out.steeringTorque) and math.isfinite(out.steeringTorqueEps) and math.isfinite(out.steeringAngleDeg))
    pitch = CC.orientationNED[1] if self.mk4 and len(CC.orientationNED) == 3 else 0.
    long_active = (engaged and self.CP.openpilotLongitudinalControl and CC.longActive and acc_ok and
                   not out.gasPressed and not out.accFaulted and math.isfinite(CC.actuators.accel) and math.isfinite(pitch) and
                   (not (self.raptor or self.dg) or CS.oem_healthy))

    # Panda returns each axis to the camera independently when its active
    # commands stop. No inactive messages or synthetic EPS feedback are sent.
    tick = self.frame % self.params.STEER_STEP == 0
    # A scheduler stall can expire Panda's replacement latch without a
    # single intervening call to update(). Reacquire from the same baseline.
    if not long_active or not 0 <= now_nanos - self.last_acc_ns < TX_TIMEOUT_NS:
      self.braking = False
      self.accel = self.gas = self.brake = 0.
    if long_active and tick and self.acc.consume():
      can_sends.append(self._acc_command(CC, CS, pitch))
      self.last_acc_ns = now_nanos

    if not lat_active or not 0 <= now_nanos - self.last_steer_ns < TX_TIMEOUT_NS:
      self.torque = 0
      self.angle = None
    # The DG camera's 50 Hz stream drifts through both phases of card's
    # 100 Hz loop. Waiting for an even tick can skip a template or let the
    # next one reach Panda first. Pace off accepted templates, never catch up
    # with a burst. Reserve 1.5 ms over Panda's 10 ms minimum for transport.
    steer_due = tick
    if self.dg:
      steer_due = ((not self.last_steer_ns or now_nanos - self.last_steer_ns >= 11_500_000) and
                   can_now - CS.steer_stock_timestamp < 20_000_000 and now_nanos - self.steer.received_at < 20_000_000)
    if lat_active and steer_due and self.steer.consume():
      command = self._steering_command(CC.actuators, CS)
      if command is not None:
        can_sends.append(command)
        self.last_steer_ns = now_nanos

    # Panda already forwards the physical cancel. Do not inject a second
    # counter while waiting for the camera's lower-rate cruise status.
    request_cancel = not self.mk4 and can_ok and not cancelled and CC.cruiseControl.cancel and stalk_ok
    cancel_due = self.frame % self.params.BUTTONS_STEP == 0
    if self.dg and self.CP.pcmCruise:
      # The physical stalk is still forwarded. Don't inject 20 extra counters
      # per second for a held ACC state. Retry only against fresh camera feedback.
      feedback_fresh = CS.cruise_timestamp > 0 and 0 <= can_now - CS.cruise_timestamp < 200_000_000
      request_cancel = request_cancel and out.cruiseState.enabled and feedback_fresh
      if not request_cancel:
        self.cancel_started_ns = self.last_cancel_ns = self.last_cancel_status = 0
      interval = 50_000_000 if now_nanos - self.cancel_started_ns < 500_000_000 else 1_000_000_000
      cancel_due = CS.cruise_timestamp > self.last_cancel_status and (not self.last_cancel_ns or now_nanos - self.last_cancel_ns >= interval)
    if request_cancel and cancel_due and self.stalk.consume():
      can_sends.append(gwmcan.create_cancel_command(self.packer, self.car, CS.stalk_stock_data))
      if self.dg and self.CP.pcmCruise:
        self.cancel_started_ns = self.cancel_started_ns or now_nanos
        self.last_cancel_ns = now_nanos
        self.last_cancel_status = CS.cruise_timestamp

    result = structs.CarControl.Actuators()
    result.longControlState = CC.actuators.longControlState
    result.accel, result.gas, result.brake = self.accel, self.gas, self.brake
    if self.mk4:
      result.steeringAngleDeg = self.angle if self.angle is not None else out.steeringAngleDeg
    else:
      result.torqueOutputCan = self.torque
      result.torque = self.torque / self.params.STEER_MAX
    self.frame += 1
    return result, can_sends
