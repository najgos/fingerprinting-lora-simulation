#include "radio_trial.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <iterator>

#include "frame.h"
#include "text.h"

namespace {

constexpr uint8_t FIRST_SPREADING_FACTOR = 9;
constexpr struct {
    float volts;
    const char* name;
} VOLTAGE[] = {{1.8f, "1.8 V"}, {3.0f, "3.0 V"}};
constexpr int OWN = CLOCK_SUPPLY < 2 ? 0 : 1;  // the voltage of the devices

constexpr uint32_t ATTEMPTS = 2;          // to set the chip up
constexpr int64_t LISTEN_US = 1'100'000;  // so long it has to go on listening: after 1 s the driver looks at it
constexpr int FRAMES = 3;                 // that a test sends
constexpr int64_t LEAD_US = 10'000;       // to hand a frame to the chip

constexpr int QUESTIONS = 10;
// In times on air, from the beginning of a frame to that of the next one: a board sends a tenth of the time at most.
constexpr int QUESTION_EVERY = 11, ANSWER_EVERY = 10;
// From the moment at which the end of a question is told to the first symbol of the answer. Within this time the other
// board listens again and this one gets the answer ready. The clocks of the boards make no error in so short a time.
constexpr int64_t REPLY_US = 20'000;
constexpr int64_t LATEST_US = 100'000;  // so late the chip may tell the end of a frame

// A frame: MAGIC, the kind, the id of ten questions (2 bytes), the number, and in an answer the signal of the question.
// The devices take none of them for theirs: there the fifth byte is the number of a station, 1 to 4.
constexpr uint8_t MAGIC[] = {'T', 'r', 'i', 'a'};
constexpr uint8_t TEST = 'T', QUESTION = 'Q', ANSWER = 'A';

// `-76 dBm, -5.0 dB`
std::string signal_text(Signal signal) {
    char text[32];
    std::snprintf(text, sizeof text, "%d dBm, %.1f dB", -(signal.rssi + 1) / 2, signal.snr / 4.0);
    return text;
}

std::string chip_fault(RadioFault fault) {
    switch (fault) {
        case RadioFault::no_answer: return "the radio chip does not answer any more";
        case RadioFault::no_clock: return "the clock of the radio chip does not start with this voltage";
        case RadioFault::other: return "the radio chip does not take its settings";
        case RadioFault::none: break;
    }
    return "the radio chip does not go on listening, perhaps because its clock stands still";
}

const std::string WORDS =
    trial_words("again (the test once more), ping (ask another board that runs this trial), "
                "sf 7 to sf 12 (the spreading factor, the same on both boards)");

}  // namespace

RadioTrial::RadioTrial(Hardware& hardware, Light& light, TrialText& text)
    : hardware_(hardware), light_(light), text_(text), radio_(hardware), spreading_factor_(FIRST_SPREADING_FACTOR) {
    static_assert(std::size(VOLTAGE) == VOLTAGES);
    say("trial of the radio. " + WORDS);
    begin_test();
}

