// What is connected to which GPIO of the XIAO ESP32S3, in all five devices, and how. GPIO21, the yellow light of the
// XIAO, must never be an output: a button of the radio board can connect it to ground.
#pragma once

// To be changed when the trials on a board say so. The programs and their tests follow.
constexpr int SCREEN_ROTATION = 0;   // 0 to 3: so many times the picture is turned by 90 degrees to the right
constexpr float CLOCK_SUPPLY = 1.8;  // volts, 1.8 or 3.0: of the oscillator (TCXO) of the radio, at its pin DIO3

namespace pins {

constexpr int BATTERY = 1;          // half of its voltage
constexpr int RADIO_SCK = 7, RADIO_MISO = 8, RADIO_MOSI = 9, RADIO_NSS = 41;
constexpr int RADIO_RESET = 42, RADIO_BUSY = 40, RADIO_DIO1 = 39;
constexpr int ANTENNA_SWITCH = 38;  // its supply: always high
constexpr int LIGHT = 48;           // green, lit when high

// Only the receiver. The buttons connect to ground.
constexpr int BUTTON_UP = 2, BUTTON_MIDDLE = 3, BUTTON_DOWN = 4;
constexpr int SCREEN_SCL = 44, SCREEN_SDA = 43, SCREEN_RESET = 6, SCREEN_DC = 5;

}  // namespace pins
