// What the trial programs have in common on the board: one task for the part under trial, and another one for the text,
// because a computer that does not read holds the serial port up.
#pragma once

#include <mutex>
#include <optional>

#include "board/board.h"
#include "board/tasks.h"
#include "board/terminal.h"
#include "board/watchdog.h"

// There is one object, and it must be global: its tasks never end.
template <typename Trial>
class TrialProgram {
public:
    // To be called once, in `setup`: begins `Trial(board, parts..., text)`. The task has the name of the part.
    template <typename... Parts>
    void start(const char* name, UBaseType_t priority, BaseType_t core, Parts&... parts) {
        begin_watchdog();
        port_.begin();
        board_.begin();
        text_.say(board_.now(), std::string("start: ") + start_reason());
        trial_.emplace(board_, parts..., text_);
        // In the other trials nothing happens for which a radio is woken.
        board_.set_radio_task(start_task(name, 8192, priority, core, [this] { run_trial(); }));
        start_task("text", 8192, FILES_PRIORITY, FILES_CORE, [this] { run_text(); });
    }

private:
    void run_trial() {
        int64_t wake;
        {
            const std::lock_guard<std::mutex> guard(lock_);
            trial_->run();
            wake = trial_->wake_at();
        }
        board_.rest(wake);
    }

    void run_text() {
        serve_terminal(port_, text_, [this](const std::string& word) {
            const std::lock_guard<std::mutex> guard(lock_);
            trial_->obey(word);
        });
        tell_alive();
        board_.rest(NEVER);
    }

    Board board_;
    UsbSerial port_;
    TrialText text_{port_};
    std::mutex lock_;  // for the trial
    std::optional<Trial> trial_;
};
