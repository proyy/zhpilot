#pragma once

// zhpilot — GWM openpilot adaptation (open-source community project)
// GitHub: https://github.com/proyy/zhpilot
// License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
// Risk: bench / learning use only — NOT for road use. Use at your own risk.


#include "opendbc/safety/declarations.h"

// GWM Tank 500 and Haval Raptor 2023-24.
// Bus 0 = vehicle (powertrain/chassis/ESP/EPS), bus 2 = front camera/ADAS.
// The stock camera originates ACC_CMD/STEER_CMD/LATERAL_STATE on bus 2.
// Vehicle-side stalk and EPS feedback travel to the camera. Stock longitudinal
// commands resume when the host releases control or its active commands stop.

#define GWM_MAIN_BUS 0U
#define GWM_CAM_BUS  2U

#define GWM_ADDR_ACC_CMD        0x143U
#define GWM_ADDR_STEER_CMD      0x12BU
#define GWM_ADDR_STALK          0x0A1U
#define GWM_ADDR_WHEEL_SPEEDS   0x13BU
#define GWM_ADDR_STEER_RELATED  0x147U
#define GWM_ADDR_STEER_ANGLE    0x15BU
#define GWM_ADDR_OVERALL        0x060U
#define GWM_ADDR_ACC            0x2ABU

// Haval DG (2020-26) addresses. Same bus split as Tank/Raptor.
#define GWM_DG_ADDR_DRIVER_TORQUE 0x162U
#define GWM_DG_ADDR_BRAKE         0x149U
#define GWM_DG_ADDR_POWERTRAIN    0x102U
#define GWM_DG_ADDR_GEAR          0x221U
#define GWM_DG_ADDR_WHEEL_FRONT   0x231U
#define GWM_DG_ADDR_WHEEL_REAR    0x246U
#define GWM_DG_DRIVER_TORQUE_ZERO 128

// DG ACC_CMD command state / actuator domain (from gwm_haval_dg.dbc).
#define GWM_DG_ACC_STATE_INACTIVE 2
#define GWM_DG_ACC_STATE_ACTIVE   3
#define GWM_DG_ACC_STATE_STANDSTILL_HOLD 6
#define GWM_DG_ACC_DOMAIN_ACCEL_OR_NEUTRAL 2
#define GWM_DG_ACC_DOMAIN_BRAKE 3
#define GWM_DG_BRAKE_CMD_MIN (-139)
#define GWM_DG_BRAKE_CMD_MAX (-13)
#define GWM_DG_STANDSTILL_HOLD_BRAKE_CMD (-81)
// The fixed moving stop/hold payload is only valid at low speed (zpilot: all
// physical moving hold samples occur below ~5 km/h). Stronger stopping at speed
// uses the hold=0 brake path instead.
#define GWM_DG_STOP_HOLD_APPROACH_MAX_SPEED 1.4F
#define GWM_DG_ACC_CMD_MAX 32768
#define GWM_DG_ACC_CMD_MIN (-1872)
// safetyParam profile for DG: brake neutral 181 in bits 4-11 and high nibble 0.
#define GWM_DG_PROFILE 181U

// ---- Haval H6 PHEV19 MK4 (2024-present LEMON platform) ----
// Safety model ported from AlexandreSato/opendbc branch
// haval2026-ngoline_gwm-haval-h6-phev-mk4 (310fc59d5, angle steering).
#define GWM_MK4_STEER_CMD     0x12BU
#define GWM_MK4_GEAR_STALK    0x0C7U
#define GWM_MK4_ACC_CMD       0x143U
#define GWM_MK4_STEER_ANGLE   0x0A1U
#define GWM_MK4_STEER_TORQUE  0x147U
#define GWM_MK4_WHEEL_SPEEDS  0x13BU
#define GWM_MK4_ACC           0x2ABU
#define GWM_MK4_GAS           0x0B5U
#define GWM_MK4_BRAKE         0x120U
#define GWM_MK4_STEER_ZERO    7796
#define GWM_MK4_DISENGAGE_TORQUE 450
#define GWM_MK4_BRAKE_OFF_RAW 140U
// safetyParam profile (bits 4-15) selecting the MK4 branch.
#define GWM_MK4_PROFILE 199U

// ---- Haval H6 PHEV 2024 (MK3 platform, Sato pre-MK4 port 43002b0d^) ----
#define GWM_MK3_ADAS_ACTIVATION 0xA1U
#define GWM_MK3_GAS             0x060U
#define GWM_MK3_BRAKE2          0x120U
#define GWM_MK3_SPEED           0x13BU
#define GWM_MK3_RX_STEER_RELATED 0x147U
#define GWM_MK3_STEER_CMD       0x12BU
#define GWM_MK3_CRUISE          0x2ABU
#define GWM_MK3_LONG_CONTROL    0x143U
#define GWM_MK3_BLIND_SPOT      0x16FU
#define GWM_MK3_HUD             0x23DU
#define GWM_MK3_PROFILE         197U

// safetyParam bits (mirror GwmSafetyFlags in values.py)
#define GWM_LONG_CONTROL     1U
#define GWM_LONG_KEEP        2U
#define GWM_LONG_STATE_OWNER 4U
#define GWM_STALK_BLIND      8U

#define GWM_STEER_MAX        253
#define GWM_STEER_DELTA_UP   4
#define GWM_STEER_DELTA_DOWN 6
#define GWM_STEER_DRIVER_ALLOWANCE 50
#define GWM_STEER_DRIVER_MULTIPLIER 2

// Per-car longitudinal scaling is carried in safetyParam (see values.py), not
// hardcoded, so one safety model serves every GWM platform:
//   bits 0-3  : GwmSafetyFlags
//   bits 4-11 : brake neutral raw byte (b13 for 0% brake)
//   bits 12-15: gas neutral raw / 16 (GAS_CMD raw for a 0% request)
#define GWM_MAX_GAS_RAW      8000  // upper backstop on the 13-bit GAS_CMD field
// Strongest brake the host may command, as a fraction of the neutral byte. The
// stock/controller brake ladder tops out near 75% of neutral; 768/1000 keeps the
// Tank limit at its historical 139 counts (181 * 768 / 1000 = 139).
#define GWM_BRAKE_MAX_NUM    768U
#define GWM_BRAKE_MAX_DEN    1000U

static uint8_t gwm_brake_neutral = 181U;
static uint8_t gwm_gas_neutral = 192U;
static bool gwm_raptor = false;
static bool gwm_dg = false;
static bool gwm_mk4 = false;
static bool gwm_mk3 = false;
static bool gwm_mk4_engage_prev = false;
static uint32_t gwm_dg_wheels[4];
static bool gwm_dg_wheel_seen[2];
static uint8_t gwm_dg_gear = 15U;

static const TorqueSteeringLimits GWM_STEER_LIMITS = {
  .max_torque = GWM_STEER_MAX,
  .max_rate_up = GWM_STEER_DELTA_UP,
  .max_rate_down = GWM_STEER_DELTA_DOWN,
  .max_rt_delta = 52,  // at most 13 updates in the 250 ms window at 50 Hz
  .driver_torque_allowance = GWM_STEER_DRIVER_ALLOWANCE,
  .driver_torque_multiplier = GWM_STEER_DRIVER_MULTIPLIER,
  .type = TorqueDriverLimited,
};

