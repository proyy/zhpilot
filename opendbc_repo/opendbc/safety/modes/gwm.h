#ifndef SAFETY_MODES_GWM_H
#define SAFETY_MODES_GWM_H

#include "opendbc/safety/declarations.h"

// GWM CAN-FD. Bus 0 is the chassis and bus 2 is the stock camera.
// Wire formats and calibrations from the zhpilot GWM DBCs and community
// ports (H6 MK3/MK4 by Alexandre Sato). See also opendbc/car/gwm/values.py.
#define GWM_TANK   0xCB5U
#define GWM_RAPTOR 140U
#define GWM_DG     181U
#define GWM_MK3    197U
#define GWM_MK4    199U

#define GWM_STALK 0xA1U
#define GWM_STEER 0x12BU
#define GWM_ACC   0x143U
#define GWM_CRUISE 0x2ABU
#define GWM_TX_TIMEOUT_US 40000U

static uint16_t gwm_profile(void) {
  return safety_setup.current_safety_param >> 4U;
}

static bool gwm_longitudinal(void) {
  return GET_FLAG(safety_setup.current_safety_param, 1U);
}

// Each protected block is eight bytes. MK4 uses a nonzero initial CRC,
// other platforms use an address- and block-specific final XOR.
static uint8_t gwm_crc(const CANPacket_t *msg, int start, uint8_t key) {
  const bool mk4 = gwm_profile() == GWM_MK4;
  uint8_t crc = mk4 ? key : 0U;
  for (int i = 1; i < 8; i++) {
    crc = crc8_update(crc, msg->data[start + i], 0x1DU);
  }
  return mk4 ? crc : (crc ^ key);
}

static bool gwm_block_valid(const CANPacket_t *msg, int start, uint8_t key) {
  return msg->data[start] == gwm_crc(msg, start, key);
}

static uint8_t gwm_counter(const CANPacket_t *msg, int index) {
  return msg->data[index] & 0xFU;
}

// The first protected counter is tracked by the core. Some DBCs use
// additional independent counters, others duplicate one logical counter.
static uint8_t gwm_get_counter(const CANPacket_t *msg) {
  int index = 7;
  if ((msg->addr == 0x60U) || (msg->addr == 0x12FU) || (msg->addr == GWM_CRUISE) ||
      (msg->addr == GWM_STEER) || (msg->addr == GWM_ACC)) {
    index = 15;
  }
  return gwm_counter(msg, index);
}

static bool gwm_counters_valid(const CANPacket_t *msg) {
  const uint16_t profile = gwm_profile();
  const uint8_t counter = gwm_get_counter(msg);
  bool valid = true;
  if (profile == GWM_MK4) {
    if (msg->addr == GWM_STEER) {
      valid = counter == gwm_counter(msg, 23);
    }
  } else {
    valid = counter < 15U;
    if ((msg->addr == GWM_ACC) || (msg->addr == GWM_CRUISE) || (msg->addr == 0x60U) || (msg->addr == 0x12FU)) {
      valid &= counter == gwm_counter(msg, 23);
      if ((msg->addr == GWM_ACC) && (profile != GWM_DG)) {
        valid &= counter == gwm_counter(msg, 31);
      }
      if ((msg->addr == 0x60U) && (profile == GWM_MK3)) {
        valid &= counter == gwm_counter(msg, 7);
      }
      if (msg->addr == GWM_CRUISE) {
        valid &= (counter == gwm_counter(msg, 39)) && (counter == gwm_counter(msg, 47));
      }
    } else if (msg->addr == GWM_STEER) {
      valid &= (profile == GWM_DG) ? (gwm_counter(msg, 23) < 15U) : (counter == gwm_counter(msg, 23));
    } else if (msg->addr == 0x13BU) {
      valid &= counter == gwm_counter(msg, 47);
    } else if (msg->addr == 0x147U) {
      valid &= counter == gwm_counter(msg, 15);
    }
  }
  return valid;
}

