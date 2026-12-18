# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

"""GWM Tank 500 and Haval Raptor platform definitions.

Independent adaptation for zhpilot, derived from the vehicle CAN protocol
(see gwm_tank_500_pt.dbc). CAN-FD, 64-byte frames, camera on bus 2.
"""
from dataclasses import dataclass, field
from enum import IntFlag

from opendbc.car import Bus, CarSpecs, DbcDict, PlatformConfig, Platforms
from opendbc.car import structs
from opendbc.car.structs import CarParams
from opendbc.car.docs_definitions import CarHarness, CarDocs, CarParts
from opendbc.car.fw_query_definitions import FwQueryConfig
from opendbc.car.lateral import AngleSteeringLimitsVM

Ecu = CarParams.Ecu
GearShifter = structs.CarState.GearShifter


class CanBus:
  main = 0      # vehicle bus (powertrain / chassis / ESP)
  camera = 2    # front camera / ADAS bus (ACC_CMD, STEER_CMD, LATERAL_STATE originate here)


class GwmFlags(IntFlag):
  """Car-level flags."""
  NONE = 0


class GwmSafetyFlags(IntFlag):
  """Flags passed to the panda safety model (gwm.h) via safetyParam."""
  LONG_CONTROL = 1     # openpilot longitudinal control enabled
  LONG_KEEP = 2        # keep stock longitudinal state machine alive
  LONG_STATE_OWNER = 4 # openpilot owns the ACC state bytes
  STALK_BLIND = 8      # clear AP_ENABLE only in the camera-side 0x0A1 copy (OP-only activation)


@dataclass
class CarControllerParams:
  # Longitudinal limits (m/s^2), from the stock ACC envelope observed on the bus.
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
    # Per-car longitudinal actuator calibration (decel -> brake%, accel -> gas%),
    # measured from each car's stock ACC. Same pattern as GM's GAS/BRAKE lookups.
    # The brake/gas wire scaling (neutral, factor) comes from each car's DBC.
    if CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV_2024:
      # H6 PHEV 2024 = Sato MK3 (torque steering). ACCEL_MAX 2.0 per Sato.
      self.ACCEL_MAX = 2.0
      self.STEER_MAX = 253
      self.STEER_DELTA_UP = 4
      self.STEER_DELTA_DOWN = 6
      self.STEER_ERROR_MAX = 80
      self.STEER_DRIVER_ALLOWANCE = 50
      self.STEER_DRIVER_MULTIPLIER = 2
      # Driver-torque override cutoff for lat_active (distinct from the torque
      # limiter's STEER_DRIVER_ALLOWANCE above).
      self.OVERRIDE_TORQUE = 100
      self.STOCK_LONG_STATES = set()
    elif CP.carFingerprint == CAR.GWM_HAVAL_H6_PHEV19_MK4:
      # Angle steering (Sato MK4 port). Fields come from his values.py.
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
      self.STOCK_LONG_STATES = set()
      self.BRAKE_LADDER_ABS = (0.0, 0.14, 0.4, 1.16, 1.94, 2.24, 3.27, 3.5)
      self.BRAKE_LADDER_PCT = (16.022099447513813, 16.85082872928177, 27.90055248618785,
                               38.67403314917127, 51.65745856353591, 62.707182320441994,
                               71.8232044198895, 74.58563535911603)
      self.GAS_PCT_PER_MS2 = 40.0
    elif CP.carFingerprint == CAR.GWM_HAVAL_DG:
      # zpilot DG steering envelope: 300-count command ceiling, 10/15 count per
      # 20 ms slew, coarse driver torque allowance 5 x10.
      self.STOCK_LONG_STATES = set()
      self.BRAKE_LADDER_ABS = (0.0, 0.14, 0.4, 1.16, 1.94, 2.24, 3.27, 3.5)
      self.BRAKE_LADDER_PCT = (16.022099447513813, 16.85082872928177, 27.90055248618785,
                               38.67403314917127, 51.65745856353591, 62.707182320441994,
                               71.8232044198895, 74.58563535911603)
      self.GAS_PCT_PER_MS2 = 40.0
      self.STEER_MAX = 300
      self.STEER_DELTA_UP = 10
      self.STEER_DELTA_DOWN = 15
      self.STEER_DRIVER_ALLOWANCE = 5
      self.STEER_DRIVER_MULTIPLIER = 10
      self.STEER_DRIVER_FACTOR = 1
      self.STEER_THRESHOLD = 5
    elif CP.carFingerprint == CAR.GWM_HAVAL_RAPTOR_23_24:
      # The factory leaves LONG_STATE at zero through launch, transition and hold.
      self.STOCK_LONG_STATES = {(20, 0), (21, 0), (25, 0)}
      # Raptor is much more brake-sensitive than Tank (~5% vs ~28% at 0.4 m/s^2).
      self.BRAKE_LADDER_ABS = (0.0, 0.226, 0.401, 0.635, 0.94, 1.264, 1.717, 2.223, 2.705, 3.295, 3.5)
      self.BRAKE_LADDER_PCT = (0.0, 3.35, 5.26, 7.6, 11.6, 15.28, 21.73, 28.95, 35.5, 44.55, 47.7)
      # Raptor needs far less gas than Tank for the same accel (open-loop estimate
      # from the driving log; refine with closed-loop acceleration tests).
      self.GAS_PCT_PER_MS2 = 10.0
    else:
      self.STOCK_LONG_STATES = {(20, 5), (25, 6), (25, 7)}
      self.BRAKE_LADDER_ABS = (0.0, 0.14, 0.4, 1.16, 1.94, 2.24, 3.27, 3.5)
      self.BRAKE_LADDER_PCT = (16.022099447513813, 16.85082872928177, 27.90055248618785,
                               38.67403314917127, 51.65745856353591, 62.707182320441994,
                               71.8232044198895, 74.58563535911603)
      self.GAS_PCT_PER_MS2 = 40.0


