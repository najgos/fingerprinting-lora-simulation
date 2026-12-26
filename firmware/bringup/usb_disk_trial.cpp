// The trial program "usb-disk": the USB disk and the serial fallback on the real board, with the code the stations and
// the receiver will use. It needs only the XIAO ESP32S3. firmware/README.md tells what to try with it.
//
// It tells what happens on the serial port of the USB cable and with the green LED of the radio board, if that is
// there. The button B (BOOT) of the XIAO, or the word `start` on the serial port, starts a pretended measurement that
// writes a recording; the same button, or `finish`, ends it.
//
// GPIO21 is never an output: a button of the radio board can connect it to ground.
#include <Arduino.h>
#include <esp_heap_caps.h>
#include <esp_system.h>

#include <deque>
#include <optional>

#include "board/flash_files.h"
#include "board/led.h"
#include "board/tasks.h"
#include "board/usb_driver.h"
#include "usb_disk.h"

namespace {

constexpr int GREEN_LED = 48;
constexpr int BOOT_BUTTON = 0;  // to ground
constexpr uint32_t BUTTON_MS = 50;  // so long a press or release must last

constexpr size_t LOG_LINES = 100;
constexpr uint32_t ROW_MS = 100;
constexpr uint32_t ROWS_PER_CHECK = 50;  // of the free space

UsbSerial port;
Led led;
Partition partition;
FlashFiles files(partition, partition);
FlashFiles::Start started;
std::optional<Store> store;
std::deque<std::string> history;  // for a terminal that is opened later

void say(const std::string& text) {
    char time[16];
    snprintf(time, sizeof time, "%8.3f  ", millis() / 1000.0);
    history.push_back(time + text + "\r\n");
    if (history.size() > LOG_LINES) history.pop_front();
    port.send(history.back());
}

void show_history() {
    std::string text;
    for (const std::string& line : history) text += line;
    port.send(text);  // at once: a computer that does not read makes each call wait
}

std::string number(uint32_t value) {
    return std::to_string(value);
}

const char* reason_of(Status status) {
    switch (status) {
        case Status::interrupted: return "the computer was still copying. Copy the files once more";
        case Status::damaged_disk: return "the file system on the disk is damaged";
        case Status::no_space: return "there is not enough space";
        default: return "the flash could not be read or written";
    }
}

// Shows what the session does. The times are for the person who tries it.
class TrialUsb : public UsbDriver {
public:
    bool has_failed() const { return has_failed_; }

    void making_disk() override { busy_since_ = millis(); }
    void show_disk() override {
        has_failed_ = false;
        say("DISK VISIBLE, made in " + number(millis() - busy_since_) + " ms");
        UsbDriver::show_disk();
    }
    void hide_disk() override {
        UsbDriver::hide_disk();
        led.light();
        say("The disk is gone. Taking its changes over ...");
        busy_since_ = millis();
    }
    void hold_writes(bool held) override {
        UsbDriver::hold_writes(held);
        if (held) busy_since_ = millis();
    }
    void leave_bus() override {
        say("The computer has been silent for 3 s: the device leaves the USB");
        UsbDriver::leave_bus();
    }
    void join_bus() override {
        UsbDriver::join_bus();
        say("The device is on the USB again");
    }
    void saved(const std::vector<std::string>& kept) override {
        has_failed_ = false;
        say("SAVED, in " + number(millis() - busy_since_) + " ms");
        for (const std::string& name : kept) say("  NOT TAKEN OVER: " + name);
    }
    void failed(Status status) override {
        has_failed_ = true;
        say(std::string("NOT SAVED: ") + reason_of(status));
    }

    // Tells the session everything and lets its timers run.
    void run(DiskSession& session) {
        UsbEvent::Kind kind;
        int64_t time;
        uint32_t now = millis();
        while (take(kind, time)) {
            tell_person(kind);
            session.happened(kind, session_time(time));
            now = millis();
        }
        session.run(now);  // everything before `now` has been told
    }

private:
    void tell_person(UsbEvent::Kind kind) {
        switch (kind) {
            case UsbEvent::connected: say("Computer: has set the device up"); break;
            case UsbEvent::suspended: say("Computer: silent (asleep, restarted, or the cable is pulled)"); break;
            case UsbEvent::resumed: say("Computer: awake"); break;
            case UsbEvent::ejected: say("Computer: has ejected the disk"); break;
            case UsbEvent::written: break;
        }
    }

    uint32_t busy_since_ = 0;
    bool has_failed_ = false;
};

TrialUsb usb;
std::optional<DiskSession> session;  // none without PSRAM
std::optional<SerialFiles> serial_files;

// A recording as in docs/device-files.md, for the example plan there: 6 nodes, 2 frames per direction. The values are
// made up. Every row is in the flash before the next one.
class PretendedMeasurement {
public:
    bool is_running() const { return writer_ != nullptr; }

