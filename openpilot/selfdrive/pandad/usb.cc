#include "selfdrive/pandad/panda_comms.h"

#include <libusb-1.0/libusb.h>

#include <memory>
#include <stdexcept>

#include "common/swaglog.h"

namespace {
constexpr unsigned int CONTROL_TIMEOUT_MS = 100;
constexpr unsigned int WRITE_TIMEOUT_MS = 10;
constexpr unsigned int READ_TIMEOUT_MS = 5;

struct UsbContext {
  libusb_context *ctx = nullptr;
  UsbContext() {
    if (libusb_init(&ctx) != LIBUSB_SUCCESS) throw std::runtime_error("libusb_init failed");
  }
  ~UsbContext() {
    if (ctx) libusb_exit(ctx);
  }
};

using UsbDevice = std::unique_ptr<libusb_device_handle, decltype(&libusb_close)>;

// Only the application PID is usable. The Python supervisor owns firmware changes and bootstub recovery.
template <typename Callback>
void scan(libusb_context *ctx, Callback visit) {
  libusb_device **devices = nullptr;
  ssize_t count = libusb_get_device_list(ctx, &devices);
  if (count < 0) return;
  for (ssize_t i = 0; i < count; ++i) {
    libusb_device_descriptor desc{};
    if (libusb_get_device_descriptor(devices[i], &desc) != LIBUSB_SUCCESS ||
        (desc.idVendor != 0xbbaa && desc.idVendor != 0x3801) || desc.idProduct != 0xddcc || !desc.iSerialNumber) continue;
    libusb_device_handle *opened = nullptr;
    if (libusb_open(devices[i], &opened) != LIBUSB_SUCCESS) continue;
    UsbDevice device(opened, libusb_close);
    unsigned char serial[64] = {};
    int len = libusb_get_string_descriptor_ascii(device.get(), desc.iSerialNumber, serial, sizeof(serial));
    if (len == 24 && visit(std::string(reinterpret_cast<char *>(serial), len), device)) break;
  }
  libusb_free_device_list(devices, 1);
}
}  // namespace

std::vector<std::string> PandaUsbHandle::list() {
  UsbContext usb;
  std::vector<std::string> serials;
  scan(usb.ctx, [&](const std::string &serial, UsbDevice &) {
    serials.push_back(serial);
    return false;
  });
  return serials;
}

PandaUsbHandle::PandaUsbHandle(const std::string &serial) : hw_serial(serial) {
  UsbContext usb;
  scan(usb.ctx, [&](const std::string &candidate, UsbDevice &opened) {
    if (candidate != serial) return false;
#ifdef __linux__
    int status = libusb_set_auto_detach_kernel_driver(opened.get(), 1);
    if (status != LIBUSB_SUCCESS && status != LIBUSB_ERROR_NOT_SUPPORTED) return false;
#endif
    if (libusb_claim_interface(opened.get(), 0) != LIBUSB_SUCCESS) return false;
    device = opened.release();
    return true;
  });
  if (!device) throw std::runtime_error("USB Panda unavailable, inaccessible or busy");
  context = usb.ctx;
  usb.ctx = nullptr;
}

PandaUsbHandle::~PandaUsbHandle() {
  // The owner joins the send thread before releasing the interface.
  libusb_release_interface(device, 0);
  libusb_close(device);
  libusb_exit(context);
}

int PandaUsbHandle::fail(int error) {
  if (connected.exchange(false)) {
    LOGE("USB Panda transfer failed: %s", libusb_error_name(error));
  }
  return -1;
}

int PandaUsbHandle::control_write(uint8_t request, uint16_t param1, uint16_t param2) {
  if (!connected) return -1;
  int ret = libusb_control_transfer(device, 0x40, request, param1, param2, nullptr, 0, CONTROL_TIMEOUT_MS);
  return ret < 0 ? fail(ret) : ret;
}

int PandaUsbHandle::control_read(uint8_t request, uint16_t param1, uint16_t param2, unsigned char *data, uint16_t length) {
  if (!connected) return -1;
  int ret = libusb_control_transfer(device, 0xc0, request, param1, param2, data, length, CONTROL_TIMEOUT_MS);
  if (ret < 0) return fail(ret);
  // Only serial logs are variable length. Never decode a partial health packet.
  if (request != 0xb6 && ret != length) return fail(LIBUSB_ERROR_IO);
  return ret;
}

int PandaUsbHandle::bulk_write(unsigned char endpoint, unsigned char *data, int length) {
  if (!connected) return -1;
  int sent = 0;
  int ret = libusb_bulk_transfer(device, endpoint, data, length, &sent, WRITE_TIMEOUT_MS);
  if (ret != LIBUSB_SUCCESS) return fail(ret);
  // A partial command cannot be retried without risking a duplicate on the bus.
  return sent == length ? sent : fail(LIBUSB_ERROR_IO);
}

int PandaUsbHandle::bulk_read(unsigned char endpoint, unsigned char *data, int length) {
  if (!connected) return -1;
  int received = 0;
  int ret = libusb_bulk_transfer(device, endpoint, data, length, &received, READ_TIMEOUT_MS);
  // A quiet bus is normal. Preserve any bytes transferred before the timeout.
  if (ret == LIBUSB_SUCCESS || ret == LIBUSB_ERROR_TIMEOUT) return received;
  return fail(ret);
}
