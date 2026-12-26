// For the emulator: the receiver as it is, with four played stations, and a person who reads its screen and presses its
// buttons: a whole scan, then a walk along the route. For each press a line `person SECONDS BUTTON` goes to UART0, and
// at the end `person SECONDS done`.
#include <Arduino.h>
#include <esp_heap_caps.h>

#include <cmath>

#include "../../receiver/receiver_program.h"
#include "board/watchdog.h"
#include "chip_board.h"
#include "device_files.h"
#include "pins.h"

namespace {

constexpr int BUTTON_PINS[] = {pins::BUTTON_UP, pins::BUTTON_MIDDLE, pins::BUTTON_DOWN};  // as in `Screen::buttons`
constexpr int64_t PATIENCE_US = 60'000'000;  // of the person who waits for a screen
constexpr uint32_t LOOK_MS = 20, THINK_MS = 300, HOLD_MS = 100;
constexpr uint32_t READ_MS = 1000;  // a message: so long it cannot be closed
constexpr float SPEED = 0.8;  // m/s
constexpr uint32_t MAP_BYTES = 256 * 1024;  // in the memory: enough for a small map

struct Spot {
    float x, y;  // m
};

Plan plan;
Map area_map;
std::vector<Spot> route;

std::mutex lock;  // for what several tasks use
Screen screen;    // what the person sees
Spot from, to;    // where the person is: on the way between the two, or already there
int64_t leaves = 0, arrives = 0;

std::optional<Air> air;
std::optional<ChipBoard> board;

// --- the world -------------------------------------------------------------------------------------------------------

Spot spot_at(int64_t time) {
    const std::lock_guard<std::mutex> guard(lock);
    if (time >= arrives) return to;
    const float part = std::max<float>(time - leaves, 0) / (arrives - leaves);
    return {from.x + part * (to.x - from.x), from.y + part * (to.y - from.y)};
}

// What the map says for this place, half a dB up or down.
Signal strength(uint8_t station, int64_t time) {
    const Spot spot = spot_at(time);
    const MapHeader& header = area_map.header;
    const uint32_t column = std::min<uint32_t>(spot.x / header.width * header.nx, header.nx - 1);
    const uint32_t row = std::min<uint32_t>(spot.y / header.height * header.ny, header.ny - 1);
    const int16_t rssi = area_map.rssi[(station - 1) * area_map.cells() + row * header.nx + column];
    return {static_cast<uint8_t>(rssi / -50 + time / 1000 % 3 - 1), 40};
}

void go_to(const Spot& spot, float speed) {
    const Spot here = spot_at(board->now());
    const std::lock_guard<std::mutex> guard(lock);
    from = here;
    to = spot;
    leaves = arrives = board->now();
    if (speed > 0) arrives += 1e6f * std::hypot(to.x - from.x, to.y - from.y) / speed;
}

// --- the person ------------------------------------------------------------------------------------------------------

Screen look() {
    const std::lock_guard<std::mutex> guard(lock);
    return screen;
}

std::string seconds() {
    char text[16];
    snprintf(text, sizeof text, "%.1f", board->now() / 1e6);
    return text;
}

// The first of `texts` that begins like this, without that part.
std::optional<std::string> find(const Screen& seen, const std::string& begin) {
    for (const Text& text : seen.texts) {
        if (text.text.rfind(begin, 0) == 0) return text.text.substr(begin.size());
    }
    return std::nullopt;
}

template <typename Condition>
Screen wait_until(const std::string& what, const Condition& condition) {
    const int64_t end = board->now() + PATIENCE_US;
    for (;;) {
        Screen seen = look();
        if (condition(seen)) return seen;
        if (board->now() > end) {
            say(("sees " + text_form(seen)).substr(0, 124));
            give_up("waited too long for " + what);
        }
        vTaskDelay(pdMS_TO_TICKS(LOOK_MS));
    }
}

int button_of(const Screen& seen, const std::string& label) {
    const auto place = std::find(std::begin(seen.buttons), std::end(seen.buttons), label);
    return place == std::end(seen.buttons) ? -1 : BUTTON_PINS[place - std::begin(seen.buttons)];
}

Screen wait_for_button(const std::string& label) {
    return wait_until(label, [&](const Screen& seen) { return button_of(seen, label) >= 0; });
}

// Waits until a button has this label, thinks for a moment, and presses it.
void press(const std::string& label) {
    wait_for_button(label);
    vTaskDelay(pdMS_TO_TICKS(THINK_MS));
    const int pin = button_of(wait_for_button(label), label);
    say("person " + seconds() + " " + label);
    board->move_button(pin, true);
    vTaskDelay(pdMS_TO_TICKS(HOLD_MS));
    board->move_button(pin, false);
}

// A line of the list on the screen: the lines before it are passed with `down`.
void choose(const std::string& line) {
    const auto chosen = [](const Screen& seen) {
        const auto is_chosen = [](const Text& text) { return text.form == Form::chosen; };
        const auto text = std::find_if(seen.texts.begin(), seen.texts.end(), is_chosen);
        return text == seen.texts.end() ? std::string() : text->text;
    };
    for (;;) {
        const std::string now = chosen(wait_for_button("choose"));
        if (now == line) break;
        press("down");
        wait_until("another line than " + now, [&](const Screen& seen) { return chosen(seen) != now; });
    }
    press("choose");
}

void wait_for_title(const std::string& title) {
    wait_until(title, [&](const Screen& seen) { return seen.title == title; });
}

void scan() {
    choose("Scan");
    press("start");
    for (uint32_t i = 0; i < 4 * plan.nodes; i++) {
        const Screen ready = wait_for_button("START measuring");
        go_to({std::stof(find(ready, "x ").value_or("0")), std::stof(find(ready, "y ").value_or("0"))}, 0);
        press("START measuring");
        wait_until("a measurement", [](const Screen& seen) { return find(seen, "STAND STILL").has_value(); });
    }
    wait_until("ALL MEASURED", [](const Screen& seen) { return find(seen, "ALL MEASURED").has_value(); });
    press("menu");
    choose("Finish scan");
    press("yes, finish");
    wait_for_title("RECEIVER");
}

void walk() {
    go_to(route[0], 0);
    choose("Walk");
    press("start");
    for (size_t i = 0; i < route.size(); i++) {
        go_to(route[i], i == 0 ? 0 : SPEED);
        while (board->now() < arrives) vTaskDelay(pdMS_TO_TICKS(LOOK_MS));
        press("CHECKPOINT " + std::to_string(i + 1));
    }
    wait_until("ROUTE FINISHED", [](const Screen& seen) { return find(seen, "ROUTE FINISHED").has_value(); });
    press("menu");
    choose("Finish walk");
    press("yes, finish");
    wait_until("SAVED", [](const Screen& seen) { return find(seen, "SAVED").has_value(); });
    vTaskDelay(pdMS_TO_TICKS(READ_MS));
    press("ok");
    wait_for_title("RECEIVER");
}

void read_files() {
    DeviceFiles files;
    files.read("plan.csv", [](OpenFile& file) { return read_plan(file, plan); });
    void* const memory = heap_caps_malloc(MAP_BYTES, MALLOC_CAP_SPIRAM);
    files.read("map.bin", [&](OpenFile& file) {
        return read_map(file, plan.site, memory, MAP_BYTES, area_map);
    });
    files.read("route.csv", [](OpenFile& file) {
        Route read;
        std::string problem = read.read(file, plan.site);
        for (uint32_t point = 1; problem.empty() && point <= read.points(); point++) {
            const std::string place(read.place(point));
            route.push_back({std::stof(place), std::stof(place.substr(place.find(',') + 1))});
        }
        return problem;
    });
}

}  // namespace

void setup() {
    begin_watchdog();
    read_files();
    air.emplace(plan, 0, strength);
    board.emplace(*air, [](const std::vector<uint8_t>&) {});
    board->begin();
    start_receiver(*board, [](const Screen& whole) {
        const std::lock_guard<std::mutex> guard(lock);
        screen = whole;
    });
}

void loop() {
    scan();
    walk();
    const std::string done = "person " + seconds() + " done";
    for (;;) {  // again and again: another message can get into a line
        say(done);
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}
