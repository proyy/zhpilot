#!/usr/bin/env python3
"""Stage a C3X source package on /data and run its normal startup installer."""
import fcntl
import hashlib
import os
from pathlib import Path
import pwd
import signal
import subprocess
import sys
import tarfile
import tempfile
import time


def unpack(archive, dest):
  # AGNOS 12.4 provides Python 3.12's data filter. Device-local files are
  # restored separately after extraction into this empty directory.
  with tarfile.open(fileobj=archive, mode="r|gz") as tar:
    for member in tar:
      if not (member.isfile() or member.isdir() or member.issym() or member.islnk()):
        raise ValueError(f"升级包包含不支持的文件类型：{member.name}")
      if Path(member.name).is_absolute() or ".." in Path(member.name).parts:
        raise ValueError(f"升级包路径无效：{member.name}")
      tar.extract(member, dest, filter="data")


def source_root(dest):
  entries = list(dest.iterdir())
  root = dest
  if len(entries) == 1 and entries[0].is_dir() and not entries[0].is_symlink():
    root = entries[0]
  for name in ("start_zhpilot.sh", "install_default_startup.sh"):
    entry = root / name
    if entry.is_symlink() or not entry.is_file() or not os.access(entry, os.X_OK):
      raise ValueError(f"升级包缺少可执行的 {name}")
  for base, dirs, files in os.walk(root):
    for name in dirs + files:
      path = Path(base) / name
      if path.is_symlink() and (os.path.isabs(os.readlink(path)) or not path.resolve().is_relative_to(root)):
        raise ValueError(f"链接超出 zhpilot 源码目录：{path.relative_to(root)}")
  return root


def extract_as_runtime(archive, dest, user):
  # Open the SSH upload as the login user/root, but unpack with the same UID
  # that will run uv, scons and manager after boot.
  if os.geteuid() == user.pw_uid:
    unpack(archive, dest)
    return
  os.chown(dest, user.pw_uid, user.pw_gid)
  pid = os.fork()
  if pid == 0:
    try:
      os.initgroups(user.pw_name, user.pw_gid)
      os.setgid(user.pw_gid)
      os.setuid(user.pw_uid)
      unpack(archive, dest)
    except BaseException as exc:
      print(f"解包失败：{exc}", file=sys.stderr, flush=True)
      os._exit(1)
    os._exit(0)
  if os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) != 0:
    raise ValueError("未能以 zhpilot 运行账户完成解包")


def copy_local(src, dst):
  # cp -a retains the owners of the device's Python packages and SSH key.
  subprocess.run(["cp", "-a", "--", str(src), str(dst)], check=True)


def install(archive_path, digest, data, user, run_installer):
  live, boot = data / "zhpilot", data / "continue.sh"
  with archive_path.open("rb") as archive, tempfile.TemporaryDirectory(prefix=".zhpilot-phone-", dir=data) as tmp:
    if hashlib.file_digest(archive, "sha256").hexdigest() != digest:
      raise ValueError("设备收到的升级包 SHA-256 与手机所选文件不一致")
    archive.seek(0)
    work = Path(tmp)
    work.chmod(0o711)
    dest = work / "source"
    dest.mkdir()
    extract_as_runtime(archive, dest, user)
    source = source_root(dest)
    for name in (".venv", ".c3x-compat", ".ssh"):
      if os.path.lexists(source / name):
        raise ValueError(f"升级包占用了设备本地目录 {name}")
      if os.path.lexists(live / name):
        copy_local(live / name, source / name)
    saved_boot = work / "previous-boot"
    had_boot = os.path.lexists(boot)
    if had_boot:
      copy_local(boot, saved_boot)
    backup = data / f"zhpilot.previous.{time.time_ns()}"
    try:
      if os.path.lexists(live):
        os.rename(live, backup)
      os.rename(source, live)
      run_installer(live / "install_default_startup.sh")
    except BaseException:
      switched = not os.path.lexists(source) and os.path.lexists(live)
      if switched:
        os.rename(live, work / "failed-update")
      if os.path.lexists(backup):
        os.rename(backup, live)
      if switched:
        if had_boot:
          os.replace(saved_boot, boot)
        else:
          boot.unlink(missing_ok=True)
      raise
  return backup if backup.exists() else None


def main():
  data = Path("/data")
  user = pwd.getpwnam("comma")
  if os.geteuid() != 0:
    raise ValueError("安装升级包需要设备的 sudo 权限")
  def interrupted(signum, frame):
    raise InterruptedError("安装连接已中断")
  for sig in (signal.SIGHUP, signal.SIGTERM):
    signal.signal(sig, interrupted)
  # This bootstrap is supplied by the signed app, independently of the archive.
  # It matches the v3.2.5 installer with its checkout fixed to /data/zhpilot.
  bootstrap = sys.stdin.buffer.read(8193)
  if hashlib.sha256(bootstrap).hexdigest() != "19d6cc5ccdf19d47d43fd1b471cf22751f31e85fa5bc8de04c20dd1ee6a772b7":
    raise ValueError("APK 内置的 C3X 开机安装脚本校验失败")
  fd = os.open(data, os.O_RDONLY | os.O_DIRECTORY)
  try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    backup = install(Path(sys.argv[1]), sys.argv[2], data, user,
                     lambda script: subprocess.run(["/bin/bash", "-s"], input=bootstrap, check=True))
  finally:
    os.close(fd)
  print("已安装到 /data/zhpilot，开机入口已就绪。")
  if backup:
    print(f"上一版保留在 {backup}")


if __name__ == "__main__":
  try:
    main()
  except Exception as exc:
    print(f"安装失败：{exc}", file=sys.stderr)
    sys.exit(1)