static bool gwm_command_crc_valid(const CANPacket_t *msg, bool host) {
  const uint16_t profile = gwm_profile();
  const bool steer = msg->addr == GWM_STEER;
  bool valid;
  if (profile == GWM_MK4) {
    if (steer) {
      valid = gwm_block_valid(msg, 8, 0xD1U) && gwm_block_valid(msg, 16, 0x05U);
    } else {
      valid = gwm_block_valid(msg, 0, 0xF9U) && gwm_block_valid(msg, 8, 0x73U) &&
              gwm_block_valid(msg, 16, 0x3FU) && gwm_block_valid(msg, 24, 0x79U);
    }
  } else {
    valid = gwm_block_valid(msg, 8, steer ? 0x9BU : 0xEFU);
    // The Raptor camera sends 0x34, its EPS expects 0xD5 from the host.
    const uint8_t steer_key = (host && (profile == GWM_RAPTOR)) ? 0xD5U : 0x34U;
    valid &= gwm_block_valid(msg, 16, steer ? steer_key : 0x8AU);
    if (!steer) {
      valid &= gwm_block_valid(msg, 24, (profile == GWM_DG) ? 0x35U : 0x87U);
    }
    if (profile != GWM_DG) {
      valid &= gwm_block_valid(msg, 0, 0U) && gwm_block_valid(msg, 32, 0U) &&
               gwm_block_valid(msg, 40, 0U) && gwm_block_valid(msg, 48, 0U);
      if (steer) {
        valid &= gwm_block_valid(msg, 24, 0U);
      }
    }
  }
  return valid;
}

// Check each CRC independently. A single scalar checksum cannot represent all
// seven blocks, so return a pass bit for the core checksum comparison.
static uint32_t gwm_get_checksum(const CANPacket_t *msg) {
  SAFETY_UNUSED(msg);
  return 1U;
}

static uint32_t gwm_compute_checksum(const CANPacket_t *msg) {
  const uint16_t profile = gwm_profile();
  bool valid = false;
  switch (msg->addr) {
    case GWM_ACC:
    case GWM_STEER:
      valid = gwm_command_crc_valid(msg, false);
      break;
    case GWM_STALK:
      valid = gwm_block_valid(msg, 0, 0x2DU);
      break;
    case GWM_CRUISE:
      valid = gwm_block_valid(msg, 8, 0x25U) && gwm_block_valid(msg, 16, 0x40U);
      valid &= gwm_block_valid(msg, 32, 0x69U) && gwm_block_valid(msg, 40, 0x0CU);
      break;
    case 0x60U:
      valid = gwm_block_valid(msg, 8, 0x95U) && gwm_block_valid(msg, 16, 0xAEU);
      if (profile == GWM_MK3) {
        valid &= gwm_block_valid(msg, 0, 0xF3U);
      }
      break;
    case 0x120U:
      valid = gwm_block_valid(msg, 0, 0xEEU);
      break;
    case 0x12FU:
      valid = gwm_block_valid(msg, 8, 0x35U) && gwm_block_valid(msg, 16, 0x50U);
      break;
    case 0x13BU:
      valid = gwm_block_valid(msg, 0, 0x7FU) && gwm_block_valid(msg, 40, 0x1AU);
      break;
    case 0x147U:
      valid = gwm_block_valid(msg, 0, 0xCEU) && gwm_block_valid(msg, 8, 0x61U);
      break;
    case 0xC7U:
      valid = gwm_block_valid(msg, 0, 0xC1U);
      break;
    case 0x102U:
      valid = gwm_block_valid(msg, 0, 0x98U);
      break;
    case 0x149U:
      valid = gwm_block_valid(msg, 0, 0x9CU);
      break;
    case 0x162U:
      valid = gwm_block_valid(msg, 0, 0x61U);
      break;
    case 0x16BU:
      valid = gwm_block_valid(msg, 0, 0xF9U);
      break;
    case 0x221U:
      valid = gwm_block_valid(msg, 0, 0xB5U);
      break;
    case 0x231U:
      valid = gwm_block_valid(msg, 0, 0x7FU);
      break;
    case 0x246U:
      valid = gwm_block_valid(msg, 0, 0x1AU);
      break;
    default:
      break;
  }
  return valid ? 1U : 0U;
}

// Never arm on startup before all required bus messages have been seen. The
// ten-period limit also protects TX between the core's one-second checks.
static bool gwm_inputs_ready(void) {
  const safety_config *cfg = &safety_setup.current_safety_config;
  bool ready = (cfg->rx_checks_len > 0) && safety.gwm_drive && !safety.gwm_cancel && !safety.gwm_eps_fault && !safety.gwm_cruise_inhibit &&
               !safety.gwm_epb_inhibit && !safety.gwm_lever_cancel && !safety.brake_pressed && !safety.steering_disengage && !safety.relay_malfunction;
  for (int i = 0; i < cfg->rx_checks_len; i++) {
    const RxStatus *status = &safety.rx_status[i];
    const CanMsgCheck *m = &cfg->rx_checks[i].msg[0];
    const uint32_t max_age = ((m->addr == GWM_STEER) || (m->addr == GWM_ACC)) ? 100000U : (10000000U / m->frequency);
    ready &= status->msg_seen && status->valid_checksum && status->valid_quality_flag &&
             (status->wrong_counters < 5) && (safety_get_ts_elapsed(safety_ts, status->last_timestamp) <= max_age);
  }
  return ready;
}

