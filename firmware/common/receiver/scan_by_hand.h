// The scan as the person sees it: its screens, its menu, and what the buttons do to the scan below.
#pragma once

#include "heard_stations.h"
#include "page.h"
#include "scan.h"

// From the moment the plan is chosen to the return to the main menu. Everything else is as for `Scan`.
class ScanByHand : private ScanView {
public:
    // `plan_name`: the file of `plan`. `has_other_plans`: the person can choose another one.
    ScanByHand(Store& store, const std::string& plan_name, const Plan& plan, CycleClock& clock,
               const HeardStations& stations, bool has_other_plans, ScreenKeeper& keeper);

    bool is_ready() const { return scan_.is_ready(); }  // the recordings are read; before that nothing can be shown
    Exit exit() const { return exit_; }                 // when there is one, no other call may follow

    // Whether a message that is not urgent may come now.
    bool can_be_covered() const { return page_ == Page::before || (page_ == Page::scan && phase_ == Phase::ready); }

    View view() const;
    void step(uint32_t page, int64_t steps);  // in the list of this page
    void act(const Action& action);

    void received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact, Signal signal) {
        scan_.received(end, bytes, size, intact, signal);
    }
    int64_t wake_at() const;
    void run(int64_t now) { scan_.run(now); }

private:
    enum class Page : uint8_t { before, scan, menu, repeat, finish };
    enum class Phase : uint8_t { ready, starting, measuring, finished };  // of the scan, as last told by it

    void show(const ScanNews& news) override;
    bool read_place();
    void go_to(Page page);
    void leave(Exit exit);
    void open_menu(Measurement seen);
    void choose(uint32_t line);

    void show_before(View& view) const;
    void show_scan(View& view) const;
    void show_ready(Screen& screen) const;
    void show_measuring(Screen& screen) const;
    void show_finished(Screen& screen) const;
    void show_menu(View& view) const;
    void show_repeat(View& view) const;
    void show_finish(View& view) const;

    Store& store_;
    const std::string plan_name_;
    const Plan& plan_;
    const CycleClock& clock_;
    const HeardStations& stations_;
    const bool has_other_plans_;
    ScreenKeeper& keeper_;

    Page page_ = Page::before;
    uint32_t page_number_;
    Exit exit_ = Exit::none;

    Phase phase_ = Phase::ready;
    Measurement measurement_{};  // unless the scan is finished
    Point place_{};              // of its node
    uint32_t fitting_ = 0;
    std::vector<Measurement> skipped_;  // the first ones of a finished scan
    uint32_t skipped_count_ = 0;

    enum class Line : uint8_t { skip_direction, skip_node, repeat, go_to_next, finish, back };
    std::vector<Line> lines_;  // of the menu
    List menu_;
    Measurement named_{};       // by the menu; node 0 for none
    uint32_t repeat_ = 0;       // in the order of the plan, from 0

    Scan scan_;  // the last one: it may tell news as soon as it exists
};
