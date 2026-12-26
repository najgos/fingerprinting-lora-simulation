// The trial of the radio, without the hardware: does the chip answer, does its clock run, does it send? Two boards with
// it can ask each other how well they hear, and how much too late the chip tells that a frame has arrived.
#pragma once

#include <deque>

#include "light.h"
#include "radio.h"
#include "trial_text.h"

// It begins with the test, which ends with a line `RESULT: ...`. After a good one it listens and answers other boards.
// All calls come from one task, or under one lock.
class RadioTrial {
public:
    RadioTrial(Hardware& hardware, Light& light, TrialText& text);

    void obey(const std::string& word);
    void run();  // to be called at `wake_at()`, after each word, and whenever the interrupt pin has risen
    int64_t wake_at() const;

    RadioSettings settings() const;

private:
    enum class Step : uint8_t { clocks, sending, listening, asking, failed };
    enum class Start : uint8_t { waiting, good, failed };
    static constexpr int VOLTAGES = 2;

    void say(const std::string& line);
    bool is_testing() const { return step_ == Step::clocks || step_ == Step::sending; }

    void begin_test();
    void set_up(float clock_supply);
    Start look_at_start();
    void try_clock();
    void judge_clocks();
    void try_sending();
    void judge_sending(Start start);
    void finish(const std::string& fault);  // empty when everything works

    void received(const ReceivedFrame& frame);
    void answer(const ReceivedFrame& question);
    void watch_radio();

    void begin_asking();
    void ask();
    int64_t question_due() const;
    void stop_asking();
    void close_question(const std::string& how_it_went);
    bool send(int64_t start, uint8_t kind, uint16_t id, uint8_t number, Signal heard);

    Hardware& hardware_;
    Light& light_;
    TrialText& text_;
    Radio radio_;
    Step step_ = Step::clocks;
    uint8_t spreading_factor_;
    std::deque<std::string> later_;  // the words that came during a test

    // The test. A start is good when the chip still listens after a while.
    uint32_t starts_ = 0;          // of the radio, before the present settings
    uint32_t start_ = 0;           // the latest one after which the chip listened
    int64_t good_at_ = NEVER;      // when that one is good
    bool is_answer_told_ = false;  // that of the chip
    int voltage_ = 0;              // the one that is tried
    bool has_clock_[VOLTAGES] = {};
    RadioFault faults_[VOLTAGES] = {};  // of the last start with each
    int frames_ = 0, ends_ = 0;    // sent, and those whose end was told
    bool is_frame_out_ = false;

    int64_t last_start_ = 0, last_air_ = 0;  // of the latest own frame
    int64_t answers_from_ = 0;               // before that an answer would be too much sending

    // The questions. Each has its place in time, whether answers come or not.
    uint16_t id_ = 0;  // of these ten
    int number_ = 0;   // of the present one, from 1
    int64_t question_at_ = 0;
    bool is_open_ = false;  // it is asked, and the answer may still come
    int answers_ = 0;
    int64_t late_ = 0;  // the sum of all: twice what is looked for
    bool is_other_told_ = false;

    bool is_down_ = false;  // the radio, after a good test
};
