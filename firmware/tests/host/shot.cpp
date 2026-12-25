#include "shot.h"

#include <cstdio>
#include <fstream>

#include "receiver/draw.h"

namespace {

struct Rgb {
    uint8_t red, green, blue;
};

// As the display widens its 5 or 6 bits to 8.
Rgb rgb(Color color) {
    const uint8_t red = color >> 11, green = color >> 5 & 63, blue = color & 31;
    return {static_cast<uint8_t>(red << 3 | red >> 2), static_cast<uint8_t>(green << 2 | green >> 4),
            static_cast<uint8_t>(blue << 3 | blue >> 2)};
}

std::string hex_color(Color color) {
    char text[8];
    std::snprintf(text, sizeof text, "%02x%02x%02x", rgb(color).red, rgb(color).green, rgb(color).blue);
    return text;
}

void describe(const Layout& layout, std::ostream& out) {
    for (const PlacedText& text : layout.texts) {
        out << "text " << text.at.x << " " << text.at.y << " " << int{text.size} << " " << hex_color(text.color) << " "
            << text.text << "\n";
    }
    if (!layout.site) return;
    // The numbers of the stations belong to the picture, like its lines: they are no texts of the screen.
    const auto line = [&](const char* name, const Box& box) {
        out << name << " " << box.x0 << " " << box.y0 << " " << box.x1 << " " << box.y1 << "\n";
    };
    line("picture", layout.site->frame);
    line("area", layout.site->area);
    out << "dot " << hex_color(layout.site->dot_color) << "\n";
    if (layout.site->facing != 0) out << "arrow " << hex_color(Layout::ARROW) << "\n";
}

}  // namespace

bool take_shot(const Screen& screen, const std::string& path) {
    const Layout layout = lay_out(screen);
    GFXcanvas16 canvas(SCREEN_WIDTH, SCREEN_HEIGHT);
    canvas.fillScreen(0xFFFF);  // what was on the display before must not show through
    draw(layout, canvas);

    std::ofstream picture(path + ".ppm", std::ios::binary);
    picture << "P6\n" << SCREEN_WIDTH << " " << SCREEN_HEIGHT << "\n255\n";
    for (int16_t y = 0; y < SCREEN_HEIGHT; y++) {
        for (int16_t x = 0; x < SCREEN_WIDTH; x++) {
            const Rgb color = rgb(canvas.getPixel(x, y));
            picture << static_cast<char>(color.red) << static_cast<char>(color.green) << static_cast<char>(color.blue);
        }
    }
    std::ofstream description(path + ".txt");
    describe(layout, description);
    picture.close();
    description.close();
    return picture && description;
}
