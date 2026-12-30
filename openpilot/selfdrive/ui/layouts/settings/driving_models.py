"""Offroad catalog. Refreshing the index never downloads model weights."""
from dataclasses import dataclass
from threading import Event, Thread
import time

import raylib_nb as rl
from openpilot.selfdrive.modeld import model_store
from openpilot.selfdrive.modeld.model_catalog import Model
from openpilot.selfdrive.ui.layouts.settings.display import ACCENT, INK, SECONDARY
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, TextAlignment
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.button import Button, ButtonStyle
from openpilot.system.ui.widgets.label import gui_label


MINT = rl.Color(100, 237, 202, 255)
AMBER = rl.Color(255, 199, 104, 255)
PAGE_SIZE = 4
STAGES = {
  "downloading": tr_noop("Downloading"),
  "verifying": tr_noop("Verifying"),
  "compiling": tr_noop("Compiling on device"),
  "testing": tr_noop("Testing performance"),
  "switching": tr_noop("Switching models"),
}


def _parked() -> bool:
  return not ui_state.started and not ui_state.ignition and model_store.allowed()


def _versioned(m: Model) -> str:
  # Several releases have identical names.
  return m.name if m.version in m.name else f"{m.name}  ·  {m.version}"


@dataclass(frozen=True)
class _Catalog:
  entries: dict[str, Model]
  cached: dict[str, float | None]
  selected: str
  previous: str
  last_error: str
  last_sync: int