static const TorqueSteeringLimits GWM_DG_STEER_LIMITS = {
  .max_torque = 300,
  .max_rate_up = 10,
  .max_rate_down = 15,
  .max_rt_delta = 160,
  .driver_torque_allowance = 5,
  .driver_torque_multiplier = 10,
  .type = TorqueDriverLimited,
};

static bool gwm_longitudinal = false;
static bool gwm_long_keep = false;
static bool gwm_stalk_blind = false;
static bool gwm_ap_enable_prev = false;
static bool gwm_ap_enable_armed = false;
static bool gwm_acc_tx_active = false;
static uint32_t gwm_acc_last_tx_us = 0U;
static bool gwm_steer_tx_active = false;
static uint32_t gwm_steer_last_tx_us = 0U;
static bool gwm_stock_holds_control = false;
static bool gwm_long_state_owner = false;
#define GWM_TX_TIMEOUT_US 40000U  // two 50 Hz command intervals

static uint8_t gwm_crc_lut[256];

typedef struct {
  uint8_t first;
  uint8_t first_xor;
  uint8_t second;
  uint8_t second_xor;
} GwmRxBlocks;

// Each selected block covers the measured signals and its rolling counter.
static GwmRxBlocks gwm_rx_blocks(int addr) {
  GwmRxBlocks blocks = {8U, 0x95U, 16U, 0xAEU};  // pedals
  if (gwm_dg) {
    if (addr == GWM_ADDR_STALK) blocks = (GwmRxBlocks){0U, 0x2DU, 0U, 0x2DU};
    else if (addr == GWM_DG_ADDR_WHEEL_FRONT) blocks = (GwmRxBlocks){0U, 0x7FU, 0U, 0x7FU};
    else if (addr == GWM_DG_ADDR_WHEEL_REAR) blocks = (GwmRxBlocks){0U, 0x1AU, 0U, 0x1AU};
    else if (addr == GWM_DG_ADDR_DRIVER_TORQUE) blocks = (GwmRxBlocks){0U, 0x61U, 0U, 0x61U};
    else if (addr == GWM_DG_ADDR_BRAKE) blocks = (GwmRxBlocks){0U, 0x9CU, 0U, 0x9CU};
    else if (addr == GWM_DG_ADDR_POWERTRAIN) blocks = (GwmRxBlocks){0U, 0x98U, 0U, 0x98U};
    else if (addr == GWM_DG_ADDR_GEAR) blocks = (GwmRxBlocks){0U, 0xB5U, 0U, 0xB5U};
    else if (addr == GWM_ADDR_ACC) blocks = (GwmRxBlocks){8U, 0x25U, 16U, 0x40U};
    else blocks = (GwmRxBlocks){0U, 0U, 0U, 0U};
    return blocks;
  }
  if (addr == GWM_ADDR_STALK) {
    blocks = (GwmRxBlocks){0U, 0x2DU, 0U, 0x2DU};
  } else if (addr == GWM_ADDR_WHEEL_SPEEDS) {
    blocks = (GwmRxBlocks){0U, 0x7FU, 40U, 0x1AU};
  } else if (addr == GWM_ADDR_STEER_RELATED) {
    blocks = (GwmRxBlocks){0U, 0xCEU, 8U, 0x61U};
  } else if (addr == GWM_ADDR_ACC) {
    blocks = (GwmRxBlocks){8U, 0x25U, 16U, 0x40U};
  }
  return blocks;
}

static uint8_t gwm_block_checksum(const CANPacket_t *msg, uint8_t start, uint8_t xorout) {
  uint8_t crc = 0U;
  for (uint8_t i = 1U; i < 8U; i++) {
    crc = gwm_crc_lut[crc ^ msg->data[start + i]];
  }
  return crc ^ xorout;
}

// A damaged host payload cannot take over forwarding from the factory camera.
static bool gwm_command_integrity(const CANPacket_t *msg) {
  bool acc = msg->addr == GWM_ADDR_ACC_CMD;
  uint8_t count = msg->data[15] & 0xFU;
  bool valid = (count < 15U) && (count == (msg->data[23] & 0xFU));
  if (acc) {
    valid = valid && (count == (msg->data[31] & 0xFU));
  } else {
    int torque_raw = to_signed((int)(((msg->data[12] & 0x7FU) << 3U) | (msg->data[13] >> 5U)), 10);
    uint8_t dir = msg->data[12] >> 7U;
    uint8_t req = (msg->data[15] >> 5U) & 1U;
    uint8_t reflected = (uint8_t)(((msg->data[9] & 3U) << 6U) | (msg->data[10] >> 2U));
    uint8_t basic = (60U - count - (8U * req) - (2U * dir) + (req * dir)) & 0x3FU;
    valid = valid && ((dir != 0U) == (torque_raw > 0)) && (reflected == (uint8_t)(-torque_raw)) && ((msg->data[9] >> 2U) == basic);
  }
  const uint8_t xors[7] = {0U, acc ? 0xEFU : 0x9BU, acc ? 0x8AU : (gwm_raptor ? 0xD5U : 0x34U), acc ? 0x87U : 0U, 0U, 0U, 0U};
  for (uint8_t i = 0U; i < 7U; i++) {
    uint8_t start = i * 8U;
    valid = valid && (msg->data[start] == gwm_block_checksum(msg, start, xors[i]));
  }
  return valid;
}

// The physical AP enable stalk is also the stock ACC button. When OP-only
// activation is requested, the camera-side copy must not see that momentary
// press, otherwise the factory camera starts its own ACC on the same press.
// Only the forwarded copy is modified: the original frame still reaches the
// safety RX hook and the host, which use AP_ENABLE_COMMAND to engage OP.
static void gwm_modify_fwd(CANPacket_t *msg) {
  if (gwm_stalk_blind && (msg->bus == GWM_MAIN_BUS) && (msg->addr == GWM_ADDR_STALK) && (GET_LEN(msg) == 8U)) {
    // AP_ENABLE_COMMAND is bit 47 (byte 5 bit 7). Clear only that bit so the
    // steering angle/rate and every other stalk command stay intact.
    msg->data[5] &= (uint8_t)~0x80U;
    // The camera validates the 0x0A1 CRC over bytes 1..7 (xorout 0x2D).
    msg->data[0] = gwm_block_checksum(msg, 0U, 0x2DU);
  }
}

static uint32_t gwm_get_checksum(const CANPacket_t *msg) {
  if (gwm_mk3) {
    // MK3 (Haval H6 PHEV 2024): only 0x0A1 / 0x13B have checksums enabled.
    return msg->data[0];
  }
  GwmRxBlocks b = gwm_rx_blocks(msg->addr);
  return ((uint32_t)msg->data[b.first] << 8U) | msg->data[b.second];
}

