from opendbc.car import get_safety_config, structs
from opendbc.car.gwm.carcontroller import CarController
from opendbc.car.gwm.carstate import CarState
from opendbc.car.gwm.radar_interface import RadarInterface
from opendbc.car.gwm.values import CAR, SAFETY_PROFILES, CanBus, CarControllerParams, GwmFlags, GwmSafetyFlags
from opendbc.car.interfaces import CarInterfaceBase


class CarInterface(CarInterfaceBase):
  CarState = CarState
  CarController = CarController
  RadarInterface = RadarInterface
  DRIVABLE_GEARS = (structs.CarState.GearShifter.manumatic,)

  @staticmethod
  def get_pid_accel_limits(CP, current_speed, cruise_speed):
    limits = CarControllerParams(CP)
    return limits.ACCEL_MIN, limits.ACCEL_MAX

  @staticmethod
  def _get_params(ret: structs.CarParams, candidate, fingerprint, car_fw, alpha_long, is_release, docs) -> structs.CarParams:
    ret.brand = "gwm"
    mk3 = candidate == CAR.GWM_HAVAL_H6_PHEV_2024
    mk4 = candidate == CAR.GWM_HAVAL_H6_PHEV19_MK4
    dg = candidate == CAR.GWM_HAVAL_DG
    ret.radarUnavailable = candidate not in (CAR.GWM_HAVAL_RAPTOR_23_24, CAR.GWM_HAVAL_DG)
    if not mk4 and fingerprint.get(CanBus.main, {}).get(0x16F) == 64:
      ret.flags |= GwmFlags.BSM.value

    # SAFETY_GWM is a development-only hook. Never select it on a release device.
    ret.dashcamOnly = is_release
    ret.alphaLongitudinalAvailable = not is_release
    ret.openpilotLongitudinalControl = alpha_long and ret.alphaLongitudinalAvailable
    ret.pcmCruise = not ret.openpilotLongitudinalControl
    param = SAFETY_PROFILES[candidate] << 4
    if ret.openpilotLongitudinalControl:
      param |= GwmSafetyFlags.LONG_CONTROL
      if not (mk3 or mk4):
        param |= GwmSafetyFlags.LONG_KEEP | GwmSafetyFlags.LONG_STATE_OWNER
    safety = structs.CarParams.SafetyModel
    ret.safetyConfigs = [get_safety_config(safety.noOutput) if is_release else get_safety_config(safety.gwm, int(param))]

    ret.steerActuatorDelay = 0.08 if mk4 else (0.2 if dg else 0.3)
    ret.steerLimitTimer = 1.0 if mk4 else 0.4
    ret.steerAtStandstill = mk4
    if mk4:
      ret.steerControlType = structs.CarParams.SteerControlType.angle
    else:
      CarInterfaceBase.configure_torque_tune(candidate, ret.lateralTuning)

    if ret.openpilotLongitudinalControl:
      ret.longitudinalActuatorDelay = 0.3 if mk4 else 0.25
      ret.stopAccel = 0.0 if mk4 else (-1.0 if dg else -0.75)
      if mk4:
        ret.longitudinalTuning.kiBP = [0., 5., 35.]
        ret.longitudinalTuning.kiV = [1.0, 0.7, 0.5]
      elif dg:
        ret.longitudinalTuning.kiBP = [0., 5., 12.]
        ret.longitudinalTuning.kiV = [0.02, 0.01, 0.005]
      else:
        ret.longitudinalTuning.kiV = [0.4 if mk3 else 0.6]
    return ret