@dataclass
class GWMPlatformConfig(PlatformConfig):
  dbc_dict: DbcDict = field(default_factory=lambda: {Bus.pt: "gwm_tank_500_pt"})


# safetyParam profile (bits 4-15) marking the H6 PHEV19 MK4 angle port.
GWM_MK4_PROFILE = 199
# safetyParam profile for the Haval H6 PHEV 2024 (MK3 torque-steering) branch.
GWM_MK3_PROFILE = 197


@dataclass
class GWMCarDocs(CarDocs):
  package: str = "all"
  car_parts: CarParts = field(default_factory=lambda: CarParts.common([CarHarness.gwm_tank500]))


class CAR(Platforms):
  GWM_TANK_500 = GWMPlatformConfig(
    [GWMCarDocs("GWM Tank 500 2022-26")],
    # Physical specs for the Tank 500 (large body-on-frame SUV).
    CarSpecs(mass=2830, wheelbase=2.85, steerRatio=19.5),
  )
  GWM_HAVAL_RAPTOR_23_24 = GWMPlatformConfig(
    [GWMCarDocs("GWM Haval Raptor 2023-24")],
    # steerRatio measured from steering-angle -> yaw-rate on the driving capture
    # (median ~17 across the linear tire region), not the Tank value.
    CarSpecs(mass=2135, wheelbase=2.738, steerRatio=17.0),
    dbc_dict={Bus.pt: "gwm_haval_raptor_pt"},
  )
  GWM_HAVAL_DG = GWMPlatformConfig(
    [GWMCarDocs("GWM Haval DG 2020-26")],
    # Specs and the compact DG CAN protocol come from the zpilot DG port
    # (validated on route captures), see docs/gwm/dg_h6_adaptation.md.
    CarSpecs(mass=1722, wheelbase=2.738, steerRatio=17.416,
             centerToFrontRatio=0.45, tireStiffnessFactor=0.65),
    dbc_dict={Bus.pt: "gwm_haval_dg"},
  )
  GWM_HAVAL_H6_PHEV_2024 = GWMPlatformConfig(
    [GWMCarDocs("GWM Haval H6 PHEV 2024")],
    # MK3 torque-steering port (Sato fbca690b5): wheelbase 2.738, steerRatio
    # 17.416. mass 1850 kg is the public PHEV curb weight (Sato's ICE H6 entry
    # uses 2040).
    CarSpecs(mass=1850, wheelbase=2.738, steerRatio=17.416),
    dbc_dict={Bus.pt: "gwm_haval_h6_mk3"},
  )
  # MK4 is the 2024-present H6 generation on the evolved LEMON platform.
  # Ported from Alexandre Sato's opendbc branch
  # haval2026-ngoline_gwm-haval-h6-phev-mk4 (310fc59d5, 2026-08-27):
  #   specs/steerRatio 18.0 measured on that car; angle steering.
  GWM_HAVAL_H6_PHEV19_MK4 = GWMPlatformConfig(
    [GWMCarDocs("GWM Haval H6 PHEV19 2026")],
    CarSpecs(mass=1915, wheelbase=2.738, centerToFrontRatio=0.420, steerRatio=18.0),
    dbc_dict={Bus.pt: "gwm_haval_h6_phev_mk4"},
  )


DBC = CAR.create_dbc_map()

# Tank selector on 0x236. On the Raptor's November 27 rlog, 0x12F code 3
# reports park before the change to code 1 (drive), then back to 0 (park).
GEAR_MAP = {0: GearShifter.park, 1: GearShifter.reverse,
            2: GearShifter.neutral, 3: GearShifter.drive}
RAPTOR_GEAR_MAP = {0: GearShifter.park, 1: GearShifter.drive, 3: GearShifter.park}

# Firmware query is not used for fingerprinting this port (CAN fingerprint only);
# kept empty so the FW query path is a no-op.
FW_QUERY_CONFIG = FwQueryConfig(requests=[])
