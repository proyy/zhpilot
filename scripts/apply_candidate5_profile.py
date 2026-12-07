#!/usr/bin/env python3
"""Explicit parked-only application; never registered as a startup process."""
import argparse
import json
import time
from pathlib import Path
from openpilot.common.params import Params
from openpilot.common.zhpilot_tuning import candidate5_profile, ensure_parked, get_tuning, set_tuning, atomic_write, control_path


def main():
  parser = argparse.ArgumentParser(description='候选5预设：只在P档、停稳、CAN有效并退出接管时写入。')
  parser.add_argument('--apply', action='store_true')
  args = parser.parse_args()
  profile = candidate5_profile()
  if not args.apply:
    print(json.dumps(dict(profile=profile,applied=False),ensure_ascii=False,indent=2))
    return
  params = Params()
  request = dict(parkConfirmed=True, values=profile['values'])
  ensure_parked(params,request)
  previous = get_tuning(params)
  backup = dict(createdUnix=time.time(), previous={k:previous['values'][k] for k in profile['values']},
                controlFileBefore=control_path(params).read_text(encoding='utf-8') if control_path(params).exists() else None)
  path = control_path(params).parent/'backups'/('candidate5-'+time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())+'-'+str(time.monotonic_ns())+'.json')
  atomic_write(path,json.dumps(backup,ensure_ascii=False,indent=2))
  result = set_tuning(params,request)
  print(json.dumps(dict(result=result,backup=str(path),note=profile['note']),ensure_ascii=False,indent=2))


if __name__=='__main__':
  main()
