#!/usr/bin/env python3
"""SSH operations for the zhpilot Android companion."""
from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path("/data/zhpilot")
CLONE = Path("/data/zhpilot-git")
os.environ["OPENPILOT_PREFIX"] = "zhpilot"
sys.path.insert(0, str(ROOT))

PARAMS = {
  "accelResponse": ("ZhPilotAccelResponseScale", 1.0, 1.25),
  "brakeResponse": ("ZhPilotBrakeResponseScale", 1.0, 1.15),
  "turnEntryLatAccel": ("ZhPilotTurnEntryLatAccel", 0.8, 1.6),
  "turnEntryDecel": ("ZhPilotTurnEntryDecel", 0.4, 1.3),
  "turnMaxLatAccel": ("ZhPilotTurnMaxLatAccel", 1.4, 2.2),
}
VISION = "SmartCruiseControlVision"
GIT_REMOTE_RE = re.compile(r"(?:git@[A-Za-z0-9.-]+:|ssh://git@[A-Za-z0-9.-]+/)[A-Za-z0-9_./-]+\Z")


def vision_available(params):
  from cereal import car, custom
  cp = params.get("CarParamsPersistent")
  if cp:
    with car.CarParams.from_bytes(cp) as profile:
      if (params.get_bool("AlphaLongitudinalEnabled") if profile.alphaLongitudinalAvailable
          else profile.openpilotLongitudinalControl):
        return True
  sp = params.get("CarParamsSPPersistent")
  if sp and params.get_bool("IntelligentCruiseButtonManagement"):
    with custom.CarParamsSP.from_bytes(sp) as profile:
      return bool(profile.intelligentCruiseButtonManagementAvailable)
  return False


def read_params(params):
  keys = {key.decode() if isinstance(key, bytes) else key for key in params.all_keys()}
  values = {}
  ranges = {}
  get_bounds = getattr(params, "get_float_bounds", None)
  for name, (key, lower, upper) in PARAMS.items():
    if key in keys:
      value = params.get(key, return_default=True)
      if value is not None:
        values[name] = value
        ranges[name] = (get_bounds(key) if get_bounds else None) or (lower, upper)
  if VISION in keys:
    values["smartCruiseVision"] = params.get_bool(VISION)
  return {"values": values, "ranges": ranges, "visionAvailable": VISION in keys and vision_available(params)}


def set_params(params, requested):
  current = read_params(params)
  if not isinstance(requested, dict) or not requested:
    raise ValueError("没有要保存的参数")
  writes = {}
  for name, value in requested.items():
    if name not in current["values"]:
      raise ValueError(f"当前固件不支持参数 {name}")
    if name == "smartCruiseVision":
      if not isinstance(value, bool) or not current["visionAvailable"]:
        raise ValueError("当前车型配置未启用视觉弯道控制所需的纵向控制或巡航按键管理")
      writes[name] = (VISION, value)
    else:
      key = PARAMS[name][0]
      lower, upper = current["ranges"][name]
      if type(value) not in (float, int) or not lower <= value <= upper:
        raise ValueError(f"{name} 超出允许范围 {lower}–{upper}")
      writes[name] = (key, float(value))
  touched = []
  try:
    for name, (key, value) in writes.items():
      if value != current["values"][name]:
        touched.append((key, params.get(key), value))
        params.put(key, value, block=True)
    result = read_params(params)
    for name, (_, value) in writes.items():
      actual = result["values"].get(name)
      if actual is None or not math.isclose(actual, value, abs_tol=1e-6):
        raise RuntimeError(f"{name} 回读与写入值不一致")
    return result
  except Exception:
    for key, previous, attempted in reversed(touched):
      actual = params.get(key)
      if actual is not None and math.isclose(actual, attempted, abs_tol=1e-6):
        if previous is None:
          params.remove(key)
        else:
          params.put(key, previous, block=True)
    raise


def run(args, *, env=None, timeout=30):
  result = subprocess.run(args, capture_output=True, text=True, env=env, timeout=timeout)
  if result.returncode:
    raise ValueError((result.stderr or result.stdout or f"{args[0]} 退出码 {result.returncode}").strip()[-2000:])
  return result.stdout.strip()


