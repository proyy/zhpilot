# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

from dataclasses import dataclass, field
from enum import IntFlag

from opendbc.car import Bus, CarSpecs, PlatformConfig, Platforms, structs, uds
from opendbc.car.docs_definitions import CarDocs, CarHarness, CarParts, SupportType
from opendbc.car.fw_query_definitions import FwQueryConfig, Request, p16
from opendbc.car.lateral import AngleSteeringLimitsVM

GearShifter = structs.CarState.GearShifter


class CanBus:
  main = 0
  camera = 2


class GwmFlags(IntFlag):
  BSM = 1


class GwmSafetyFlags(IntFlag):
  LONG_CONTROL = 1
  LONG_KEEP = 2
  LONG_STATE_OWNER = 4


@dataclass
class GWMCarDocs(CarDocs):
  package: str = "CAN-FD with front camera"
  car_parts: CarParts = field(default_factory=CarParts.common([CarHarness.custom]))
  support_type: SupportType = SupportType.CUSTOM
  support_link: str | None = None


class CAR(Platforms):
  GWM_TANK_500 = PlatformConfig(
    [GWMCarDocs("GWM Tank 500 2022-26")],
    CarSpecs(wheelbase=2.85, steerRatio=19.5),
    {Bus.pt: "gwm_tank_500_pt"},
  )
  GWM_HAVAL_RAPTOR_23_24 = PlatformConfig(
    [GWMCarDocs("GWM Haval Raptor 2023-24")],
    CarSpecs(wheelbase=2.738, steerRatio=17.0),
    {Bus.pt: "gwm_haval_raptor_pt"},
  )
  GWM_HAVAL_DG = PlatformConfig(
    [GWMCarDocs("GWM Haval DG 2020-26")],
    CarSpecs(wheelbase=2.738, steerRatio=17.416, centerToFrontRatio=0.45, tireStiffnessFactor=0.65),
    {Bus.pt: "gwm_haval_dg"},
  )
  GWM_HAVAL_H6_PHEV_2024 = PlatformConfig(
    [GWMCarDocs("GWM Haval H6 PHEV 2024")],
    CarSpecs(wheelbase=2.738, steerRatio=17.416),
    {Bus.pt: "gwm_haval_h6_mk3"},
  )
  # H6 MK4 angle steering calibration from the Alexandre Sato port (310fc59d5).
  GWM_HAVAL_H6_PHEV19_MK4 = PlatformConfig(
    [GWMCarDocs("GWM Haval H6 PHEV19 2026")],
    CarSpecs(wheelbase=2.738, centerToFrontRatio=0.420, steerRatio=18.0),
    {Bus.pt: "gwm_haval_h6_phev_mk4"},
  )


DBC = CAR.create_dbc_map()

# H6 PHEV19 MK4 engine, diagnostic bus 1, 0x7E0 -> 0x7E8 (Alexandre Sato, 310fc59d5).
# The ECU returns F187 and F189 but skips F182 in this multi-DID read.
GWM_VERSION_REQUEST = (bytes([uds.SERVICE_TYPE.READ_DATA_BY_IDENTIFIER]) +
                       p16(uds.DATA_IDENTIFIER_TYPE.VEHICLE_MANUFACTURER_SPARE_PART_NUMBER) +
                       p16(uds.DATA_IDENTIFIER_TYPE.VEHICLE_MANUFACTURER_ECU_SOFTWARE_VERSION_NUMBER) +
                       p16(uds.DATA_IDENTIFIER_TYPE.APPLICATION_DATA_IDENTIFICATION))
GWM_VERSION_RESPONSE = bytes([uds.SERVICE_TYPE.READ_DATA_BY_IDENTIFIER + 0x40])
FW_QUERY_CONFIG = FwQueryConfig(
  requests=[Request([GWM_VERSION_REQUEST], [GWM_VERSION_RESPONSE], whitelist_ecus=[structs.CarParams.Ecu.engine],
                    bus=1, obd_multiplexing=mux) for mux in (True, False)],
  fw_version_regex=br"\xf1\x87[A-Z0-9]{15}\xf1\x89[A-Z0-9]{15}",
)

# Upper twelve bits of safetyParam. Tank and Raptor encode the two pedal zero offsets.
GWM_MK3_PROFILE = 197
GWM_MK4_PROFILE = 199
SAFETY_PROFILES = {
  CAR.GWM_TANK_500: 0xCB5,
  CAR.GWM_HAVAL_RAPTOR_23_24: 140,
  CAR.GWM_HAVAL_DG: 181,
  CAR.GWM_HAVAL_H6_PHEV_2024: GWM_MK3_PROFILE,
  CAR.GWM_HAVAL_H6_PHEV19_MK4: GWM_MK4_PROFILE,
}

# Tank selector on 0x236. On the Raptor's November 27 rlog, 0x12F code 3
# reports park before the change to code 1 (drive), then back to 0 (park).
GEAR_MAP = {0: GearShifter.park, 1: GearShifter.reverse,
            2: GearShifter.neutral, 3: GearShifter.drive}
