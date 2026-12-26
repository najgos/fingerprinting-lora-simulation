// The base of everything that can print, see Arduino.h.
#pragma once

#include <cstddef>
#include <cstdint>

class Print {
public:
    virtual ~Print() = default;
    virtual size_t write(uint8_t) = 0;
    size_t print(const char* text) {
        size_t count = 0;
        while (text[count] != '\0') count += write(text[count]);
        return count;
    }
};