    void start() {
        if (is_running()) return;
        if (session && !session->start_measurement(millis())) {
            say("REFUSED: no measurement while the disk is visible. Eject it first");
            return;
        }
        rows_ = slowest_ = 0;
        Status status = open_new_file();
        const std::string head = "#lorasim-scan,1\n#site,32a93ba7\nnode,direction,station,seq,rssi_dbm,snr_db\n";
        if (status == Status::ok) status = writer_->write(head.data(), head.size());
        if (status == Status::ok) status = writer_->commit();
        if (status != Status::ok) {
            end(std::string("The measurement cannot begin: ") + reason_of(status));
            return;
        }
        next_row_ = millis();
        say("MEASUREMENT RUNNING, it writes " + name_);
    }

    void finish() {
        if (is_running()) end("MEASUREMENT FINISHED");
    }

    void run() {
        if (!is_running() || static_cast<int32_t>(millis() - next_row_) < 0) return;
        next_row_ += ROW_MS;
        int32_t free = 0;
        if (rows_ % ROWS_PER_CHECK == 0 && (store->free_blocks(free) != Status::ok || free < 2)) {
            end("MEASUREMENT FINISHED: the flash is full");
            return;
        }
        const std::string row = next_row();
        const uint32_t begin = millis();
        Status status = writer_->write(row.data(), row.size());
        if (status == Status::ok) status = writer_->commit();
        slowest_ = std::max<uint32_t>(slowest_, millis() - begin);
        if (status != Status::ok) end(std::string("MEASUREMENT FINISHED: ") + reason_of(status));
    }

private:
    Status open_new_file() {
        std::vector<FileInfo> found;
        const Status status = store->list(found);
        if (status != Status::ok) return status;
        int number = 1;
        const auto is_taken = [&](const FileInfo& file) { return same_name(file.name, name_); };
        do {
            char name[24];
            snprintf(name, sizeof name, "scan-%03d.csv", number++);
            name_ = name;
        } while (std::any_of(found.begin(), found.end(), is_taken));
        return store->append(name_, writer_);
    }

    std::string next_row() {
        const uint32_t in_measurement = rows_ % 10, measurement = rows_ / 10;
        rows_++;
        char row[48];
        const int start = snprintf(row, sizeof row, "%lu,%lu,", measurement / 4 % 6 + 1, measurement % 4 + 1);
        char* rest = row + start;
        const size_t space = sizeof row - start;
        if (in_measurement == 0) {
            snprintf(rest, space, "0,0,,\n");
        } else if (in_measurement == 9) {
            snprintf(rest, space, "0,2,,\n");
        } else {
            const uint32_t station = (in_measurement - 1) % 4 + 1, frame = (in_measurement - 1) / 4 + 1;
            snprintf(rest, space, "%lu,%lu,%ld.0,9.5\n", station, frame, -50L - static_cast<long>(rows_ % 40));
        }
        return row;
    }

    void end(const std::string& text) {
        writer_.reset();
        say(text + ". " + number(rows_) + " rows, the slowest took " + number(slowest_) + " ms");
        if (session) session->finish_measurement(millis());
    }

    std::unique_ptr<Writer> writer_;
    std::string name_;
    uint32_t rows_ = 0, slowest_ = 0, next_row_ = 0;
};

PretendedMeasurement measurement;

// --- the state -------------------------------------------------------------------------------------------------------

const char* reset_reason() {
    switch (esp_reset_reason()) {
        case ESP_RST_POWERON: return "the power came on";
        case ESP_RST_EXT:
        case ESP_RST_USB: return "a reset";
        case ESP_RST_SW: return "the program restarted itself";
        case ESP_RST_BROWNOUT: return "THE VOLTAGE WAS TOO LOW";
        case ESP_RST_PANIC: return "A FAULT IN THE PROGRAM";
        case ESP_RST_INT_WDT:
        case ESP_RST_TASK_WDT:
        case ESP_RST_WDT: return "THE PROGRAM HUNG";
        default: return "another one";
    }
}

void show_state() {
    say(std::string("Trial of the USB disk, built ") + __DATE__ + " " + __TIME__);
    say(std::string("Reason of the last start: ") + reset_reason());
    if (ESP.getPsramSize() == 0) {
        say("FAULT: THE PSRAM IS MISSING. There will be no USB disk; files go through the serial port only");
    } else {
        say("PSRAM: " + number(ESP.getPsramSize()) + " bytes, " + number(ESP.getFreePsram()) + " free");
        if (store && !session) say("FAULT: THE PSRAM IS TOO SMALL FOR THE DISK");
    }
    switch (started) {
        case FlashFiles::Start::ok: break;
        case FlashFiles::Start::formatted: say("The flash was formatted: it held no files of this program"); break;
        case FlashFiles::Start::no_partition:
            say("FAULT: THE PARTITION \"files\" IS MISSING. Flash the whole image at address 0");
            break;
        case FlashFiles::Start::unreadable:
            say("FAULT: THE FILES IN THE FLASH CANNOT BE READ. The word  format  deletes them and begins anew");
            break;
        case FlashFiles::Start::failed:
            say("FAULT: THE FLASH CANNOT BE READ OR WRITTEN. Unplug the board and plug it in again");
            break;
    }
    if (store) {
        std::vector<FileInfo> found;
        int32_t free = 0;
        const bool good = store->list(found) == Status::ok && store->free_blocks(free) == Status::ok;
        say("Flash for files: " + number(partition.size()) + " bytes, " +
            (good ? number(std::max<int32_t>(free, 0) * BLOCK_BYTES) + " free, " + number(found.size()) + " files"
                  : std::string("FAULT: IT CANNOT BE READ")));
        for (const FileInfo& file : found) say("  " + number(file.size) + "  " + file.name);
    }
    if (session) say(session->is_visible() ? "The disk is visible" : "The disk is not visible");
    say(measurement.is_running() ? "A measurement is running" : "No measurement is running");
    say("Memory: " + number(uxTaskGetStackHighWaterMark(nullptr)) + " bytes of the stack never used, " +
        number(heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT)) + " of the internal memory");
    say("Words: start, finish, state, log, help - each with Enter");
}