static void gwm_cruise_rx(const CANPacket_t *msg) {
  const uint16_t profile = gwm_profile();
  const uint8_t state = (msg->data[18] >> 3U) & 7U;
  bool engaged = (state == 3U) || (state == 5U);
  if (profile == GWM_DG) {
    engaged = (msg->data[21] >> 3U) == 8U;
  } else if (profile == GWM_MK4) {
    engaged = GET_BIT(msg, 380U);
  }
  // Stock longitudinal follows a rising edge, never a held active state on
  // startup or after the driver has overridden. Alpha relies on the stalk.
  safety.gwm_cruise_inhibit = ((profile == GWM_MK3) && (state == 0U)) || ((profile == GWM_MK4) && gwm_longitudinal() && engaged);
  if (!gwm_longitudinal()) {
    if (safety.acc_main_on && gwm_inputs_ready()) {
      pcm_cruise_check(engaged);
    } else {
      safety.cruise_engaged_prev = engaged;
      exit_controls();
    }
    safety.acc_main_on = true;  // first ACC sample establishes the initial state
  }
}

// A held switch at startup, missing release or damaged sample must not be
// interpreted as a clean press/release. Do not arm across a CAN interruption.
static bool gwm_button_contiguous(const CANPacket_t *msg) {
  const uint8_t modulus = (gwm_profile() == GWM_MK4) ? 16U : 15U;
  const uint8_t counter = gwm_get_counter(msg);
  const bool contiguous = safety.gwm_button_seen && (safety_get_ts_elapsed(safety_ts, safety.gwm_last_button_ts) <= 100000U) &&
                          (counter == ((safety.gwm_button_counter + 1U) % modulus));
  safety.gwm_last_button_ts = safety_ts;
  safety.gwm_button_counter = counter;
  safety.gwm_button_seen = true;
  return contiguous;
}

static void gwm_stalk_rx(const CANPacket_t *msg) {
  const bool enable = GET_BIT(msg, 47U);
  safety.gwm_cancel = GET_BIT(msg, 46U);
  if (gwm_profile() == GWM_MK4) {
    const int magnitude = (int)((GET_BYTES_BE(msg, 1, 2) >> 1U) & 0x1FFFU);
    update_sample(&safety.angle_meas, GET_BIT(msg, 16U) ? -magnitude : magnitude);
  } else {
    if (gwm_profile() == GWM_DG) {
      safety.steering_disengage = (msg->data[6] & 0xC0U) != 0U;
    }
    if (gwm_longitudinal()) {
      if (!gwm_button_contiguous(msg)) {
        safety.gwm_button_armed = false;
      } else if (enable && (safety.cruise_button_prev == 0U)) {
        safety.gwm_button_armed = gwm_inputs_ready();
      } else if (!enable && (safety.cruise_button_prev != 0U)) {
        if (safety.gwm_button_armed && gwm_inputs_ready()) {
          enter_controls();
        }
        safety.gwm_button_armed = false;
      }
      safety.cruise_button_prev = enable ? 1U : 0U;
    }
  }
}

static uint32_t gwm_axle_speed_sum(const CANPacket_t *msg, int start) {
  return (GET_BYTES_BE(msg, start, 2) & 0x1FFFU) + (GET_BYTES_BE(msg, start + 2, 2) & 0x1FFFU);
}

// The core tolerates isolated missed counters. A duplicate still cannot
// supply another TX template, even after the 40 ms forwarding latch expires.
static bool gwm_new_template(const CANPacket_t *msg, uint8_t *last) {
  const uint8_t sample = gwm_get_counter(msg) + 1U;  // zero = never received
  const bool fresh = sample != *last;
  *last = sample;
  return fresh;
}

