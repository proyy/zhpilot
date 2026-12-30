from threading import Thread

import raylib_nb as rl

from openpilot.selfdrive.ui.panorama import weights
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.selfdrive.ui.onroad.sr_preview import SRPreview, illustration
from openpilot.system.ui.lib.application import FontWeight, TextAlignment, gui_app
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.label import gui_label

INK = rl.Color(16, 23, 32, 255)
ACCENT = rl.Color(50, 133, 255, 255)
SECONDARY = rl.Color(182, 197, 216, 255)


def _preview(rect: rl.Rectangle, reality: bool):
  if reality:
    illustration(rect)
    return
  # Static illustrations of the two views. No camera or model is started in Settings.
  x, y, w, h = rect.x, rect.y, rect.width, rect.height
  cx, horizon = x + w / 2, y + h * 0.36

  def trapezoid(top, bottom, half_top, half_bottom, color):
    pts = [(cx - half_top, top), (cx - half_bottom, bottom), (cx + half_bottom, bottom), (cx + half_top, top)]
    rl.draw_triangle_fan(pts, 4, color)

  def lane_point(side, t):
    return rl.Vector2(cx + side * w * (0.014 + t * 0.25), horizon + h * 0.64 * t)

  rl.draw_rectangle_gradient_v(int(x), int(y), int(w), int(h), rl.Color(44, 79, 119, 255), rl.Color(207, 231, 244, 255))
  for side in (-1, 1):
    left = x if side == -1 else x + w
    hill = [(left, horizon - h * 0.13), (left, horizon), (cx, horizon)]
    rl.draw_triangle_fan(hill if side < 0 else hill[::-1], 3, rl.Color(42, 76, 83, 255))
  rl.draw_rectangle_gradient_v(int(x), int(horizon), int(w), int(y + h - horizon), rl.Color(84, 103, 121, 255), INK)
  trapezoid(horizon, y + h, w * 0.036, w * 0.48, rl.Color(70, 82, 96, 255))
  for side in (-1, 1):
    for start, stop in ((0.02, 0.06), (0.11, 0.19), (0.27, 0.41), (0.55, 0.79)):
      rl.draw_line_ex(lane_point(side, start), lane_point(side, stop), 2 + start * 9, rl.Color(210, 223, 235, 255))

  trapezoid(horizon + h * 0.03, y + h, w * 0.008, w * 0.15, rl.Color(133, 231, 172, 170))
  gui_label(rl.Rectangle(cx - 70, y + 12, 140, 66), "80", 56, rl.WHITE, FontWeight.BOLD, TextAlignment.CENTER)


class _ViewCard(Widget):
  def __init__(self, reality: bool):
    super().__init__()
    self.reality = reality
    self.set_click_callback(self._select)

  def _select(self):
    if self.reality != ui_state.reality_view:
      ui_state.params.put_bool("RealityView", self.reality, block=True)
      ui_state.reality_view = self.reality

  def _render(self, rect: rl.Rectangle):
    selected = self.reality == ui_state.reality_view
    x, y, w, h = rect.x, rect.y, rect.width, rect.height
    bg = rl.Color(28, 53, 86, 255) if selected or self.is_pressed else INK
    rl.draw_rectangle_rounded(rect, 0.09, 14, bg)
    rl.draw_rectangle_rounded_lines_ex(rect, 0.09, 14, 5 if selected else 2, ACCENT if selected else rl.Color(63, 79, 100, 255))
    _preview(rl.Rectangle(x + 28, y + 28, w - 56, h - 223), self.reality)

    title = "Reality View" if self.reality else tr("Classic")
    subtitle = tr("Front camera and 3D road view") if self.reality else tr("Full-screen front camera")
    gui_label(rl.Rectangle(x + 36, y + h - 171, w - 142, 80), title, 52, rl.WHITE, FontWeight.SEMI_BOLD)
    gui_label(rl.Rectangle(x + 36, y + h - 89, w - 72, 60), subtitle, 34, SECONDARY)
    cx, cy = x + w - 66, y + h - 131
    if selected:
      rl.draw_circle_v(rl.Vector2(cx, cy), 28, ACCENT)
      rl.draw_line_ex(rl.Vector2(cx - 14, cy), rl.Vector2(cx - 4, cy + 10), 6, rl.WHITE)
      rl.draw_line_ex(rl.Vector2(cx - 6, cy + 10), rl.Vector2(cx + 14, cy - 10), 6, rl.WHITE)
    else:
      rl.draw_ring(rl.Vector2(cx, cy), 23, 27, 0, 360, 40, SECONDARY)


