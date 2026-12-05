import json
from pathlib import Path

import pytest

from openpilot.common.params import Params, ParamKeyFlag
from openpilot.common.zhpilot_app_params import CONTROL_KEYS, migrate_legacy_control_params, read_control_values
from openpilot.common.zhpilot_tuning import read_values, write_control_values


def test_legacy_migration_is_independent_and_repeatable(tmp_path):
  params = Params(str(tmp_path / "params"))
  old = tmp_path / "control.json"
  old.write_text(json.dumps({"accelResponse": 1.2, "brakeResponse": None, "turnEntryDecel": "invalid",
                             "turnEntryLatAccel": True, "turnMaxLatAccel": 2.2}))
  migrate_legacy_control_params(params, old)
  assert {name: params.get(key) for name, key in CONTROL_KEYS.items()} == {
    "accelResponse": 1.2, "brakeResponse": None, "turnEntryDecel": None, "turnEntryLatAccel": None, "turnMaxLatAccel": 2.0,
  }
  params.put(CONTROL_KEYS["accelResponse"], 1.1, block=True)
  migrate_legacy_control_params(params, old)
  params.clear_all(ParamKeyFlag.CLEAR_ON_MANAGER_START)
  assert params.get(CONTROL_KEYS["accelResponse"]) == 1.1


def test_vehicle_float_bounds(tmp_path):
  params = Params(str(tmp_path / "params"))
  key = CONTROL_KEYS["turnMaxLatAccel"]
  lower, upper = params.get_float_bounds(key)
  assert (lower, upper) == (0.5, 2.0)
  for value in (upper, lower):
    params.put(key, value, block=True)
    assert params.get(key) == value
  for value in (2.05, float("nan"), float("inf")):
    with pytest.raises(ValueError):
      params.put(key, value, block=True)
    assert params.get(key) == lower
  Path(params.get_param_path(key)).write_text("nan")
  assert params.get(key) is None
  assert params.get(key, return_default=True) == upper


def test_329_tuning_and_installed_companion_share_settings(tmp_path):
  params = Params(str(tmp_path / "params"))
  write_control_values(params, {"accelResponse": 1.2, "followStopDistanceMeters": 5.5, "laneCenterAssist": False})
  assert params.get(CONTROL_KEYS["accelResponse"]) == 1.2
  params.put(CONTROL_KEYS["accelResponse"], 1.1, block=True)
  write_control_values(params, {"turnEntryDecel": 0.8})
  for values in (read_control_values(params), read_values(params)):
    assert values["accelResponse"] == 1.1
    assert values["turnEntryDecel"] == 0.8
    assert values["followStopDistanceMeters"] == 5.5
    assert values["laneCenterAssist"] is False
