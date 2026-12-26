#include "draw.h"

#include <algorithm>

namespace {

constexpr int SIGN_REACH = 5;

struct Rows {
    int first, last;

    bool touch(int y0, int y1) const { return y0 <= last && y1 >= first; }
};

void paint_box(const PlacedBox& placed, Adafruit_GFX& display) {
    const Box& box = placed.box;
    const int width = box.x1 - box.x0 + 1, height = box.y1 - box.y0 + 1;
    if (placed.is_filled) display.fillRect(box.x0, box.y0, width, height, placed.color);
    else display.drawRect(box.x0, box.y0, width, height, placed.color);
}

// `along`: pixels in the direction in which the person faces, `across`: to the left of it.
Pixel beside(const PlacedSite& site, int along, int across) {
    const Pixel dot = site.dot;
    switch (site.facing) {
        case 1: return {dot.x + along, dot.y - across};
        case 2: return {dot.x - across, dot.y - along};
        case 3: return {dot.x - along, dot.y + across};
        default: return {dot.x + across, dot.y + along};
    }
}

void paint_arrow(const PlacedSite& site, Adafruit_GFX& display) {
    constexpr int HEAD = Layout::ARROW_END - 8;
    for (int across = -1; across <= 1; across++) {
        const Pixel begin = beside(site, Layout::ARROW_BEGIN, across), end = beside(site, HEAD, across);
        display.drawLine(begin.x, begin.y, end.x, end.y, Layout::ARROW);
    }
    const Pixel left = beside(site, HEAD, Layout::ARROW_REACH), right = beside(site, HEAD, -Layout::ARROW_REACH);
    const Pixel tip = beside(site, Layout::ARROW_END, 0);
    display.fillTriangle(left.x, left.y, right.x, right.y, tip.x, tip.y, Layout::ARROW);
}

void paint_text(const PlacedText& text, Adafruit_GFX& display) {
    int x = text.at.x;
    for (const char c : text.text) {
        display.drawChar(x, text.at.y, c, text.color, text.background, text.size);
        x += 6 * text.size;
    }
}

void paint_site(const PlacedSite& site, Adafruit_GFX& display, const Rows& rows) {
    for (const PlacedWay& way : site.ways) {
        if (!rows.touch(std::min(way.from.y, way.to.y), std::max(way.from.y, way.to.y))) continue;
        display.drawLine(way.from.x, way.from.y, way.to.x, way.to.y, way.color);
    }
    for (const PlacedMark& mark : site.marks) {
        if (!rows.touch(mark.at.y - mark.reach, mark.at.y + mark.reach)) continue;
        const int side = 2 * mark.reach + 1;
        display.fillRect(mark.at.x - mark.reach, mark.at.y - mark.reach, side, side, mark.color);
    }
    for (const PlacedText& number : site.numbers) paint_text(number, display);
    display.fillCircle(site.dot.x, site.dot.y, Layout::DOT_REACH, site.dot_color);
    if (site.facing != 0) paint_arrow(site, display);
}

}  // namespace

void draw(const Layout& layout, Adafruit_GFX& display, int first, int last) {
    const Rows rows = {first, last};
    display.fillScreen(0);
    for (const PlacedBox& box : layout.boxes) paint_box(box, display);
    if (layout.site) paint_site(*layout.site, display, rows);
    for (const PlacedText& text : layout.texts) {
        const Box box = text.box();
        if (rows.touch(box.y0, box.y1)) paint_text(text, display);
    }

    const auto [up, middle, down] = layout.signs;
    display.fillTriangle(up.x, up.y - SIGN_REACH, up.x - SIGN_REACH, up.y + SIGN_REACH, up.x + SIGN_REACH,
                         up.y + SIGN_REACH, layout.sign_colors[0]);
    display.fillCircle(middle.x, middle.y, SIGN_REACH, layout.sign_colors[1]);
    display.fillTriangle(down.x, down.y + SIGN_REACH, down.x - SIGN_REACH, down.y - SIGN_REACH, down.x + SIGN_REACH,
                         down.y - SIGN_REACH, layout.sign_colors[2]);
}