// Everything that needs the files.
void open_files() {
    store.emplace(files);
    const uint32_t size = partition.size() + DISK_EXTRA_BYTES;
    auto* image = static_cast<uint8_t*>(heap_caps_malloc(size, MALLOC_CAP_SPIRAM));
    if (image != nullptr) {
        usb.set_image(image, size);
        session.emplace(*store, usb, image, size);
    }
    serial_files.emplace(*store, port, session ? &*session : nullptr);
}

void show_led() {
    if (!store || !session || usb.has_failed()) {
        led.blink_fast();
    } else if (measurement.is_running()) {
        led.blink(3);
    } else if (!session->is_visible()) {
        led.blink(2);
    } else if (session->is_unsaved()) {
        led.light();
    } else {
        led.blink(1);
    }
}

// --- what the person does --------------------------------------------------------------------------------------------

void obey(const std::string& word) {
    if (word == "start" && store) {
        measurement.start();
    } else if (word == "finish") {
        measurement.finish();
    } else if (word == "state" || word == "help") {
        show_state();
    } else if (word == "log") {
        show_history();
    } else if (word == "format" && started == FlashFiles::Start::unreadable && !store) {
        started = files.format() ? FlashFiles::Start::formatted : FlashFiles::Start::failed;
        if (started == FlashFiles::Start::formatted) open_files();
        show_state();
    } else {
        say("Not possible: " + word);
    }
}

// Words between the requests of the serial fallback, which are lines that begin with @.
void read_words(const char* data, uint32_t size) {
    static std::string word;
    static bool in_request = false;
    for (const char c : std::string_view(data, size)) {
        if (c == '\r' || c == '\n') {
            if (!in_request && !word.empty()) {
                port.send("\r\n");
                obey(word);
            }
            word.clear();
            in_request = false;
        } else if (c == '@' || word.size() > 20) {
            in_request = true;  // or something else that is no word
        } else if (!in_request && c >= ' ' && c <= '~') {
            word += c;
            port.send(std::string(1, c));  // a terminal does not show by itself what is typed
        }
    }
}

void read_serial() {
    static bool was_open = false;
    const bool is_open = Serial;
    if (is_open && !was_open) show_history();
    was_open = is_open;
    static char data[1024];
    while (const uint32_t size = port.receive(data, sizeof data)) {
        if (serial_files) serial_files->receive(data, size, millis());
        read_words(data, size);
    }
}

void read_button() {
    static bool pressed = false;
    static uint32_t since = 0;
    const bool now_pressed = digitalRead(BOOT_BUTTON) == LOW;
    if (now_pressed == pressed) {
        since = millis();
    } else if (millis() - since >= BUTTON_MS) {
        pressed = now_pressed;
        if (pressed) obey(measurement.is_running() ? "finish" : "start");
    }
}

}  // namespace

void setup() {
    port.begin();
    led.begin(GREEN_LED);
    pinMode(BOOT_BUTTON, INPUT_PULLUP);
    started = files.start();
    if (started == FlashFiles::Start::ok || started == FlashFiles::Start::formatted) open_files();
    show_state();
}

void loop() {
    if (session) usb.run(*session);
    read_serial();
    read_button();
    if (store) measurement.run();
    show_led();
    tell_alive();
    delay(1);
}