def git_operation(action, request):
  import pwd
  import stat

  # v1.0.0 generated these files as root. Adopt only the existing device
  # key inside its real directory, then run git and keygen as the boot user.
  remote = request.get("remote", "")
  if action == "gitPull" and (not isinstance(remote, str) or not GIT_REMOTE_RE.fullmatch(remote)
                              or ".." in remote.replace(":", "/").split("/")):
    raise ValueError("请填写 Git SSH 仓库地址")
  user = pwd.getpwnam("comma")
  key_dir = ROOT / ".ssh"
  if os.geteuid() == 0:
    if ROOT.is_symlink() or key_dir.is_symlink():
      raise ValueError("设备 Git 密钥目录不能是软链接")
    if not ROOT.exists():
      ROOT.mkdir(mode=0o755)
      with _directory(ROOT) as fd:
        os.fchown(fd, user.pw_uid, user.pw_gid)
    key_dir.mkdir(mode=0o700, exist_ok=True)
    with _directory(key_dir) as fd:
      os.fchown(fd, user.pw_uid, user.pw_gid)
      os.fchmod(fd, 0o700)
      for name, mode in (("id_ed25519", 0o600), ("id_ed25519.pub", 0o644)):
        try:
          child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        except FileNotFoundError:
          continue
        try:
          st = os.fstat(child)
          if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError("设备 Git 密钥文件类型异常")
          os.fchown(child, user.pw_uid, user.pw_gid)
          os.fchmod(child, mode)
        finally:
          os.close(child)
    if action == "gitPull" and (key_dir / "id_ed25519").is_file() and not (ROOT / ".git").exists() and not CLONE.exists():
      CLONE.mkdir(mode=0o755, exist_ok=True)
      with _directory(CLONE) as fd:
        os.fchown(fd, user.pw_uid, user.pw_gid)
    os.initgroups(user.pw_name, user.pw_gid)
    os.setgid(user.pw_gid)
    os.setuid(user.pw_uid)
    os.environ.update(HOME=user.pw_dir, USER=user.pw_name, LOGNAME=user.pw_name)
    os.chdir(user.pw_dir)
  key_dir.mkdir(mode=0o700, exist_ok=True)
  with _directory(key_dir) as fd:
    fcntl.flock(fd, fcntl.LOCK_EX)
    key = key_dir / "id_ed25519"
    public = key_dir / "id_ed25519.pub"
    if action == "registerGitKey":
      if not key.exists():
        run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)])
      if not public.exists():
        public.write_text(run(["ssh-keygen", "-y", "-f", str(key)]) + "\n")
      return {"publicKey": public.read_text().strip()}
    if not key.is_file():
      raise ValueError("请先生成并登记设备 SSH 公钥")
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0",
               GIT_SSH_COMMAND=f"ssh -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -i {key}")
    repo = ROOT if (ROOT / ".git").exists() else CLONE
    if repo == CLONE and repo.exists() and not os.access(repo / (".git" if (repo / ".git").exists() else "."), os.W_OK):
      # An older app could create a root-owned clone. Keep its checkout intact.
      repo = Path(user.pw_dir) / "zhpilot-git"
    if not (repo / ".git").exists():
      out = run(["git", "clone", "--depth", "1", "--", remote, str(repo)], env=env, timeout=150)
      return {"mode": "clone", "path": str(repo), "output": out}
    branch = run(["git", "-C", str(repo), "symbolic-ref", "--short", "HEAD"])
    tracked = subprocess.run(["git", "-C", str(repo), "config", "--get", f"branch.{branch}.merge"],
                             capture_output=True, text=True, check=False)
    ref = tracked.stdout.strip() if tracked.returncode == 0 else f"refs/heads/{branch}"
    out = run(["git", "-C", str(repo), "pull", "--ff-only", "--", remote, ref], env=env, timeout=150)
    if "origin" in run(["git", "-C", str(repo), "remote"]).splitlines():
      run(["git", "-C", str(repo), "remote", "set-url", "origin", remote])
    return {"mode": "pull", "path": str(repo), "output": out}


@contextmanager
def _directory(path):
  fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
  try:
    yield fd
  finally:
    os.close(fd)


def handle(request):
  action = request.get("action")
  if action != "get" and request.get("parkConfirmed") is not True:
    raise ValueError("请先确认车辆已停稳并挂入 P 档")
  if action in ("get", "set"):
    from openpilot.common.params import Params
    params = Params()
    return read_params(params) if action == "get" else set_params(params, request.get("values"))
  if action in ("registerGitKey", "gitPull"):
    return git_operation(action, request)
  raise ValueError("不支持的远程操作")


if __name__ == "__main__":
  try:
    request = json.load(sys.stdin)
    with _directory(ROOT.parent) as fd:
      lock = fcntl.LOCK_SH if request.get("action") == "get" else fcntl.LOCK_EX
      try:
        fcntl.flock(fd, lock | fcntl.LOCK_NB)
      except BlockingIOError as exc:
        raise ValueError("设备正在处理另一项管理操作，请稍后重试") from exc
      result = handle(request)
    print(json.dumps(dict(ok=True, **result), ensure_ascii=False))
  except Exception as exc:
    print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
    sys.exit(1)
