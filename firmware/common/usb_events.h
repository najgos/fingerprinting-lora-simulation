// What happens on the USB, put in order for DiskSession. TinyUSB tells it from its own task and from an interrupt, the
// session needs it from the task of the program.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

struct UsbEvent {
    enum Kind : uint8_t { connected, suspended, resumed, written, ejected };  // as the methods of DiskSession
    Kind kind;
    uint32_t time;
};

// One call at a time: the caller locks. Times in milliseconds.
class UsbEvents {
public:
    // Reported by TinyUSB.
    void set_up(uint32_t now);  // the computer chooses a configuration; may be called again for each of its parts
    void reset(uint32_t now);   // the device is set up no longer: bus reset, configuration 0
    void sleep(uint32_t now);   // the bus is silent
    void wake(uint32_t now);
    void write(uint32_t now);   // the computer has changed the image
    void eject(uint32_t now);

    bool take(UsbEvent& event);  // the oldest one; false when there is none
    bool has_writes() const;     // that were not taken yet

private:
    void add(UsbEvent::Kind kind, uint32_t now);

    // Writes in a row are one event, so this is enough for several times of plugging in during one long take-over.
    std::array<UsbEvent, 32> events_{};
    size_t count_ = 0;
    bool set_up_ = false;
    bool away_ = true;  // not set up, or asleep: `suspended` has been reported, or nothing yet
};
