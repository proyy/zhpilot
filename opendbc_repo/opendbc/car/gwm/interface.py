# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

"""GWM car interface (independent zhpilot adaptation, Tank 500 + Haval Raptor)."""
from opendbc.can.dbc import DBC as DBCFile
from opendbc.car import Bus, get_safety_config, structs
from opendbc.car.gwm.carcontroller import CarController
from opendbc.car.gwm.carstate import CarState
from opendbc.car.gwm.radar_interface import RadarInterface
from opendbc.car.gwm.values import CAR
from opendbc.car.gwm.values import DBC, CanBus, CarControllerParams, GwmSafetyFlags, GWM_MK4_PROFILE, GWM_MK3_PROFILE
from opendbc.car.interfaces import CarInterfaceBase


def _op_only_activation() -> bool:
  """True when the driver has not explicitly asked for stock ACC activation.

  The control file is the same one used by the phone app. Keep the default True
  even if the tuning module is unavailable so the stock camera cannot start its
  ACC behind OP's back; the user can set opOnlyActivation=false to restore the
  previous shared-button behaviour.
  """
  try:
    from openpilot.common.zhpilot_app_params import get_control_params
    return bool(get_control_params().get("opOnlyActivation", True))
  except Exception:
    return True


class CarInterface(CarInterfaceBase):
  CarState = CarState
  CarController = CarController
  RadarInterface = RadarInterface

  @staticmethod
  def get_pid_accel_limits(CP, CP_SP, current_speed, cruise_speed):
    if CP.carFingerprint in (CAR.GWM_HAVAL_H6_PHEV19_MK4, CAR.GWM_HAVAL_H6_PHEV_2024):
      return -3.5, 2.0
    return CarControllerParams.ACCEL_MIN, CarControllerParams.ACCEL_MAX

  def update(self, can_packets):
    # Stash the camera's raw STEER_CMD / ACC_CMD frames for the controller to
    # patch (H6 PHEV19 MK4 angle port), together with their CAN receive time so
    # the controller can refuse to re-send a stale template after camera loss.
    if self.CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV19_MK4:
      for ts, msgs in can_packets:
        for addr, dat, src in msgs:
          if src != CanBus.camera:
            continue
          if addr == 0x12B:
            self.CS.mk4_stock_steer_cmd = bytes(dat)
            self.CS.mk4_stock_steer_ts = ts
          elif addr == 0x143:
            self.CS.mk4_stock_acc_cmd = bytes(dat)
            self.CS.mk4_stock_acc_ts = ts
    return super().update(can_packets)

  @staticmethod
  def _get_params_mk4(ret: structs.CarParams, candidate, fingerprint, alpha_long) -> structs.CarParams:
    """Haval H6 PHEV19 MK4: angle steering, OP-owned engagement (Sato 310fc59d5)."""
    ret.pcmCruise = False
    ret.radarUnavailable = True
    ret.enableBsm = False
    ret.steerControlType = structs.CarParams.SteerControlType.angle
    ret.steerActuatorDelay = 0.08
    ret.steerLimitTimer = 1.0
    ret.steerAtStandstill = True
    ret.wheelSpeedFactor = 1.0

    ret.safetyConfigs = [get_safety_config(structs.CarParams.SafetyModel.gwm)]
    # profile (bits 4-15) selects the MK4 branch in gwm_init / gwm.h.
    ret.safetyConfigs[0].safetyParam |= GWM_MK4_PROFILE << 4
    ret.alphaLongitudinalAvailable = True
    ret.openpilotLongitudinalControl = bool(alpha_long)
    if alpha_long:
      ret.safetyConfigs[0].safetyParam |= GwmSafetyFlags.LONG_CONTROL.value
      ret.longitudinalActuatorDelay = 0.3
      ret.longitudinalTuning.kiBP = [0., 5., 35.]
      ret.longitudinalTuning.kiV = [1.0, 0.7, 0.5]
      ret.vEgoStopping = 0.25
      ret.vEgoStarting = 0.25
      ret.stopAccel = 0.0
      ret.stoppingDecelRate = 0.8
    return ret

  @staticmethod
  def _get_params_h6_mk3(ret: structs.CarParams, candidate, fingerprint, alpha_long) -> structs.CarParams:
    """Haval H6 PHEV 2024 on the matured MK3 DBC: torque steering (Sato fbca690b5)."""
    ret.pcmCruise = True   # follows the stock ACC (pcm_cruise_check(acc_main_on))
    ret.steerControlType = structs.CarParams.SteerControlType.torque
    CarInterfaceBase.configure_torque_tune(candidate, ret.lateralTuning)
    ret.steerActuatorDelay = 0.3
    ret.steerLimitTimer = 0.4
    ret.steerAtStandstill = False
    ret.radarUnavailable = True
    ret.enableBsm = fingerprint.get(CanBus.main, {}).get(0x16F) == 64
    ret.safetyConfigs = [get_safety_config(structs.CarParams.SafetyModel.gwm)]
    ret.safetyConfigs[0].safetyParam |= GWM_MK3_PROFILE << 4
    ret.alphaLongitudinalAvailable = True
    ret.openpilotLongitudinalControl = bool(alpha_long)
    if alpha_long:
      ret.safetyConfigs[0].safetyParam |= GwmSafetyFlags.LONG_CONTROL.value
      ret.longitudinalActuatorDelay = 0.25
      ret.vEgoStopping = 0.25
      ret.vEgoStarting = 0.25
      ret.stopAccel = -0.75
      ret.stoppingDecelRate = 0.75
      ret.longitudinalTuning.kiBP = [0.]
      ret.longitudinalTuning.kiV = [0.4]
    return ret

  @staticmethod
  def _get_params(ret: structs.CarParams, candidate, fingerprint, car_fw, alpha_long, is_release, docs) -> structs.CarParams:
    ret.brand = "gwm"
    if candidate == CAR.GWM_HAVAL_H6_PHEV19_MK4:
      return CarInterface._get_params_mk4(ret, candidate, fingerprint, alpha_long)
    if candidate == CAR.GWM_HAVAL_H6_PHEV_2024:
      return CarInterface._get_params_h6_mk3(ret, candidate, fingerprint, alpha_long)

    # GWM's camera ACC state can drop out while the host is driving. The AP
    # enable stalk is our engagement source, so model this as openpilot cruise.
    ret.pcmCruise = False

    # Only the logged Raptor camera target protocol is enabled.
    ret.radarUnavailable = candidate not in (CAR.GWM_HAVAL_RAPTOR_23_24, CAR.GWM_HAVAL_DG)
    # Tank/Raptor BSM decoding (RADAR_BEHIND) does not exist in the new DG /
    # H6 DBCs; they must not claim BSM support before a decoder is added.
    # DG has its own 0x16F field names (DG_ADAS_16F BSM_LEFT/BSM_RIGHT).
    ret.enableBsm = (candidate in (CAR.GWM_TANK_500, CAR.GWM_HAVAL_RAPTOR_23_24, CAR.GWM_HAVAL_DG) and
                     fingerprint.get(CanBus.main, {}).get(0x16F) == 64)

    # Lateral: torque command on STEER_CMD (0x12B).
    ret.steerControlType = structs.CarParams.SteerControlType.torque
    CarInterfaceBase.configure_torque_tune(candidate, ret.lateralTuning)
    ret.steerActuatorDelay = 0.3
    ret.steerLimitTimer = 0.4
    ret.steerAtStandstill = True

    ret.longitudinalTuning.kiBP = [0.]
    ret.longitudinalTuning.kiV = [0.6]
    ret.longitudinalActuatorDelay = 0.25
    ret.vEgoStopping = 0.25
    ret.vEgoStarting = 0.5
    ret.stoppingDecelRate = 0.75
    ret.stopAccel = -0.75
    ret.startAccel = 1.0
    ret.startingState = True

    if candidate == CAR.GWM_HAVAL_DG:
      # Align DG to the validated zpilot calibration. The shared high integral
      # gain (kiV 0.6) is the regime zpilot explicitly links to sustained
      # no-lead throttle/brake oscillation; restore its conservative gains and
      # stop/launch parameters. DG-only so Tank/Raptor tuning is unchanged.
      ret.steerActuatorDelay = 0.2
      ret.vEgoStarting = 0.25
      ret.stopAccel = -1.0
      ret.longitudinalTuning.kpBP = [0.0, 5.0, 20.0]
      ret.longitudinalTuning.kpV = [0.6, 0.4, 0.2]
      ret.longitudinalTuning.kiBP = [0.0, 5.0, 12.0]
      ret.longitudinalTuning.kiV = [0.02, 0.01, 0.005]

    ret.safetyConfigs = [get_safety_config(structs.CarParams.SafetyModel.gwm)]

    # GWM C3X mode: OP owns speed, following, stop, and launch decisions when
    # the user has explicitly enabled alpha longitudinal control.
    ret.openpilotLongitudinalControl = bool(alpha_long)
    if ret.openpilotLongitudinalControl:
      flags = GwmSafetyFlags.LONG_CONTROL | GwmSafetyFlags.LONG_KEEP | GwmSafetyFlags.LONG_STATE_OWNER
      # OP-only activation: the stock camera must not start its own ACC on the
      # same AP enable press that engages openpilot. The panda clears only the
      # forwarded camera-side AP_ENABLE bit; the vehicle-side frame still arms
      # and engages OP. This removes the stock ACC Active->Standby exit that is
      # caused by OP replacing the camera's longitudinal request while moving.
      # Disable opOnlyActivation in the tuning file to restore stock ACC use.
      if _op_only_activation():
        flags |= GwmSafetyFlags.STALK_BLIND
      ret.safetyConfigs[-1].safetyParam |= flags.value

    # Per-car longitudinal scaling for the panda safety model, derived from the
    # DBC so no car-specific constants are hardcoded in the safety code:
    #   bits 4-11 = brake neutral raw, bits 12-15 = gas neutral raw / 16.
    dbc = DBCFile(DBC[candidate][Bus.pt])
    acc_sigs = dbc.addr_to_msg[0x143].sigs
    if "GAS_CMD" in acc_sigs and "BRAKE_CMD" in acc_sigs:
      brake_sig, gas_sig = acc_sigs["BRAKE_CMD"], acc_sigs["GAS_CMD"]
      brake_neutral = int(round((0.0 - brake_sig.offset) / brake_sig.factor))
      gas_neutral = int(round((0.0 - gas_sig.offset) / gas_sig.factor))
      ret.safetyConfigs[-1].safetyParam |= (brake_neutral << 4) | ((gas_neutral // 16) << 12)
    elif candidate == CAR.GWM_HAVAL_DG:
      # DG ACC_CMD carries ACCEL_CMD (m/s^2) + BRAKE_CMD instead of GAS_CMD.
      # brake neutral from the DBC; the high nibble stays 0 -> profile 181.
      brake_sig = acc_sigs["BRAKE_CMD"]
      brake_neutral = int(round((0.0 - brake_sig.offset) / brake_sig.factor))
      ret.safetyConfigs[-1].safetyParam |= brake_neutral << 4
    ret.alphaLongitudinalAvailable = True

    return ret
