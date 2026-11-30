import pytest
import pyray as rl
from openpilot.selfdrive.ui.layouts.sidebar import Sidebar
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.touch import TouchContacts
from openpilot.system.ui.widgets import Widget


def test_settings_click_and_cancel(monkeypatch):
  contacts = TouchContacts(2160, 1080)
  sidebar = Sidebar.__new__(Sidebar)
  Widget.__init__(sidebar)
  sidebar.set_rect(rl.Rectangle(0, 0, 300, 1080))
  clicks = []
  sidebar._on_settings_click = lambda: clicks.append(True)
  sidebar._recording_audio = False
  # Both edges arrive before the next render. Release has no compositor coordinates.
  contacts.update(0, 47, 0.05, 0.07, 254)
  contacts.update(2, 47, 0, 0, 268)
  events = list(contacts.events)
  assert events[1].pos == pytest.approx((108, 75.6))
  assert events[1].t - events[0].t == pytest.approx(0.014)
  monkeypatch.setattr(gui_app, "_mouse_events", events)
  sidebar._process_mouse_events()
  assert clicks == [True]

  for end, x in [(3, 0.05), (2, 0.5)]:
    contacts.events.clear()
    contacts.update(0, 47, 0.05, 0.07, 302)
    contacts.update(1, 47, x, 0.07, 307)
    contacts.update(end, 47, 0, 0, 308)
    gui_app._mouse_events = list(contacts.events)
    sidebar._process_mouse_events()
    assert not sidebar.is_pressed
  assert clicks == [True]


def test_contact_slots_wrap_and_pointer():
  contacts = TouchContacts(2160, 1080)
  contacts.update(0, 8, 0, 0, 0xfffffff0)
  contacts.update(0, 1, 1, 1, 0xfffffff2)
  contacts.update(0, 99, 0.1, 0.1, 0xfffffff4)  # third contact is outside the widget slot count
  contacts.update(4, 0, 0, 0, 0xfffffff6)
  contacts.update(2, 8, 0, 0, 5)
  contacts.update(1, 1, 0.8, 0.5, 8)
  contacts.update(3, 1, 0, 0, 0)
  contacts.update(2, 99, 0, 0, 9)
  contacts.update(4, 0, 0.1, 0.1, 10)
  contacts.update(5, 0, 0.2, 0.2, 11)
  contacts.update(6, 0, 0.2, 0.2, 13)
  events = list(contacts.events)
  assert [ev.slot for ev in events] == [0, 1, 0, 1, 1, 0, 0, 0]
  assert events[0].pos == (0, 0)
  assert events[2].t - events[0].t == pytest.approx(0.021)
  assert events[4].cancelled and not events[4].left_released
  assert events[7].left_released and events[7].pos == (432, 216)
  assert contacts.active == {}


def test_device_touch_reader_to_settings(monkeypatch):
  from openpilot.system.ui.lib.application import (ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_TRACKING_ID, BTN_TOUCH,
                                                  C3XTouchReader, EV_ABS, EV_KEY, EV_SYN, INPUT_EVENT_STRUCT, MouseState, SYN_DROPPED, SYN_REPORT)
  reader, mouse = C3XTouchReader(), MouseState()
  sidebar = Sidebar.__new__(Sidebar)
  Widget.__init__(sidebar)
  sidebar.set_rect(rl.Rectangle(0, 0, 300, 1080))
  clicks = []
  sidebar._on_settings_click = lambda: clicks.append(True)
  sidebar._recording_audio = False

  down = [(EV_KEY, BTN_TOUCH, 1), (EV_ABS, ABS_MT_TRACKING_ID, 12), (EV_ABS, ABS_MT_POSITION_X, 1010),
          (EV_ABS, ABS_MT_POSITION_Y, 100), (EV_SYN, SYN_REPORT, 0)]
  up = [(EV_ABS, ABS_MT_TRACKING_ID, -1), (EV_KEY, BTN_TOUCH, 0), (EV_SYN, SYN_REPORT, 0)]
  for end in (up, [(EV_SYN, SYN_DROPPED, 0), (EV_SYN, SYN_REPORT, 0)]):
    data = b"".join(INPUT_EVENT_STRUCT.pack(0, 0, *fields) for fields in down + end)
    for part in (data[:9], data[9:]):
      for event in reader._parse_events(part, 1.0):
        mouse._queue_c3x_event(event)
    events = mouse.get_events()
    assert len(events) == 2 and events[0].pos == (100, 70)
    assert events[-1].cancelled == (end != up)
    monkeypatch.setattr(gui_app, "_mouse_events", events)
    sidebar._process_mouse_events()
    assert not sidebar.is_pressed
  assert clicks == [True]
