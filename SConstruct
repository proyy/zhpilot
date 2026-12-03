import os
import sys

# zhpilot: restore the upstream "build at startup" logic for the panda firmware.
# The prebuilt native binaries are kept as-is; the panda firmware (which embeds the
# GWM safety model in opendbc/safety) is rebuilt from source on every build so it can
# never go stale relative to the safety code, then pandad auto-flashes it by signature.

# Make the opendbc package importable for panda/SConscript (it reads opendbc.INCLUDE_PATH).
for p in [os.path.abspath("opendbc_repo")]:
  if p not in sys.path:
    sys.path.insert(0, p)

# zhpilot bench/development build: DEBUG profile so ALLOW_DEBUG is defined.
# The bootstub only accepts a debug-signed firmware when it is built with
# ALLOW_DEBUG (a RELEASE bootstub verifies the release key only and rejects the
# debug key). We sign with the repository development (debug) cert, so the
# bootstub must be built with ALLOW_DEBUG for the firmware to boot.
# Overridable: set RELEASE=1 + CERT=<release key> for a release-signed image.
os.environ.setdefault("RELEASE", "")
os.environ.setdefault("CERT", os.path.abspath("panda/board/certs/debug"))
# Only the zhpilot vehicle build fixes the H7 routing for the GWM C3X harness.
os.environ["ZHPILOT_C3X_GWM"] = "1"

SetOption('num_jobs', max(1, (os.cpu_count() or 1) // 2))
Decider('MD5')

# panda firmware (panda_h7 / jungle / body) + libpanda safety test library
SConscript('panda/SConscript')
if os.getenv("ZHPILOT_REBUILD") == "1":
  AlwaysBuild("panda/board/obj/panda_h7/main.elf")
