from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.updated.zhpilot import BRANCH, BUSY, REQUEST, SHA
from openpilot.system.ui.widgets import Widget, DialogResult
from openpilot.system.ui.widgets.confirm_dialog import ConfirmDialog
from openpilot.system.ui.widgets.list_view import button_item, text_item
from openpilot.system.ui.widgets.scroller_tici import Scroller


STATUS = {
  "idle": tr_noop("Manual updates only"),
  "checking": tr_noop("Checking GitHub…"),
  "current": tr_noop("Up to date"),
  "available": tr_noop("New version"),
  "preparing": tr_noop("Downloading and building…"),
  "ready": tr_noop("Ready to install"),
  "restarting": tr_noop("Restarting ZHPilot…"),
  "interrupted": tr_noop("Stopped. Turn ignition off and retry."),
  "timeout": tr_noop("Update timed out. Retry."),
  "check_failed": tr_noop("Cannot reach GitHub. Retry."),
  "build_failed": tr_noop("Download or build failed. Check update.log."),
  "failed": tr_noop("Update failed. Current build kept."),
  "unavailable": tr_noop("Use the ZHPilot launcher"),
}


class SoftwareLayout(Widget):
  def __init__(self):
    super().__init__()

    self._version_item = text_item(lambda: tr("Current Version"), ui_state.params.get("UpdaterCurrentDescription") or "")
    self._state = "unavailable"
    self._sha = ""
    self._status = text_item(lambda: tr("Update status"), "")
    self._scroller = Scroller([
      self._version_item,
      text_item(lambda: tr("Update source"), f"GitHub · proyy/zhpilot · {BRANCH}"),
      self._status,
      button_item(lambda: tr("Check for updates"), lambda: tr("Check"), callback=lambda: self._request("check"),
                  enabled=lambda: self._can_update() and self._state not in BUSY),
      button_item(lambda: tr("Install Update") if self._state == "ready" else tr("Download and build"),
                  lambda: tr("Install") if self._state == "ready" else tr("Download"), callback=self._on_upgrade,
                  enabled=lambda: self._can_update() and self._state in ("available", "ready") and bool(SHA.fullmatch(self._sha))),
      button_item(lambda: tr("Uninstall"), lambda: tr("UNINSTALL"), callback=self._on_uninstall),
    ], line_separator=True, spacing=0)

  def show_event(self):
    super().show_event()
    self._scroller.show_event()

  def _render(self, rect):
    self._scroller.render(rect)

  def _update_state(self):
    # Update current version and release notes
    current_desc = ui_state.params.get("UpdaterCurrentDescription") or ""
    current_release_notes = (ui_state.params.get("UpdaterCurrentReleaseNotes") or b"").decode("utf-8", "replace")
    self._version_item.action_item.set_text(current_desc)
    self._version_item.set_description(current_release_notes)

    self._state = ui_state.params.get("UpdaterState") or "unavailable"
    self._sha = ui_state.params.get("UpdaterNewDescription") or ""
    message = tr(STATUS.get(self._state, STATUS["unavailable"]))
    if self._state in ("current", "available", "ready"):
      message += f" · {self._sha[:9]}"
    if not self._parked():
      message = tr("Turn ignition off to update")
    self._status.action_item.set_text(message)

  @staticmethod
  def _parked():
    return not ui_state.started and not ui_state.ignition and ui_state.params.get_bool("IsOffroad")

  def _can_update(self):
    return self._parked() and self._state in STATUS and self._state != "unavailable" and not ui_state.params.get(REQUEST)

  def _request(self, action):
    if self._can_update() and self._state not in BUSY:
      ui_state.params.put(REQUEST, action, block=True)

  def _on_upgrade(self):
    sha = self._sha
    if not self._can_update() or not SHA.fullmatch(sha):
      return
    if self._state == "available":
      self._request(f"prepare:{sha}")
    elif self._state == "ready":
      def confirmed(result: DialogResult):
        if result == DialogResult.CONFIRM and self._state == "ready" and self._sha == sha:
          self._request(f"install:{sha}")

      message = tr("Install {} and restart ZHPilot?").format(sha[:9])
      gui_app.push_widget(ConfirmDialog(message, tr("Install"), callback=confirmed))

  def _on_uninstall(self):
    def handle_uninstall_confirmation(result: DialogResult):
      if result == DialogResult.CONFIRM:
        ui_state.params.put_bool("DoUninstall", True, block=True)

    dialog = ConfirmDialog(tr("Are you sure you want to uninstall?"), tr("Uninstall"), callback=handle_uninstall_confirmation)
    gui_app.push_widget(dialog)
