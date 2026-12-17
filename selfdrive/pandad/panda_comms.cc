#include "selfdrive/pandad/panda_comms.h"

#include <libusb-1.0/libusb.h>

#include <chrono>
#include <memory>
#include <stdexcept>
#include <thread>

#include "common/swaglog.h"

namespace {

constexpr int USB_TRANSFER_ATTEMPTS = 3;
constexpr unsigned int USB_CONTROL_TIMEOUT_MS = 100;
constexpr auto USB_RETRY_DELAY = std::chrono::milliseconds(1);

libusb_context *init_usb_ctx() {
  libusb_context *context = nullptr;
  int err = libusb_init(&context);
  if (err != 0) {
    LOGE("libusb initialization error");
    return nullptr;
  }

  // Empty CAN polls normally time out. Some libusb backends log each timeout
  // as a warning; transport failures are checked and logged by this class.
#if LIBUSB_API_VERSION >= 0x01000106
  libusb_set_option(context, LIBUSB_OPTION_LOG_LEVEL, LIBUSB_LOG_LEVEL_ERROR);
#else
  libusb_set_debug(context, LIBUSB_LOG_LEVEL_ERROR);
#endif
  return context;
}

bool is_panda_usb_device(libusb_device *device) {
  const uint16_t panda_vids[] = {0xbbaa, 0x3801};
  const uint16_t panda_pids[] = {0xddee, 0xddcc};

  libusb_device_descriptor desc = {};
  int ret = libusb_get_device_descriptor(device, &desc);
  if (ret < 0) {
    return false;
  }

  bool known_vid = false;
  for (uint16_t vid : panda_vids) {
    known_vid |= desc.idVendor == vid;
  }

  bool known_pid = false;
  for (uint16_t pid : panda_pids) {
    known_pid |= desc.idProduct == pid;
  }

  return known_vid && known_pid;
}

}  // namespace

PandaUsbHandle::PandaUsbHandle(std::string serial) {
  libusb_device **dev_list = nullptr;
  ssize_t num_devices = 0;

  ctx = init_usb_ctx();
  if (ctx == nullptr) {
    throw std::runtime_error("Error connecting to panda: libusb init failed");
  }

  num_devices = libusb_get_device_list(ctx, &dev_list);
  if (num_devices < 0) {
    cleanup();
    throw std::runtime_error("Error connecting to panda: failed to get USB device list");
  }

  try {
    for (ssize_t i = 0; i < num_devices; ++i) {
      libusb_device *device = dev_list[i];
      if (!is_panda_usb_device(device)) {
        continue;
      }

      libusb_device_descriptor desc = {};
      int ret = libusb_get_device_descriptor(device, &desc);
      if (ret < 0) {
        continue;
      }

      libusb_device_handle *candidate_handle = nullptr;
      ret = libusb_open(device, &candidate_handle);
      if (ret < 0 || candidate_handle == nullptr) {
        continue;
      }

      unsigned char desc_serial[26] = {};
      ret = libusb_get_string_descriptor_ascii(candidate_handle, desc.iSerialNumber, desc_serial, sizeof(desc_serial));
      if (ret < 0) {
        libusb_close(candidate_handle);
        continue;
      }

      std::string candidate_serial((char *)desc_serial, ret);
      if (!serial.empty() && serial != candidate_serial) {
        libusb_close(candidate_handle);
        continue;
      }

      dev_handle = candidate_handle;
      hw_serial = candidate_serial;
      break;
    }

    libusb_free_device_list(dev_list, 1);
    dev_list = nullptr;

    if (dev_handle == nullptr) {
      throw std::runtime_error("Error connecting to panda: USB panda not found");
    }

    if (libusb_kernel_driver_active(dev_handle, 0) == 1) {
      libusb_detach_kernel_driver(dev_handle, 0);
    }

    int err = libusb_set_configuration(dev_handle, 1);
    if (err != 0) {
      throw std::runtime_error("Error connecting to panda: failed to set USB configuration");
    }

    err = libusb_claim_interface(dev_handle, 0);
    if (err != 0) {
      throw std::runtime_error("Error connecting to panda: failed to claim USB interface");
    }
  } catch (...) {
    if (dev_list != nullptr) {
      libusb_free_device_list(dev_list, 1);
    }
    cleanup();
    throw;
  }
}

