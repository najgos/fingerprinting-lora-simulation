#include "played_radio.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <string>

#include "times.h"

namespace {

// How long it is busy, by the data sheet or a little more.
constexpr int64_t START_US = 3500;  // after a reset, and to calibrate everything
constexpr int64_t IMAGE_US = 1000;  // to calibrate for a band
constexpr int64_t SWITCH_US = 100;  // to begin to listen
constexpr int64_t COMMAND_US = 2;

constexpr uint16_t TX_DONE = 1, RX_DONE = 2, HEADER_VALID = 1 << 4, CRC_ERROR = 1 << 6;
constexpr uint16_t CLOCK_ERROR = 1 << 5;  // the oscillator did not start
constexpr uint32_t SUPPLIES_MV[] = {1600, 1700, 1800, 2200, 2400, 2700, 3000, 3300};  // at DIO3, as SET_SUPPLY counts
constexpr uint16_t SYNC_WORD = 0x0740;
constexpr uint16_t VERSION = 0x0320;

constexpr uint8_t NOP = 0x00, GET_STATUS = 0xC0, WRITE_REGISTER = 0x0D, READ_REGISTER = 0x1D, WRITE_BUFFER = 0x0E,
                  READ_BUFFER = 0x1E, CLEAR_INTERRUPTS = 0x02, CLEAR_ERRORS = 0x07, GET_ERRORS = 0x17,
                  GET_INTERRUPTS = 0x12, GET_TYPE = 0x11, GET_BUFFER_STATUS = 0x13, GET_PACKET_STATUS = 0x14,
                  SET_STANDBY = 0x80, SET_RX = 0x82, SET_TX = 0x83, SET_TYPE = 0x8A, SET_FREQUENCY = 0x86,
                  SET_MODULATION = 0x8B, SET_PACKET = 0x8C, SET_BASES = 0x8F, SET_INTERRUPTS = 0x08, CALIBRATE = 0x89,
                  CALIBRATE_IMAGE = 0x98, SET_SUPPLY = 0x97;
// Those that only leave a setting behind: fallback mode, regulator, amplifier, power, search for a preamble, DIO2.
constexpr uint8_t OTHER_SETTINGS[] = {0x93, 0x96, 0x95, 0x8E, 0x88, 0x9D};

[[noreturn]] void refuse_command(const char* reason, uint8_t command) {
    std::fprintf(stderr, "the played radio chip %s: command %02x\n", reason, command);
    std::abort();
}

}  // namespace

void PlayedRadio::forget(int64_t now) {
    mode_ = standby_rc;
    values_.clear();
    registers_.clear();
    registers_[SYNC_WORD] = 0x14;
    registers_[SYNC_WORD + 1] = 0x24;
    const std::string version = "SX1261 V2D 2D02";  // what the SX1262 has here too
    for (size_t i = 0; i < version.size(); i++) registers_[VERSION + i] = version[i];
    buffer_.fill(0);
    interrupts_ = on_dio1_ = 0;
    errors_ = CLOCK_ERROR;  // it has tried to start the oscillator, and DIO3 gives no supply yet
    has_failed_ = false;
    place_ = frame_place_ = frame_size_ = 0;
    busy_until_ = starts_until_ = now + START_US;
}

void PlayedRadio::power(bool on, int64_t now) {
    is_on_ = on;
    forget(now);
}

void PlayedRadio::reset(bool high, int64_t now) {
    is_in_reset_ = !high;
    forget(now);
}

uint8_t PlayedRadio::value(uint8_t command, uint32_t index) const {
    const auto found = values_.find(command);
    return found != values_.end() && index < found->second.size() ? found->second[index] : 0;
}

bool PlayedRadio::is_lora() const {
    return value(SET_TYPE, 0) == 1;
}

uint8_t PlayedRadio::status() const {
    const int state = has_failed_ ? 5 : (interrupts_ & TX_DONE) != 0 ? 6 : (interrupts_ & RX_DONE) != 0 ? 2 : 1;
    return 0x80 | mode_ << 4 | state << 1;
}

