#include "radio.h"

#include <modules/SX126x/SX1262.h>

#include <algorithm>

namespace {

constexpr uint32_t BUS_HERTZ = 8'000'000;  // the chip can take 16
constexpr float CURRENT_LIMIT = 140;       // mA, for the highest power; RadioLib would leave it at 60
constexpr uint8_t SYNC_WORD = 0x12;        // of private networks
constexpr uint8_t CODING_RATE = 5, PREAMBLE = 8;

constexpr int64_t RESET_US = 1000;
constexpr int64_t ANSWER_US = 50'000;      // so long a chip that works is never busy
constexpr int64_t AGAIN_US = 1'000'000;    // between two attempts to set the chip up
constexpr int64_t CHECK_US = 1'000'000;    // so often the chip is asked whether it still is as it was set up

constexpr int64_t FIRST_DELAY_US = 500;    // a guess, before the first frame was sent
constexpr int64_t LONGEST_DELAY_US = 1100;
constexpr int64_t LATE_US = 50;            // a frame that would begin later than this is left out
constexpr int64_t END_MARGIN_US = 2000;    // so long after its time the end of a frame may be reported

static_assert(CLOCK_SUPPLY == 1.8f || CLOCK_SUPPLY == 3.0f);

// RadioLib reaches the board through this. The pins are set up by `Radio`, and a transfer includes the select pin.
class Hal : public RadioLibHal {
public:
    explicit Hal(Hardware& hardware) : RadioLibHal(0, 1, 0, 1, 0, 1), hardware_(hardware) {}

    // RadioLib waits for some commands without a limit. After ANSWER_US it is told that the chip is no longer busy.
    uint32_t digitalRead(uint32_t pin) override {
        if (static_cast<int>(pin) != pins::RADIO_BUSY || !hardware_.read(pin)) {
            busy_since_ = NEVER;
            return 0;
        }
        const int64_t now = hardware_.now();
        busy_since_ = std::min(busy_since_, now);
        is_stuck_ = is_stuck_ || now - busy_since_ > ANSWER_US;
        return is_stuck_ ? 0 : 1;
    }
    bool is_stuck() const { return is_stuck_; }

    void delay(RadioLibTime_t ms) override { hardware_.wait_until(hardware_.now() + int64_t{1000} * ms); }
    void delayMicroseconds(RadioLibTime_t us) override { hardware_.wait_until(hardware_.now() + us); }
    RadioLibTime_t millis() override { return hardware_.now() / 1000; }
    RadioLibTime_t micros() override { return hardware_.now(); }
    void spiTransfer(uint8_t* out, size_t size, uint8_t* in) override { hardware_.transfer(out, in, size); }

    void pinMode(uint32_t, uint32_t) override {}
    void digitalWrite(uint32_t, uint32_t) override {}
    void attachInterrupt(uint32_t, void (*)(), uint32_t) override {}
    void detachInterrupt(uint32_t) override {}
    long pulseIn(uint32_t, uint32_t, RadioLibTime_t) override { return 0; }
    void spiBegin() override {}
    void spiBeginTransaction() override {}
    void spiEndTransaction() override {}
    void spiEnd() override {}

private:
    Hardware& hardware_;
    int64_t busy_since_ = NEVER;
    bool is_stuck_ = false;
};

class Sx1262 : public SX1262 {
public:
    using SX1262::SX1262;
    using SX126x::getDeviceErrors;
    using SX126x::getPacketStatus;
    using SX126x::getPacketType;
    using SX126x::getStatus;

    bool is_lora() { return getPacketType() == RADIOLIB_SX126X_PACKET_TYPE_LORA; }
};

}  // namespace

// New for each time the chip is set up: RadioLib leaves the image calibration out when `begin` is called again.
struct Radio::Chip {
    explicit Chip(Hardware& hardware)
        : hal(hardware),
          module(&hal, pins::RADIO_NSS, pins::RADIO_DIO1, pins::RADIO_RESET, pins::RADIO_BUSY), lora(&module) {}

    bool is_good(int16_t result) const { return result == RADIOLIB_ERR_NONE && !hal.is_stuck(); }

    Hal hal;
    Module module;
    Sx1262 lora;
};

Radio::Radio(Hardware& hardware) : hardware_(hardware), delay_(FIRST_DELAY_US) {
    hardware.make_output(pins::RADIO_RESET, true);
    hardware.make_output(pins::ANTENNA_SWITCH, true);
    hardware.make_input(pins::RADIO_BUSY, false);
    hardware.make_input(pins::RADIO_DIO1, false);
    hardware.watch(pins::RADIO_DIO1);
    hardware.begin_bus(BUS_HERTZ, pins::RADIO_SCK, pins::RADIO_MISO, pins::RADIO_MOSI, pins::RADIO_NSS);
}