RadioSettings RadioTrial::settings() const {
    return {869'525'000, 125'000, spreading_factor_, 14, FRAME_BYTES};
}

void RadioTrial::say(const std::string& line) {
    text_.say(hardware_.now(), line);
}

// --- the person ------------------------------------------------------------------------------------------------------

void RadioTrial::obey(const std::string& word) {
    uint32_t factor = 0;
    const bool is_factor = word.rfind("sf ", 0) == 0 && read_number(word.substr(3), factor) && factor >= 7 &&
                           factor <= 12;
    if (word != "again" && word != "ping" && !is_factor) {
        return say("not possible: " + word + ". " + WORDS);
    }
    if (is_testing()) {
        if (word == "again") return say("again: the test is still running");
        later_.push_back(word);
        return say(word + ": comes after the test");
    }
    if (word == "ping") {
        if (step_ == Step::failed || is_down_) say("ping: not possible, because the radio does not work");
        else if (step_ == Step::asking) say("ping: is still running");
        else begin_asking();
        return;
    }
    if (step_ == Step::asking) stop_asking();
    if (word == "again") return begin_test();
    spreading_factor_ = factor;
    if (step_ == Step::listening) radio_.use(settings());
    say("spreading factor " + std::to_string(factor) + " until the power goes off. The other board needs the same");
}

// --- the test --------------------------------------------------------------------------------------------------------

void RadioTrial::run() {
    if (step_ == Step::failed) return;
    ReceivedFrame frame;
    while (radio_.take(frame)) {
        if (!is_testing()) received(frame);
    }
    if (step_ == Step::clocks) try_clock();
    if (step_ == Step::sending) try_sending();
    if (is_testing() || step_ == Step::failed) return;
    watch_radio();
    if (step_ == Step::asking) ask();
}

int64_t RadioTrial::wake_at() const {
    const int64_t radio = radio_.wake_at();
    switch (step_) {
        case Step::failed: return NEVER;
        case Step::listening: return radio;
        case Step::clocks: return radio_.is_listening() ? std::min(radio, good_at_) : radio;
        case Step::sending: return radio_.is_listening() ? NOW : radio;
        case Step::asking: break;
    }
    return std::min(radio, question_due());
}

void RadioTrial::begin_test() {
    say("the test begins. It takes a few seconds");
    light_.dark();
    step_ = Step::clocks;
    is_answer_told_ = is_down_ = false;
    voltage_ = 0;
    set_up(VOLTAGE[voltage_].volts);
}

void RadioTrial::set_up(float clock_supply) {
    radio_.use(settings(), clock_supply);
    starts_ = start_ = radio_.starts();
}

RadioTrial::Start RadioTrial::look_at_start() {
    if (!radio_.is_listening()) {
        return radio_.starts() - starts_ < ATTEMPTS ? Start::waiting : Start::failed;
    }
    if (start_ != radio_.starts()) {
        start_ = radio_.starts();
        good_at_ = hardware_.now() + LISTEN_US;
    }
    return Start::good;
}

void RadioTrial::try_clock() {
    const Start start = look_at_start();
    if (start == Start::waiting || (start == Start::good && hardware_.now() < good_at_)) return;
    const bool answers = start == Start::good || radio_.fault() != RadioFault::no_answer;
    if (!is_answer_told_) {
        say(answers ? "chip: ok" : "chip: no answer");
        if (!answers) return finish("the radio chip does not answer. Is the radio board pressed on all the way?");
        is_answer_told_ = true;
    }

    has_clock_[voltage_] = start == Start::good;
    faults_[voltage_] = radio_.fault();
    say(std::string("clock ") + VOLTAGE[voltage_].name + ": " +
        (start == Start::good ? "ok" : "FAILED, " + chip_fault(radio_.fault())));
    if (++voltage_ < VOLTAGES) return set_up(VOLTAGE[voltage_].volts);
    judge_clocks();
}

void RadioTrial::judge_clocks() {
    if (has_clock_[OWN]) {
        if (!has_clock_[1 - OWN]) {
            say(std::string("the devices give the clock ") + VOLTAGE[OWN].name +
                ", so they do not need the other voltage");
        }
        step_ = Step::sending;
        frames_ = ends_ = 0;
        is_frame_out_ = false;
        return set_up(CLOCK_SUPPLY);
    }
    const std::string own = VOLTAGE[OWN].name, other = VOLTAGE[1 - OWN].name;
    if (radio_.fault() == RadioFault::no_answer) return finish(chip_fault(radio_.fault()));
    if (!has_clock_[1 - OWN]) return finish("the clock of the radio chip runs neither with 1.8 V nor with 3.0 V");
    if (faults_[OWN] != RadioFault::no_clock) {  // the chip may only have restarted at the wrong moment
        return finish("the radio chip has worked with " + other + ", but not with " + own +
                      ", which the devices give its clock. That can be chance: repeat the test with the word again. "
                      "When this comes every time, CLOCK_SUPPLY in firmware/common/pins.h has to be " +
                      other.substr(0, 3));
    }
    finish("the clock of the radio chip runs only with " + other + ", but the devices give it " + own +
           ". CLOCK_SUPPLY in firmware/common/pins.h has to be " + other.substr(0, 3));
}

void RadioTrial::try_sending() {
    if (radio_.is_sending()) return;
    if (is_frame_out_ && radio_.sent_until() != NEVER) ends_++;
    is_frame_out_ = false;
    const Start start = look_at_start();
    if (start == Start::waiting) return;
    if (start == Start::failed || frames_ == FRAMES) return judge_sending(start);
    frames_++;
    is_frame_out_ = true;
    send(hardware_.now() + LEAD_US, TEST, 0, frames_, {});
    starts_ = start_;  // after a frame whose end is not told the chip is set up anew
}

void RadioTrial::judge_sending(Start start) {
    if (ends_ == FRAMES) {
        say("end of sending: ok");
        say("send delay: " + std::to_string(radio_.send_delay()) + " us");
        return finish("");
    }
    if (start == Start::failed) {
        const std::string fault = chip_fault(radio_.fault());
        say("end of sending: FAILED, " + fault);
        return finish(fault);
    }
    say("end of sending: FAILED, the chip has told the end of " + std::to_string(ends_) + " of " +
        std::to_string(frames_) + " frames");
    if (ends_ > 0) say("send delay: " + std::to_string(radio_.send_delay()) + " us");
    finish(std::string("the board does not ") + (ends_ > 0 ? "always " : "") +
           "notice when a frame has been sent. Either the chip does not send, or its pin DIO1 has no contact");
}

void RadioTrial::finish(const std::string& fault) {
    if (fault.empty()) {
        say("RESULT: ok");
        say("listening with spreading factor " + std::to_string(spreading_factor_) +
            ". This board answers another one that runs this trial. The word ping asks the other one");
        light_.light();
        step_ = Step::listening;
    } else {
        say("RESULT: FAILED, " + fault);
        say("the word again repeats the test");
        light_.blink_fast();
        radio_.stop();
        step_ = Step::failed;
    }
    std::deque<std::string> words;
    words.swap(later_);
    for (const std::string& word : words) obey(word);
}

// --- afterwards ------------------------------------------------------------------------------------------------------

// The driver sets a chip up again that has failed. The light goes on telling good from bad.
void RadioTrial::watch_radio() {
    if (radio_.has_failed() == is_down_) return;
    is_down_ = !is_down_;
    if (is_down_) {
        say("radio: FAILED since the test, " +
            (radio_.fault() == RadioFault::none ? "the radio chip does not tell any more when a frame has been sent"
                                                : chip_fault(radio_.fault())) + ". The word again repeats the test");
        light_.blink_fast();
    } else {
        say("radio: works again");
        light_.light();
    }
}

bool RadioTrial::send(int64_t start, uint8_t kind, uint16_t id, uint8_t number, Signal heard) {
    uint8_t bytes[FRAME_BYTES];
    std::memcpy(bytes, MAGIC, sizeof MAGIC);
    const uint8_t rest[] = {kind, static_cast<uint8_t>(id >> 8), static_cast<uint8_t>(id), number, heard.rssi,
                            static_cast<uint8_t>(heard.snr)};
    std::memcpy(bytes + sizeof MAGIC, rest, sizeof rest);
    static_assert(sizeof MAGIC + sizeof rest == sizeof bytes);
    last_start_ = start;
    last_air_ = time_on_air_us(settings());
    if (kind != TEST) answers_from_ = start + ANSWER_EVERY * last_air_;
    radio_.send(start, bytes, sizeof bytes);
    return radio_.is_sending();
}

void RadioTrial::received(const ReceivedFrame& frame) {
    if (!frame.intact || frame.size != FRAME_BYTES || std::memcmp(frame.bytes, MAGIC, sizeof MAGIC) != 0) return;
    const uint8_t* const rest = frame.bytes + sizeof MAGIC;
    if (rest[0] == QUESTION) return answer(frame);
    const bool is_mine = rest[0] == ANSWER && is_open_ && (rest[1] << 8 | rest[2]) == id_ && rest[3] == number_;
    if (!is_mine || radio_.sent_until() == NEVER) return;

    // Everything else on the way there and back is known: the other board has waited for REPLY_US, and the answer was
    // on the air for its time. What is left is the delay of both boards. Every `end` is what an interrupt has noted.
    // The errors: the clocks of both boards may differ by 40 millionths, which is 20 us for the 1 s of SF 12; an answer
    // begins up to 50 us late, half of which counts; the whole microseconds of both clocks are lost in the mean.
    answers_++;
    late_ += frame.end - radio_.sent_until() - REPLY_US - last_air_;
    close_question("here " + signal_text(frame.signal) + ", there " +
                   signal_text({rest[4], static_cast<int8_t>(rest[5])}));
}

void RadioTrial::answer(const ReceivedFrame& question) {
    const uint8_t* const rest = question.bytes + sizeof MAGIC;
    if (step_ == Step::asking) {
        // It would send for more than a tenth of the time, and both would miss answers.
        if (!is_other_told_) say("another board is asking too and gets no answer. Only one board at a time can ask");
        is_other_told_ = true;
        return;
    }
    const std::string name = "question " + std::to_string(rest[3]) + " of another board: " +
                             signal_text(question.signal) + ", ";
    const int64_t start = question.end + REPLY_US;
    if (start < answers_from_) {
        return say(name + "not answered, or this board would send for more than a tenth of the time");
    }
    const bool is_sent = send(start, ANSWER, rest[1] << 8 | rest[2], rest[3], question.signal);
    say(name + (is_sent ? "answered" : "not answered, it was too late"));
}

// --- asking ----------------------------------------------------------------------------------------------------------

void RadioTrial::begin_asking() {
    step_ = Step::asking;
    id_ = hardware_.random();
    number_ = 1;
    answers_ = 0;
    late_ = 0;
    is_open_ = is_other_told_ = false;
    question_at_ = std::max(hardware_.now() + LEAD_US * 10, last_start_ + QUESTION_EVERY * last_air_);
    const int64_t all = int64_t{QUESTIONS} * QUESTION_EVERY * time_on_air_us(settings());
    say("ping: 10 questions with spreading factor " + std::to_string(spreading_factor_) + ", they take " +
        std::to_string((all + 999'999) / 1'000'000) + " s");
}

int64_t RadioTrial::question_due() const {
    if (is_open_) return question_at_ + 2 * (last_air_ + LATEST_US) + REPLY_US + LEAD_US;
    return number_ > QUESTIONS ? question_at_ : question_at_ - LEAD_US;
}

void RadioTrial::ask() {
    if (hardware_.now() < question_due()) return;
    if (is_open_) return close_question("no answer");
    if (number_ > QUESTIONS) {
        std::string line = "PING: " + std::to_string(answers_) + " of 10 answered";
        if (answers_ > 0) {
            line += ", a frame is told " + std::to_string(std::lround(late_ / (2.0 * answers_))) + " us late";
        }
        say(line);
        step_ = Step::listening;
        return;
    }
    is_open_ = true;
    if (!send(question_at_, QUESTION, id_, number_, {})) {
        close_question("no answer, because this board could not send the question");
    }
}

void RadioTrial::close_question(const std::string& how_it_went) {
    say("ping " + std::to_string(number_) + ": " + how_it_went);
    is_open_ = false;
    number_++;
    question_at_ += QUESTION_EVERY * last_air_;
}

void RadioTrial::stop_asking() {
    say("PING: stopped");
    is_open_ = false;
    step_ = Step::listening;
}