static uint32_t gwm_compute_checksum(const CANPacket_t *msg) {
  if (gwm_mk3) {
    uint8_t crc = 0U;
    for (int i = 1; i < 8; i++) {
      crc ^= msg->data[i];
      for (int bit = 0; bit < 8; bit++) {
        crc = (crc & 0x80U) ? (uint8_t)((crc << 1) ^ 0x1DU) : (uint8_t)(crc << 1);
      }
    }
    const uint8_t xor_out = (msg->addr == GWM_MK3_ADAS_ACTIVATION) ? 0x2DU : 0x7FU;
    return (uint32_t)(crc ^ xor_out);
  }
  GwmRxBlocks b = gwm_rx_blocks(msg->addr);
  return ((uint32_t)gwm_block_checksum(msg, b.first, b.first_xor) << 8U) | gwm_block_checksum(msg, b.second, b.second_xor);
}

static uint8_t gwm_get_counter(const CANPacket_t *msg) {
  if (gwm_mk3) {
    return msg->data[7] & 0xFU;
  }
  GwmRxBlocks b = gwm_rx_blocks(msg->addr);
  return msg->data[b.first + 7U] & 0xFU;
}

static bool gwm_counters_valid(const CANPacket_t *msg) {
  GwmRxBlocks b = gwm_rx_blocks(msg->addr);
  uint8_t counter = gwm_get_counter(msg);
  return (counter < 15U) && (counter == (msg->data[b.second + 7U] & 0xFU));
}


// ---------------------------------------------------------------------------
// Haval DG (2020-26). Same bus split (main 0 / camera 2) but its own
// ACC_CMD/STEER_CMD protocol and per-message CRCs (gwm_haval_dg.dbc, zpilot).
// ---------------------------------------------------------------------------
static bool gwm_dg_steer_integrity(const CANPacket_t *msg) {
  if (GET_LEN(msg) != 64U) {
    return false;
  }
  const int raw_torque = (int)(((msg->data[12] & 0x7FU) << 3U) | (msg->data[13] >> 5U));
  const int desired_torque = to_signed(raw_torque, 10) + 1;
  const bool steer_req = GET_BIT(msg, 125U);
  const bool invert_direction = GET_BIT(msg, 103U);
  const int counter = (int)(msg->data[15] & 0xFU);
  const int counter_x34 = (int)(msg->data[23] & 0xFU);
  const int reflected = (int)(((msg->data[9] & 0x3U) << 6U) | (msg->data[10] >> 2U));
  const int expected_reflected = (1 - desired_torque) & 0xFF;
  const int basic_checksum = (int)((msg->data[9] >> 2U) & 0x1FU);
  const int torque_one_adjust = (steer_req && (desired_torque == 1)) ? 1 : 0;
  const int torque_byte_adjust = (desired_torque <= 1) ? ((1 - desired_torque) / 256) : -((desired_torque - 2) / 256);
  const int expected_basic = (28 - (8 * (int)steer_req) - counter - (int)invert_direction +
                              torque_one_adjust + torque_byte_adjust) & 0x1F;
  bool valid = true;
  valid &= counter <= 14;
  valid &= counter_x34 <= 14;
  valid &= GET_BIT(msg, 79U);  // SET_ME_X01
  valid &= (invert_direction == (steer_req && (desired_torque > 0)));
  valid &= (reflected == expected_reflected);
  valid &= (basic_checksum == expected_basic);
  valid &= (msg->data[8] == gwm_block_checksum(msg, 8U, 0x9BU));
  valid &= (msg->data[16] == gwm_block_checksum(msg, 16U, 0x34U));
  return valid;
}

static bool gwm_dg_acc_integrity(const CANPacket_t *msg) {
  return (GET_LEN(msg) == 64U) &&
         ((msg->data[15] & 0xFU) <= 14U) &&
         ((msg->data[23] & 0xFU) <= 14U) &&
         ((msg->data[15] & 0xFU) == (msg->data[23] & 0xFU)) &&
         (msg->data[8] == gwm_block_checksum(msg, 8U, 0xEFU)) &&
         (msg->data[16] == gwm_block_checksum(msg, 16U, 0x8AU)) &&
         (msg->data[24] == gwm_block_checksum(msg, 24U, 0x35U));
}

static bool gwm_dg_acc_command_allowed(const CANPacket_t *msg) {
  static const LongitudinalLimits limits = {
    .max_accel = GWM_DG_ACC_CMD_MAX,
    .min_accel = GWM_DG_ACC_CMD_MIN,
    .inactive_accel = 0,
    .max_gas = 0,
    .min_gas = 0,
    .inactive_gas = 0,
    .max_brake = -GWM_DG_BRAKE_CMD_MIN,
  };
  const int accel = (int)((msg->data[10] << 8U) | msg->data[11]) - 32767;
  const int brake_cmd = (int)msg->data[13] - 181;
  const int brake_amount = -brake_cmd;
  const int command_state = (int)((msg->data[9] >> 2U) & 0x7U);
  const int actuator_domain = (int)(msg->data[9] & 0x3U);
  const bool stop_hold_request = GET_BIT(msg, 101U);
  const int accel_status = (int)(msg->data[12] >> 6U);
  const int stage_1 = (int)(msg->data[17] >> 4U);
  const int stage_2 = (int)(msg->data[19] >> 4U);

  bool violation = false;
  violation |= ((msg->data[9] >> 5U) != 0U);
  violation |= ((msg->data[15] >> 4U) != 0xFU);
  violation |= ((msg->data[31] & 0xFU) != 0U);

  const bool in_drive = (gwm_dg_gear == 5U) || (gwm_dg_gear == 8U);
  const bool long_allowed = get_longitudinal_allowed() && gwm_longitudinal;

  if ((command_state == GWM_DG_ACC_STATE_INACTIVE) &&
      (actuator_domain == GWM_DG_ACC_DOMAIN_ACCEL_OR_NEUTRAL)) {
    violation |= (accel != 0) || (brake_cmd != 0) || stop_hold_request ||
                 (accel_status != 0) || (stage_1 != 2) || (stage_2 != 2);
  } else if ((command_state == GWM_DG_ACC_STATE_ACTIVE) &&
             (actuator_domain == GWM_DG_ACC_DOMAIN_ACCEL_OR_NEUTRAL)) {
    violation |= !long_allowed || brake_pressed || !in_drive;
    violation |= (brake_cmd != 0) || stop_hold_request || (accel_status != 2);
    violation |= (stage_1 != 3) || (stage_2 != 3);
    violation |= (accel < limits.min_accel) || (accel > limits.max_accel);
  } else if ((command_state == GWM_DG_ACC_STATE_ACTIVE) &&
             (actuator_domain == GWM_DG_ACC_DOMAIN_BRAKE)) {
    violation |= !long_allowed || brake_pressed || !in_drive;
    violation |= (accel != 0) || (accel_status != 0) || (stage_1 != 3) || (stage_2 != 3);
    violation |= (brake_cmd < GWM_DG_BRAKE_CMD_MIN) || (brake_cmd > GWM_DG_BRAKE_CMD_MAX);
    if (stop_hold_request) {
      violation |= (brake_cmd != GWM_DG_STANDSTILL_HOLD_BRAKE_CMD);
      violation |= ((float)vehicle_speed.values[0] / VEHICLE_SPEED_FACTOR) >
                   GWM_DG_STOP_HOLD_APPROACH_MAX_SPEED;
    }
    violation |= longitudinal_brake_checks(brake_amount, limits);
  } else if ((command_state == GWM_DG_ACC_STATE_STANDSTILL_HOLD) &&
             (actuator_domain == GWM_DG_ACC_DOMAIN_BRAKE)) {
    violation |= !long_allowed || brake_pressed || vehicle_moving || !in_drive;
    violation |= (accel != 0) || (brake_cmd != GWM_DG_STANDSTILL_HOLD_BRAKE_CMD) || !stop_hold_request;
    violation |= (accel_status != 0) || (stage_1 != 2) || (stage_2 != 7);
    violation |= longitudinal_brake_checks(brake_amount, limits);
  } else {
    violation = true;
  }
  return !violation;
}

