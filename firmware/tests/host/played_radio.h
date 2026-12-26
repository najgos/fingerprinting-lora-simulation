// The radio chip SX1262 as its data sheet describes it, as far as the devices use it: commands, registers, buffer,
// modes, the pins BUSY and DIO1. A command it does not know, or gets while it is busy with another one, stops the
// program.
#pragma once

#include <array>
#include <cstdint>
#include <deque>
#include <functional>
#include <map>
#include <vector>

#include "frame.h"
#include "radio_settings.h"

// Every time is in microseconds of the played world.
class PlayedRadio {
public:
    // `send_delay`: from the end of the command SetTx to the first symbol. `sent` gets each LoRa frame when its last
    // symbol has left the antenna.
    PlayedRadio(int64_t send_delay, std::function<void(int64_t, const std::vector<uint8_t>&)> sent)
        : send_delay_(send_delay), sent_(std::move(sent)) {}

    void power(bool on, int64_t now);  // it has forgotten everything after that
    void set_clock_need(uint32_t millivolts) { clock_need_mv_ = millivolts; }  // its oscillator starts only with these
    // So long after its last symbol the chip tells that a frame has come. The end of its own frames it tells at once.
    void set_late(int64_t late) { late_ = late; }
    void reset(bool high, int64_t now);
    void transfer(const uint8_t* out, uint8_t* in, uint32_t size, int64_t now);  // `now`: its end

    bool is_busy(int64_t now) const { return !is_on_ || is_in_reset_ || now < busy_until_; }
    bool dio1() const { return is_on_ && (interrupts_ & on_dio1_) != 0; }

    int64_t next() const;       // when something happens by itself, or NEVER
    void go_on_to(int64_t now);  // not beyond `next()`

    // The last symbol of a frame arrives. The chip has it only if it has listened since the frame began and until it
    // tells of it, with the settings with which it was sent.
    void arrive(const RadioSettings& settings, const std::vector<uint8_t>& bytes, Signal signal, bool intact,
                int64_t now);

private:
    enum Mode : uint8_t { standby_rc = 2, standby_oscillator = 3, listening = 5, sending = 6 };

    struct Arrival {
        RadioSettings settings;
        std::vector<uint8_t> bytes;
        Signal signal;
        bool intact;
        int64_t end;
    };

    void forget(int64_t now);
    void take(const Arrival& frame);
    void obey(const uint8_t* out, uint32_t size, int64_t now);
    std::vector<uint8_t> answer(const uint8_t* out, uint32_t size) const;
    void begin_mode(Mode mode, int64_t now);
    bool can_start_clock() const;
    void fail_without_clock();
    bool is_lora() const;
    uint8_t value(uint8_t command, uint32_t index) const;  // the last ones of a command, 0 without them
    RadioSettings settings() const;
    uint8_t status() const;

    const int64_t send_delay_;
    int64_t late_ = 0;
    std::deque<Arrival> arrivals_;  // not told yet
    const std::function<void(int64_t, const std::vector<uint8_t>&)> sent_;

    bool is_on_ = true, is_in_reset_ = false;
    int64_t busy_until_ = 0;
    int64_t starts_until_ = 0;  // after a reset, which can come in the middle of anything
    Mode mode_ = standby_rc;
    int64_t since_ = 0;     // when it began to listen
    int64_t sent_at_ = 0;   // the end of the frame it sends
    std::map<uint8_t, std::vector<uint8_t>> values_;  // of each setting command
    std::map<uint16_t, uint8_t> registers_;
    std::array<uint8_t, 256> buffer_{};
    uint16_t interrupts_ = 0, on_dio1_ = 0;
    uint32_t clock_need_mv_ = 1700;  // at DIO3
    uint16_t errors_ = 0;            // kept until they are cleared
    bool has_failed_ = false;        // the last command
    uint8_t place_ = 0;                    // in the buffer, for the next frame
    uint8_t frame_place_ = 0, frame_size_ = 0;  // of the last one
    Signal signal_{};
};
