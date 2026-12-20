"""Host-only process test. Synthetic camera and CAN, private msgq and Params, no Panda transport."""
from collections import Counter
import os
import subprocess
import sys
import time

import numpy as np

from opendbc.car import structs
from opendbc.car.gwm.fingerprints import FINGERPRINTS, REQUIRED_PT
from opendbc.car.gwm.protocol import TX_TIMEOUT_NS
from opendbc.car.gwm.tests.helpers import Chassis, DG, MK4, RAPTOR, TANK, engagement
from opendbc.car.gwm.values import CAR
from opendbc.safety.tests.libsafety import libsafety_py
from openpilot.cereal import messaging
from openpilot.common.hardware.host import HOST_WEBCAM, NO_IMU, NO_GPS, WHEEL_ONLY
from openpilot.common.params import Params
from openpilot.common.prefix import OpenpilotPrefix
from openpilot.selfdrive.locationd.calibrationd import Calibrator, INPUTS_NEEDED
from openpilot.selfdrive.pandad import can_list_to_can_capnp
from openpilot.selfdrive.pandad.pandad_api_impl import SENDCAN_CLOCK
from openpilot.system.camerad.webcam.camera import Frame, bgr_to_nv12
from openpilot.system.camerad.webcam.camerad import Camerad
from openpilot.system.camerad.webcam.devices import Device

MODULES = ("car.card", "modeld.modeld", "locationd.locationd", "locationd.calibrationd", "locationd.paramsd",
           "locationd.lagd", "locationd.torqued", "selfdrived.selfdrived", "controls.controlsd", "controls.radard",
           "controls.plannerd", "monitoring.dmonitoringd")


def prepare(alpha):
  params = Params()
  for key in params.all_keys():
    default = params.get_default_value(key)
    if default is not None:
      params.put(key, default, block=True)
  params.put_bool("OpenpilotEnabledToggle", True, block=True)
  params.put_bool("AlphaLongitudinalEnabled", alpha, block=True)
  # A stationary grey test image cannot supply a road calibration.
  calibration = Calibrator()
  calibration.reset(valid_blocks=INPUTS_NEEDED)
  calibration.update_status()
  params.put("CalibrationParams", calibration.get_msg(True).to_bytes(), block=True)
  return params