static void gwm_rx_hook(const CANPacket_t *msg) {
  const uint16_t profile = gwm_profile();
  // RX is called only after the core has matched ID, bus and DLC and
  // validated all configured checks for the profile.
  switch (msg->addr) {
    case GWM_STALK:
      gwm_stalk_rx(msg);
      break;
    case GWM_CRUISE:
      gwm_cruise_rx(msg);
      break;
    case GWM_STEER:
      safety.gwm_steer_template = gwm_new_template(msg, &safety.gwm_steer_rx);
      break;
    case GWM_ACC:
      safety.gwm_acc_template = gwm_new_template(msg, &safety.gwm_acc_rx);
      break;
    case 0xC7U: {
      // MK4: wait for a complete soft-down return. A hard-down can
      // physically pass through the soft position in either direction.
      const uint8_t position = msg->data[1];
      safety.gwm_lever_cancel = (position == 45U) || (position == 60U) || (gwm_longitudinal() && (position == 90U));
      if (!gwm_longitudinal() || !gwm_button_contiguous(msg) || (safety.vehicle_speed.values[0] <= 500) || !gwm_inputs_ready()) {
        safety.gwm_button_armed = false;
      } else if (position != safety.cruise_button_prev) {
        if (safety.gwm_button_armed && (safety.cruise_button_prev == 75U) && (position == 15U)) {
          enter_controls();
        }
        safety.gwm_button_armed = (safety.cruise_button_prev == 15U) && (position == 75U);
      }
      safety.cruise_button_prev = position;
      break;
    }
    case 0x16BU:
      // DG: only stable EPB release is eligible, including during transitions.
      safety.gwm_epb_inhibit = msg->data[3] != 4U;
      break;
    case 0x60U:
      safety.gas_pressed = msg->data[9] != 0U;
      if (profile != GWM_MK3) {
        safety.brake_pressed = GET_BIT(msg, 86U);
      }
      break;
    case 0xB5U:
      safety.gas_pressed = msg->data[30] != 0U;
      break;
    case 0x120U:
      safety.brake_pressed = GET_BIT(msg, 11U);
      break;
    case 0x102U:
      safety.gas_pressed = GET_BIT(msg, 15U);
      break;
    case 0x149U:
      safety.brake_pressed = msg->data[3] >= 6U;
      break;
    case 0x236U:
      safety.gwm_drive = (msg->data[13] & 0x60U) == 0x60U;
      break;
    case 0x12FU:
      safety.gwm_drive = (msg->data[20] & 0x60U) == 0x20U;
      break;
    case 0x221U: {
      const uint8_t gear = msg->data[6] & 0xFU;
      safety.gwm_drive = (profile == GWM_DG) ? ((gear == 5U) || (gear == 8U)) : ((msg->data[7] & 0x30U) == 0x10U);
      break;
    }
    case 0x13BU: {
      const uint32_t total = gwm_axle_speed_sum(msg, 1) + gwm_axle_speed_sum(msg, 41);
      safety.vehicle_moving = total > 0U;
      UPDATE_VEHICLE_SPEED((float)total * (0.05924739F / 4.0F) * KPH_TO_MS);
      break;
    }
    case 0x231U:
    case 0x246U: {
      safety.gwm_wheel_sums[(msg->addr == 0x231U) ? 0 : 1] = gwm_axle_speed_sum(msg, 1);
      const uint32_t total = safety.gwm_wheel_sums[0] + safety.gwm_wheel_sums[1];
      safety.vehicle_moving = total > 0U;
      UPDATE_VEHICLE_SPEED((float)total * (0.05625F / 4.0F) * KPH_TO_MS);
      break;
    }
    case 0x162U:
      // Coarse intervention units are the high eight bits of the centered
      // 12-bit driver torque, matching floor((raw - 2048) / 16) in CarState.
      update_sample(&safety.torque_driver, (int)msg->data[1] - 128);
      safety.gwm_eps_fault = GET_BIT(msg, 63U) && GET_BIT(msg, 61U);
      break;
    case 0x147U: {
      const int driver = to_signed((GET_BYTES_BE(msg, 9, 2) >> 4U) & 0x7FFU, 11);
      update_sample(&safety.torque_driver, driver);
      if (profile == GWM_MK4) {
        // MK4 bit 125 changes during normal operation, see its DBC.
        safety.steering_disengage = safety_max_limit_check(driver, 400, -400);
      } else {
        safety.gwm_eps_fault = GET_BIT(msg, 125U);
        if (profile == GWM_MK3) {
          update_sample(&safety.torque_meas, to_signed(GET_BYTES_BE(msg, 13, 2) & 0x7FFU, 11) + 548);
        }
      }
      break;
    }
    default:
      break;
  }
  if (safety.brake_pressed || !safety.gwm_drive || safety.gwm_cancel || safety.gwm_eps_fault || safety.steering_disengage ||
      safety.gwm_cruise_inhibit || safety.gwm_epb_inhibit || safety.gwm_lever_cancel) {
    exit_controls();
    safety.gwm_button_armed = false;
  }
  if (!safety.controls_allowed || safety.gas_pressed) {
    safety.gwm_acc_active = false;
  }
  if (!safety.controls_allowed) {
    safety.gwm_steer_active = false;
  }
}