RadioSettings PlayedRadio::settings() const {
    uint32_t steps = 0;
    for (int i = 0; i < 4; i++) steps = steps << 8 | value(SET_FREQUENCY, i);
    const uint8_t width = value(SET_MODULATION, 1);
    RadioSettings radio{};
    radio.frequency = static_cast<uint32_t>(uint64_t{steps} * 32'000'000 >> 25);
    radio.bandwidth = width == 4 ? 125'000 : width == 5 ? 250'000 : 500'000;
    radio.spreading_factor = value(SET_MODULATION, 0);
    radio.payload = value(SET_PACKET, 3);
    return radio;
}

void PlayedRadio::transfer(const uint8_t* out, uint8_t* in, uint32_t size, int64_t now) {
    std::fill_n(in, size, 0);
    if (!is_on_ || is_in_reset_) return;
    if (is_busy(now)) {
        if (out[0] != NOP && now >= starts_until_) refuse_command("is busy", out[0]);
        return;
    }
    const std::vector<uint8_t> answered = answer(out, size);
    std::fill_n(in, size, status());
    // Every answer begins behind the command, its values and one byte of status.
    if (answered.size() < size) std::copy(answered.begin(), answered.end(), in + size - answered.size());
    obey(out, size, now);
}

std::vector<uint8_t> PlayedRadio::answer(const uint8_t* out, uint32_t size) const {
    const auto halves = [](uint16_t number) {
        return std::vector<uint8_t>{static_cast<uint8_t>(number >> 8), static_cast<uint8_t>(number)};
    };
    std::vector<uint8_t> bytes;
    switch (out[0]) {
        case GET_INTERRUPTS: return halves(interrupts_);
        case GET_ERRORS: return halves(errors_);
        case GET_TYPE: return {value(SET_TYPE, 0)};
        case GET_BUFFER_STATUS: return {frame_size_, frame_place_};
        case GET_PACKET_STATUS:  // the third one is the strength of the signal alone, below the noise another one
            return {signal_.rssi, static_cast<uint8_t>(signal_.snr), static_cast<uint8_t>(signal_.rssi / 2 + 9)};
        case READ_REGISTER:
            for (uint32_t i = 4; i < size; i++) {
                const auto found = registers_.find((out[1] << 8 | out[2]) + i - 4);
                bytes.push_back(found == registers_.end() ? 0 : found->second);
            }
            return bytes;
        case READ_BUFFER:
            for (uint32_t i = 3; i < size; i++) bytes.push_back(buffer_[(out[1] + i - 3) % buffer_.size()]);
            return bytes;
        default: return {};
    }
}

void PlayedRadio::obey(const uint8_t* out, uint32_t size, int64_t now) {
    const uint8_t command = out[0];
    const auto pair = [&](uint32_t at) { return static_cast<uint16_t>(out[at] << 8 | out[at + 1]); };
    busy_until_ = now + COMMAND_US;
    has_failed_ = false;
    switch (command) {
        case NOP:
        case GET_STATUS:
        case GET_INTERRUPTS:
        case GET_ERRORS:
        case GET_TYPE:
        case GET_BUFFER_STATUS:
        case GET_PACKET_STATUS:
        case READ_REGISTER:
        case READ_BUFFER: return;
        case CLEAR_ERRORS: errors_ = 0; return;
        case CLEAR_INTERRUPTS: interrupts_ &= ~pair(1); return;
        case WRITE_REGISTER:
            for (uint32_t i = 3; i < size; i++) registers_[pair(1) + i - 3] = out[i];
            return;
        case WRITE_BUFFER:
            for (uint32_t i = 2; i < size; i++) buffer_[(out[1] + i - 2) % buffer_.size()] = out[i];
            return;
        case SET_STANDBY: return begin_mode(out[1] == 1 ? standby_oscillator : standby_rc, now);
        case SET_RX: return begin_mode(listening, now);
        case SET_TX: return begin_mode(sending, now);
        case CALIBRATE:
        case CALIBRATE_IMAGE:
            busy_until_ = now + (command == CALIBRATE ? START_US : IMAGE_US);
            if (!can_start_clock()) fail_without_clock();
            return;
        case SET_INTERRUPTS: on_dio1_ = pair(3); break;
        case SET_TYPE:
        case SET_FREQUENCY:
        case SET_MODULATION:
        case SET_PACKET:
        case SET_BASES:
        case SET_SUPPLY: break;
        default:
            if (std::find(std::begin(OTHER_SETTINGS), std::end(OTHER_SETTINGS), command) == std::end(OTHER_SETTINGS)) {
                refuse_command("does not know this", command);
            }
    }
    values_[command].assign(out + 1, out + size);
}

