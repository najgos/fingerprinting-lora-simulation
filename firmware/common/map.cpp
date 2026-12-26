#include "map.h"

#include <algorithm>
#include <cmath>
#include <cstring>

#include "crc32.h"

namespace {

constexpr uint32_t CHECKSUM_BYTES = 4;
constexpr uint32_t BYTES_AROUND_GRIDS = sizeof(MapHeader) + CHECKSUM_BYTES;

bool in_range(uint32_t number, uint32_t least, uint32_t most) {
    return number >= least && number <= most;
}

bool is_allowed(const Map& map) {
    const MapHeader& h = map.header;
    if (h.header_bytes != sizeof h || h.nx < 2 || h.ny < 2 || !in_range(map.cells(), 2500, MOST_CELLS) ||
        h.file_bytes != BYTES_AROUND_GRIDS + CELL_BYTES * map.cells()) {
        return false;
    }
    if ((h.usable_bits & 0x0F) == 0 || !in_range(h.particles, 100, MOST_PARTICLES) || h.frames == 0 ||
        h.period_ms == 0) {
        return false;
    }
    for (const auto& station : h.stations) {
        if (!std::isfinite(station.x) || !std::isfinite(station.y)) return false;
    }
    for (const float number : {h.width, h.height, h.correlation, h.noise, h.leg}) {
        if (!std::isfinite(number) || number <= 0) return false;
    }
    for (const float number : {h.offset_sd, h.body1, h.body2}) {
        if (!std::isfinite(number) || number < 0) return false;
    }
    return std::isfinite(h.offset_mean);
}

// The document does not ask for this, but a radio cannot be set to anything else.
bool has_possible_radio(const Map& map) {
    const MapHeader& h = map.header;
    return is_possible(h.frequency, h.bandwidth, h.spreading_factor, h.payload) &&
           uint64_t{time_on_air_us(map.radio())} * STATIONS <= uint64_t{h.period_ms} * 1000;
}

}  // namespace

RadioSettings Map::radio() const {
    return {header.frequency, header.bandwidth, header.spreading_factor, 0, header.payload};
}

// The checks in the order of the document, then that of the radio.
std::string read_map(OpenFile& file, std::optional<uint32_t> site, void* memory, uint32_t memory_bytes, Map& map) {
    const char* const CUT = "the map is damaged: it was cut or is too long";
    map = Map{};
    const MapHeader& header = map.header;
    const int32_t start = file.read(&map.header, sizeof header);
    if (start < 0) return UNREADABLE;
    if (start < 4 || std::memcmp(header.magic, "LMAP", 4) != 0) return "this is not a map";
    if (start >= 6 && header.version != 1) return "the map has a newer format, the firmware is too old for it";
    if (start < static_cast<int32_t>(sizeof header) || header.file_bytes < BYTES_AROUND_GRIDS) return CUT;

    // Grids that are too large are only read through, to find out what is wrong first.
    const uint32_t grids = header.file_bytes - BYTES_AROUND_GRIDS;
    char* const kept = grids <= memory_bytes ? static_cast<char*>(memory) : nullptr;
    char part[512];
    uint32_t checksum = crc32(&header, sizeof header);
    for (uint32_t at = 0; at < grids;) {
        char* const to = kept != nullptr ? kept + at : part;
        const int32_t size = file.read(to, std::min<uint32_t>(grids - at, sizeof part));
        if (size < 0) return UNREADABLE;
        if (size == 0) return CUT;
        checksum = crc32(to, size, checksum);
        at += size;
    }
    const int32_t end = file.read(part, CHECKSUM_BYTES + 1);
    if (end < 0) return UNREADABLE;
    if (end != CHECKSUM_BYTES) return CUT;
    std::memcpy(&map.id, part, CHECKSUM_BYTES);
    if (map.id != checksum) return "the map is damaged";

    if (!is_allowed(map)) return "the map holds numbers that are not allowed";
    if (site && *site != header.site) return "the map is of another site";
    if (kept == nullptr || memory_bytes - grids < PARTICLE_BYTES * header.particles) {
        return "the map is too large for this receiver";
    }
    if (!has_possible_radio(map)) return "the map has impossible radio settings";
    map.rssi = reinterpret_cast<const int16_t*>(kept);
    map.variance = reinterpret_cast<const uint16_t*>(kept + grids / 2);
    map.rest = kept + grids;
    return "";
}