static void gwm_dg_rx_hook(const CANPacket_t *msg) {
  if (msg->bus == GWM_MAIN_BUS) {
    if (msg->addr == GWM_ADDR_STALK) {
      const bool ap_cancel = GET_BIT(msg, 46U);
      const bool ap_enable = GET_BIT(msg, 47U);
      if (ap_cancel) {
        controls_allowed = false;
        gwm_ap_enable_armed = false;
      } else if (brake_pressed) {
        gwm_ap_enable_armed = false;
      } else if (ap_enable) {
        if (!gwm_ap_enable_prev) {
          gwm_ap_enable_armed = true;
        }
      } else if (gwm_ap_enable_prev && gwm_ap_enable_armed) {
        controls_allowed = true;
        gwm_ap_enable_armed = false;
      }
      gwm_ap_enable_prev = ap_enable;
    }
    if (msg->addr == GWM_DG_ADDR_DRIVER_TORQUE) {
      update_sample(&torque_driver, (int)msg->data[1] - GWM_DG_DRIVER_TORQUE_ZERO);
    }
    if (msg->addr == GWM_DG_ADDR_BRAKE) {
      brake_pressed = msg->data[3] >= 6U;
    }
    if (msg->addr == GWM_DG_ADDR_POWERTRAIN) {
      gas_pressed = ((msg->data[1] >> 7U) & 1U) != 0U;
    }
    if (msg->addr == GWM_DG_ADDR_GEAR) {
      gwm_dg_gear = msg->data[6] & 0xFU;
    }
    if (msg->addr == GWM_DG_ADDR_WHEEL_FRONT) {
      gwm_dg_wheels[0] = (uint32_t)(((msg->data[1] << 8U) | msg->data[2]) & 0x1FFFU);
      gwm_dg_wheels[1] = (uint32_t)(((msg->data[3] << 8U) | msg->data[4]) & 0x1FFFU);
      gwm_dg_wheel_seen[0] = true;
    }
    if (msg->addr == GWM_DG_ADDR_WHEEL_REAR) {
      gwm_dg_wheels[2] = (uint32_t)(((msg->data[1] << 8U) | msg->data[2]) & 0x1FFFU);
      gwm_dg_wheels[3] = (uint32_t)(((msg->data[3] << 8U) | msg->data[4]) & 0x1FFFU);
      gwm_dg_wheel_seen[1] = true;
    }
    if (((msg->addr == GWM_DG_ADDR_WHEEL_FRONT) || (msg->addr == GWM_DG_ADDR_WHEEL_REAR)) &&
        gwm_dg_wheel_seen[0] && gwm_dg_wheel_seen[1]) {
      const uint32_t total = gwm_dg_wheels[0] + gwm_dg_wheels[1] +
                             gwm_dg_wheels[2] + gwm_dg_wheels[3];
      vehicle_moving = total > 0U;
      UPDATE_VEHICLE_SPEED(((float)total / 4.0F) * 0.05625F * KPH_TO_MS);
    }
  }

  if ((msg->bus == GWM_CAM_BUS) && (msg->addr == GWM_ADDR_ACC)) {
    // The generic 16-bit checksum checker only covers the two blocks at
    // bytes 8/16. DG's 0x2AB has four independently protected 8-byte blocks:
    // also verify blocks 4-5 (CRC bytes 32/40, counters bytes 39/47).
    const bool extra_blocks_ok =
      (msg->data[32] == gwm_block_checksum(msg, 32U, 0x69U)) &&
      (msg->data[40] == gwm_block_checksum(msg, 40U, 0x0CU)) &&
      ((msg->data[39] & 0xFU) <= 14U) && ((msg->data[47] & 0xFU) <= 14U);
    if (!extra_blocks_ok) {
      controls_allowed = false;
      return;
    }
    // DG ACC_MODE_STATE: 0 off, 4 standby, 8 active (bits 175..171).
    const int cruise_state = (int)((msg->data[21] >> 3U) & 0x1FU);
    const bool cruise_engaged = cruise_state == 8;
    if (!cruise_engaged && cruise_engaged_prev && !gwm_long_keep) {
      controls_allowed = false;
    }
    cruise_engaged_prev = cruise_engaged;
  }

  if (brake_pressed) {
    controls_allowed = false;
    gwm_ap_enable_armed = false;
  }
  if (gas_pressed) {
    gwm_acc_tx_active = false;
  }
  if (!controls_allowed) {
    gwm_acc_tx_active = false;
    gwm_steer_tx_active = false;
  }
}

static bool gwm_dg_tx_hook(const CANPacket_t *msg) {
  bool allowed = false;

  if ((msg->addr == GWM_ADDR_STEER_CMD) && gwm_dg_steer_integrity(msg)) {
    const int raw_torque = (int)(((msg->data[12] & 0x7FU) << 3U) | (msg->data[13] >> 5U));
    const int torque = to_signed(raw_torque, 10) + 1;
    const bool steer_req = GET_BIT(msg, 125U);
    const TorqueSteeringLimits limits = GWM_DG_STEER_LIMITS;
    const bool violation = steer_torque_cmd_checks(torque, steer_req, limits);
    // Steering is only authorized in a drivable gear (zpilot parity); otherwise
    // OP could keep commanding torque after a shift to P/R/N.
    const bool in_drive = (gwm_dg_gear == 5U) || (gwm_dg_gear == 8U);
    allowed = controls_allowed && in_drive && !violation;
    if (allowed) {
      gwm_steer_last_tx_us = microsecond_timer_get();
      gwm_steer_tx_active = steer_req;
    }
  }

  if ((msg->addr == GWM_ADDR_ACC_CMD) && gwm_dg_acc_integrity(msg)) {
    allowed = gwm_longitudinal && controls_allowed && gwm_dg_acc_command_allowed(msg);
    if (allowed) {
      gwm_acc_last_tx_us = microsecond_timer_get();
      const int command_state = (int)((msg->data[9] >> 2U) & 0x7U);
      gwm_acc_tx_active = (command_state == GWM_DG_ACC_STATE_ACTIVE) ||
                          (command_state == GWM_DG_ACC_STATE_STANDSTILL_HOLD);
    }
  }

  if (msg->addr == GWM_ADDR_STALK) {
    const bool cancel = GET_BIT(msg, 46U);
    const bool resume = GET_BIT(msg, 47U);
    allowed = ((cancel && !resume) || (resume && !cancel && controls_allowed && !vehicle_moving)) &&
              ((msg->data[7] & 0xFU) < 15U) &&
              (msg->data[0] == gwm_block_checksum(msg, 0U, 0x2DU));
  }
  return allowed;
}


