# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.
"""Small macOS-only conventions shared by the UI and manager."""

# Exit status the UI uses when the user closes its native window on a desktop
# host. The manager sees this status before its restart-if-crash logic and
# shuts the whole stack down instead of re-launching the UI.
MACOS_UI_CLOSED_EXIT_CODE = 42
