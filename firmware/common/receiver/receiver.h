// The whole receiver but its hardware: what the person sees and what the three buttons do, from power-up on. The main
// menu, the choice of the files, information and messages are here; the scan, the walks and the USB disk have classes
// of their own.
#pragma once

#include "heard_stations.h"
#include "page.h"
#include "scan_by_hand.h"
#include "site_files.h"
#include "usb_disk_by_hand.h"
#include "walk_by_hand.h"

class Display {
public:
    virtual ~Display() = default;

    // Shows this instead of what was there, and never waits for that. When the person sees the whole screen,
    // `Receiver::appeared` must be called with its number, at once or later, unless another screen has come before.
    virtual void show(const Screen& screen, uint32_t number) = 0;
};

// One block, placed for floats. It holds the map, and at other times the image of the USB disk.
struct ReceiverMemory {
    void* bytes;
    uint32_t map_bytes;   // so much of it for a map, see `read_map`
    uint32_t disk_bytes;  // and so much for the disk
};

// Never waits and never reads a clock. Every time is in microseconds of the receiver's own clock, since power-up. The
// flash is used within these calls, and one of them may take seconds then.
//
// What the board does, in a loop: it passes on everything that has happened in the meantime, in its order, with the
// time at which it happened: frames, contacts of the buttons, the USB, positions. Then it calls `run` when `wake_at()`
// has come. The radio goes on receiving during all calls.
//
// A press counts for what the screen showed at its first contact, however late the receiver comes to it.
class Receiver : private ScreenKeeper {
public:
    // Walk number n since power-up has the random numbers of `seed` + n - 1.
    Receiver(Store& store, Display& display, PositionTask& task, DiskDriver& usb, SerialPort& port,
             const ReceiverMemory& memory, uint32_t seed);
    Receiver(const Receiver&) = delete;
    Receiver& operator=(const Receiver&) = delete;

    // First of all: opens the main menu, with this voltage of the receiver.
    void begin(uint16_t millivolts);

    // `end`: when the frame was completely received. `intact`: its checksum is right.
    void received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact, Signal signal);
    void changed(Button button, bool is_low, int64_t time);  // the pin of a button, also while it bounces
    void radio_changed(bool works, int64_t time);            // the chip; at first it does
    void happened(UsbEvent::Kind kind, int64_t time);        // what the board must report: see `DiskSession`
    void wrote(const std::string& bytes, int64_t time);      // the computer, to the serial port
    void calculated(const Position& position, int64_t now);  // what `task` was asked for last
    void appeared(uint32_t number, int64_t time);            // a screen, see `Display`

    // Of the receiver. `is_sure`: it is no short dip, so a low one is to be told.
    void measured_battery(uint16_t millivolts, bool is_sure, int64_t now);

    // What the radio must listen with, from this call on. Without a value it need not listen.
    std::optional<RadioSettings> radio() const;

    int64_t wake_at() const;  // may be another moment after every call
    void run(int64_t now);

private:
    enum class Activity : uint8_t { scan, refresh_walk, walk };  // in the order of the main menu
    enum class Page : uint8_t { main_menu, files, information };  // while there is no scan or walk

    struct Shown {  // a screen and since when the person sees it, NEVER when that is still to come
        uint32_t number;
        int64_t since = NEVER;
        int64_t accepts_from = NEVER;  // earlier presses do not count
        uint32_t message;
        Action actions[BUTTONS];
    };
    struct WaitingMessage {
        uint32_t number;
        Message message;
    };

    uint32_t new_page() override { return ++last_page_; }
    void show_now() override;
    void tell(const Message& message) override;
    void drop_disk_messages() override;

    void forget_before(int64_t time);
    void update();
    void act(const Action& action);
    void step(uint32_t page, int64_t steps);

    // The scan or walk, from the screen before it begins to its end.
    bool has_activity() const { return scan_ || walk_; }
    bool is_activity_ready() const { return scan_ ? scan_->is_ready() : walk_ && walk_->is_ready(); }
    int64_t activity_wake_at() const;
    void run_activity(int64_t now);
    void leave_when_over();

    template <typename Work>
    void with_disk(const Work& work);
    bool is_free_for_disk() const;

    void open_main_menu();
    void ask_free();
    void choose_in_main_menu(uint32_t line);
    void open_information();
    void describe_plan(Screen& screen);

    // The files of the activity: each kind it needs is taken or chosen, in the order plan, map, route.
    void choose_files();
    void go_on_with(uint8_t kind);
    void open_files(FileKind kind);
    std::vector<std::string> lines_of(FileKind kind) const;
    void choose_file(uint32_t line);
    bool take(FileKind kind, const std::string& name);
    std::string read(FileKind kind, OpenFile& file);
    void refuse(FileKind kind, const std::string& name, const std::string& reason);
    void open_activity();
    bool needs(FileKind kind) const;
    bool is_choice(FileKind kind) const { return files_.of(kind).size() > 1 || kind != FileKind::plan; }
    std::string activity_title() const;

    View view() const;
    View message_view(const Message& message, uint32_t number) const;
    View warning_view() const;
    View page_view() const;
    bool shows_warning() const;
    bool is_weak(uint8_t device) const { return weak_[device] != 0; }

    Store& store_;
    Display& display_;
    PositionTask& task_;
    const ReceiverMemory memory_;
    uint32_t seed_;  // of the next walk
    UsbDiskByHand disk_;

    int64_t now_ = 0;  // of the latest call
    Buttons buttons_;
    Action held_;  // the step that repeats
    uint32_t last_page_ = 0;
    std::vector<Shown> shown_;  // the screens that a press may still count for, the present one last
    uint32_t last_shown_ = 0;   // its number
    std::string shown_text_;    // of the present one

    // Messages. The first one covers the page that comes after it.
    std::vector<WaitingMessage> messages_;
    bool has_radio_warning_ = false;  // to come or on the screen
    uint16_t millivolts_ = 0;
    static constexpr uint8_t DEVICES = 1 + STATIONS;  // the receiver, then the stations
    uint16_t weak_[DEVICES]{};     // the voltage of a weak battery, to be reported or reported
    uint8_t reported_ = 0;         // one bit for each

    // The pages of this class.
    Page page_ = Page::main_menu;
    uint32_t page_number_ = 0;
    bool is_reading_ = false;  // files, before the next page can come
    List list_;
    uint32_t main_line_ = 0;  // chosen last in the main menu
    std::string free_;        // `5.9 MB`
    uint32_t changes_ = 0;    // of the store, when it was asked for `free_`
    std::vector<Text> information_;
    bool shows_batteries_ = false;  // the second page of the information

    // Files.
    Activity activity_ = Activity::scan;
    SiteFiles files_;
    FileKind kind_ = FileKind::plan;                // of the list on the screen
    bool asked_[FILE_KINDS]{};                      // its list was shown on the way to this activity
    std::optional<std::string> latest_[FILE_KINDS];  // chosen since power-up; empty for `no map` and `no route`
    bool has_plan_ = false;
    Plan plan_{};
    std::string plan_name_;  // its file
    WalkFiles walk_files_{};

    // The time of the cycles goes on from one activity to the next, as long as the stations are the same.
    std::optional<CycleClock> clock_;
    uint32_t clock_site_ = 0, clock_period_ = 0;
    HeardStations stations_;
    uint32_t site_ = 0;  // whose stations are heard
    std::optional<ScanByHand> scan_;
    std::optional<WalkByHand> walk_;
};
