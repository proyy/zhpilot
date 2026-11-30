import unittest

from opendbc.can import CANPacker
from opendbc.car import structs
from opendbc.car.gwm import gwmcan
from opendbc.car.gwm.values import CanBus, CarControllerParams, CAR
from opendbc.safety.tests.libsafety import libsafety_py


def _params(car):
  cp = structs.CarParams()
  cp.carFingerprint = car
  return CarControllerParams(cp)


class TestGwmReceive(unittest.TestCase):
  def test_pedal_counter_wrap_and_checksum(self):
    safety = libsafety_py.libsafety
    self.assertEqual(safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, 7), 0)
    # The four pedal blocks span counters 13, 14, 0 and 1 in the Nov 20 capture.
    for block in ("070034b00000008d", "200034b00000008e", "860034b000000080", "9b0034b000000081"):
      data = bytearray(64)
      data[8:16] = bytes.fromhex(block)
      self.assertTrue(safety.safety_rx_hook(libsafety_py.make_CANPacket(0x60, 0, data)))
    data[9] ^= 1
    self.assertFalse(safety.safety_rx_hook(libsafety_py.make_CANPacket(0x60, 0, data)))
    self.assertFalse(safety.get_controls_allowed())
    self.assertEqual(safety.safety_fwd_hook(2, 0x143), 0)
    self.assertEqual(safety.safety_fwd_hook(0, 0x147), 2)
    self.assertEqual(safety.safety_fwd_hook(0, 0x0A1), 2)

  def test_moving_on_rear_wheel(self):
    safety = libsafety_py.libsafety
    self.assertEqual(safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, 7), 0)
    data = bytearray(64)
    data[:8] = bytes.fromhex("57e000e0002071c3")
    data[40:48] = bytes.fromhex("1de000e00308e2c3")
    self.assertTrue(safety.safety_rx_hook(libsafety_py.make_CANPacket(0x13B, 0, data)))
    self.assertTrue(safety.get_vehicle_moving())

  def test_factory_priority_and_command_timeout(self):
    safety = libsafety_py.libsafety
    self.assertEqual(safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, 7), 0)

    # OEM camera payload blocks from the Nov 13 route.
    def camera(addr, blocks):
      return libsafety_py.make_CANPacket(addr, CanBus.camera, bytes(8) + bytes.fromhex(blocks) + bytes(40))

    self.assertTrue(safety.safety_rx_hook(camera(0x2AB, "bf00047fff00000957801a8000622309")))
    self.assertTrue(safety.get_controls_allowed())
    packer = CANPacker("gwm_tank_500_pt")

    def host(msg):
      addr, data, bus = msg
      return safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, bus, data))

    demand = gwmcan.create_longitudinal_command(packer, CanBus, {}, 0, -0.5, True, False, _params(CAR.GWM_TANK_500))
    normal = camera(0x143, "e80c7fff80b51e093f20003000000009")
    for blocks in ("e8147fff80b51f0a462000500000000a", "92197fff20811e07e820006000000007",
                   "8b197fff20641e070620007000000007"):
      self.assertEqual(safety.safety_fwd_packet(normal), CanBus.main)
      self.assertTrue(host(demand))
      self.assertEqual(safety.safety_fwd_packet(normal), -1)
      self.assertEqual(safety.safety_fwd_packet(camera(0x143, blocks)), CanBus.main)
      self.assertFalse(host(demand))
    self.assertEqual(safety.safety_fwd_packet(normal), CanBus.main)
    for msg in (demand, gwmcan.create_steer_command(packer, CanBus, {}, 0, 0, True)):
      addr = msg[0]
      safety.set_timer(100000)
      self.assertTrue(host(msg))
      safety.set_timer(139999)
      self.assertEqual(safety.safety_fwd_hook(CanBus.camera, addr), -1)
      safety.set_timer(140000)
      self.assertEqual(safety.safety_fwd_hook(CanBus.camera, addr), CanBus.main)
    self.assertTrue(host(gwmcan.create_steer_command(packer, CanBus, {}, 1, 0, True)))
    self.assertTrue(host(gwmcan.create_steer_command(packer, CanBus, {}, 2, 0, False)))
    self.assertEqual(safety.safety_fwd_hook(CanBus.camera, 0x12B), CanBus.main)
    self.assertEqual(safety.safety_fwd_hook(CanBus.camera, 0x23D), CanBus.main)

  def test_cancel_destination_and_physical_stalk(self):
    safety = libsafety_py.libsafety
    self.assertEqual(safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, 7), 0)
    packer = CANPacker("gwm_tank_500_pt")
    addr, data, bus = gwmcan.create_buttons_command(packer, CanBus, {}, 12, cancel=True)
    self.assertEqual(bus, CanBus.camera)
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, bus, data)))
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, CanBus.main, data)))
    physical = libsafety_py.make_CANPacket(addr, CanBus.main, bytes.fromhex("c1029108fc00000b"))
    self.assertEqual(safety.safety_fwd_packet(physical), CanBus.camera)


