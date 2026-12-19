#!/usr/bin/env python3
from math import isfinite

import openpilot.cereal.messaging as messaging
from openpilot.common.hardware.host import WHEEL_ONLY
from openpilot.common.params import Params
from openpilot.common.realtime import DT_DMON, Ratekeeper, config_realtime_process
from openpilot.selfdrive.monitoring.policy import DriverMonitoring


def wheel_state(dm, sm):
  # Both sources run at 100 Hz. Never credit repeated steering or pedal input.
  valid = sm.all_checks() and all(sm.updated.values()) and sm['carState'].canValid and isfinite(sm['carState'].vEgo)
  if valid:
    dm.run_step(sm)
  else:
    dm.driver_interacting = False
  return dm.get_state_packet(valid=valid)


def dmonitoringd_thread():
  config_realtime_process([0, 1, 2, 3], 5)

  params = Params()
  pm = messaging.PubMaster(['driverMonitoringState'])
  DM = DriverMonitoring(rhd_saved=params.get_bool("IsRhdDetected"), always_on=params.get_bool("AlwaysOnDM"), wheel_only=WHEEL_ONLY)

  if WHEEL_ONLY:
    sm = messaging.SubMaster(['carState', 'selfdriveState'], frequency=1. / DT_DMON)
    rk = Ratekeeper(1. / DT_DMON)
    while True:
      sm.update(0)
      pm.send('driverMonitoringState', wheel_state(DM, sm))
      if rk.frame % 40 == 0:
        DM.always_on = params.get_bool("AlwaysOnDM")
      rk.keep_time()

  sm = messaging.SubMaster(['driverStateV2', 'extrinsicsCalibration', 'carState', 'selfdriveState', 'modelV2'], poll='driverStateV2')
  demo_mode=False

  # 20Hz <- dmonitoringmodeld
  while True:
    sm.update()
    if not sm.updated['driverStateV2']:
      # iterate when model has new output
      continue

    valid = sm.all_checks()
    if demo_mode and sm.valid['driverStateV2']:
      DM.run_step(sm, demo=True)
    elif valid:
      DM.run_step(sm, demo=demo_mode)

    # publish
    dat = DM.get_state_packet(valid=valid)
    pm.send('driverMonitoringState', dat)

    # load live always-on toggle
    if sm['driverStateV2'].frameId % 40 == 1:
      DM.always_on = params.get_bool("AlwaysOnDM")
      demo_mode = params.get_bool("IsDriverViewEnabled")

    # save rhd virtual toggle every 5 mins
    if (sm['driverStateV2'].frameId % 6000 == 0 and not demo_mode and
     DM.wheelpos_offsetter.filtered_stat.n > DM.settings._WHEELPOS_FILTER_MIN_COUNT and
     DM.wheel_on_right == (DM.wheelpos_offsetter.filtered_stat.M > DM.settings._WHEELPOS_THRESHOLD)):
      params.put_bool("IsRhdDetected", DM.wheel_on_right)

def main():
  dmonitoringd_thread()


if __name__ == '__main__':
  main()
