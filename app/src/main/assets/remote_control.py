#!/usr/bin/env python3
"""Narrow SSH control API used by the optional Android companion app."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path("/data/zhpilot")
os.environ.setdefault("OPENPILOT_PREFIX", "zhpilot")
sys.path.insert(0, str(ROOT))

from openpilot.common.params import Params  # noqa: E402


PARAMS = {
  "accelResponse": ("ZhPilotAccelResponseScale", 1.0, 1.25),
  "brakeResponse": ("ZhPilotBrakeResponseScale", 1.0, 1.15),
  "turnEntryLatAccel": ("ZhPilotTurnEntryLatAccel", 0.8, 1.6),
  "turnEntryDecel": ("ZhPilotTurnEntryDecel", 0.4, 1.3),
  "turnMaxLatAccel": ("ZhPilotTurnMaxLatAccel", 1.4, 2.2),
}
GIT_REMOTE_RE = re.compile(r"(?:git@[A-Za-z0-9.-]+:[A-Za-z0-9_./-]+|ssh://git@[A-Za-z0-9.-]+/[A-Za-z0-9_./-]+)(?:\.git)?\Z")


def emit(**values):
  print(json.dumps(values, ensure_ascii=False))


def ensure_park_confirmed(request):
  if request.get("parkConfirmed") is not True:
    raise ValueError("请先确认车辆已停稳并挂入 P 档")


def handle(request):
  action = request.get("action")
  params = Params()
  if action == "get":
    return {"ok": True, "values": {
      key: params.get(param, return_default=True) for key, (param, _, _) in PARAMS.items()
    } | {"smartCruiseVision": params.get_bool("SmartCruiseControlVision")}}

  if action == "set":
    ensure_park_confirmed(request)
    values = request.get("values")
    if not isinstance(values, dict):
      raise ValueError("缺少参数对象")
    applied = {}
    for key, value in values.items():
      if key == "smartCruiseVision":
        if not isinstance(value, bool):
          raise ValueError("弯道视觉控制必须为开关值")
        params.put_bool("SmartCruiseControlVision", value, block=True)
        applied[key] = value
        continue
      if key not in PARAMS:
        raise ValueError(f"不允许修改参数：{key}")
      param, lower, upper = PARAMS[key]
      number = float(value)
      if not lower <= number <= upper:
        raise ValueError(f"{key} 超出允许范围 {lower}–{upper}")
      params.put(param, number, block=True)
      applied[key] = number
    return {"ok": True, "applied": applied}

  if action == "registerGitKey":
    ensure_park_confirmed(request)
    key_dir = ROOT / ".ssh"
    private_key = key_dir / "id_ed25519"
    public_key = key_dir / "id_ed25519.pub"
    key_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(key_dir, 0o700)
    if not private_key.exists():
      subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(private_key)],
                     check=True, timeout=15)
      os.chmod(private_key, 0o600)
    return {"ok": True, "publicKey": public_key.read_text(encoding="utf-8").strip()}

  if action == "gitPull":
    ensure_park_confirmed(request)
    remote = str(request.get("remote", "")).strip()
    if not GIT_REMOTE_RE.fullmatch(remote):
      raise ValueError("Git 地址只接受 git@host:owner/repo.git 或 ssh://git@host/owner/repo.git")
    params.put("GitRemote", remote, block=True)
    key = ROOT / ".ssh" / "id_ed25519"
    if not key.exists():
      raise ValueError("请先生成并登记设备 SSH 公钥")
    env = os.environ.copy()
    env["GIT_SSH_COMMAND"] = f"ssh -i {key} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
    repo = ROOT
    if (repo / ".git").exists():
      subprocess.run(["git", "-C", str(repo), "remote", "set-url", "origin", remote],
                     check=True, timeout=15, env=env)
      result = subprocess.run(["git", "-C", str(repo), "pull", "--ff-only"],
                              check=True, timeout=120, capture_output=True, text=True, env=env)
      return {"ok": True, "mode": "pull", "output": result.stdout[-4000:]}
    clone = Path("/data/zhpilot-git")
    if clone.exists() and (clone / ".git").exists():
      subprocess.run(["git", "-C", str(clone), "remote", "set-url", "origin", remote],
                     check=True, timeout=15, env=env)
      result = subprocess.run(["git", "-C", str(clone), "pull", "--ff-only"],
                              check=True, timeout=120, capture_output=True, text=True, env=env)
      return {"ok": True, "mode": "pull", "path": str(clone), "output": result.stdout[-4000:]}
    result = subprocess.run(["git", "clone", "--depth", "1", remote, str(clone)],
                            check=True, timeout=120, capture_output=True, text=True, env=env)
    return {"ok": True, "mode": "clone", "path": str(clone), "output": result.stdout[-4000:]}

  raise ValueError("不支持的远程操作")


def main():
  try:
    request = json.load(sys.stdin)
    response = handle(request)
    emit(**response)
  except Exception as exc:
    emit(ok=False, error=str(exc))
    raise SystemExit(1)


if __name__ == "__main__":
  main()
