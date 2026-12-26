#include "trial_player.h"

#include <SPI.h>

#include <map>

#include "buttons_trial/buttons_trial.h"
#include "played_arduino.h"
#include "played_board.h"
#include "radio_trial/radio_trial.h"
#include "screen_trial/screen_trial.h"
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

// From power-up on. `parts` are what `Trial` needs besides the board and the text. The serial port and the program take
// their turns, which they do at the same time on the board.
template <typename Trial, typename... Parts>
int play(const std::vector<std::string>& options, std::istream& events, Light* light,
         const std::function<void(PlayedBoard&, const Trial&)>& before_sleep, Parts&... parts) {
    SimulatedFlash no_flash("", 0);
    PlayedBoard board(no_flash);
    board.expect_trial();
    const std::string problem = board.read_options(options, events);
    if (!problem.empty()) return refuse(problem);
    play_arduino_on(board);
    board.power_on(light);
    PrintingText port(board);
    TrialText text(port);
    text.say(board.now(), "start: the power came on");
    Trial trial(board, parts..., text);
    while (!board.is_off()) {
        DeviceEvent event;
        while (board.take(event)) {
            const std::string bytes(event.bytes.begin(), event.bytes.end());
            text.receive(bytes.data(), bytes.size(), [&](const std::string& word) { trial.obey(word); });
        }
        trial.run();
        text.send_new();
        if (before_sleep) before_sleep(board, trial);
        if (!board.has_events()) board.sleep_until(trial.wake_at());
    }
    return board.problem().empty() ? 0 : refuse(board.problem());
}

int play_radio(const std::vector<std::string>& options, std::istream& events) {
    Light light;
    const auto set_air = [](PlayedBoard& board, const RadioTrial& trial) {
        board.set_air(trial.settings());  // of the other board
    };
    return play<RadioTrial>(options, events, &light, set_air, light);
}

int play_screen(const std::vector<std::string>& options, std::istream& events) {
    SPIClass bus;
    return play<ScreenTrial>(options, events, nullptr, nullptr, bus);
}

int play_buttons(const std::vector<std::string>& options, std::istream& events) {
    return play<ButtonsTrial>(options, events, nullptr, nullptr);
}

const std::map<std::string, int (*)(const std::vector<std::string>&, std::istream&)> TRIALS = {
    {"radio-trial", play_radio},
    {"screen-trial", play_screen},
    {"buttons-trial", play_buttons},
};

}  // namespace

bool is_trial(const std::string& name) {
    return TRIALS.count(name) > 0;
}

int play_trial(const std::string& name, const std::vector<std::string>& options, std::istream& events) {
    return TRIALS.at(name)(options, events);
}
