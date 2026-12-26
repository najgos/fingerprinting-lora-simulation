#include "panel.h"

#include "layout.h"
#include "pins.h"

namespace {

constexpr uint32_t BUS_HERTZ = 40'000'000;
constexpr int NO_PIN = -1;
static_assert(SCREEN_ROTATION >= 0 && SCREEN_ROTATION <= 3);

// Of the reset of the display, by its data sheet: how long the pin must be low, and the wait before the first command.
constexpr int64_t RESET_US = 20, AFTER_RESET_US = 5'000;

}  // namespace

// The library would hold up the first screen for 400 ms with a reset of its own, so it does not get the pin.
Panel::Panel(Hardware& hardware, SPIClass& bus)
    : Adafruit_ST7789(&bus, NO_PIN, pins::SCREEN_DC, NO_PIN), hardware_(hardware), bus_(bus) {}

void Panel::start() {
    // The bus rests at its level before the reset ends: the display has no CS, so it would count any edge of the clock.
    bus_.begin(pins::SCREEN_SCL, NO_PIN, pins::SCREEN_SDA, NO_PIN);
    bus_.beginTransaction(SPISettings(BUS_HERTZ, MSBFIRST, SPI_MODE3));
    bus_.endTransaction();

    hardware_.make_output(pins::SCREEN_RESET, false);
    hardware_.wait_until(hardware_.now() + RESET_US);
    hardware_.write(pins::SCREEN_RESET, true);
    hardware_.wait_until(hardware_.now() + AFTER_RESET_US);
    init(SCREEN_WIDTH, SCREEN_HEIGHT, SPI_MODE3);
    setRotation(SCREEN_ROTATION);
    setSPISpeed(BUS_HERTZ);  // `init` has set its own
    fillScreen(0);
}