// ---------------------------------------------------------------------------
// Haval H6 PHEV19 MK4 (2024-present). Angle steering, OP-owned engagement from
// the soft-down gear stalk gesture; the stock ACC is never used (pcmCruise=False).
// ---------------------------------------------------------------------------
static void gwm_mk4_rx_hook(const CANPacket_t *msg) {
  if (msg->bus == GWM_MAIN_BUS) {
    if (msg->addr == GWM_MK4_GEAR_STALK) {
      // soft down = STALK_DOWN && !STALK_FURTHER: stock ACC ignores it.
      const bool soft_down = ((msg->data[1] & 0x40U) != 0U) && ((msg->data[1] & 0x10U) == 0U);
      if (soft_down && !gwm_mk4_engage_prev && vehicle_moving) {
        controls_allowed = true;
      }
      gwm_mk4_engage_prev = soft_down;
    }

    if (msg->addr == GWM_MK4_STEER_ANGLE) {
      // AP_CANCEL_COMMAND byte5 bit6 always exits.
      if ((msg->data[5] & 0x40U) != 0U) {
        controls_allowed = false;
      }
      const int raw = (int)(((msg->data[1] & 0x3FU) << 7) | (msg->data[2] >> 1));
      const int sign = ((msg->data[2] & 0x1U) != 0U) ? -1 : 1;
      update_sample(&angle_meas, raw * sign);
    }

    if (msg->addr == GWM_MK4_WHEEL_SPEEDS) {
      const int fl = (int)(((msg->data[1] & 0x1FU) << 8) | msg->data[2]);
      vehicle_moving = fl > 0;
      UPDATE_VEHICLE_SPEED(fl * 0.05924739F * KPH_TO_MS);
    }

    if (msg->addr == GWM_MK4_STEER_TORQUE) {
      // DRIVER_TORQUE: signed 11-bit, bit 78 len 11 big-endian.
      const int t = (int)(((msg->data[9] & 0x7FU) << 4) | (msg->data[10] >> 4));
      update_sample(&torque_driver, to_signed(t, 11));
      const int max_tq = SAFETY_MAX(SAFETY_ABS(torque_driver.min), SAFETY_ABS(torque_driver.max));
      steering_disengage = max_tq > GWM_MK4_DISENGAGE_TORQUE;
    }

    if (msg->addr == GWM_MK4_GAS) {
      gas_pressed = msg->data[30] > 0U;
    }

    if (msg->addr == GWM_MK4_BRAKE) {
      brake_pressed = ((msg->data[1] >> 3) & 1U) != 0U;
    }
  }
  // MK4 always runs OP-owned cruise: ACC (0x2AB) is read by carstate but the
  // panda does not gate controls on the stock cruise bit (no pcm_cruise_check).
}

static bool gwm_mk4_tx_hook(const CANPacket_t *msg) {
  bool tx = true;

  static const AngleSteeringLimits GWM_MK4_STEERING_LIMITS = {
    .max_angle = 3000,       // 300 deg in 0.1-deg CAN units
    .angle_deg_to_can = 10,
    .frequency = 50U,
  };
  static const AngleSteeringParams GWM_MK4_STEERING_PARAMS = {
    .slip_factor = -0.000612593970148998,  // matches VehicleModel on this car
    .steer_ratio = 18.,
    .wheelbase = 2.738,
  };
  static const LongitudinalLimits GWM_MK4_LONG_LIMITS = {
    .max_gas = 2500,
    .min_gas = 0,
    .inactive_gas = 0,
    .max_brake = 60,
  };

  if (msg->addr == GWM_MK4_ACC_CMD) {
    const int req = msg->data[9] & 0x1FU;
    const int gas = (int)(((msg->data[27] & 0x1FU) << 8) | msg->data[28]);
    const int brake = (int)GWM_MK4_BRAKE_OFF_RAW - (int)msg->data[13];
    if (!gwm_longitudinal) {
      tx = false;
    } else {
      bool violation = false;
      violation |= longitudinal_gas_checks(gas, GWM_MK4_LONG_LIMITS);
      violation |= longitudinal_brake_checks(brake, GWM_MK4_LONG_LIMITS);
      if (req == 12) {
        violation |= brake != 0;
      } else if (req == 13) {
        violation |= gas != 0;
      } else {
        violation |= (gas != 0) || (brake != 0);
      }
      if (violation) {
        tx = false;
      }
    }
  }

  if (msg->addr == GWM_MK4_STEER_CMD) {
    const int raw = (int)((msg->data[17] << 6) | (msg->data[18] >> 2));
    const int desired_angle = raw - GWM_MK4_STEER_ZERO;
    const bool lka_active = msg->data[21] == 0x3FU;
    if (steer_angle_cmd_checks_vm(desired_angle, lka_active,
                                  GWM_MK4_STEERING_LIMITS, GWM_MK4_STEERING_PARAMS)) {
      tx = false;
    }
  }
  return tx;
}


// ---------------------------------------------------------------------------
// Haval H6 PHEV 2024 on the Sato MK3 DBC (pre-MK4 port, 43002b0d^): torque
// steering (250 Nm? no: 253 raw), pcmCruise follows the stock ACC state.
// ---------------------------------------------------------------------------
static void gwm_mk3_rx_hook(const CANPacket_t *msg) {
  if (msg->bus == GWM_MAIN_BUS) {
    if (msg->addr == GWM_MK3_GAS) {
      gas_pressed = msg->data[9] > 0U;
    }

    if (msg->addr == GWM_MK3_SPEED) {
      const uint32_t fl = ((msg->data[1] << 8) | msg->data[2]) & 0x1FFFU;
      const uint32_t fr = ((msg->data[3] << 8) | msg->data[4]) & 0x1FFFU;
      const uint32_t rl = ((msg->data[41] << 8) | msg->data[42]) & 0x1FFFU;
      const uint32_t rr = ((msg->data[43] << 8) | msg->data[44]) & 0x1FFFU;
      const float speed = (float)((fr + rr + rl + fl) / 4.0f * 0.05924739 * KPH_TO_MS);
      vehicle_moving = speed > 0.0f;
      UPDATE_VEHICLE_SPEED(speed);
    }

    if (msg->addr == GWM_MK3_BRAKE2) {
      brake_pressed = GET_BIT(msg, 11U);
    }

    if (msg->addr == GWM_MK3_RX_STEER_RELATED) {
      int torque_meas_new = ((msg->data[13] & 0x7U) << 8) | (msg->data[14]);
      torque_meas_new = to_signed(torque_meas_new, 11) + 548;
      update_sample(&torque_meas, torque_meas_new);
      // conservative on rounding
      torque_meas.min--;
      torque_meas.max++;
    }

    if (msg->addr == GWM_MK3_ADAS_ACTIVATION) {
      const bool cruise_button = GET_BIT(msg, 47U);
      if (cruise_button && !cruise_button_prev) {
        acc_main_on = true;
      }
      const bool cancel_button = GET_BIT(msg, 46U);
      if (cancel_button || brake_pressed) {
        acc_main_on = false;
      }
      pcm_cruise_check(acc_main_on);
      cruise_button_prev = cruise_button ? 1 : 0;
    }
  }
}

