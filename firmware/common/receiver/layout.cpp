#include "layout.h"

#include <algorithm>
#include <climits>
#include <cstdio>
#include <cstdlib>

#include "heard_stations.h"

namespace {

constexpr Color rgb(uint8_t red, uint8_t green, uint8_t blue) {
    return (red >> 3) << 11 | (green >> 2) << 5 | blue >> 3;
}

// Every text has a contrast of at least 4.5 against its background, by the formula of WCAG; only a button without use
// has less.
constexpr Color BLACK = 0, WHITE = rgb(255, 255, 255), BAR = rgb(30, 50, 90), CHOSEN = rgb(0, 90, 200);
constexpr Color QUIET = rgb(165, 168, 176), OFF = rgb(74, 84, 104), OUTLINE = rgb(150, 150, 156);
constexpr Color GOOD = rgb(60, 230, 90), ATTENTION = rgb(255, 210, 0), BAD = rgb(255, 80, 60);
constexpr Color BAD_ON_BAR = rgb(255, 112, 96), BLUE = rgb(75, 155, 255), WAY = rgb(176, 144, 0);

constexpr uint8_t NORMAL = 2, HEADLINE = 3, LARGE_HEADLINE = 4, SMALLEST_NUMBER = 3, LARGEST_NUMBER = 6;  // sizes
constexpr int ROW = 8 * NORMAL, LINE = ROW + 4, STATION_ROW = ROW + 1, NARROW_GAP = 2;
constexpr int TOP_BAR = 22, BUTTON_ROW = 18, BOTTOM_BAR = 3 * BUTTON_ROW + 2;
constexpr int TOP = TOP_BAR, BOTTOM = SCREEN_HEIGHT - BOTTOM_BAR - 1;  // all between the bars
constexpr int LEFT = 7, MIDDLE = 132;  // where the two columns begin
constexpr int BAR_HEIGHT = 12;         // of the progress

constexpr int LEFT_OF_PICTURE = 132, RIGHT_OF_PICTURE = 84;  // the width of the column beside it
constexpr int ARROW_MARGIN = Layout::ARROW_END + 1, DOT_MARGIN = Layout::DOT_REACH + 2;
constexpr int NUMBER_X = 11, NUMBER_Y = 13;  // from a station to the middle of its number in the picture
constexpr int CHECKPOINT_REACH = 2, NEXT_REACH = 3;  // of the marks
constexpr int NUMBER_GAP = 2, NUMBER_AWAY = 16;  // from a mark to the number of a checkpoint, at least and at most

int width_of(size_t characters, uint8_t size) {
    return characters * 6 * size;
}

Color color_of(Tone tone) {
    switch (tone) {
        case Tone::plain: return WHITE;
        case Tone::quiet: return QUIET;
        case Tone::good: return GOOD;
        case Tone::attention: return ATTENTION;
        case Tone::bad: break;
    }
    return BAD;
}

bool is_apart(const Box& a, const Box& b) {
    return a.x1 < b.x0 || b.x1 < a.x0 || a.y1 < b.y0 || b.y1 < a.y0;
}

bool is_inside(const Box& inner, const Box& outer) {
    return inner.x0 >= outer.x0 && inner.y0 >= outer.y0 && inner.x1 <= outer.x1 && inner.y1 <= outer.y1;
}

// Builds the layout from top to bottom. A part is a row, or all texts that stand in columns. The stations stand below
// all parts, always in the same place.
class Arranger {
public:
    explicit Arranger(const Screen& screen) : screen_(screen) {}

    Layout arrange() {
        place_bars();
        find_parts();
        place_parts();
        return std::move(layout_);
    }

private:
    struct Part {
        size_t first, end;  // texts
        bool is_in_columns;
    };

    // --- the bars ---

