#include "trial_player.h"

#include "played_board.h"
#include "radio_trial/radio_trial.h"
#include "site_commands.h"
#include "trial_text.h"

namespace {

// Prints each line without its time. What a terminal shows of the words that are typed is left out.
class PrintingText : public SerialPort {
public:
    explicit PrintingText(PlayedBoard& board) : board_(board) {}

    void send(const std::string& bytes) override {
        for (size_t start = 0, end; (end = bytes.find("\r\n", start)) != std::string::npos; start = end + 2) {
            const size_t behind_time = bytes.find("  ", bytes.find('.', start));
            if (behind_time < end) board_.say("text " + bytes.substr(behind_time + 2, end - behind_time - 2));
        }
    }

private:
    PlayedBoard& board_;
};

// The serial port and the program take their turns, which they do at the same time on the board.
template <typename Trial>
int play(PlayedBoard& board, TrialText& text, Trial& trial, const std::function<void()>& before_sleep) {
    while (!board.is_off()) {
        DeviceEvent event;
        while (board.take(event)) {
            const std::string bytes(event.bytes.begin(), event.bytes.end());
            text.receive(bytes.data(), bytes.size(), [&](const std::string& word) { trial.obey(word); });
        }
        trial.run();
        text.send_new();
        before_sleep();
        if (!board.has_events()) board.sleep_until(trial.wake_at());
    }
    return board.problem().empty() ? 0 : refuse(board.problem());
}

}  // namespace

int play_radio_trial(const std::vector<std::string>& options, std::istream& events) {
    SimulatedFlash no_flash("", 0);
    PlayedBoard board(no_flash);
    board.expect_trial();
    const std::string problem = board.read_options(options, events);
    if (!problem.empty()) return refuse(problem);
    Light light;
    board.power_on(&light);
    PrintingText port(board);
    TrialText text(port);
    text.say(board.now(), "start: the power came on");
    RadioTrial trial(board, light, text);
    return play(board, text, trial, [&] { board.set_air(trial.settings()); });  // of the other board
}
