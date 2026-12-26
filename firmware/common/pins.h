// What is connected to which GPIO of the XIAO ESP32S3, in all five devices. GPIO21, the yellow light of the XIAO, must
// never be an output: a button of the radio board can connect it to ground.
#pragma once

namespace pins {

constexpr int BATTERY = 1;          // half of its voltage
constexpr int RADIO_SCK = 7, RADIO_MISO = 8, RADIO_MOSI = 9, RADIO_NSS = 41;
constexpr int RADIO_RESET = 42, RADIO_BUSY = 40, RADIO_DIO1 = 39;
constexpr int ANTENNA_SWITCH = 38;  // its supply: always high
constexpr int LIGHT = 48;           // green, lit when high

}  // namespace pins