class _ModelDownload(Widget):
  LABELS = {
    "checking": tr_noop("Checking models…"),
    "missing": tr_noop("Download models · 65 MB"),
    "downloading": tr_noop("Downloading models…"),
    "ready": tr_noop("Models ready"),
    "failed": tr_noop("Download failed · Retry"),
  }

  def __init__(self):
    super().__init__()
    self._state = "missing"
    self.set_click_callback(self._download)

  @staticmethod
  def _parked():
    return not ui_state.started and not ui_state.ignition and ui_state.params.get_bool("IsOffroad")

  def show_event(self):
    super().show_event()
    if self._state not in ("checking", "downloading"):
      self._state = "checking"
      Thread(target=self._run, args=(False,), daemon=True).start()

  def _download(self):
    if self._state in ("missing", "failed") and self._parked():
      self._state = "downloading"
      Thread(target=self._run, args=(True,), daemon=True).start()

  def _run(self, download: bool):
    try:
      if download:
        weights.install(allowed=self._parked)
        self._state = "ready"
      else:
        self._state = "ready" if all(weights.verified(weights.model_path(name)) for name in weights.WEIGHTS) else "missing"
    except InterruptedError:
      self._state = "missing"
    except Exception:
      self._state = "failed"

  def _render(self, rect: rl.Rectangle):
    state = self._state
    available = state in ("missing", "failed")
    self.set_enabled(available and self._parked())
    label = tr("Turn ignition off to download") if available and not self.enabled else tr(self.LABELS[state])
    bg = ACCENT if self.enabled and not self.is_pressed else rl.Color(38, 64, 98, 255)
    rl.draw_rectangle_rounded(rect, 0.36, 14, bg)
    gui_label(rect, label, 32, rl.WHITE, FontWeight.SEMI_BOLD, TextAlignment.CENTER)


class _SRButton(Widget):
  def __init__(self):
    super().__init__()
    self.set_click_callback(self._open)

  def _open(self):
    if not ui_state.started and not ui_state.ignition:
      gui_app.push_widget(SRPreview())

  def _render(self, rect):
    rl.draw_rectangle_rounded(rect, 0.36, 14, rl.Color(38, 64, 98, 255))
    gui_label(rect, tr("3D SR Preview"), 32, rl.WHITE, FontWeight.SEMI_BOLD, TextAlignment.CENTER)


class DisplayLayout(Widget):
  def __init__(self):
    super().__init__()
    self._cards = [self._child(_ViewCard(reality)) for reality in (False, True)]
    self._models = self._child(_ModelDownload())
    self._sr = self._child(_SRButton())

  def _render(self, rect: rl.Rectangle):
    x, y, w = rect.x + 18, rect.y, rect.width - 36
    gui_label(rl.Rectangle(x, y + 40, w, 98), tr("Driving view"), 66, rl.WHITE, FontWeight.SEMI_BOLD)
    card_w = (w - 40) / 2
    for i, card in enumerate(self._cards):
      card.render(rl.Rectangle(x + i * (card_w + 40), y + 192, card_w, rect.height - 444))
    bottom = y + rect.height
    button_w = 480
    note_w = w - button_w - 30
    gui_label(rl.Rectangle(x, bottom - 207, note_w, 54),
              tr("On-device models for traffic and AI 360°."), 32, SECONDARY)
    gui_label(rl.Rectangle(x, bottom - 153, note_w, 54),
              tr("Do not use it to judge road conditions."), 32, rl.WHITE, FontWeight.SEMI_BOLD)
    gui_label(rl.Rectangle(x, bottom - 99, note_w, 54),
              tr("Changing the view does not change driving assistance."), 32, SECONDARY)
    self._models.render(rl.Rectangle(x + w - button_w, bottom - 184, button_w, 116))
    if not ui_state.started and not ui_state.ignition:
      self._sr.render(rl.Rectangle(x + w - 300, y + 40, 280, 84))