static bool gwm_torque_allowed(const CANPacket_t *msg) {
  static const TorqueSteeringLimits tank_limits = {
    .max_torque = 253, .max_rate_up = 4, .max_rate_down = 6, .max_rt_delta = 52,
    .driver_torque_allowance = 50, .driver_torque_multiplier = 2, .type = TorqueDriverLimited,
  };
  static const TorqueSteeringLimits raptor_limits = {
    .max_torque = 201, .max_rate_up = 4, .max_rate_down = 6, .max_rt_delta = 52,
    .driver_torque_allowance = 50, .driver_torque_multiplier = 2, .type = TorqueDriverLimited,
  };
  static const TorqueSteeringLimits dg_limits = {
    .max_torque = 300, .max_rate_up = 10, .max_rate_down = 15, .max_rt_delta = 160,
    .driver_torque_allowance = 5, .driver_torque_multiplier = 10, .type = TorqueDriverLimited,
  };
  static const TorqueSteeringLimits mk3_limits = {
    .max_torque = 253, .max_rate_up = 4, .max_rate_down = 6, .max_rt_delta = 100,
    .max_torque_error = 80, .type = TorqueMotorLimited,
  };
  const bool dg = gwm_profile() == GWM_DG;
  const bool mk3 = gwm_profile() == GWM_MK3;
  const int torque = to_signed((GET_BYTES_BE(msg, 12, 2) >> 5U) & 0x3FFU, 10) + 1;
  const uint32_t reflected = (GET_BYTES_BE(msg, 9, 2) >> 2U) & 0xFFU;
  const bool invert = GET_BIT(msg, 103U);
  const uint8_t counter = gwm_counter(msg, 15);
  // An active torque command uses three redundant encodings. Tank/Raptor's
  // direction uses the sign of *raw* torque, before the DBC offset of one.
  bool valid = GET_BIT(msg, 125U) && (reflected == ((uint32_t)(1 - torque) & 0xFFU));
  if (mk3 || dg) {
    int check = 20 - (int)counter - (invert ? 1 : 0);
    if (dg) {
      check += (torque == 1) ? 1 : 0;
      check += (torque <= 1) ? ((1 - torque) / 256) : -((torque - 2) / 256);
    }
    valid &= (invert == (torque > 0)) && GET_BIT(msg, 79U) && (((msg->data[9] >> 2U) & 0x1FU) == ((uint32_t)check & 0x1FU));
    if (mk3) {
      valid &= !safety_max_limit_check(safety.torque_driver.values[0], 99, -99);
    }
  } else {
    const uint32_t check = 52U - counter - (invert ? 1U : 0U);
    valid &= (invert == (torque > 1)) && ((msg->data[9] >> 2U) == check);
  }
  const TorqueSteeringLimits *limits = dg ? &dg_limits : (mk3 ? &mk3_limits : (gwm_profile() == GWM_RAPTOR) ? &raptor_limits : &tank_limits);
  // After an interruption, require a fresh ramp from zero.
  if (!safety.gwm_steer_active) {
    safety.desired_torque_last = 0;
    safety.rt_torque_last = 0;
    safety.ts_torque_check_last = safety_ts;
  }
  return valid && !steer_torque_cmd_checks(torque, true, *limits);
}

static bool gwm_angle_allowed(const CANPacket_t *msg) {
  static const AngleSteeringLimits limits = {
    .max_angle = 3000, .angle_deg_to_can = 10.0F, .frequency = 50U,
  };
  static const AngleSteeringParams params = {
    .slip_factor = -0.00061259394F, .steer_ratio = 18.0F, .wheelbase = 2.738F,
  };
  const int angle = from_offset(GET_BYTES_BE(msg, 17, 2) >> 2U, 7796);
  const int measured = safety.angle_meas.values[0];
  if (!safety.gwm_steer_active) {
    safety.desired_angle_last = measured;
  }
  bool valid = (msg->data[21] == 0x3FU) && (msg->data[22] == 0xE5U);
  valid &= !safety_max_limit_check(angle, limits.max_angle, -limits.max_angle);
  valid &= !safety_max_limit_check(angle - measured, 81, -81);  // 8 degrees plus one count
  valid &= !safety_max_limit_check(angle - safety.desired_angle_last, 21, -21);
  return valid && !steer_angle_cmd_checks_vm(angle, true, limits, params);
}