static bool gwm_mk3_tx_hook(const CANPacket_t *msg) {
  static const TorqueSteeringLimits GWM_MK3_TORQUE_STEERING_LIMITS = {
    .max_torque = 253,
    .max_rate_up = 4,
    .max_rate_down = 6,
    .max_torque_error = 80,
    .max_rt_delta = 100,
    .type = TorqueMotorLimited,
  };

  static const LongitudinalLimits GWM_MK3_LONG_LIMITS = {
    .max_gas = 4577,
    .min_gas = -10,
    .inactive_gas = 0,
    .max_brake = 107,
  };

  bool tx = true;
  bool violation = false;

  if (msg->bus == GWM_MAIN_BUS) {
    if (msg->addr == GWM_MK3_STEER_CMD) {
      int desired_torque = (((msg->data[12] & 0x7FU) << 3) | ((msg->data[13] & 0xE0U) >> 5));
      desired_torque = to_signed(desired_torque, 10) + 1;
      const bool steer_req = GET_BIT(msg, 125U);
      violation |= steer_torque_cmd_checks(desired_torque, steer_req, GWM_MK3_TORQUE_STEERING_LIMITS);
    }

    if (msg->addr == GWM_MK3_LONG_CONTROL) {
      int brake_raw = msg->data[13];
      brake_raw = 181 - brake_raw;
      violation |= longitudinal_brake_checks(brake_raw, GWM_MK3_LONG_LIMITS);

      int gas_raw = ((msg->data[27] & 0x1FU) << 8) | msg->data[28];
      gas_raw = gas_raw - 192;
      violation |= longitudinal_gas_checks(gas_raw, GWM_MK3_LONG_LIMITS);
    }
  }

  if (violation) {
    tx = false;
  }
  return tx;
}

static void gwm_observe_fwd(const CANPacket_t *msg) {
  if (gwm_dg) {
    return;  // DG uses the host state-owner protocol, not Tank hold observation
  }
  if ((msg->bus == GWM_CAM_BUS) && (msg->addr == GWM_ADDR_ACC_CMD) && (GET_LEN(msg) == 64U) &&
      gwm_command_integrity(msg)) {
    int domain = msg->data[9] & 0x1FU;
    int state = msg->data[19] >> 4U;
    // Factory transition, brake hold, or settled hold. The camera owns this sequence.
    if (gwm_raptor) {
      gwm_stock_holds_control = (state == 0) && ((domain == 20) || (domain == 21) || (domain == 25));
    } else {
      gwm_stock_holds_control = ((domain == 20) && (state == 5)) || ((domain == 25) && ((state == 6) || (state == 7)));
    }
    // In the legacy handoff mode the factory camera owns hold transitions.
    // Host-owner mode keeps the host command latch active and lets the TX
    // hook arbitrate by forwarding only one ACC_CMD source at a time.
    if (gwm_stock_holds_control && !gwm_long_state_owner) {
      gwm_acc_tx_active = false;
    }
  }
}

static void gwm_rx_hook(const CANPacket_t *msg) {
  if (gwm_mk3) {
    gwm_mk3_rx_hook(msg);
    return;
  }
  if (gwm_mk4) {
    gwm_mk4_rx_hook(msg);
    return;
  }
  if (gwm_dg) {
    gwm_dg_rx_hook(msg);
    return;
  }
  if (msg->bus == GWM_MAIN_BUS) {
    // The momentary AP enable stalk arms host control. Cancel always disarms.
    if (msg->addr == GWM_ADDR_STALK) {
      bool ap_cancel = GET_BIT(msg, 46U);
      bool ap_enable = GET_BIT(msg, 47U);
      if (ap_cancel) {
        controls_allowed = false;
        gwm_ap_enable_armed = false;
      } else if (brake_pressed) {
        gwm_ap_enable_armed = false;
      } else if (ap_enable) {
        if (!gwm_ap_enable_prev) {
          gwm_ap_enable_armed = true;
        }
      } else if (gwm_ap_enable_prev && gwm_ap_enable_armed) {
        // AP enable is momentary; engage only after a clean press/release.
        controls_allowed = true;
        gwm_ap_enable_armed = false;
      }
      gwm_ap_enable_prev = ap_enable;
    }

    // driver torque (0x147, 11-bit signed at b9/b10)
    if (msg->addr == GWM_ADDR_STEER_RELATED) {
      int torque_driver_new = (int)(((msg->data[9] & 0x7FU) << 4U) | (msg->data[10] >> 4U));
      torque_driver_new = to_signed(torque_driver_new, 11);
      update_sample(&torque_driver, torque_driver_new);
    }

    // gas / brake (0x060)
    if (msg->addr == GWM_ADDR_OVERALL) {
      gas_pressed = msg->data[9] != 0U;          // GAS_POSITION raw
      brake_pressed = GET_BIT(msg, 86U);          // BRAKE_PRESSED
    }

    // Each wheel has an unsigned 13-bit speed. Any rolling wheel means moving.
    if (msg->addr == GWM_ADDR_WHEEL_SPEEDS) {
      uint32_t fl = (uint32_t)(((msg->data[1] & 0x1FU) << 8U) | msg->data[2]);
      uint32_t fr = (uint32_t)(((msg->data[3] & 0x1FU) << 8U) | msg->data[4]);
      uint32_t rl = (uint32_t)(((msg->data[41] & 0x1FU) << 8U) | msg->data[42]);
      uint32_t rr = (uint32_t)(((msg->data[43] & 0x1FU) << 8U) | msg->data[44]);
      uint32_t total = fl + fr + rl + rr;
      vehicle_moving = total > 0U;
      UPDATE_VEHICLE_SPEED(((float)total / 4.0F) * 0.05924739F * KPH_TO_MS);
    }
  }

  // cruise state from the camera ACC message (0x2AB)
  if ((msg->bus == GWM_CAM_BUS) && (msg->addr == GWM_ADDR_ACC)) {
    int cruise_state = (msg->data[18] >> 3U) & 0x7U;   // CRUISE_STATE_2
    bool cruise_engaged = (cruise_state == 3) || (cruise_state == 5);
    // Stock ACC is not an engagement source; the AP stalk owns that transition.
    if (!cruise_engaged && cruise_engaged_prev && !gwm_long_keep) {
      controls_allowed = false;
    }
    cruise_engaged_prev = cruise_engaged;
  }

  // Driver override: brake releases both axes. Accelerator only releases the
  // longitudinal command so lateral control can remain engaged.
  if (brake_pressed) {
    controls_allowed = false;
    gwm_ap_enable_armed = false;
  }
  if (gas_pressed) {
    // Hand throttle authority back to the driver without dropping steering.
    gwm_acc_tx_active = false;
  }
  if (!controls_allowed) {
    gwm_acc_tx_active = false;
    gwm_steer_tx_active = false;
  }
}