    void place_bars() {
        box({0, 0, SCREEN_WIDTH - 1, TOP_BAR - 1}, BAR);
        box({0, BOTTOM + 1, SCREEN_WIDTH - 1, SCREEN_HEIGHT - 1}, BAR);
        const std::string voltage = ::voltage(screen_.battery);
        const int voltage_x = SCREEN_WIDTH - width_of(voltage.size(), NORMAL);
        text({3, 3}, NORMAL, WHITE, screen_.title, BAR);
        text({voltage_x, 3}, NORMAL, screen_.battery < WEAK_BATTERY ? BAD_ON_BAR : QUIET, voltage, BAR);

        // The time of a walk, if it has room between them.
        constexpr int SPACE = 9;
        for (const Text& time : screen_.texts) {
            if (time.form != Form::time) continue;
            const int from = 3 + width_of(screen_.title.size(), NORMAL) + SPACE, to = voltage_x - SPACE;
            const int spare = to - from - width_of(time.text.size(), NORMAL);
            if (spare < 0) continue;
            text({from + spare / 2, 3}, NORMAL, WHITE, time.text, BAR);
            time_in_bar_ = &time;
        }

        for (uint8_t i = 0; i < 3; i++) {
            const int y = BOTTOM + 2 + i * BUTTON_ROW;
            const bool has_use = screen_.buttons[i] != "-";
            text({20, y}, NORMAL, has_use ? WHITE : OFF, screen_.buttons[i], BAR);
            layout_.signs[i] = {9, y + 7};
            layout_.sign_colors[i] = has_use ? ATTENTION : OFF;
        }
    }

    // --- how much room every part needs ---

    void find_parts() {
        const std::vector<Text>& texts = screen_.texts;
        for (size_t i = 0; i < texts.size(); i++) {
            const Text& text = texts[i];
            if (&text == time_in_bar_) continue;
            if (text.form == Form::station) {
                stations_.push_back(&text);
                continue;
            }
            const bool in_columns = text.column != Column::whole;
            const bool goes_on = !parts_.empty() && parts_.back().end == i &&
                                 (in_columns ? parts_.back().is_in_columns : text.is_beside);
            if (goes_on) parts_.back().end++;
            else parts_.push_back({i, i + 1, in_columns});
        }
    }

    uint8_t headline_size(const Text& headline) const {
        const auto is_headline = [](const Text& text) { return text.form == Form::large; };
        const bool is_only_one = std::count_if(screen_.texts.begin(), screen_.texts.end(), is_headline) == 1;
        const bool has_room = width_of(headline.text.size(), LARGE_HEADLINE) <= SCREEN_WIDTH - 2 * LEFT;
        return screen_.is_centred && is_only_one && has_room ? LARGE_HEADLINE : HEADLINE;
    }

    int height_of(const Text& text) const {
        switch (text.form) {
            case Form::large: return 8 * headline_size(text);
            case Form::value: return ROW + NARROW_GAP + 8 * number_size_;
            case Form::side_value: return 8 * HEADLINE;
            case Form::line:
            case Form::chosen: return LINE;
            case Form::progress: return BAR_HEIGHT + 4 + ROW + NARROW_GAP + ROW;
            case Form::normal:
            case Form::station:
            case Form::time: break;
        }
        return ROW;
    }

    int height_of(const Part& part) const {
        int heights[2] = {0, 0};  // of the columns
        for (size_t i = part.first; i < part.end; i++) {
            const Text& text = screen_.texts[i];
            if (!part.is_in_columns && text.is_beside && has_room_beside(i)) continue;
            int& height = heights[text.column == Column::right ? 1 : 0];
            height += height_of(text) + (height > 0 ? NARROW_GAP : 0);
        }
        return std::max(heights[0], heights[1]);
    }

    // Whether this text fits behind the one before it.
    bool has_room_beside(size_t i) const {
        const Text &before = screen_.texts[i - 1], &text = screen_.texts[i];
        return width_of(before.text.size() + 1 + text.text.size(), NORMAL) <= SCREEN_WIDTH - LEFT;
    }

