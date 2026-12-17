#include "selfdrive/pandad/panda_comms.h"

#include <stdexcept>

PandaSpiHandle::PandaSpiHandle(std::string) {
  throw std::runtime_error("Panda SPI transport is unavailable on macOS");
}

PandaSpiHandle::~PandaSpiHandle() = default;

int PandaSpiHandle::control_write(uint8_t, uint16_t, uint16_t, unsigned int) {
  return -1;
}

int PandaSpiHandle::control_read(uint8_t, uint16_t, uint16_t, unsigned char *,
                                 uint16_t, unsigned int) {
  return -1;
}

int PandaSpiHandle::bulk_write(unsigned char, unsigned char *, int,
                               unsigned int) {
  return -1;
}

int PandaSpiHandle::bulk_read(unsigned char, unsigned char *, int,
                              unsigned int) {
  return -1;
}

void PandaSpiHandle::cleanup() {}

std::vector<std::string> PandaSpiHandle::list() { return {}; }

PandaSpiErrorEvent get_latest_panda_spi_error_event() { return {}; }
uint64_t get_panda_spi_error_sequence() { return 0U; }