PandaUsbHandle::~PandaUsbHandle() {
  std::lock_guard lk(hw_lock);
  cleanup();
  connected = false;
}

void PandaUsbHandle::cleanup() {
  if (dev_handle != nullptr) {
    libusb_release_interface(dev_handle, 0);
    libusb_close(dev_handle);
    dev_handle = nullptr;
  }

  if (ctx != nullptr) {
    libusb_exit(ctx);
    ctx = nullptr;
  }
}

std::vector<std::string> PandaUsbHandle::list() {
  static std::unique_ptr<libusb_context, decltype(&libusb_exit)> context(init_usb_ctx(), libusb_exit);
  std::vector<std::string> serials;
  if (!context) {
    return serials;
  }

  libusb_device **dev_list = nullptr;
  ssize_t num_devices = libusb_get_device_list(context.get(), &dev_list);
  if (num_devices < 0) {
    LOGE("libusb can't get device list");
    return serials;
  }

  for (ssize_t i = 0; i < num_devices; ++i) {
    libusb_device *device = dev_list[i];
    if (!is_panda_usb_device(device)) {
      continue;
    }

    libusb_device_descriptor desc = {};
    int ret = libusb_get_device_descriptor(device, &desc);
    if (ret < 0) {
      continue;
    }

    libusb_device_handle *handle = nullptr;
    ret = libusb_open(device, &handle);
    if (ret < 0 || handle == nullptr) {
      continue;
    }

    unsigned char desc_serial[26] = {};
    ret = libusb_get_string_descriptor_ascii(handle, desc.iSerialNumber, desc_serial, sizeof(desc_serial));
    libusb_close(handle);
    if (ret < 0) {
      continue;
    }

    serials.emplace_back((char *)desc_serial, ret);
  }

  libusb_free_device_list(dev_list, 1);
  return serials;
}

bool PandaUsbHandle::handle_usb_issue(int err, const char func[], unsigned char endpoint, int attempt) {
  LOGE_100("usb error %d \"%s\" in %s", err, libusb_strerror((enum libusb_error)err), func);

  bool retryable = (err == LIBUSB_ERROR_IO) || (err == LIBUSB_ERROR_PIPE) ||
                   (err == LIBUSB_ERROR_INTERRUPTED) || (err == LIBUSB_ERROR_BUSY);
  if ((err == LIBUSB_ERROR_PIPE) && (endpoint != 0U)) {
    const int clear_err = libusb_clear_halt(dev_handle, endpoint);
    retryable &= clear_err == LIBUSB_SUCCESS;
    if (clear_err != LIBUSB_SUCCESS) {
      LOGE("failed to clear USB endpoint 0x%02x: %d \"%s\"",
           endpoint, clear_err, libusb_strerror((enum libusb_error)clear_err));
    }
  }

  if (retryable && (attempt + 1 < USB_TRANSFER_ATTEMPTS)) {
    std::this_thread::sleep_for(USB_RETRY_DELAY);
    return true;
  }

  comms_healthy = false;
  connected = false;
  LOGE("USB panda transport failed in %s; disconnecting for process-level reconnect", func);
  return false;
}