    // --- from top to bottom ---

    void place_parts() {
        const int bottom = stations_.empty() ? BOTTOM : BOTTOM - 2 * STATION_ROW - 1;
        const bool has_list = std::any_of(screen_.texts.begin(), screen_.texts.end(),
                                          [](const Text& text) { return text.form == Form::chosen; });
        const int count = parts_.size() + screen_.spare_rows;
        const int room = bottom - TOP + 1;
        int spare = 0;
        for (number_size_ = LARGEST_NUMBER;; number_size_--) {  // the largest numbers that leave a gap at every part
            spare = room - screen_.spare_rows * ROW;
            for (const Part& part : parts_) spare -= height_of(part);
            if (spare >= count * NARROW_GAP || number_size_ == SMALLEST_NUMBER) break;
        }
        const bool has_walk_picture = screen_.picture && screen_.picture->facing == 0;  // every pixel for the picture
        const int largest_gap = screen_.is_centred ? 12 : has_walk_picture ? NARROW_GAP : has_list ? 4 : 7;
        const int gaps = screen_.is_centred ? count + 1 : std::max(count, 1);
        const int gap = std::min(largest_gap, spare / gaps);
        const bool has_columns = std::any_of(parts_.begin(), parts_.end(),
                                             [](const Part& part) { return part.is_in_columns; });
        spare -= gap * count;  // what is left below
        int y = TOP + (screen_.is_centred ? (spare + gap) / 2 : has_columns ? gap : gap + std::min(spare / 2, 6));
        for (const Part& part : parts_) {
            int height = height_of(part);
            if (part.is_in_columns && screen_.picture) height += spare;  // the picture takes what is left
            if (part.is_in_columns) place_columns(part, y, height);
            else place_row(part, y);
            y += height + gap;
        }
        for (size_t i = 0; i < stations_.size(); i++) {
            const int row = bottom + 2 + i / 2 * STATION_ROW;
            place_station(*stations_[i], {i % 2 == 0 ? LEFT : MIDDLE, row});
        }
    }

    void place_row(const Part& part, int y) {
        const Text& first = screen_.texts[part.first];
        const uint8_t size = first.form == Form::large ? headline_size(first) : NORMAL;
        const int width = width_of(first.text.size(), size);
        const bool is_centred = screen_.is_centred || first.form == Form::large;
        const int x = is_centred ? (SCREEN_WIDTH - width) / 2 : LEFT;
        Color background = BLACK;
        if (first.form == Form::chosen) {
            background = CHOSEN;
            box({0, y, SCREEN_WIDTH - 1, y + LINE - 1}, CHOSEN);
        }
        if (first.form == Form::progress) {
            place_progress(first, y);
            y += BAR_HEIGHT + 4;
        }
        if (first.form == Form::chosen || first.form == Form::line) y += (LINE - ROW) / 2;
        text({x, y}, size, color_of(first.tone), first.text, background);
        for (size_t i = part.first + 1; i < part.end; i++) {
            const Text& next = screen_.texts[i];
            const int next_width = width_of(next.text.size(), NORMAL);
            const int end_before = LEFT + width_of(screen_.texts[i - 1].text.size(), NORMAL);
            // In the second column, or a little behind the text before it when that is longer.
            int next_x = std::max(std::min(MIDDLE, SCREEN_WIDTH - next_width), end_before + 5);
            if (!has_room_beside(i)) {
                next_x = LEFT;
                y += ROW + NARROW_GAP;
            }
            text({next_x, y}, NORMAL, color_of(next.tone), next.text);
        }
    }