Radio::~Radio() = default;

// --- setting up ------------------------------------------------------------------------------------------------------

void Radio::use(const RadioSettings& settings, float clock_supply) {
    settings_ = settings;
    clock_supply_ = clock_supply;
    state_ = State::broken;
    due_ = hardware_.now();
}

void Radio::stop() {
    if (chip_ != nullptr && (is_listening() || is_sending())) chip_->lora.standby();
    settings_.reset();
    if (state_ == State::broken) return;  // it is tried on, or nobody would know that it has failed
    state_ = State::idle;
    due_ = hardware_.now() + CHECK_US;
}

void Radio::go_on(bool good) {
    if (good) return;
    state_ = State::broken;
    due_ = hardware_.now();
}

// After a reset the chip is busy for some milliseconds, and then has a status.
bool Radio::answers_after_reset() {
    hardware_.write(pins::RADIO_RESET, false);
    hardware_.wait_until(hardware_.now() + RESET_US);
    hardware_.write(pins::RADIO_RESET, true);
    const int64_t end = hardware_.now() + ANSWER_US;
    hardware_.wait_until(hardware_.now() + 100);  // until it says that it is busy
    while (hardware_.read(pins::RADIO_BUSY)) {
        if (hardware_.now() >= end) return false;
    }
    return has_status();
}

bool Radio::has_status() {
    const uint8_t ask[] = {RADIOLIB_SX126X_CMD_GET_STATUS, 0};
    uint8_t answer[sizeof ask];
    hardware_.transfer(ask, answer, sizeof ask);
    return answer[1] != 0x00 && answer[1] != 0xFF;
}

bool Radio::set_up() {
    // A chip that was dead may get its supply only after the reset. Then it needs another one.
    const bool was_busy = hardware_.read(pins::RADIO_BUSY);
    fault_ = RadioFault::no_answer;
    if (!answers_after_reset() || (was_busy && !answers_after_reset())) return false;
    fault_ = RadioFault::none;
    if (!settings_) {
        state_ = State::idle;
        due_ = hardware_.now() + CHECK_US;
        return true;
    }
    chip_ = std::make_unique<Chip>(hardware_);
    Sx1262& lora = chip_->lora;
    lora.resetOnStartup = false;  // it has been done; RadioLib would try it for 10 s with a chip that has just died
    lora.tcxoVoltage = clock_supply_;
    lora.standbyXOSC = true;  // or the oscillator would have to start before each frame, which takes 5 ms
    chip_->module.spiConfig.timeout = ANSWER_US / 1000;

    ConfigLoRa_t config;
    config.frequency = settings_->frequency / 1e6f;
    config.bandwidth = settings_->bandwidth / 1e3f;
    config.spreadingFactor = settings_->spreading_factor;
    config.codingRate = CODING_RATE;
    config.syncWord = SYNC_WORD;
    config.power = settings_->power;
    config.preambleLength = PREAMBLE;
    const int16_t begun = lora.begin(config);
    const bool good = chip_->is_good(begun) && lora.tcxoVoltage > 0 &&
                      chip_->is_good(lora.setCurrentLimit(CURRENT_LIMIT)) && listen();
    if (!good) fault_ = begun == RADIOLIB_ERR_CHIP_NOT_FOUND ? RadioFault::no_answer : find_fault();
    return good;
}

RadioFault Radio::find_fault() {
    const uint8_t status = chip_->lora.getStatus();
    if (chip_->hal.is_stuck() || status == 0x00 || status == 0xFF) return RadioFault::no_answer;
    // RadioLib sets this to 0 when the oscillator has not started, and goes on without it.
    return chip_->lora.tcxoVoltage <= 0 || !has_clock() ? RadioFault::no_clock : RadioFault::other;
}

bool Radio::listen() {
    // A chip that has restarted meanwhile would listen in another way.
    if (!chip_->is_good(chip_->lora.startReceive()) || !has_clock() || !chip_->lora.is_lora()) return false;
    int64_t earlier;
    hardware_.take_rise(earlier);
    next_place_ = 0;
    state_ = State::listening;
    due_ = hardware_.now() + CHECK_US;
    return true;
}

// Without its oscillator the chip takes every command, but waits instead of listening or sending. It says so only in
// these errors, which `begin` has cleared. That is untried on a real chip: RadioLib 7.8.1 says that the errors may be 0
// unless the chip is in standby, and here it has just been told to listen.
bool Radio::has_clock() {
    return (chip_->lora.getDeviceErrors() & RADIOLIB_SX126X_XOSC_START_ERR) == 0;
}

