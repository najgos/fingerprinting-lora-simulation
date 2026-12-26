// As much of the Arduino core as the libraries of Adafruit need to draw on the computer. The functions of the pins are
// in played_arduino.cpp.
#pragma once

#include <math.h>

#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <string>

#define PROGMEM
#define pgm_read_byte(address) (*reinterpret_cast<const uint8_t*>(address))
#define LOW 0
#define HIGH 1
#define INPUT 0
#define OUTPUT 1
#define bit(b) (1UL << (b))  // so that a name of ours that the core takes is noticed here
#define radians(degrees) ((degrees) * 0.017453292519943295)

using boolean = bool;
using String = std::string;
class __FlashStringHelper;

void pinMode(int pin, int mode);
void digitalWrite(int pin, int level);
int digitalRead(int pin);
void delay(uint32_t milliseconds);