bool PlayedRadio::can_start_clock() const {
    return values_.count(SET_SUPPLY) > 0 && SUPPLIES_MV[value(SET_SUPPLY, 0) & 7] >= clock_need_mv_;
}

// As RadioLib 7.8.1 expects it of the chip. No real one has been asked.
void PlayedRadio::fail_without_clock() {
    errors_ |= CLOCK_ERROR;
    has_failed_ = true;
}

// The oscillator runs in all modes but `standby_rc`, and takes its time to start.
void PlayedRadio::begin_mode(Mode mode, int64_t now) {
    const int64_t steps = value(SET_SUPPLY, 1) << 16 | value(SET_SUPPLY, 2) << 8 | value(SET_SUPPLY, 3);
    const int64_t start = mode_ == standby_rc && mode != standby_rc ? steps * 125 / 8 : 0;
    busy_until_ = now + start + COMMAND_US;
    if ((mode == listening || mode == sending) && !can_start_clock()) {
        fail_without_clock();
        mode_ = standby_rc;
        return;
    }
    mode_ = mode == standby_oscillator && mode_ == standby_rc && !can_start_clock() ? standby_rc : mode;
    if (mode == listening) {
        busy_until_ = since_ = now + start + SWITCH_US;
        place_ = value(SET_BASES, 1);
    }
    if (mode == sending) {
        busy_until_ = now + start + std::max(send_delay_, COMMAND_US);
        sent_at_ = now + start + send_delay_ + (is_lora() ? time_on_air_us(settings()) : 0);
    }
}

int64_t PlayedRadio::next() const {
    const int64_t sent = is_on_ && mode_ == sending ? sent_at_ : NEVER;
    return arrivals_.empty() ? sent : std::min(sent, arrivals_.front().end + late_);
}

void PlayedRadio::go_on_to(int64_t now) {
    while (!arrivals_.empty() && arrivals_.front().end + late_ <= now) {
        take(arrivals_.front());
        arrivals_.pop_front();
    }
    if (now < next()) return;
    std::vector<uint8_t> bytes;
    for (int i = 0; i < value(SET_PACKET, 3); i++) bytes.push_back(buffer_[(value(SET_BASES, 0) + i) % buffer_.size()]);
    mode_ = value(0x93, 0) == 0x30 ? standby_oscillator : standby_rc;
    interrupts_ |= TX_DONE & (value(SET_INTERRUPTS, 0) << 8 | value(SET_INTERRUPTS, 1));
    if (is_lora()) sent_(now, bytes);
}

void PlayedRadio::arrive(const RadioSettings& settings, const std::vector<uint8_t>& bytes, Signal signal, bool intact,
                         int64_t now) {
    if (late_ == 0) take({settings, bytes, signal, intact, now});
    else arrivals_.push_back({settings, bytes, signal, intact, now});
}

void PlayedRadio::take(const Arrival& arrival) {
    const auto& [sent, bytes, signal, intact, end] = arrival;
    if (!is_on_ || is_in_reset_ || mode_ != listening || !is_lora()) return;
    RadioSettings frame = sent;
    frame.payload = static_cast<uint8_t>(bytes.size());
    const RadioSettings own = settings();
    const bool is_same = std::abs(int64_t{own.frequency} - sent.frequency) <= 1000 &&
                         own.bandwidth == sent.bandwidth && own.spreading_factor == sent.spreading_factor &&
                         (value(SET_MODULATION, 3) != 0) == low_data_rate_optimisation(sent) &&
                         registers_[SYNC_WORD] == 0x14 && registers_[SYNC_WORD + 1] == 0x24 &&
                         value(SET_PACKET, 2) == 0 && value(SET_PACKET, 5) == 0;
    if (!is_same || since_ > end - static_cast<int64_t>(time_on_air_us(frame)) || own.payload < bytes.size()) return;

    frame_place_ = place_;
    frame_size_ = static_cast<uint8_t>(bytes.size());
    for (const uint8_t byte : bytes) buffer_[place_++] = byte;
    signal_ = signal;
    interrupts_ |= (RX_DONE | HEADER_VALID | (intact ? 0 : CRC_ERROR)) &
                   (value(SET_INTERRUPTS, 0) << 8 | value(SET_INTERRUPTS, 1));
}