static bool gwm_dg_acc_allowed(const CANPacket_t *msg) {
  static const LongitudinalLimits limits = {
    .max_accel = 32768, .min_accel = -1872, .inactive_accel = 0, .max_brake = 139,
  };
  const int accel = from_offset(GET_BYTES_BE(msg, 10, 2), 32767);
  const int brake = 181 - (int)msg->data[13];
  const bool hold = GET_BIT(msg, 101U);
  const uint8_t status = msg->data[12] >> 6U;
  const uint8_t camera_state = msg->data[17] >> 4U;
  const uint8_t acc_state = msg->data[19] >> 4U;
  const bool driving = (camera_state == 3U) && (acc_state == 3U);
  bool valid = ((msg->data[15] >> 4U) == 0xFU) && (gwm_counter(msg, 31) == 0U);
  if (msg->data[9] == 0x0EU) {  // state 3, acceleration domain 2
    valid &= driving && (status == 2U) && (brake == 0) && !hold && !longitudinal_accel_checks(accel, limits);
  } else if (msg->data[9] == 0x0FU) {  // state 3, braking domain 3
    valid &= driving && (status == 0U) && (accel == 0) && (brake >= 13) && !longitudinal_brake_checks(brake, limits);
    if (hold) {
      valid &= (brake == 81) && (safety.vehicle_speed.values[0] <= 1400);
    }
  } else if (msg->data[9] == 0x1BU) {  // state 6, stationary brake hold
    valid &= (camera_state == 2U) && (acc_state == 7U) && (status == 0U) && (accel == 0) &&
             hold && (brake == 81) && !safety.vehicle_moving;
  } else {
    valid = false;
  }
  return valid;
}

static bool gwm_pedal_allowed(const CANPacket_t *msg) {
  // Raw gas and brake bounds are the DBC encodings of each controller's
  // pedal envelope. MK4's brake-off code is 140 (-41 in DBC units).
  static const LongitudinalLimits tank = {.min_gas = 192, .inactive_gas = 192, .max_gas = 3680, .max_brake = 135};
  static const LongitudinalLimits raptor = {.max_gas = 2048, .max_brake = 67};
  static const LongitudinalLimits mk3 = {.min_gas = 192, .inactive_gas = 192, .max_gas = 4769, .max_brake = 107};
  static const LongitudinalLimits mk4 = {.max_gas = 2500, .max_brake = 60};
  const uint16_t profile = gwm_profile();
  const LongitudinalLimits *limits = (profile == GWM_TANK) ? &tank : (profile == GWM_RAPTOR) ? &raptor : (profile == GWM_MK3) ? &mk3 : &mk4;
  const uint8_t domain = msg->data[9] & 0x1FU;
  const bool throttle = domain == 12U;
  const int gas = (int)(GET_BYTES_BE(msg, 27, 2) & 0x1FFFU);
  const int brake = (((profile == GWM_TANK) || (profile == GWM_MK3)) ? 181 : 140) - (int)msg->data[13];
  bool valid = (throttle && (brake == 0)) || ((domain == 13U) && (gas == limits->inactive_gas));
  valid &= (brake >= 0) && !longitudinal_brake_checks(brake, *limits) && !longitudinal_gas_checks(gas, *limits);
  const bool stopped = GET_BIT(msg, 101U);
  const uint8_t stage = msg->data[27] >> 5U;
  const bool moving_flag = GET_BIT(msg, 239U);
  if (profile == GWM_MK4) {
    valid &= (GET_BIT(msg, 103U) == throttle) && (moving_flag == throttle);
  } else if (profile == GWM_MK3) {
    valid &= stopped ? ((!throttle) && (stage == 3U) && !moving_flag) : ((stage == 4U) && moving_flag);
  } else {
    const uint8_t mode = msg->data[17] >> 4U;
    const uint8_t state = msg->data[19] >> 4U;
    valid &= GET_BYTES_BE(msg, 10, 2) == 0x7FFFU;
    if (profile == GWM_TANK) {
      valid &= (mode == 2U) && (state == 3U) && (stage == 3U) && !moving_flag;
    } else {
      valid &= (mode == 0U) && (state == 0U) && (stage == 4U) && !stopped && (moving_flag == throttle);
    }
  }
  return valid;
}

static void gwm_expire_commands(void) {
  if (!safety.controls_allowed || (safety_get_ts_elapsed(safety_ts, safety.gwm_last_steer_ts) >= GWM_TX_TIMEOUT_US)) {
    safety.gwm_steer_active = false;
  }
  if (!get_longitudinal_allowed() || (safety_get_ts_elapsed(safety_ts, safety.gwm_last_acc_ts) >= GWM_TX_TIMEOUT_US)) {
    safety.gwm_acc_active = false;
  }
}