static bool gwm_tx_hook(const CANPacket_t *msg) {
  if (gwm_mk3) {
    return gwm_mk3_tx_hook(msg);
  }
  if (gwm_mk4) {
    return gwm_mk4_tx_hook(msg);
  }
  if (gwm_dg) {
    return gwm_dg_tx_hook(msg);
  }
  bool allowed = false;

  if ((msg->addr == GWM_ADDR_STEER_CMD) && gwm_command_integrity(msg)) {
    // 10-bit signed torque (offset 1) at b12 low7 + b13 high3
    int raw = (int)(((msg->data[12] & 0x7FU) << 3U) | (msg->data[13] >> 5U));
    int torque = to_signed(raw, 10) + 1;
    bool steer_req = GET_BIT(msg, 125U);

    bool violation = steer_torque_cmd_checks(torque, steer_req, GWM_STEER_LIMITS);
    allowed = controls_allowed && !violation;
    if (allowed) {
      gwm_steer_last_tx_us = microsecond_timer_get();
      gwm_steer_tx_active = steer_req;
    }
  }

  if ((msg->addr == GWM_ADDR_ACC_CMD) && gwm_command_integrity(msg)) {
    int acc_mode = msg->data[17] >> 4U;
    int long_state = msg->data[19] >> 4U;
    int domain = msg->data[9] & 0x1FU;
    int brake_magnitude = (int)gwm_brake_neutral - (int)msg->data[13];
    int gas_raw = (int)(((msg->data[27] & 0x1FU) << 8U) | msg->data[28]);
    int standstill_1 = (msg->data[12] >> 5U) & 1U;
    int standstill_2 = (msg->data[27] >> 5U) & 7U;
    int standstill_3 = (msg->data[29] >> 7U) & 1U;
    bool gas_request = (domain == 12) && (brake_magnitude == 0);
    bool brake_request = (domain == 13) && (gas_raw == (int)gwm_gas_neutral);
    bool demand;
    bool release;
    if (gwm_raptor) {
      bool stock_state = (long_state == 0) && (acc_mode == 0) && (standstill_1 == 0) && (standstill_2 == 4);
      demand = stock_state && ((gas_request && (standstill_3 == 1)) ||
                               (brake_request && (standstill_3 == 0)));
      // Raptor releases by stopping host ACC_CMD transmission; the factory
      // camera frame is then forwarded again by the 40 ms TX timeout.
      release = false;
    } else {
      demand = (long_state == 3) && (gas_request || brake_request);
      release = (long_state == 2) && gas_request && (gas_raw == (int)gwm_gas_neutral);
    }
    const LongitudinalLimits limits = {
      .max_accel = 0, .min_accel = 0, .inactive_accel = 0,
      .max_gas = GWM_MAX_GAS_RAW, .min_gas = gwm_gas_neutral, .inactive_gas = gwm_gas_neutral,
      .max_brake = (int)(((uint32_t)gwm_brake_neutral * GWM_BRAKE_MAX_NUM) / GWM_BRAKE_MAX_DEN),
      .max_transmission_rpm = 0, .min_transmission_rpm = 0, .inactive_transmission_rpm = 0,
      .inactive_speed = 0,
    };
    bool violation = longitudinal_brake_checks(brake_magnitude, limits);
    violation |= longitudinal_gas_checks(gas_raw, limits);
    bool valid_acc_mode = gwm_raptor ? (acc_mode == 0) : (acc_mode == 2);
    allowed = valid_acc_mode && (demand || release) && (brake_magnitude >= 0) && !violation &&
              controls_allowed && gwm_longitudinal &&
              (gwm_long_state_owner || !gwm_stock_holds_control) && !gas_pressed;
    if (allowed) {
      gwm_acc_last_tx_us = microsecond_timer_get();
      gwm_acc_tx_active = demand;
    }
  }

  if (msg->addr == GWM_ADDR_STALK) {
    // The host requests cancel or resume. Real stalk traffic uses the forwarding path.
    bool cancel = GET_BIT(msg, 46U);
    bool resume = GET_BIT(msg, 47U);
    allowed = ((cancel && !resume) || (resume && !cancel && controls_allowed && !vehicle_moving)) &&
              ((msg->data[7] & 0xFU) < 15U) && (msg->data[0] == gwm_block_checksum(msg, 0U, 0x2DU));
  }

  return allowed;
}

static bool gwm_fwd_hook(int bus_num, int addr) {
  bool block_msg = false;
  if ((bus_num == GWM_CAM_BUS) && controls_allowed) {
    if (addr == GWM_ADDR_STEER_CMD) {
      if (safety_get_ts_elapsed(microsecond_timer_get(), gwm_steer_last_tx_us) >= GWM_TX_TIMEOUT_US) {
        gwm_steer_tx_active = false;
      }
      block_msg = gwm_steer_tx_active;
    }
    if (addr == GWM_ADDR_ACC_CMD) {
      if (safety_get_ts_elapsed(microsecond_timer_get(), gwm_acc_last_tx_us) >= GWM_TX_TIMEOUT_US) {
        gwm_acc_tx_active = false;
      }
      block_msg = gwm_acc_tx_active;
    }
  }
  return block_msg;
}