class TestGwmTankStalk(unittest.TestCase):
  tank_profile = (12 << 12) | (181 << 4)

  def setUp(self):
    self.safety = libsafety_py.libsafety
    self.packer = CANPacker("gwm_tank_500_pt")
    self.select(self.tank_profile | 7)

  def select(self, param):
    self.assertEqual(self.safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, param), 0)

  def receive(self, message, bus=CanBus.main, **values):
    addr, data, _ = self.packer.make_can_msg(message, bus, values)
    return self.safety.safety_rx_hook(libsafety_py.make_CANPacket(addr, bus, data))

  def test_release_and_driver_takeover(self):
    addr, data, bus = gwmcan.create_longitudinal_command(self.packer, CanBus, {}, 0, -0.5, True, False, _params(CAR.GWM_TANK_500))
    brake_request = libsafety_py.make_CANPacket(addr, bus, data)
    stalk = "STEER_AND_AP_STALK"
    for button in ("AP_ENABLE_COMMAND", "AP_INCREASE_SPEED_COMMAND", "AP_DECREASE_SPEED_COMMAND"):
      with self.subTest(button=button):
        self.assertTrue(self.receive(stalk, **{button: 1}))
        self.assertFalse(self.safety.get_controls_allowed())
        self.assertFalse(self.safety.safety_tx_hook(brake_request))
        self.assertTrue(self.receive(stalk))
        self.assertTrue(self.safety.get_controls_allowed())
        self.assertTrue(self.safety.safety_tx_hook(brake_request))
        self.assertTrue(self.receive(stalk, AP_CANCEL_COMMAND=1))
        self.assertFalse(self.safety.get_controls_allowed())
        self.assertFalse(self.safety.safety_tx_hook(brake_request))
        self.assertTrue(self.receive(stalk))

    for override in ("brake", "cancel"):
      with self.subTest(override=override):
        self.assertTrue(self.receive(stalk, AP_ENABLE_COMMAND=1))
        if override == "brake":
          self.assertTrue(self.receive("CAR_OVERALL_SIGNALS2", BRAKE_PRESSED=1))
          self.assertTrue(self.receive("CAR_OVERALL_SIGNALS2", BRAKE_PRESSED=0))
        else:
          self.assertTrue(self.receive(stalk, AP_ENABLE_COMMAND=1, AP_CANCEL_COMMAND=1))
          self.assertTrue(self.receive(stalk, AP_ENABLE_COMMAND=1))
        self.assertTrue(self.receive(stalk))
        self.assertFalse(self.safety.get_controls_allowed())

    self.assertTrue(self.receive(stalk, AP_ENABLE_COMMAND=1))
    self.assertTrue(self.receive(stalk))
    self.assertTrue(self.safety.safety_tx_hook(brake_request))
    self.assertTrue(self.receive("CAR_OVERALL_SIGNALS2", BRAKE_PRESSED=1))
    self.assertFalse(self.safety.get_controls_allowed())
    self.assertFalse(self.safety.safety_tx_hook(brake_request))

  def test_stalk_integrity_and_profile_selection(self):
    stalk = "STEER_AND_AP_STALK"
    addr, data, bus = self.packer.make_can_msg(stalk, CanBus.main, {"AP_ENABLE_COMMAND": 1})
    bad_crc = bytes([data[0] ^ 1]) + data[1:]
    self.assertFalse(self.safety.safety_rx_hook(libsafety_py.make_CANPacket(addr, bus, bad_crc)))
    self.assertFalse(self.receive(stalk, AP_ENABLE_COMMAND=1, COUNTER=15))
    self.assertTrue(self.receive(stalk, CanBus.camera, AP_ENABLE_COMMAND=1))
    self.assertTrue(self.safety.safety_rx_hook(libsafety_py.make_CANPacket(addr, bus, data + bytes(8))))
    self.assertTrue(self.receive(stalk, COUNTER=0))
    self.assertFalse(self.safety.get_controls_allowed())

    for param in (self.tank_profile, (140 << 4) | 7, 7):
      with self.subTest(param=param):
        self.select(param)
        self.assertTrue(self.receive(stalk, AP_ENABLE_COMMAND=1, COUNTER=14))
        self.assertTrue(self.receive(stalk, COUNTER=0))
        self.assertEqual(self.safety.get_controls_allowed(), param == 7)  # legacy Tank host-long profile