    // `3 of 5`
    void place_progress(const Text& progress, int y) {
        unsigned done = 0, all = 1;
        std::sscanf(progress.text.c_str(), "%u of %u", &done, &all);
        const Box frame = {LEFT, y, SCREEN_WIDTH - LEFT - 1, y + BAR_HEIGHT - 1};
        const int width = frame.x1 - frame.x0 - 3;
        const int end = frame.x0 + 1 + width * std::min(done, all) / std::max(all, 1u);
        box(frame, OUTLINE, false);
        box({frame.x0 + 2, y + 2, end, frame.y1 - 2}, GOOD);
    }

    void place_columns(const Part& part, int top, int height) {
        const auto is_right = [](const Text& text) { return text.column == Column::right; };
        const auto first = screen_.texts.begin() + part.first, end = screen_.texts.begin() + part.end;
        int x[2] = {LEFT, MIDDLE}, width[2], y[2] = {top, top};
        for (auto text = first; text != end; ++text) {  // the place of a checkpoint can be far away
            if (!is_right(*text) || text->form != Form::normal) continue;
            x[1] = std::min(x[1], SCREEN_WIDTH - width_of(text->text.size(), NORMAL));
        }
        width[0] = x[1] - LEFT - 14;  // two numbers beside each other must not look like one
        width[1] = SCREEN_WIDTH - x[1];
        if (screen_.picture) {
            const bool is_picture_left = std::any_of(first, end, is_right);
            width[0] = LEFT_OF_PICTURE;
            width[1] = RIGHT_OF_PICTURE;
            x[1] = SCREEN_WIDTH - RIGHT_OF_PICTURE;
            const int bottom = top + height - 1;
            const Box left = {2, top, x[1] - 5, bottom}, right = {x[0] + width[0] + 3, top, SCREEN_WIDTH - 2, bottom};
            place_site(*screen_.picture, is_picture_left ? left : right);
        }
        for (auto text = first; text != end; ++text) {
            const int column = is_right(*text) ? 1 : 0;
            place_in_column(*text, {x[column], y[column]}, width[column]);
            y[column] += height_of(*text) + NARROW_GAP;
        }
    }

    void place_in_column(const Text& text, Pixel at, int width) {
        const Color color = color_of(text.tone);
        const size_t space = text.text.rfind(' ');
        if (text.form != Form::value && text.form != Form::side_value) return this->text(at, NORMAL, color, text.text);
        const std::string label = text.text.substr(0, space), number = text.text.substr(space + 1);
        if (text.form == Form::side_value) {
            const int number_x = at.x + width_of(label.size(), NORMAL) + 5;
            const int label_y = at.y + 7;  // on the same line as the number
            this->text({at.x, label_y}, NORMAL, color, label);
            return this->text({number_x, at.y}, HEADLINE, color, number);
        }
        uint8_t size = number_size_;
        while (width_of(number.size(), size) > width) size--;
        this->text(at, NORMAL, QUIET, label);
        this->text({at.x, at.y + ROW + NARROW_GAP}, size, color, number);
    }

    // `1 -71`, `1 -71 !` or `4 silent`
    void place_station(const Text& station, Pixel at) {
        const Color square = station.tone == Tone::bad ? BAD : BLUE;
        const bool is_weak = station.text.back() == '!';
        const std::string signal = station.text.substr(2, station.text.size() - (is_weak ? 4 : 2));
        const int signal_x = at.x + 21;
        box({at.x - 3, at.y, at.x + 12, at.y + ROW - 1}, square);
        text(at, NORMAL, BLACK, station.text.substr(0, 1), square);
        text({signal_x, at.y}, NORMAL, color_of(station.tone), signal);
        if (!is_weak) return;
        text({signal_x + width_of(signal.size() + 1, NORMAL), at.y}, NORMAL, ATTENTION, "!");
    }

    // --- the picture of the site ---