RAPTOR_GEAR_MAP = {0: GearShifter.park, 1: GearShifter.drive, 3: GearShifter.park}


class CarControllerParams:
  ACCEL_MIN = -3.5
  ACCEL_MAX = 2.5

  # Lateral torque command limits (raw torque units on STEER_CMD).
  STEER_MAX = 253
  STEER_DELTA_UP = 4
  STEER_DELTA_DOWN = 6
  STEER_ERROR_MAX = 80
  STEER_DRIVER_ALLOWANCE = 50
  STEER_DRIVER_MULTIPLIER = 2
  STEER_DRIVER_FACTOR = 1
  STEER_THRESHOLD = 80
  STEER_STEP = 2          # STEER_CMD at 50 Hz (every 2nd 100 Hz tick)
  BUTTONS_STEP = 5        # stalk/button commands at 20 Hz

  def __init__(self, CP):
    self.STOCK_LONG_STATES = set()
    # Up to 14 commands including the boundary of the 250 ms Panda window.
    # Bound changes in either direction, including reversals.
    if CP.carFingerprint in (CAR.GWM_TANK_500, CAR.GWM_HAVAL_RAPTOR_23_24):
      self.STEER_DELTA_UP = self.STEER_DELTA_DOWN = 3
    if CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV_2024:
      self.ACCEL_MAX = 2.0
      self.OVERRIDE_TORQUE = 100
    elif CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV19_MK4:
      self.ANGLE_LIMITS = AngleSteeringLimitsVM(
        300.0, MAX_LATERAL_ACCEL=3.0, MAX_LATERAL_JERK=2.5, MAX_ANGLE_RATE=2.0)
      self.MAX_ANGLE_ERROR = 8.0
      self.OVERRIDE_TORQUE = 150
      self.OVERRIDE_FRAMES = 7
      self.OVERRIDE_HOLD_FRAMES = 100
      self.DISENGAGE_TORQUE = 400
      self.DISENGAGE_FRAMES = 5
      self.GAS_PER_ACCEL = 1177.0
      self.GAS_PER_SPEED = 5.8
      self.GAS_BASE = 1110.0
      self.BRAKE_PER_ACCEL = 18.4
      self.BRAKE_PER_SPEED = 0.08
      self.BRAKE_BASE = 1.6
      # Raw actuator envelope enforced by the panda safety model
      # (gwm.h GWM_MK4_LONG_LIMITS). The feedforward below can exceed these at
      # full accel/brake demand; clamp so the safety model never drops the whole
      # ACC_CMD frame (which would silently remove all longitudinal command).
      self.GAS_RAW_MAX = 2500
      self.BRAKE_MAG_MAX = 60
      self.LIFT_OFF_ACCEL = -1.00
      self.RESUME_GAS_ACCEL = -0.80
      self.ACCEL_MIN = -3.5
      self.ACCEL_MAX = 2.0
      self.EPS_FAULT_FRAMES = 100
      self.STEER_DRIVER_ALLOWANCE = 120
    elif CP.carFingerprint == CAR.GWM_HAVAL_RAPTOR_23_24:
      # 253 counts corresponded to 3.76 m/s^2. Limit both host and Panda
      # to floor(253 * 3 / 3.76), and scale the normalized torque tune.
      self.STEER_MAX = 201
      # The factory leaves LONG_STATE at zero through launch, transition and hold.
      self.STOCK_LONG_STATES = {(20, 0), (21, 0), (25, 0)}
      # Raptor is much more brake-sensitive than Tank (~5% vs ~28% at 0.4 m/s^2).
      self.BRAKE_LADDER_ABS = (0.0, 0.226, 0.401, 0.635, 0.94, 1.264, 1.717, 2.223, 2.705, 3.295, 3.5)
      self.BRAKE_LADDER_PCT = (0.0, 3.35, 5.26, 7.6, 11.6, 15.28, 21.73, 28.95, 35.5, 44.55, 47.7)
      # Raptor needs far less gas than Tank for the same accel (open-loop estimate
      # from the driving log; refine with closed-loop acceleration tests).
      self.GAS_PCT_PER_MS2 = 10.0
    else:
      self.BRAKE_LADDER_ABS = (0.0, 0.14, 0.4, 1.16, 1.94, 2.24, 3.27, 3.5)
      self.BRAKE_LADDER_PCT = (16.022099447513813, 16.85082872928177, 27.90055248618785,
                               38.67403314917127, 51.65745856353591, 62.707182320441994,
                               71.8232044198895, 74.58563535911603)
      self.GAS_PCT_PER_MS2 = 40.0
      if CP.carFingerprint == CAR.GWM_HAVAL_DG:
        self.STEER_MAX = 300
        self.STEER_DELTA_UP = 10
        self.STEER_DELTA_DOWN = 11
        self.STEER_DRIVER_ALLOWANCE = 5
        self.STEER_DRIVER_MULTIPLIER = 10
        self.STEER_DRIVER_FACTOR = 1
        self.STEER_THRESHOLD = 5
      elif CP.carFingerprint == CAR.GWM_TANK_500:
        self.STOCK_LONG_STATES = {(20, 5), (25, 6), (25, 7)}