// TX starts one count ahead of the last forwarded camera packet. While
// already replacing a stream, latency can put the camera one packet ahead
// of the template seen by the host. That camera packet was blocked.
static bool gwm_counter_fresh(const CANPacket_t *msg, bool active, uint8_t previous, uint32_t last_ts) {
  const safety_config *cfg = &safety_setup.current_safety_config;
  const uint8_t counter = gwm_get_counter(msg);
  bool fresh = false;
  for (int i = 0; i < cfg->rx_checks_len; i++) {
    const CanMsgCheck *m = &cfg->rx_checks[i].msg[0];
    if ((m->addr == msg->addr) && (m->bus == 2U)) {
      const uint8_t latest = safety.rx_status[i].last_counter;
      fresh = (counter == ((latest + 1U) % (m->max_counter + 1U))) || (active && (counter == latest));
      break;
    }
  }
  return fresh && (!active || ((counter != previous) && (safety_get_ts_elapsed(safety_ts, last_ts) >= 10000U)));
}

static bool gwm_tx_hook(const CANPacket_t *msg) {
  // Core TX allowlist guarantees the correct bus and exact DLC before any
  // payload access. Host never sends virtual EPS feedback or an enable event.
  bool allowed = false;
  gwm_expire_commands();
  if (msg->addr == GWM_STALK) {
    allowed = ((msg->data[5] & 0xF0U) == 0x40U) && ((msg->data[6] & 0xCU) == 0U) &&
              gwm_counters_valid(msg) && gwm_block_valid(msg, 0, 0x2DU);
  } else if (safety.controls_allowed && gwm_inputs_ready() && gwm_command_crc_valid(msg, true) && gwm_counters_valid(msg)) {
    // One host command per new camera template. A failed check never renews
    // the 40 ms forwarding latch. The primary counter can skip on packet loss.
    const uint8_t counter = gwm_counter(msg, 15);
    if (msg->addr == GWM_STEER) {
      if (safety.gwm_steer_template && gwm_counter_fresh(msg, safety.gwm_steer_active, safety.gwm_steer_counter, safety.gwm_last_steer_ts)) {
        allowed = (gwm_profile() == GWM_MK4) ? gwm_angle_allowed(msg) : gwm_torque_allowed(msg);
        if (allowed) {
          safety.gwm_last_steer_ts = safety_ts;
          safety.gwm_steer_counter = counter;
          safety.gwm_steer_active = true;
          safety.gwm_steer_template = false;
        }
      }
    } else if ((msg->addr == GWM_ACC) && gwm_longitudinal() && get_longitudinal_allowed()) {
      if (safety.gwm_acc_template && gwm_counter_fresh(msg, safety.gwm_acc_active, safety.gwm_acc_counter, safety.gwm_last_acc_ts)) {
        allowed = (gwm_profile() == GWM_DG) ? gwm_dg_acc_allowed(msg) : gwm_pedal_allowed(msg);
        if (allowed) {
          safety.gwm_last_acc_ts = safety_ts;
          safety.gwm_acc_counter = counter;
          safety.gwm_acc_active = true;
          safety.gwm_acc_template = false;
        }
      }
    }
  }
  return allowed;
}

static bool gwm_fwd_hook(int bus_num, int addr) {
  // Always forward real stalk and EPS signals unmodified. Only suppress a
  // camera command while a validated host replacement is still current.
  gwm_expire_commands();
  return (bus_num == 2) && (((addr == GWM_STEER) && safety.gwm_steer_active) ||
                            ((addr == GWM_ACC) && safety.gwm_acc_active));
}

// Only explicitly documented CRC/counter domains are enabled. The FD
// messages without an identified protection field still have DLC and age checks.
#define GWM_CHECK(addr_, bus_, len_, hz_, max_) \
  {.msg = {{addr_, bus_, len_, hz_, .max_counter = max_}, {0}, {0}}}