class DrivingModelsLayout(Widget):
  def __init__(self):
    super().__init__()
    self._catalog = _Catalog({}, {}, "", "", "", 0)
    self._incoming: _Catalog | None = None
    self._read_error = ""
    self._reader: Thread | None = None
    self._reload = True
    self._auto_sync = True
    self._sync: Thread | None = None
    self._sync_cancel = Event()
    self._sync_failed = False
    self._cancel = Event()
    self._worker: Thread | None = None
    self._job = ""
    self._progress = ("", -1.)
    self._result = ""
    self._detail = ""
    self._page = 0
    self._cached_only = False
    self._buttons: dict[str, Button] = {}
    self._refresh = self._child(Button(lambda: tr("Refresh"), lambda: self._refresh_catalog(force=True), font_size=32, border_radius=20))
    self._all = self._child(Button("", lambda: self._filter(False), font_size=32, border_radius=20))
    self._local = self._child(Button("", lambda: self._filter(True), font_size=32, border_radius=20))
    self._rollback = self._child(Button("", lambda: self._start(self._catalog.previous), font_size=30, border_radius=20, elide_right=True))
    self._back = self._child(Button(lambda: tr("Previous"), lambda: self._move(-1), font_size=32, border_radius=20))
    self._next = self._child(Button(lambda: tr("Next"), lambda: self._move(1), font_size=32, border_radius=20))
    self._stop = self._child(Button(lambda: tr("Cancel"), self._cancel.set, font_size=34, border_radius=23))

  def show_event(self):
    super().show_event()
    self._reload = True
    self._auto_sync = not (self._sync or self._worker)

  def _read_catalog(self):
    # Even a local cache check can fingerprint compiler files on first use.
    try:
      entries = {m.key: m for m in model_store.models()}
      cached = {key: model_store.benchmark_ms(key) for key in entries if model_store.cached(key)}
      self._incoming = _Catalog(entries, cached, model_store.selected(), model_store.previous(), model_store.last_error(), model_store.last_sync())
      self._read_error = ""
    except Exception as exc:
      self._read_error = " ".join(str(exc).split())[:180] or type(exc).__name__

  def _refresh_catalog(self, *, force=False):
    if self._sync or self._worker or not _parked():
      return
    self._auto_sync = self._sync_failed = False
    self._sync_cancel.clear()
    self._sync = Thread(target=self._run_sync, args=(force,), daemon=True)
    self._sync.start()

  def _run_sync(self, force):
    def cancelled():
      return self._sync_cancel.is_set() or ui_state.started or ui_state.ignition

    try:
      model_store.sync_catalog(cancelled, force=force)
    except Exception:
      self._sync_failed = not cancelled()

  def _filter(self, cached_only: bool):
    if not self._job:
      self._cached_only = cached_only
      self._page = 0

  def _move(self, delta):
    if not self._job:
      self._page += delta

  def _entries(self):
    return [m for m in self._catalog.entries.values() if not self._cached_only or m.key in self._catalog.cached]

  def _start(self, key):
    model = self._catalog.entries.get(key)
    if self._job or not _parked() or not model or model.reason or (key == self._catalog.selected and key in self._catalog.cached):
      return
    # A slow or unreachable index must never hold up a cached switch.
    self._sync_cancel.set()
    if key not in self._catalog.cached:
      self._cached_only = False
    self._page = self._entries().index(model) // PAGE_SIZE
    self._cancel.clear()
    self._progress = ("", -1.)
    self._result = self._detail = ""
    self._job = key
    self._worker = Thread(target=self._run, args=(key,), daemon=True)
    self._worker.start()

  def _run(self, key):
    def publish(stage, fraction):
      self._progress = stage, fraction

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
    if not _parked():
      self._sync_cancel.set()
      self._cancel.set()
    elif self._auto_sync:
      self._refresh_catalog()
    if self._sync and not self._sync.is_alive():
      self._sync = None
      self._reload = True
    if self._worker and not self._worker.is_alive():
      self._worker = None
      self._reload = True
    if self._reader and not self._reader.is_alive():
      self._reader = None
      if not self._reload and not self._worker:
        if self._incoming:
          self._catalog = self._incoming
        self._job = ""
    # Keep the displayed rows stable while installing, then read the committed selection.
    if self._reload and not self._reader and not self._worker:
      self._reload = False
      self._incoming = None
      self._reader = Thread(target=self._read_catalog, daemon=True)
      self._reader.start()

  def _render(self, rect):
    x, y, w, h = rect.x+18, rect.y, rect.width-36, rect.height
    data = self._catalog
    parked = _parked()
    gui_label(rl.Rectangle(x, y, w*.5, 72), tr("Driving models"), 54, rl.WHITE, FontWeight.SEMI_BOLD)
    selected = data.entries.get(data.selected)
    if selected:
      gui_label(rl.Rectangle(x, y+70, w*.59, 49), f'{tr("Selected")}  ·  {_versioned(selected)}', 31, MINT)
    if self._sync and not self._sync_cancel.is_set():
      status = tr("Refreshing catalog…")
    elif self._sync_failed:
      status = tr("Refresh failed · local catalog")
    elif 0 < data.last_sync <= time.time():  # noqa: TID251  Compare persisted Unix timestamps.
      status = f'{tr("Updated")}  {time.strftime("%m-%d %H:%M", time.localtime(data.last_sync))}'
    else:
      status = tr("Local catalog")
    gui_label(rl.Rectangle(x+w*.56, y+9, w*.44-230, 89), status, 29, AMBER if self._sync_failed else SECONDARY,
              alignment=TextAlignment.RIGHT)
    self._refresh.set_enabled(parked and not self._sync and not self._job)
    self._refresh.render(rl.Rectangle(x+w-206, y+12, 206, 88))

    for i, (button, label, count) in enumerate(((self._all, tr("All models"), len(data.entries)), (self._local, tr("Cached"), len(data.cached)))):
      button.set_text(f"{label}  {count}")
      button.set_enabled(not self._job)
      button.set_button_style(ButtonStyle.PRIMARY if bool(i) == self._cached_only else ButtonStyle.NORMAL)
      button.render(rl.Rectangle(x+i*278, y+138, 264, 86))
    previous = data.entries.get(data.previous)
    if previous and previous.key != data.selected and previous.key in data.cached and not previous.reason:
      self._rollback.set_text(f'{tr("Switch back")}  ·  {_versioned(previous)}')
      self._rollback.set_enabled(parked and not self._job)
      self._rollback.render(rl.Rectangle(x+w*.46, y+138, w*.54, 86))

    entries = self._entries()
    pages = max(1, (len(entries)+PAGE_SIZE-1) // PAGE_SIZE)
    self._page = max(0, min(self._page, pages-1))
    first = self._page * PAGE_SIZE
    step = (h-350) / PAGE_SIZE
    for i, model in enumerate(entries[first:first+PAGE_SIZE]):
      self._row(model, rl.Rectangle(x, y+246+i*step, w, step-14), parked)

    self._back.set_enabled(not self._job and self._page > 0)
    self._next.set_enabled(not self._job and self._page < pages-1)
    self._back.render(rl.Rectangle(x+w-534, y+h-96, 196, 88))
    self._next.render(rl.Rectangle(x+w-196, y+h-96, 196, 88))
    gui_label(rl.Rectangle(x+w-338, y+h-96, 142, 88), f"{self._page+1} / {pages}", 32, rl.WHITE, alignment=TextAlignment.CENTER)
    if not self._job and (self._result or self._read_error or data.last_error):
      message = tr(self._result) if self._result else tr("Model unavailable")
      detail = self._detail if self._result else self._read_error or data.last_error
      gui_label(rl.Rectangle(x, y+h-101, w-555, 48), message, 32, AMBER, FontWeight.SEMI_BOLD)
      gui_label(rl.Rectangle(x, y+h-55, w-555, 46), detail, 28, SECONDARY)
    else:
      hint = tr("The selected model takes effect on your next drive.") if parked else tr("Turn the ignition off to change models.")
      gui_label(rl.Rectangle(x, y+h-96, w-555, 88), hint, 32, SECONDARY if parked else AMBER)

  def _row(self, m: Model, box, parked):
    selected = m.key == self._catalog.selected
    ready = m.key in self._catalog.cached
    busy = m.key == self._job
    center = box.y + box.height/2
    rl.draw_rectangle_rounded(box, .28, 16, rl.Color(24, 60, 74, 255) if selected else INK)
    if selected:
      rl.draw_rectangle_rounded_lines_ex(box, .28, 16, 2, MINT)
    button_w = min(390., .32*box.width)
    action = rl.Rectangle(box.x+box.width-30-button_w, center-49, button_w, 98)
    x = box.x+34
    info_w = action.x-x-24
    gui_label(rl.Rectangle(x, center-61, info_w, 65), m.name, 44, rl.WHITE, FontWeight.SEMI_BOLD)
    kind = tr("Large model") if m.big else tr("Standard model")
    fields = [kind, f"{m.size/1e6:.0f} MB", m.date]
    if m.version not in m.name:
      fields.append(m.version)
    if m.key == "standard":
      fields.append(tr("Built in"))
    elif ready:
      fields.append(tr("Cached"))
    latency = self._catalog.cached.get(m.key)
    if latency is not None:
      fields.append(f"P95 {latency:.1f} ms")
    info = "  ·  ".join(filter(None, fields))

    if busy:
      stage, fraction = self._progress
      info = tr("Cancelling…") if self._cancel.is_set() else tr(STAGES.get(stage, tr_noop("Preparing")))
      if not self._cancel.is_set():
        bar = rl.Rectangle(x, box.y+box.height-15, info_w, 6)
        rl.draw_rectangle_rec(bar, rl.Color(54, 74, 98, 255))
        if 0 <= fraction <= 1:
          info += f"  {fraction:.0%}"
          bar.width *= fraction
        else:
          bar.x += info_w * .76 * abs(time.monotonic() % 2 - 1)
          bar.width *= .24
        rl.draw_rectangle_rec(bar, ACCENT)
      self._stop.set_enabled(parked and not self._cancel.is_set() and stage != "switching" and bool(self._worker))
      self._stop.render(action)
    elif m.reason:
      reason = tr("Navigation inputs unavailable") if m.reason == "Navigation inputs unavailable" else m.reason
      gui_label(action, reason, 25, AMBER, alignment=TextAlignment.CENTER)
    elif selected and ready:
      gui_label(action, tr("Selected"), 38, MINT, FontWeight.SEMI_BOLD, TextAlignment.CENTER)
    else:
      if m.key not in self._buttons:
        self._buttons[m.key] = self._child(Button("", lambda key=m.key: self._start(key), font_size=34,
                                                 button_style=ButtonStyle.PRIMARY, border_radius=23))
      button = self._buttons[m.key]
      button.set_text(tr("Switch") if ready else tr("Prepare & switch"))
      button.set_enabled(parked and not self._job)
      button.render(action)
    gui_label(rl.Rectangle(x, center+4, info_w, 50), info, 30, MINT if busy else SECONDARY)
