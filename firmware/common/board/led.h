// A light that shows a state by itself, also while the program is busy with the flash.
#pragma once

#include "light.h"

class Led : public Light {
public:
    void begin(int pin);  // lit when the pin is high

private:
    int pin_ = -1;
};
