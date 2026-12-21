"""Mac and Linux tablet inputs. All samples are synthetic and use no devices."""
import unittest
from types import SimpleNamespace

from opendbc.car.gwm.tests.helpers import Chassis, MK4
from openpilot.cereal import log
from openpilot.common.hardware.host import host_inputs
from openpilot.selfdrive.locationd.locationd import CameraMotionEstimator
from openpilot.selfdrive.locationd.paramsd import CameraMotionSamples, VehicleParamsLearner
from openpilot.selfdrive.monitoring.policy import no_dm_state_packet


class Samples(dict):
  valid = True

  def all_checks(self):
    return self.valid


class TestHostInputs(unittest.TestCase):
  def test_camera_only_vehicle_parameters(self):
    cp = Chassis(MK4).ci.CP
    learner = VehicleParamsLearner(cp, cp.steerRatio, 1., 0.)
    samples = CameraMotionSamples()
    motion = log.DeviceMotion.new_message(inputsOK=True, posenetOK=True, sensorsOK=False)
    motion.angularVelocityDevice.valid = True
    motion.angularVelocityDevice.zStd = .01
    calib = log.ExtrinsicsCalibration.new_message(rpyCalib=[0., 0., 0.], calStatus="calibrated")
    sm = Samples(deviceMotion=motion, extrinsicsCalibration=calib)
    # Vision reports a pose 100 ms before exposure, plus the host inference delay.
    for i in range(300):
      t = 2_000_000_000 + i * 50_000_000
      motion.timestamp = t - 120_000_000
      sm['carState'] = SimpleNamespace(canValid=True, vEgo=15. + i * .01, steeringAngleDeg=0., gearShifter="drive")
      sm.logMonoTime = {"carState": t, "deviceMotion": t + 1_000_000}
      sm.updated = dict.fromkeys(sm, True)
      self.assertEqual(samples.update(sm, learner), i >= 3)
      if i >= 3:
        self.assertAlmostEqual(learner.observed_speed, 15. + (i - 3) * .01)
        self.assertAlmostEqual(learner.kf.t, motion.timestamp * 1e-9)
        self.assertTrue(learner.get_msg(True).vehicleParameters.valid)
    self.assertFalse(samples.update(sm, learner))  # duplicated pose
    motion.timestamp = t + 2_000_000
    self.assertFalse(samples.update(sm, learner))  # future pose
    sm.updated['carState'] = False
    sm.logMonoTime['deviceMotion'] = t + 250_000_000
    motion.timestamp = t + 100_000_000
    self.assertFalse(samples.update(sm, learner))  # stale steering
    sm.valid = False
    self.assertFalse(samples.update(sm, learner))

  def test_declared_devices(self):
    for target in ("macos", "pad5"):
      env = {"ZHPILOT_TARGET": target}
      self.assertEqual(host_inputs(True, env), (True, True, True))
      self.assertEqual(host_inputs(True, env | {"DRIVER_CAM": "0"}), (False, True, True))
      self.assertEqual(host_inputs(True, env | {"ZHPILOT_IMU": "1", "ZHPILOT_GPS": "1"}), (True, False, False))
      self.assertEqual(host_inputs(True, env | {"DRIVER_CAM": "0", "ZHPILOT_NO_DM": "1"}), (True, True, True))
      self.assertEqual(host_inputs(False, env), (False, False, False))
    for env in ({}, {"ZHPILOT_TARGET": "c3x"}):
      self.assertEqual(host_inputs(True, env), (False, False, False))
    # comma hardware only disables DM when explicitly declared
    self.assertEqual(host_inputs(False, {}), (False, False, False))
    self.assertEqual(host_inputs(False, {"ZHPILOT_NO_DM": "1"}), (True, False, False))

  def test_no_dm_neutral(self):
    # No-DM installs publish a benign state: no alerts, no lockout, no decel.
    dat = no_dm_state_packet(rhd=False)
    self.assertTrue(dat.valid)
    dm = dat.driverMonitoringState
    self.assertEqual(dm.activePolicy, "wheeltouch")
    self.assertEqual(dm.alertLevel, "none")
    self.assertFalse(dm.lockout)
    self.assertFalse(dm.alwaysOnLockout)
    self.assertFalse(dm.noResponseForceDecel)
    self.assertFalse(dm.visionPolicyState.faceDetected)
    self.assertEqual(dm.visionPolicyState.awarenessPercent, 100)
    self.assertEqual(dm.wheeltouchPolicyState.awarenessPercent, 100)
    self.assertTrue(no_dm_state_packet(rhd=True).driverMonitoringState.isRHD)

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