class TestGwmRaptorLongitudinal(unittest.TestCase):
  """Raptor uses different brake/gas neutrals (140 / 0) carried in safetyParam."""

  def test_raptor_longitudinal_allowed(self):
    safety = libsafety_py.libsafety
    # flags=7, brake_neutral=140 (bits 4-11), gas_neutral=0 (bits 12-15)
    param = 7 | (140 << 4) | (0 << 12)
    self.assertEqual(safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, param), 0)
    # Real driving-capture frames (brake released, cruise engaged).
    wheel = bytes.fromhex("af63ba63b6331cc138000104000028010000000000000000551770177000000100000000000000006363b663ba63f4c1000000000000000006e95c95958de252")
    overall = bytes.fromhex("5a4b08008380380c4d0034b0073ffe8c4674e4b04b1c4b0c7c7d07d07d07d00cf6ffff3fff28000ca07ffc000000023cc91004b00000080cff00000000000000")
    steerrel = bytes.fromhex("380200000000400e9b806005dc05d79e220000050009040e00000000000000000000000000000000000000000000000000000000000000000000000000000000")
    acc = bytes.fromhex("00a00000000c0000fe000c7fff8c000400801a8200612804e600000080000004db50000142500004b6500001650a3004003c7879e000000003a89ab1af192dfb")
    self.assertTrue(safety.safety_rx_hook(libsafety_py.make_CANPacket(0x13B, 0, wheel)))
    self.assertTrue(safety.safety_rx_hook(libsafety_py.make_CANPacket(0x060, 0, overall)))
    self.assertTrue(safety.safety_rx_hook(libsafety_py.make_CANPacket(0x147, 0, steerrel)))
    self.assertTrue(safety.safety_rx_hook(libsafety_py.make_CANPacket(0x2AB, 2, acc)))
    self.assertTrue(safety.get_controls_allowed())
    packer = CANPacker("gwm_haval_raptor_pt")
    raptor_params = _params(CAR.GWM_HAVAL_RAPTOR_23_24)
    _, brake, _ = gwmcan.create_longitudinal_command(packer, CanBus, {}, 0, -1.0, True, False, raptor_params)
    self.assertEqual(brake[13], 123)  # Raptor brake byte for ~-12% (per-car brake ladder)
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x143, 0, brake)))
    _, gas, _ = gwmcan.create_longitudinal_command(packer, CanBus, {}, 0, 1.0, True, False, raptor_params)
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x143, 0, gas)))

  def test_raptor_transition_priority(self):
    safety = libsafety_py.libsafety
    safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, 7 | (140 << 4))
    safety.set_controls_allowed(True)
    packer = CANPacker("gwm_haval_raptor_pt")
    _, data, _ = gwmcan.create_longitudinal_command(packer, CanBus, {}, 0, -1.0, True, False, _params(CAR.GWM_HAVAL_RAPTOR_23_24))
    command = libsafety_py.make_CANPacket(0x143, 0, data)
    normal = bytes.fromhex("050d7fff008838019700000000000001b900008000000001")
    for block in ("b5549dbd808c3805e300000000000005b20000802e800005", "51157fff005c380c160000000000000c380000800000000c",
                  "99997fff206b380e2c0000000000000e020000800000000e"):
      safety.safety_fwd_packet(libsafety_py.make_CANPacket(0x143, 2, bytes(8) + normal + bytes(32)))
      self.assertTrue(safety.safety_tx_hook(command))
      self.assertEqual(safety.safety_fwd_packet(libsafety_py.make_CANPacket(0x143, 2, bytes(8) + bytes.fromhex(block) + bytes(32))), 0)
      self.assertFalse(safety.safety_tx_hook(command))
