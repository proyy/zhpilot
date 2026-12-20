"""Stage native builds separately from the working tree."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {"openpilot/common/hardware/comma/id_rsa", "openpilot/common/hardware/comma/updater",
            "openpilot/selfdrive/pandad/tests/bootstub.panda_h7.bin", "prebuilt", "build.json", "openpilot/selfdrive/pandad/pandad",
            "openpilot/system/camerad/camerad",
            "openpilot/system/loggerd/bootlog", "openpilot/system/loggerd/loggerd", "openpilot/system/loggerd/encoderd"}


def git(*args):
  return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def stage(platform, archive=False):
  dest = ROOT / "build" / "zhpilot" / platform / "src"
  dest.mkdir(parents=True, exist_ok=True)
  paths = git("ls-files", "-z", "--cached", "--", "openpilot", "opendbc_repo", "msgq_repo",
              "panda", "rednose_repo", "teleoprtc_repo", "tinygrad_repo", "third_party", "site_scons", "scripts",
              "SConstruct", "start_zhpilot.sh", "launch_*.sh",
              "pyproject.toml", "uv.lock", ".python-version", "RELEASES.md", "README.md", "LICENSE").split("\0")
  manifest = dest.parent / "files.json"
  old = set(json.loads(manifest.read_text())) if manifest.exists() else set()
  files = set()
  changed = False
  for name in paths:
    if not name or name in EXCLUDED or name.startswith(("panda/board/obj/", "openpilot/cereal/gen/")):
      continue
    if name.endswith((".so", ".a", ".dylib", ".o", ".pyc")) or ".so." in name:
      continue
    if platform != "c3x" and name.startswith("openpilot/selfdrive/modeld/models/") and name.endswith(".pkl"):
      continue
    source, target = ROOT / name, dest / name
    if not source.is_file() and not source.is_symlink():
      continue
    files.add(name)
    if target.is_symlink():
      if source.is_symlink() and source.readlink() == target.readlink():
        continue
      target.unlink()
    elif target.exists() and source.is_symlink():
      target.unlink()
    elif target.exists() and target.stat().st_mtime_ns == source.stat().st_mtime_ns and target.stat().st_size == source.stat().st_size:
      continue
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target, follow_symlinks=False)
    changed = True
  for name in old - files:
    if not Path(name).is_absolute() and ".." not in Path(name).parts:
      (dest / name).unlink(missing_ok=True)
  manifest.write_text(json.dumps(sorted(files)))
  (dest / "openpilot/cereal/gen/cpp").mkdir(parents=True, exist_ok=True)
  (dest / "panda/board/obj").mkdir(parents=True, exist_ok=True)
  metadata = {"channel": git("rev-parse", "--abbrev-ref", "HEAD"), "openpilot": {
    "version": (ROOT / "openpilot/common/version.h").read_text().split('"')[1],
    "git_commit": git("rev-parse", "HEAD"), "git_commit_date": git("show", "-s", "--format=%cI", "HEAD"),
    "git_origin": "local", "build_style": platform, "release_notes": (ROOT / "RELEASES.md").read_text().split("\n\n")[0]}}
  build = dest / "build.json"
  if changed or old != files or not build.exists() or json.loads(build.read_text()) != metadata:
    (dest / ".zhpilot-built").unlink(missing_ok=True)
  build.write_text(json.dumps(metadata))
  (dest / ".zhpilot-target").write_text(platform + "\n")
  if archive:
    output = dest.parent / f"zhpilot-{platform}-{metadata['openpilot']['git_commit'][:9]}.tar.gz"
    with tarfile.open(output, "w:gz", compresslevel=3) as tar:
      for name in sorted(files | {"build.json", ".zhpilot-target", "openpilot/cereal/gen/cpp", "panda/board/obj"}):
        tar.add(dest / name, arcname=name, recursive=False)
    print(output)


if __name__ == "__main__":
  parser = argparse.ArgumentParser()
  parser.add_argument("platform", choices=("macos", "pad5", "c3x"))
  parser.add_argument("--archive", action="store_true", help="Create a source-only bundle for a separate device")
  args = parser.parse_args()
  stage(args.platform, args.archive)