    void place_site(const SitePicture& picture, const Box& frame) {
        const int margin = picture.facing != 0 ? ARROW_MARGIN : DOT_MARGIN;
        const int most_x = frame.x1 - frame.x0 - 2 * margin, most_y = frame.y1 - frame.y0 - 2 * margin;
        // A side of the area of a map may be shorter than 1 mm.
        const int64_t width = std::max<int32_t>(picture.area.x, 1), height = std::max<int32_t>(picture.area.y, 1);
        int x = most_x, y = most_y;  // the size of the area, as large as it fits, in the same scale in both directions
        if (most_x * height <= most_y * width) y = (most_x * height + width / 2) / width;
        else x = (most_y * width + height / 2) / height;
        const int x0 = frame.x0 + margin + (most_x - x) / 2;
        const int y0 = frame.y0 + margin + (most_y - y) / 2;
        const Box area = {x0, y0, x0 + x, y0 + y};
        const auto pixel = [&](const Point& point) {
            return Pixel{area.x0 + static_cast<int>((point.x * int64_t{x} + width / 2) / width),
                         area.y1 - static_cast<int>((point.y * int64_t{y} + height / 2) / height)};
        };
        const auto is_in_area = [&](const Point& point) {
            return point.x >= 0 && point.y >= 0 && point.x <= width && point.y <= height;
        };

        box(area, OUTLINE, false);
        PlacedSite& site = layout_.site.emplace();
        site.frame = frame;
        site.area = area;
        site.dot = pixel(picture.dot);
        site.dot_color = picture.facing != 0 ? WHITE : GOOD;
        site.facing = picture.facing;
        for (uint8_t i = 0; i < picture.shown_checkpoints; i++) {
            const Point* const place = picture.checkpoints + i;
            if (!is_in_area(*place)) continue;
            if (i > 0 && is_in_area(place[-1])) site.ways.push_back({pixel(place[-1]), pixel(*place), WAY});
            if (i != picture.next) site.marks.push_back({pixel(*place), WHITE, CHECKPOINT_REACH});
        }
        const Point& next = picture.checkpoints[picture.next];  // over all others
        if (picture.shown_checkpoints > 0 && is_in_area(next)) place_next(picture.next_number, pixel(next));
        if (picture.shown_checkpoints > 0) return;
        for (uint8_t s = 0; s < STATIONS; s++) {
            if (is_in_area(picture.stations[s])) place_number(s + 1, pixel(picture.stations[s]));
        }
    }

    // The next checkpoint, and its number at the nearest place where it covers nothing else and no other checkpoint is
    // nearer to it; if there is none close by, only the line at the top of the screen tells the number.
    void place_next(uint32_t number, Pixel at) {
        PlacedSite& site = *layout_.site;
        site.marks.push_back({at, ATTENTION, NEXT_REACH});
        PlacedText text = {{}, NORMAL, ATTENTION, BLACK, std::to_string(number)};
        const int half_width = width_of(text.text.size(), NORMAL) / 2, half_height = ROW / 2;
        const int reach_x = half_width + NUMBER_AWAY, reach_y = half_height + NUMBER_AWAY;
        const auto distance = [&](Pixel middle, Pixel mark) {  // from the number to a mark, squared
            const int beside = std::max(std::abs(middle.x - mark.x) - half_width, 0);
            const int above = std::max(std::abs(middle.y - mark.y) - half_height, 0);
            return beside * beside + above * above;
        };
        const size_t own = site.marks.size() - 1;
        int nearest = INT_MAX;
        for (int y = -reach_y; y <= reach_y; y += 2) {
            for (int x = -reach_x; x <= reach_x; x += 2) {
                const Pixel middle = {at.x + x, at.y + y};
                const int away = distance(middle, at);
                const PlacedText there = {{middle.x - half_width, middle.y - half_height}, NORMAL, ATTENTION, BLACK,
                                          text.text};
                if (away >= nearest || !is_free_in_site(there.box())) continue;
                if (std::any_of(site.marks.begin(), site.marks.begin() + own,
                                [&](const PlacedMark& other) { return distance(middle, other.at) < away; })) {
                    continue;
                }
                nearest = away;
                text = there;
            }
        }
        if (nearest != INT_MAX) site.numbers.push_back(text);
    }