// --- what is due -----------------------------------------------------------------------------------------------------

int64_t Radio::wake_at() const {
    return state_ == State::off ? NEVER : due_;
}

bool Radio::take(ReceivedFrame& frame) {
    if (state_ == State::off) return false;
    if (state_ == State::broken) {
        if (hardware_.now() < due_) return false;
        starts_++;
        if (set_up()) {
            failures_ = 0;
        } else {
            failures_++;
            state_ = State::broken;
            due_ = hardware_.now() + AGAIN_US;
        }
        return false;
    }
    if (state_ == State::idle) {
        if (hardware_.now() < due_) return false;
        due_ = hardware_.now() + CHECK_US;
        go_on(!hardware_.read(pins::RADIO_BUSY) && has_status());
        return false;
    }

    const bool is_high = hardware_.read(pins::RADIO_DIO1);
    int64_t time;
    const bool has_risen = hardware_.take_rise(time);
    if (is_sending()) {
        if (!has_risen && hardware_.now() < due_) return false;
        const bool is_told = has_risen && has_sent(time);
        lost_ends_ = is_told ? 0 : lost_ends_ + 1;
        go_on(is_told && listen());
        return false;
    }
    if (has_risen) return read(time, frame);
    // The pin that is high without having been seen to rise would never rise again.
    if (hardware_.now() >= due_) go_on(!is_high && is_well());
    return false;
}

// A restarted chip waits instead of listening.
bool Radio::is_well() {
    due_ = hardware_.now() + CHECK_US;
    const bool listens = (chip_->lora.getStatus() & 0x70) == RADIOLIB_SX126X_STATUS_MODE_RX;
    return listens && chip_->lora.is_lora() && !chip_->hal.is_stuck();
}

// --- receiving -------------------------------------------------------------------------------------------------------

bool Radio::read(int64_t end, ReceivedFrame& frame) {
    Sx1262& lora = chip_->lora;
    uint8_t place = 0;
    frame.size = lora.getPacketLength(true, &place);
    const uint32_t signal = lora.getPacketStatus();
    const int16_t result = lora.readData(frame.bytes, frame.size);
    const int64_t now = hardware_.now();
    const bool is_read = result == RADIOLIB_ERR_CRC_MISMATCH || chip_->is_good(result);
    if (!is_read || !lora.is_lora()) {
        go_on(false);
        return false;
    }
    due_ = now + CHECK_US;

    // While the flash was erased for long, a second frame may have come. The pin has risen for the first one, the
    // chip has kept the last one, so nobody knows when that one ended. The chip puts its frames one behind the other.
    const bool is_next = place == next_place_;
    next_place_ = place + frame.size;
    if (!is_next && now - end > time_on_air_us(*settings_) / 2) return false;

    frame.end = end;
    frame.intact = result == RADIOLIB_ERR_NONE;
    frame.signal = {static_cast<uint8_t>(signal >> 16), static_cast<int8_t>(signal >> 8 & 0xFF)};
    return true;
}

// --- sending ---------------------------------------------------------------------------------------------------------

void Radio::send(int64_t start, const uint8_t* bytes, uint8_t size) {
    sent_until_ = NEVER;
    if (!is_listening()) return;
    Sx1262& lora = chip_->lora;
    RadioModeConfig_t mode = {};
    mode.transmit = {bytes, size, 0};
    // A chip that has restarted would send something else, with its own settings.
    if (!chip_->is_good(lora.standby()) || !chip_->is_good(lora.stageMode(RADIOLIB_RADIO_MODE_TX, &mode)) ||
        !lora.is_lora() || chip_->hal.is_stuck()) {
        return go_on(false);
    }
    int64_t earlier;
    hardware_.take_rise(earlier);
    const int64_t launch = start - delay_;
    if (hardware_.now() > launch + LATE_US) return go_on(listen());
    hardware_.wait_until(launch);
    launched_ = hardware_.now();
    if (!chip_->is_good(lora.launchMode())) return go_on(false);
    state_ = State::sending;
    due_ = start + time_on_air_us(*settings_) + END_MARGIN_US;
}

bool Radio::has_sent(int64_t end) {
    if ((chip_->lora.getIrqFlags() & RADIOLIB_SX126X_IRQ_TX_DONE) == 0) return false;
    const int64_t delay = std::clamp<int64_t>(end - time_on_air_us(*settings_) - launched_, 0, LONGEST_DELAY_US);
    delay_ += is_delay_known_ ? (delay - delay_) / 4 : delay - delay_;
    is_delay_known_ = true;
    sent_until_ = end;
    return true;
}
