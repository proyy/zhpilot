import json
from pathlib import Path

import pytest

from openpilot.common.params import Params, ParamKeyFlag
from openpilot.common.zhpilot_app_params import CONTROL_KEYS, migrate_legacy_control_params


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
  assert (lower, upper) == (1.4, 2.0)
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