#define GWM_TIMING(addr_, bus_, len_, hz_) \
  {.msg = {{addr_, bus_, len_, hz_, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, {0}, {0}}}
#define GWM_CAMERA(max_) \
  GWM_CHECK(GWM_STEER, 2, 64, 50U, max_), \
  GWM_CHECK(GWM_ACC, 2, 64, 50U, max_)
#define GWM_COMMON \
  GWM_CHECK(GWM_STALK, 0, 8, 100U, 14U), \
  GWM_CHECK(0x60U, 0, 64, 100U, 14U), \
  GWM_CHECK(0x13BU, 0, 64, 50U, 14U), \
  GWM_CHECK(0x147U, 0, 64, 50U, 14U), \
  GWM_CHECK(GWM_CRUISE, 2, 64, 10U, 14U), \
  GWM_CAMERA(14U)

static safety_config gwm_init(uint16_t param) {
  static const RxCheck tank_rx[] = {
    GWM_COMMON,
    GWM_TIMING(0x236U, 0, 64, 20U),
  };
  static const RxCheck raptor_rx[] = {
    GWM_COMMON,
    GWM_CHECK(0x12FU, 0, 64, 50U, 14U),
  };
  static const RxCheck dg_rx[] = {
    GWM_CHECK(GWM_STALK, 0, 8, 100U, 14U),
    GWM_CHECK(0x231U, 0, 8, 50U, 14U),
    GWM_CHECK(0x246U, 0, 8, 50U, 14U),
    GWM_CHECK(0x162U, 0, 8, 50U, 14U),
    GWM_CHECK(0x16BU, 0, 8, 50U, 14U),
    GWM_CHECK(0x149U, 0, 16, 50U, 14U),
    GWM_CHECK(0x102U, 0, 8, 50U, 14U),
    GWM_CHECK(0x221U, 0, 8, 50U, 14U),
    GWM_CHECK(GWM_CRUISE, 2, 64, 10U, 14U),
    GWM_CAMERA(14U),
  };
  static const RxCheck mk3_rx[] = {
    GWM_COMMON,
    GWM_CHECK(0x120U, 0, 64, 50U, 14U),
    GWM_CHECK(0x12FU, 0, 64, 50U, 14U),
  };
  static const RxCheck mk4_rx[] = {
    {.msg = {{GWM_STALK, 0, 8, 100U, .ignore_checksum = true, .max_counter = 15U, .ignore_quality_flag = true}, {0}, {0}}},
    GWM_CHECK(0xC7U, 0, 8, 20U, 15U),
    GWM_TIMING(0x221U, 0, 8, 20U),
    GWM_TIMING(0x13BU, 0, 64, 50U),
    GWM_TIMING(0x147U, 0, 64, 50U),
    GWM_TIMING(0xB5U, 0, 64, 100U),
    GWM_TIMING(0x120U, 0, 64, 50U),
    GWM_TIMING(GWM_CRUISE, 2, 64, 10U),
    GWM_CAMERA(15U),
  };
  // Relay malfunction checks remain enabled on both replaced camera IDs.
  // Blocking is dynamic so the factory path is preserved with no host TX.
  static const CanMsg tx[] = {
    {GWM_STALK, 2, 8, .check_relay = false},
    {GWM_STEER, 0, 64, .check_relay = true, .disable_static_blocking = true},
    {GWM_ACC, 0, 64, .check_relay = true, .disable_static_blocking = true},
  };

  const uint16_t profile = param >> 4U;
  const uint16_t flags = param & 0xFU;
  const bool h6 = (profile == GWM_MK3) || (profile == GWM_MK4);
  safety_config cfg = {0};
  // Reject unknown profiles, partial ownership and the old stalk-masking flag.
  if ((flags == 0U) || (flags == (h6 ? 1U : 7U))) {
    switch (profile) {
      case GWM_TANK:
        SET_RX_CHECKS(tank_rx, cfg);
        break;
      case GWM_RAPTOR:
        SET_RX_CHECKS(raptor_rx, cfg);
        break;
      case GWM_DG:
        SET_RX_CHECKS(dg_rx, cfg);
        break;
      case GWM_MK3:
        SET_RX_CHECKS(mk3_rx, cfg);
        break;
      case GWM_MK4:
        SET_RX_CHECKS(mk4_rx, cfg);
        break;
      default:
        break;
    }
  }
  if (cfg.rx_checks_len > 0) {
    const int offset = (profile == GWM_MK4) ? 1 : 0;  // no MK4 synthetic stalk
    cfg.tx_msgs = &tx[offset];
    cfg.tx_msgs_len = SAFETY_ARRAY_LEN(tx) - offset - ((flags == 0U) ? 1 : 0);
  }
  return cfg;
}

#undef GWM_CHECK
#undef GWM_TIMING
#undef GWM_CAMERA
#undef GWM_COMMON

const safety_hooks gwm_hooks = {
  .init = gwm_init,
  .rx = gwm_rx_hook,
  .tx = gwm_tx_hook,
  .fwd = gwm_fwd_hook,
  .get_counter = gwm_get_counter,
  .get_checksum = gwm_get_checksum,
  .compute_checksum = gwm_compute_checksum,
  .get_quality_flag_valid = gwm_counters_valid,
};

#endif  // SAFETY_MODES_GWM_H