    bool is_free_in_site(const Box& box) const {
        const PlacedSite& site = *layout_.site;
        const Box& area = site.area;
        const auto has_point = [&](int x, int y) { return is_inside({x, y, x, y}, box); };
        const auto covers_mark = [&](const PlacedMark& mark) {
            const int reach = mark.reach + NUMBER_GAP;
            return !is_apart(box, {mark.at.x - reach, mark.at.y - reach, mark.at.x + reach, mark.at.y + reach});
        };
        const auto covers_way = [&](const PlacedWay& way) {
            const int x = way.to.x - way.from.x, y = way.to.y - way.from.y;
            const int steps = std::max({std::abs(x), std::abs(y), 1});
            for (int i = 0; i <= steps; i++) {
                if (has_point(way.from.x + x * i / steps, way.from.y + y * i / steps)) return true;
            }
            return false;
        };
        const bool covers_outline = box.x0 <= area.x0 || box.x1 >= area.x1 || box.y0 <= area.y0 || box.y1 >= area.y1;
        return !covers_outline && is_apart(box, dot_and_arrow()) &&
               std::none_of(site.marks.begin(), site.marks.end(), covers_mark) &&
               std::none_of(site.ways.begin(), site.ways.end(), covers_way);
    }

    // The number of a station beside its place: outside the area if it can be, and nowhere when it would touch the dot,
    // the arrow or another number.
    void place_number(uint8_t number, Pixel station) {
        PlacedSite& site = *layout_.site;
        site.marks.push_back({station, BLUE, 1});
        const int outwards_x = 2 * station.x < site.area.x0 + site.area.x1 ? -1 : 1;
        const int outwards_y = 2 * station.y < site.area.y0 + site.area.y1 ? -1 : 1;
        for (const auto& [side_x, side_y] : {std::pair(1, 1), std::pair(1, -1), std::pair(-1, 1), std::pair(-1, -1)}) {
            const PlacedText text = {{station.x + side_x * outwards_x * NUMBER_X - 6,
                                      station.y + side_y * outwards_y * NUMBER_Y - 8},
                                     NORMAL, BLUE, BLACK, std::to_string(number)};
            const Box box = text.box();
            const auto is_free = [&](const PlacedText& other) { return is_apart(box, other.box()); };
            if (!is_inside(box, site.frame) || !is_apart(box, dot_and_arrow()) ||
                !std::all_of(site.numbers.begin(), site.numbers.end(), is_free)) {
                continue;
            }
            site.numbers.push_back(text);
            return;
        }
    }

    Box dot_and_arrow() const {
        const PlacedSite& site = *layout_.site;
        constexpr int REACH = Layout::DOT_REACH;
        int reach[5] = {0, REACH, REACH, REACH, REACH};  // from 1 on: to the right, up, left, down
        if (site.facing != 0) reach[site.facing] = Layout::ARROW_END;
        return {site.dot.x - reach[3], site.dot.y - reach[2],
                site.dot.x + reach[1], site.dot.y + reach[4]};
    }

    // ---

    void text(Pixel at, uint8_t size, Color color, const std::string& text, Color background = BLACK) {
        layout_.texts.push_back({at, size, color, background, text});
    }
    void box(const Box& box, Color color, bool is_filled = true) { layout_.boxes.push_back({box, color, is_filled}); }

    const Screen& screen_;
    Layout layout_{};
    const Text* time_in_bar_ = nullptr;
    std::vector<Part> parts_;
    std::vector<const Text*> stations_;
    uint8_t number_size_ = LARGEST_NUMBER;  // of a `Form::value`, at most
};

}  // namespace

Box PlacedText::box() const {
    return {at.x, at.y, at.x + width_of(text.size(), size) - 1,
            at.y + 8 * size - 1};
}

Layout lay_out(const Screen& screen) {
    return Arranger(screen).arrange();
}
