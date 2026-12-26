// The whole receiver but its hardware, its USB with the serial port, and the calculation of the positions: buttons,
// battery, radio and screen at their pins.
#pragma once

#include <functional>
#include <map>

#include "battery.h"
#include "receiver.h"
#include "receiver_radio.h"
#include "receiver_flash.h"

// Four tasks of the board, in this order of priority: that of the radio, that of buttons and files, that of the
// display, which only calls `ScreenPainter::run`, and the calculation of the positions.
class ReceiverDevice {
public:
    // `flash` is that of `store`. For the others see `Receiver`.
    ReceiverDevice(Hardware& hardware, ScreenPainter& painter, const ReceiverFlash& flash, Store& store,
                   PositionTask& task, DiskDriver& usb, SerialPort& port, const ReceiverMemory& memory, uint32_t seed);

    // The radio: to be called at `radio_wake_at()` and when its interrupt pin has risen.
    void run_radio() { radio_.run(); }
    int64_t radio_wake_at() const { return radio_.wake_at(); }
    std::optional<RadioSettings> radio() const { return receiver_.radio(); }  // what it must listen with

    // Buttons and files. `run` may take as long as writing a file. It is to be called at `wake_at()`, and as soon as a
    // button has changed, a frame has come, a screen has become whole, or one of the other three was called. The first
    // call begins everything.
    void happened(UsbEvent::Kind kind, int64_t time);  // see `Receiver`
    void wrote(const std::string& bytes, int64_t time);
    void calculated(const Position& position, int64_t time);
    void run();
    int64_t wake_at() const;

private:
    void begin();
    void measure_battery(int64_t now);
    void watch_radio();
    void collect();
    void go_on_to(int64_t now);

    Hardware& hardware_;
    ScreenPainter& painter_;
    const ReceiverFlash& flash_;
    ReceiverRadio radio_;
    Receiver receiver_;
    Battery battery_;
    int64_t measure_at_ = 0;
    bool has_begun_ = false;
    bool radio_answers_ = true;  // as the receiver was told

    // What the receiver has not been told yet, by the time at which it happened.
    std::multimap<int64_t, std::function<void(int64_t)>> events_;

    // The receiver lives in this time, never ahead of the clock. It goes on from event to event, and while the flash
    // stops the chip. What else takes time, like radio and display, does not count, so it never changes what is
    // recorded: everything that has happened comes with its own time.
    int64_t time_ = 0;
};