static safety_config gwm_init(uint16_t param) {
  // Only the two vehicle calibrations are supported. Older Tank hosts send flags alone.
  uint16_t profile = param >> 4U;
  gwm_raptor = profile == 140U;
  gwm_dg = profile == GWM_DG_PROFILE;
  gwm_mk4 = profile == GWM_MK4_PROFILE;
  gwm_mk3 = profile == GWM_MK3_PROFILE;
  bool tank = (profile == 0U) || (profile == ((12U << 8U) | 181U));
  gwm_longitudinal = ((param & GWM_LONG_CONTROL) != 0U) && (tank || gwm_raptor || gwm_dg || gwm_mk4 || gwm_mk3);
  gwm_long_keep = (param & GWM_LONG_KEEP) != 0U;
  gwm_stalk_blind = (param & GWM_STALK_BLIND) != 0U;
  gwm_long_state_owner = ((param & GWM_LONG_STATE_OWNER) != 0U) && gwm_longitudinal;
  gwm_ap_enable_prev = false;
  gwm_ap_enable_armed = false;
  gwm_brake_neutral = gwm_raptor ? 140U : 181U;
  gwm_gas_neutral = gwm_raptor ? 0U : 192U;
  gwm_acc_tx_active = false;
  gwm_acc_last_tx_us = 0U;
  gwm_steer_tx_active = false;
  gwm_steer_last_tx_us = 0U;
  gwm_stock_holds_control = false;
  gwm_mk4_engage_prev = false;
  gwm_dg_gear = 15U;
  gwm_dg_wheel_seen[0] = false;
  gwm_dg_wheel_seen[1] = false;
  gwm_dg_wheels[0] = gwm_dg_wheels[1] = gwm_dg_wheels[2] = gwm_dg_wheels[3] = 0U;

  gen_crc_lookup_table_8(0x1DU, gwm_crc_lut);
  static RxCheck gwm_rx_checks[] = {
    {.msg = {{GWM_ADDR_STALK, GWM_MAIN_BUS, 8, 100U, .max_counter = 14U}, {0}, {0}}},
    {.msg = {{GWM_ADDR_WHEEL_SPEEDS, GWM_MAIN_BUS, 64, 50U, .max_counter = 14U}, {0}, {0}}},
    {.msg = {{GWM_ADDR_STEER_RELATED, GWM_MAIN_BUS, 64, 50U, .max_counter = 14U}, {0}, {0}}},
    {.msg = {{GWM_ADDR_OVERALL, GWM_MAIN_BUS, 64, 100U, .max_counter = 14U}, {0}, {0}}},
    {.msg = {{GWM_ADDR_ACC, GWM_CAM_BUS, 64, 10U, .max_counter = 14U}, {0}, {0}}},
  };

  static CanMsg gwm_tx_msgs[] = {
    {GWM_ADDR_ACC_CMD, GWM_MAIN_BUS, 64, .check_relay = false},
    {GWM_ADDR_STEER_CMD, GWM_MAIN_BUS, 64, .check_relay = false},
    {GWM_ADDR_STALK, GWM_CAM_BUS, 8, .check_relay = false},
  };

  if (gwm_mk3) {
    acc_main_on = false;
    cruise_button_prev = 0;
    static RxCheck gwm_mk3_rx_checks[] = {
      {.msg = {{GWM_MK3_ADAS_ACTIVATION, GWM_MAIN_BUS, 8, 100U, .max_counter = 15U, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK3_SPEED, GWM_MAIN_BUS, 64, 50U, .max_counter = 15U, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK3_GAS, GWM_MAIN_BUS, 64, 50U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK3_BRAKE2, GWM_MAIN_BUS, 64, 50U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK3_RX_STEER_RELATED, GWM_MAIN_BUS, 64, 50U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK3_STEER_CMD, GWM_CAM_BUS, 64, 50U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK3_CRUISE, GWM_CAM_BUS, 64, 10U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK3_LONG_CONTROL, GWM_CAM_BUS, 64, 50U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK3_BLIND_SPOT, GWM_MAIN_BUS, 64, 50U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK3_HUD, GWM_CAM_BUS, 64, 20U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
    };
    static CanMsg gwm_mk3_tx_msgs[] = {
      {GWM_MK3_ADAS_ACTIVATION, GWM_CAM_BUS, 8, .check_relay = false},
      {GWM_MK3_RX_STEER_RELATED, GWM_CAM_BUS, 64, .check_relay = true},
      {GWM_MK3_STEER_CMD, GWM_MAIN_BUS, 64, .check_relay = true},
      {GWM_MK3_HUD, GWM_MAIN_BUS, 64, .check_relay = true},
    };
    static CanMsg gwm_mk3_long_tx_msgs[] = {
      {GWM_MK3_ADAS_ACTIVATION, GWM_CAM_BUS, 8, .check_relay = false},
      {GWM_MK3_RX_STEER_RELATED, GWM_CAM_BUS, 64, .check_relay = true},
      {GWM_MK3_STEER_CMD, GWM_MAIN_BUS, 64, .check_relay = true},
      {GWM_MK3_LONG_CONTROL, GWM_MAIN_BUS, 64, .check_relay = true},
      {GWM_MK3_HUD, GWM_MAIN_BUS, 64, .check_relay = true},
    };
    return gwm_longitudinal ? BUILD_SAFETY_CFG(gwm_mk3_rx_checks, gwm_mk3_long_tx_msgs)
                            : BUILD_SAFETY_CFG(gwm_mk3_rx_checks, gwm_mk3_tx_msgs);
  }

  if (gwm_mk4) {
    static RxCheck gwm_mk4_rx_checks[] = {
      {.msg = {{GWM_MK4_STEER_ANGLE,  GWM_MAIN_BUS, 8,  100U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK4_WHEEL_SPEEDS, GWM_MAIN_BUS, 64, 50U,  .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK4_STEER_TORQUE, GWM_MAIN_BUS, 64, 50U,  .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK4_GAS,          GWM_MAIN_BUS, 64, 100U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK4_BRAKE,        GWM_MAIN_BUS, 64, 50U,  .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK4_GEAR_STALK,   GWM_MAIN_BUS, 8,  20U,  .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
      {.msg = {{GWM_MK4_ACC,          GWM_CAM_BUS,  64, 10U,  .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},
    };
    static CanMsg gwm_mk4_tx_msgs[] = {
      {GWM_MK4_STEER_CMD, GWM_MAIN_BUS, 64, .check_relay = true},
    };
    static CanMsg gwm_mk4_long_tx_msgs[] = {
      {GWM_MK4_STEER_CMD, GWM_MAIN_BUS, 64, .check_relay = true},
      {GWM_MK4_ACC_CMD,   GWM_MAIN_BUS, 64, .check_relay = true},
    };
    return gwm_longitudinal ? BUILD_SAFETY_CFG(gwm_mk4_rx_checks, gwm_mk4_long_tx_msgs)
                            : BUILD_SAFETY_CFG(gwm_mk4_rx_checks, gwm_mk4_tx_msgs);
  }

  if (gwm_dg) {
    static RxCheck gwm_dg_rx_checks[] = {
      {.msg = {{GWM_ADDR_STALK, GWM_MAIN_BUS, 8, 100U, .max_counter = 14U}, {0}, {0}}},
      {.msg = {{GWM_DG_ADDR_WHEEL_FRONT, GWM_MAIN_BUS, 8, 50U, .max_counter = 14U}, {0}, {0}}},
      {.msg = {{GWM_DG_ADDR_WHEEL_REAR, GWM_MAIN_BUS, 8, 50U, .max_counter = 14U}, {0}, {0}}},
      {.msg = {{GWM_DG_ADDR_DRIVER_TORQUE, GWM_MAIN_BUS, 8, 50U, .max_counter = 14U}, {0}, {0}}},
      {.msg = {{GWM_DG_ADDR_BRAKE, GWM_MAIN_BUS, 16, 50U, .max_counter = 14U}, {0}, {0}}},
      {.msg = {{GWM_DG_ADDR_POWERTRAIN, GWM_MAIN_BUS, 8, 50U, .max_counter = 14U}, {0}, {0}}},
      {.msg = {{GWM_DG_ADDR_GEAR, GWM_MAIN_BUS, 8, 50U, .max_counter = 14U}, {0}, {0}}},
      // 0x2AB has four independent block counters (zpilot checks each of them
      // separately); the generic two-block quality flag would require equality.
      {.msg = {{GWM_ADDR_ACC, GWM_CAM_BUS, 64, 10U, .max_counter = 14U, .ignore_quality_flag = true}, {0}, {0}}},
    };
    static CanMsg gwm_dg_tx_msgs[] = {
      {GWM_ADDR_ACC_CMD, GWM_MAIN_BUS, 64, .check_relay = false},
      {GWM_ADDR_STEER_CMD, GWM_MAIN_BUS, 64, .check_relay = false},
      {GWM_ADDR_STALK, GWM_CAM_BUS, 8, .check_relay = false},
    };
    safety_config dg_cfg = BUILD_SAFETY_CFG(gwm_dg_rx_checks, gwm_dg_tx_msgs);
    return dg_cfg;
  }

  safety_config cfg = BUILD_SAFETY_CFG(gwm_rx_checks, gwm_tx_msgs);
  return cfg;
}

const safety_hooks gwm_hooks = {
  .init = gwm_init,
  .rx = gwm_rx_hook,
  .tx = gwm_tx_hook,
  .fwd = gwm_fwd_hook,
  .observe_fwd = gwm_observe_fwd,
  .fwd_modify = gwm_modify_fwd,
  .get_counter = gwm_get_counter,
  .get_checksum = gwm_get_checksum,
  .compute_checksum = gwm_compute_checksum,
  .get_quality_flag_valid = gwm_counters_valid,
};