class TestBus:
  def __init__(self, car, alpha):
    self.chassis = Chassis(car, alpha=alpha)
    self.car, self.alpha = car, alpha
    self.period = {a: round(100 / (state.frequency or 10)) for cp in self.chassis.ci.can_parsers.values()
                   for a, state in cp.message_states.items()}
    # Include fingerprint-only addresses, without duplicating parsed frames.
    self.extra = [(a, bytes(FINGERPRINTS[car][0][a]), 0) for a in REQUIRED_PT[car] - self.period.keys()]

  def frames(self, tick, delta):
    # Hold the stalk down for 100 ms, return to rest, cancel after 1.4 s.
    values = engagement(self.car, self.alpha, 5 if 0 <= delta < 10 else 6 if 10 <= delta < 140 else 0)
    values.setdefault(0xA1, {}).update(STEERING_ANGLE=0, STEERING_RATE=0, AP_CANCEL_COMMAND=int(140 <= delta < 150))
    if self.car in (TANK, RAPTOR):
      values[0x143] = {"BRAKE_CMD": 0, "GAS_CMD": 0}
    if self.car == RAPTOR:
      count = (tick // 10) % 15
      values.setdefault(0x2AB, {}).update(COUNTER=count, OEM_TARGET_COUNTER=count)
    if self.car == DG:
      values[0x162] = {"DRIVER_STEERING_TORQUE": 0}
    else:
      values[0x147] = {"DRIVER_TORQUE" if self.car == MK4 else "B_RX_DRIVER_TORQUE": 0}
    self.chassis.step(values, skip={a for a, period in self.period.items() if tick % period})
    return self.chassis.frames + self.extra


def drive(car, alpha, safety, procs):
  params = prepare(alpha)
  bus = TestBus(car, alpha)
  pm = messaging.PubMaster(["can", "pandaStates", "peripheralState", "deviceState", "managerState"])
  sm = messaging.SubMaster(["carState", "onroadEvents", "selfdriveState", "carControl", "vehicleParameters", "deviceMotion"])
  send = messaging.sub_sock("sendcan")
  server = Camerad({"ROAD": Device(0, "ROAD", "IMX678")})
  image = bgr_to_nv12(np.full((1080, 1920, 3), 50, np.uint8), (1344, 760), None)
  for name in MODULES:
    cmd = [sys.executable, "-c", f"from openpilot.selfdrive.{name} import main; main()"]
    procs[name] = subprocess.Popen(cmd, env=dict(os.environ, SKIP_FW_QUERY="1", FINGERPRINT=""))

  counts = Counter()
  start = time.monotonic()
  arm = cfg = None
  for tick in range(2000):
    sm.update(0)
    for name, proc in procs.items():
      if proc.poll() is not None:
        raise RuntimeError(f"{name} stopped with {proc.returncode}")
    for event in messaging.drain_sock(send):
      for frame in event.sendcan:
        addr = frame.address
        age = time.clock_gettime_ns(SENDCAN_CLOCK) - event.logMonoTime
        if not 0 <= age < TX_TIMEOUT_NS:
          raise RuntimeError(f"{car} stale sendcan at {tick}, age {age} ns")
        packet = libsafety_py.make_CANPacket(addr, frame.src, frame.dat)
        if cfg is None or not event.valid or not safety.safety_tx_hook(packet) or safety.safety_fwd_hook(2, addr) != -1:
          raise RuntimeError(f"{car} rejected TX or failed to suppress stock {addr:#x} at {tick}")
        counts[addr] += 1

    if tick % 10 == 0 and cfg is None and params.get_bool("FirmwareQueryDone") and params.get_bool("ControlsReady"):
      cp = messaging.log_from_bytes(params.get("CarParams"), structs.CarParams)
      if cp.carFingerprint != car or cp.openpilotLongitudinalControl != alpha or cp.passive:
        raise RuntimeError(f"Incorrect profile for {car}, got {cp.carFingerprint}")
      cfg = cp.safetyConfigs[0]
      if cfg.safetyModel != "gwm" or safety.set_safety_hooks(cfg.safetyModel.raw, cfg.safetyParam) != 0:
        raise RuntimeError(f"Failed to configure {car}")
      safety.init_tests()

    state = sm["selfdriveState"]
    if arm is None and cfg is not None and tick >= 700 and tick % 10 == 0 and state.engageable:
      arm = tick
    delta = tick - arm if arm is not None else -1
    if 25 <= delta < 140:
      cc = sm["carControl"]
      if not (state.enabled and state.active and cc.latActive and cc.longActive == alpha and safety.get_controls_allowed()):
        raise RuntimeError(f"{car} did not maintain control at {delta}, events {[str(e.name) for e in sm['onroadEvents']]}")
    if delta >= 170:
      if state.enabled or safety.get_controls_allowed() or any(safety.safety_fwd_hook(2, a) != 0 for a in (0x12B, 0x143)):
        raise RuntimeError(f"{car} did not return control on cancel")
      expected = {0x12B, 0x143} if alpha else {0x12B}
      if set(counts) != expected or min(counts.values()) < 60:
        raise RuntimeError(f"{car} unexpected frame counts {counts}")
      print(f"GWM OK {car} {'OP' if alpha else 'ACC'} steer={counts[0x12B]} long={counts[0x143]} cancel=OK")
      return

    frames = bus.frames(tick, delta)
    if cfg is not None:
      safety.set_timer((tick + 1) * 10000)
      for addr, data, src in frames:
        if not safety.safety_rx_hook(libsafety_py.make_CANPacket(addr, src, data)):
          raise RuntimeError(f"{car} rejected RX {addr:#x} at {tick}")
      if tick % 100 == 0:
        safety.safety_heartbeat_check()
        safety.safety_tick()
    if tick % 50 == 0:
      msg = messaging.new_message("deviceState", valid=True)
      msg.deviceState.deviceType = "pc"
      msg.deviceState.started = True
      msg.deviceState.freeSpacePercent = 75.
      pm.send("deviceState", msg)
      for name in ("peripheralState", "managerState"):
        pm.send(name, messaging.new_message(name, valid=True))
    if tick % 10 == 0:
      if cfg is not None:
        safety.safety_heartbeat(sm.valid["selfdriveState"] and state.enabled)
      msg = messaging.new_message("pandaStates", 1, valid=True)
      ps = msg.pandaStates[0]
      ps.safetyModel = cfg.safetyModel if cfg is not None else "elm327"
      ps.safetyParam = cfg.safetyParam if cfg is not None else 0
      ps.controlsAllowed = cfg is not None and safety.get_controls_allowed()
      ps.safetyRxChecksInvalid = cfg is not None and not safety.safety_config_valid()
      ps.ignitionLine = True
      pm.send("pandaStates", msg)
    if tick % 5 == 0:
      now = time.monotonic_ns()
      server.publish(1 + tick // 5, {"ROAD": Frame(now, now, image)})
    pm.send("can", can_list_to_can_capnp(frames))
    deadline = start + (tick + 1) * .01
    while (left := deadline - time.monotonic()) > 0:
      time.sleep(min(.0015, left))
  raise RuntimeError(f"{car} test timed out, events {[str(e.name) for e in sm['onroadEvents']]}")


def main():
  if os.getenv("LOG_ROOT") or not (HOST_WEBCAM and NO_IMU and NO_GPS and WHEEL_ONLY and os.getenv("NOBOARD") == "1"):
    raise RuntimeError("Use --gwm-smoke on a host")
  safety = libsafety_py.ffi.dlopen(libsafety_py._build_libsafety(release=True))
  for car in CAR:
    for alpha in (False, True):
      with OpenpilotPrefix():
        procs = {}
        try:
          drive(car, alpha, safety, procs)
        finally:
          for proc in procs.values():
            proc.terminate()
          for proc in procs.values():
            try:
              proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
              proc.kill()
              proc.wait()


if __name__ == "__main__":
  main()
