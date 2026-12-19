"""Mac and Linux tablet inputs. All samples are synthetic and use no devices."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from openpilot.common.hardware.host import host_inputs
from openpilot.selfdrive.locationd.locationd import CameraMotionEstimator
from openpilot.selfdrive.monitoring.dmonitoringd import wheel_state
from openpilot.selfdrive.monitoring.policy import DriverMonitoring


class Samples(dict):
  valid = True

  def all_checks(self):
    return self.valid


class TestHostInputs(unittest.TestCase):
  def test_declared_devices(self):
    for target in ("macos", "pad5"):
      env = {"ZHPILOT_TARGET": target}
      self.assertEqual(host_inputs(True, env), (True, True, True))
      self.assertEqual(host_inputs(True, env | {"DRIVER_CAM": "0"}), (False, True, True))
      self.assertEqual(host_inputs(True, env | {"ZHPILOT_IMU": "1", "ZHPILOT_GPS": "1"}), (True, False, False))
      self.assertEqual(host_inputs(False, env), (False, False, False))
    for env in ({}, {"ZHPILOT_TARGET": "c3x"}):
      self.assertEqual(host_inputs(True, env), (False, False, False))

  @patch("openpilot.selfdrive.monitoring.policy.Params")
  def test_wheel_policy(self, params):
    params.return_value.get.return_value = 0
    params.return_value.get_bool.return_value = False
    dm = DriverMonitoring(wheel_only=True)
    car = SimpleNamespace(vEgo=20., gearShifter="drive", gasPressed=False, steeringPressed=False, canValid=True)
    sm = Samples(carState=car, selfdriveState=SimpleNamespace(enabled=True))
    sm.updated = dict.fromkeys(sm, True)
    for _ in range(105):
      state = wheel_state(dm, sm)
    self.assertTrue(state.valid)
    self.assertEqual(state.driverMonitoringState.activePolicy, "wheeltouch")
    self.assertEqual(state.driverMonitoringState.alertLevel, "one")
    car.steeringPressed = True
    sm.updated["carState"] = False
    self.assertFalse(wheel_state(dm, sm).valid)
    self.assertLess(dm.awareness, 1.)
    sm.updated["carState"] = True
    car.canValid = False
    self.assertFalse(wheel_state(dm, sm).valid)
    car.canValid = True
    self.assertTrue(wheel_state(dm, sm).driverMonitoringState.wheeltouchPolicyState.driverInteracting)
    self.assertEqual(dm.awareness, 1.)
    car.steeringPressed = False
    for _ in range(610):
      state = wheel_state(dm, sm)
    self.assertTrue(state.driverMonitoringState.noResponseForceDecel)
    self.assertTrue(state.driverMonitoringState.lockout)

  def test_relative_motion(self):
    est = CameraMotionEstimator()
    odo = SimpleNamespace(timestampEof=1_000_000_000, trans=[8., 0., 0.], rot=[0., 0., .05],
                          transStd=[.05]*3, rotStd=[.002]*3)
    sm = Samples(cameraOdometry=odo, extrinsicsCalibration=SimpleNamespace(rpyCalib=[0., 0., 0.]),
                 carState=SimpleNamespace(canValid=True, vEgo=8.))
    sm.logMonoTime = {"cameraOdometry": 1_020_000_000}
    for _ in range(12):
      odo.timestampEof += 50_000_000
      sm.logMonoTime["cameraOdometry"] += 50_000_000
      motion = est.update(sm)
    self.assertTrue(motion.valid)
    self.assertFalse(motion.deviceMotion.sensorsOK)
    self.assertFalse(motion.deviceMotion.orientationNED.valid)
    self.assertGreater(motion.deviceMotion.angularVelocityDevice.z, .01)
    self.assertFalse(est.update(sm).valid)  # repeated frame
    odo.timestampEof += 10_000_000
    sm["carState"].canValid = False
    self.assertFalse(est.update(sm).valid)
    sm["carState"].canValid = True
    odo.rot[0] = float("nan")
    self.assertFalse(est.update(sm).valid)
    odo.rot[0] = 0.
    sm.logMonoTime["cameraOdometry"] += 1_000_000_000
    self.assertFalse(est.update(sm).valid)