int PandaUsbHandle::control_write(uint8_t request, uint16_t param1, uint16_t param2, unsigned int timeout) {
  // libusb interprets zero as infinite; EP0 shares the CAN transport lock.
  if (timeout == 0) timeout = USB_CONTROL_TIMEOUT_MS;
  const uint8_t request_type = LIBUSB_ENDPOINT_OUT | LIBUSB_REQUEST_TYPE_VENDOR | LIBUSB_RECIPIENT_DEVICE;
  if (!connected) {
    return LIBUSB_ERROR_NO_DEVICE;
  }

  int err = LIBUSB_ERROR_OTHER;
  std::lock_guard lk(hw_lock);
  for (int attempt = 0; attempt < USB_TRANSFER_ATTEMPTS && connected; ++attempt) {
    err = libusb_control_transfer(dev_handle, request_type, request, param1, param2, nullptr, 0, timeout);
    if ((err >= 0) || !handle_usb_issue(err, __func__, 0U, attempt)) {
      break;
    }
  }

  return err;
}

int PandaUsbHandle::control_read(uint8_t request, uint16_t param1, uint16_t param2, unsigned char *data, uint16_t length, unsigned int timeout) {
  if (timeout == 0) timeout = USB_CONTROL_TIMEOUT_MS;
  const uint8_t request_type = LIBUSB_ENDPOINT_IN | LIBUSB_REQUEST_TYPE_VENDOR | LIBUSB_RECIPIENT_DEVICE;
  if (!connected) {
    return LIBUSB_ERROR_NO_DEVICE;
  }

  int err = LIBUSB_ERROR_OTHER;
  std::lock_guard lk(hw_lock);
  for (int attempt = 0; attempt < USB_TRANSFER_ATTEMPTS && connected; ++attempt) {
    err = libusb_control_transfer(dev_handle, request_type, request, param1, param2, data, length, timeout);
    if ((err >= 0) || !handle_usb_issue(err, __func__, 0U, attempt)) {
      break;
    }
  }

  return err;
}

int PandaUsbHandle::bulk_write(unsigned char endpoint, unsigned char* data, int length, unsigned int timeout) {
  if (!connected) {
    return 0;
  }

  int transferred = 0;
  std::lock_guard lk(hw_lock);
  if (!connected) {
    return 0;
  }
  const int err = libusb_bulk_transfer(dev_handle, endpoint, data, length, &transferred, timeout);
  if (err == LIBUSB_ERROR_TIMEOUT && transferred == 0) {
    LOGW("Transmit buffer full");
  } else if (((err != LIBUSB_SUCCESS) && (err != LIBUSB_ERROR_TIMEOUT)) || transferred != length) {
    // CAN writes are a byte stream. Replaying an ambiguous transfer duplicates
    // bytes, and abandoning a partial write leaves a truncated packet on Panda.
    // Reconnect resets the protocol buffers before accepting another batch.
    comms_healthy = false;
    connected = false;
    LOGE("USB write failed (%d, %d of %d bytes); disconnecting for clean stream recovery", err, transferred, length);
  }

  return transferred;
}

int PandaUsbHandle::bulk_read(unsigned char endpoint, unsigned char* data, int length, unsigned int timeout) {
  if (!connected) {
    return 0;
  }

  int err = LIBUSB_ERROR_OTHER;
  int transferred = 0;
  std::lock_guard lk(hw_lock);
  for (int attempt = 0; attempt < USB_TRANSFER_ATTEMPTS && connected; ++attempt) {
    err = libusb_bulk_transfer(dev_handle, endpoint, data, length, &transferred, timeout);

    if (err == LIBUSB_ERROR_TIMEOUT) {
      break;
    } else if (err != LIBUSB_SUCCESS && (transferred > 0 || err == LIBUSB_ERROR_OVERFLOW)) {
      comms_healthy = false;
      connected = false;
      LOGE("USB receive failed (%d, %d bytes); disconnecting for clean stream recovery", err, transferred);
      break;
    } else if (err == LIBUSB_SUCCESS) {
      break;
    } else if (!handle_usb_issue(err, __func__, endpoint, attempt)) {
      break;
    }
  }

  return transferred;
}
