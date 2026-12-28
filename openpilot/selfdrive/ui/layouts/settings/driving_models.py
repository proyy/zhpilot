"""Driving model selection. Only a user action may start a download or switch."""
import time
from threading import Event, Thread

import raylib_nb as rl
from openpilot.selfdrive.modeld import model_store
from openpilot.selfdrive.ui.layouts.settings.display import ACCENT, INK, SECONDARY
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, TextAlignment
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.button import Button, ButtonStyle
from openpilot.system.ui.widgets.label import gui_label


MINT = rl.Color(100, 237, 202, 255)
AMBER = rl.Color(255, 199, 104, 255)
STAGES = {
  "downloading": tr_noop("Downloading"),
  "verifying": tr_noop("Verifying"),
  "compiling": tr_noop("Compiling on device"),
  "testing": tr_noop("Testing performance"),
  "switching": tr_noop("Switching models"),
}


def _parked() -> bool:
  return not ui_state.started and not ui_state.ignition and model_store.allowed()


class DrivingModelsLayout(Widget):
  def __init__(self):
    super().__init__()
    self._buttons = {m.key: self._child(Button("", lambda key=m.key: self._start(key), font_size=34,
                                              button_style=ButtonStyle.PRIMARY, border_radius=23))
                     for m in model_store.MODELS}
    self._cancel = Event()
    self._stop_button = self._child(Button(lambda: tr("Cancel"), self._cancel.set, font_size=34, border_radius=23))
    self._worker: Thread | None = None
    self._job = ""
    self._progress = ("", -1.)
    self._result = ""
    self._detail = ""
    self._last_error = ""
    self._refresh_at = 0.
    self._selected = ""
    self._cached: set[str] = set()

  def show_event(self):
    super().show_event()
    self._refresh_at = 0.

  def _start(self, key):
    if self._worker or not _parked() or (key == self._selected and key in self._cached):
      return
    self._cancel.clear()
    self._progress = ("", -1.)
    self._result = self._detail = ""
    self._job = key
    self._worker = Thread(target=self._run, args=(key,), daemon=True)
    self._worker.start()

  def _run(self, key):
    def publish(stage, fraction):
      self._progress = stage, fraction

    # Remain cancellable on ignition even when the settings panel is hidden.
    def cancelled():
      return self._cancel.is_set() or ui_state.started or ui_state.ignition

    try:
      model_store.install(key, publish, cancelled)
    except Exception as exc:
      if cancelled() or isinstance(exc, InterruptedError):
        self._result = tr_noop("Model switch cancelled")
      else:
        self._result = tr_noop("Model switch failed")
        self._detail = " ".join(str(exc).split())[:180] or type(exc).__name__

  def _update_state(self):
    if self._worker and not self._worker.is_alive():
      self._worker = None
      self._job = ""
      self._refresh_at = 0.
    now = time.monotonic()
    if now >= self._refresh_at:
      self._selected = model_store.selected()
      self._cached = {m.key for m in model_store.MODELS if model_store.cached(m.key)}
      self._last_error = model_store.last_error()
      self._refresh_at = now + 1.

  def _render(self, rect):
    x, y, w, h = rect.x+18, rect.y, rect.width-36, rect.height
    parked = _parked()
    gui_label(rl.Rectangle(x, y+8, w, 90), tr("Driving models"), 62, rl.WHITE, FontWeight.SEMI_BOLD)
    hint = tr("The selected model takes effect on your next drive.") if parked else tr("Turn the ignition off to change models.")
    gui_label(rl.Rectangle(x, y+101, w, 55), hint, 34, SECONDARY if parked else AMBER)
    gap = 15
    step = (h-285) / len(model_store.MODELS)
    stage, fraction = self._progress

    for i, m in enumerate(model_store.MODELS):
      selected, ready, busy = m.key == self._selected, m.key in self._cached, m.key == self._job
      top = y + 178 + i*step
      box = rl.Rectangle(x, top, w, step-gap)
      center = top + box.height/2
      rl.draw_rectangle_rounded(box, .28, 16, rl.Color(24, 60, 74, 255) if selected else INK)
      if selected:
        rl.draw_rectangle_rounded_lines_ex(box, .28, 16, 2, MINT)
      button_w = min(440., .35*w)
      action = rl.Rectangle(x+w-32-button_w, center-53, button_w, 106)
      info_w = action.x-x-72
      gui_label(rl.Rectangle(x+38, center-66, info_w, 71), m.name, 47, rl.WHITE, FontWeight.SEMI_BOLD)
      kind = tr("Large model") if m.big else tr("Standard model")
      status = tr("Built in") if m.key == "standard" else tr("Cached") if ready else tr("Setup required")
      if busy:
        status = tr("Cancelling…") if self._cancel.is_set() else tr(STAGES.get(stage, tr_noop("Preparing")))
        if not self._cancel.is_set():
          bar = rl.Rectangle(x+38, top+box.height-15, info_w, 6)
          rl.draw_rectangle_rec(bar, rl.Color(54, 74, 98, 255))
          if 0 <= fraction <= 1:
            status += f"  {fraction:.0%}"
            bar.width *= fraction
          else:
            # Compilation and inference tests have no reliable percentage.
            bar.x += info_w * .76 * abs(time.monotonic() % 2 - 1)
            bar.width *= .24
          rl.draw_rectangle_rec(bar, ACCENT)
      info = f"{kind}  ·  {m.size/1e6:.0f} MB  ·  {status}"
      gui_label(rl.Rectangle(x+38, center+5, info_w, 55), info, 32, MINT if busy else SECONDARY)

      if busy:
        self._stop_button.set_enabled(parked and not self._cancel.is_set() and stage != "switching")
        self._stop_button.render(action)
      elif selected and ready:
        gui_label(action, tr("Selected"), 38, MINT, FontWeight.SEMI_BOLD, TextAlignment.CENTER)
      else:
        button = self._buttons[m.key]
        button.set_text(tr("Switch") if ready or m.key == "standard" else tr("Prepare & switch"))
        button.set_enabled(parked and not self._job)
        button.render(action)

    if not self._job and (self._result or self._last_error):
      message = tr(self._result) if self._result else tr("Model unavailable")
      detail = self._detail if self._result else self._last_error
      gui_label(rl.Rectangle(x, y+h-110, w, 48), message, 32, AMBER, FontWeight.SEMI_BOLD)
      gui_label(rl.Rectangle(x, y+h-60, w, 46), detail, 28, SECONDARY)
    else:
      gui_label(rl.Rectangle(x, y+h-99, w, 70), tr("New models download once, then compile and run a test on this device."), 32, SECONDARY)
