// A walk or refresh walk as the person sees it: its screens, its menu, and what the buttons do to the walk below.
#pragma once

#include "heard_stations.h"
#include "page.h"
#include "walk.h"

// From the moment the files are chosen to the return to the main menu: one walk at most. Everything else is as for
// `Walk`.
class WalkByHand : private WalkView {
public:
    struct Choice {
        bool is_refresh;
        bool has_other_period;  // the map has another one than the plan
        bool has_other_files;   // the person can choose others
    };

    // `files` must stay, and the memory of the map as long as this object exists.
    WalkByHand(Store& store, const WalkFiles& files, const Choice& choice, CycleClock& clock,
               const HeardStations& stations, PositionTask& task, uint32_t seed, ScreenKeeper& keeper);

    bool is_ready() const { return is_ready_; }  // before that nothing can be shown

    // When there is one, no other call may follow. It waits for the end of a calculation, because that uses the map.
    Exit exit() const { return walk_.needs_map() ? Exit::none : exit_; }

    uint32_t next_seed() const { return walk_.next_seed(); }  // for the walk after this one

    // Whether a message that is not urgent may come now.
    bool can_be_covered() const { return page_ == Page::before; }

    View view() const;
    void step(uint32_t page, int64_t steps);  // in the list of this page
    void act(const Action& action, int64_t now);  // `now`: when the button was pressed

    void received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact, Signal signal);
    void calculated(const Position& position, int64_t now);  // the update requested last
    int64_t wake_at() const;
    void run(int64_t now);

private:
    enum class Page : uint8_t { before, walk, menu, finish };
    enum class Line : uint8_t { skip, undo, finish, back };  // of the menu

    void show(const WalkNews& news) override;
    void tell_saved();
    void leave(Exit exit) { exit_ = exit; }
    void go_to(Page page);
    void press(Walk::Press press, uint32_t seen);
    void open_menu();
    void choose(uint32_t line);

    bool is_running() const { return has_begun_ && !walk_.is_ending() && !walk_.is_over(); }
    uint32_t points_left() const;
    // But `REFRESH` during the walk, beside its time.
    std::string title() const { return choice_.is_refresh ? "REFRESH WALK" : "WALK"; }

    void show_before(View& view) const;
    void show_walk(View& view) const;
    void show_position(Screen& screen) const;
    Point place_of(uint32_t checkpoint) const;
    void show_finish(View& view) const;

    const WalkFiles& files_;
    const Choice choice_;
    const CycleClock& clock_;
    const HeardStations& stations_;
    ScreenKeeper& keeper_;

    Page page_ = Page::before;
    uint32_t page_number_;
    Exit exit_ = Exit::none;
    int64_t now_ = 0;  // of the latest call

    bool is_ready_ = false;
    uint32_t room_ = 0;  // s, so long a walk has room
    bool is_other_site_ = false;
    bool has_begun_ = false;
    std::optional<WalkNews> position_;  // the latest one
    std::string note_;                  // what the latest press did
    int64_t note_until_ = 0;
    std::vector<Text> remarks_;  // about the end of the walk

    std::vector<Line> lines_;  // of the menu
    List menu_;
    uint32_t skipped_ = 0, undone_ = 0;  // the checkpoints that its lines name

    Walk walk_;
};
