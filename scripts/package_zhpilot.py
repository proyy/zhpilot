#!/usr/bin/env python3
"""Export a pinned zhpilot tag with version metadata for a Git-free checkout."""
import argparse
import gzip
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git(*args: str) -> str:
  return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def main() -> None:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("tag")
  parser.add_argument("--output", type=Path, default=ROOT / "build/releases")
  args = parser.parse_args()
  tag = args.tag
  commit = git("rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}")
  version_notes = git("show", f"{commit}:VERSION_ZHPILOT.txt")
  if tag != version_notes.splitlines()[0]:
    parser.error("tag does not match the archived VERSION_ZHPILOT.txt")
  manifest_path = "panda/board/obj/gwm_h7_build.json"
  if git("ls-tree", commit, manifest_path):
    firmware = json.loads(git("show", f"{commit}:{manifest_path}"))
    style = "prebuilt-development"
  else:
    safety = "opendbc_repo/opendbc/safety/modes/gwm.h"
    dbcs = ["opendbc_repo/opendbc/dbc/gwm_tank_500_pt.dbc", "opendbc_repo/opendbc/dbc/gwm_haval_raptor_pt.dbc"]
    inputs = {path: hashlib.sha256(subprocess.check_output(["git", "show", f"{commit}:{path}"], cwd=ROOT)).hexdigest()
              for path in ["SConstruct", "panda/SConscript", "panda/board/main.c", safety, *dbcs]}
    firmware = {"source_commit": commit, "target_path": "panda/board/obj/panda_h7.bin.signed", "source_sha256": inputs}
    style = "source-built-panda-development"
  version = git("show", f"{commit}:sunnypilot/common/version.h").split('"')[1]
  metadata = json.loads(git("show", f"{commit}:build.json")) if git("ls-tree", commit, "build.json") else {}
  metadata.setdefault("channel", f"dev-{tag}")
  source = metadata.setdefault("openpilot", {})
  source.setdefault("version", f"{version}-{tag}")
  source.setdefault("release_notes", version_notes)
  source.setdefault("git_origin", "")
  source.setdefault("build_style", style)
  source.update(git_commit=commit, git_commit_date=git("show", "-s", "--format=%ci", commit))
  metadata["gwm_h7"] = firmware
  payload = json.dumps(metadata, ensure_ascii=False, indent=2) + "\n"
  directory = args.output.resolve()
  directory.mkdir(parents=True, exist_ok=True)
  archive = directory / f"{tag}.tar.gz"
  with tempfile.TemporaryDirectory(dir=directory) as tmp:
    raw = Path(tmp) / "tree.tar"
    subprocess.run(["git", "-c", "tar.umask=0022", "archive", "--format=tar", "--prefix=zhpilot/",
                    f"--add-virtual-file=zhpilot/build.json:{payload}", "-o", str(raw), commit,
                    "--", ".", ":(exclude)build.json"], cwd=ROOT, check=True)
    packed = Path(tmp) / archive.name
    with raw.open("rb") as source, packed.open("wb") as target, gzip.GzipFile(filename="", mode="wb", fileobj=target,
                                                                             compresslevel=6, mtime=0) as compressed:
      shutil.copyfileobj(source, compressed, length=1024 * 1024)
    with packed.open("rb") as source:
      digest = hashlib.file_digest(source, "sha256").hexdigest()
    checksum = Path(tmp) / f"{archive.name}.sha256"
    checksum.write_text(f"{digest}  {archive.name}\n")
    packed.replace(archive)
    checksum.replace(directory / checksum.name)
  print(f"{digest}  {archive}")


if __name__ == "__main__":
  main()
