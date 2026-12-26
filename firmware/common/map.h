// The map of a site, `map.bin`: what the receiver needs for the live position. Its format is described in
// docs/device-files.md.
#pragma once

#include <optional>
#include <string>

#include "file_system.h"
#include "frame.h"
#include "radio_settings.h"

// The first bytes of the file, as they are there. The names are those of the document where it has some.
struct MapHeader {
    char magic[4];
    uint16_t version, header_bytes;
    uint32_t file_bytes;
    uint32_t site;
    float width, height;  // m
    struct {
        float x, y;  // m
    } stations[STATIONS];
    uint16_t nx, ny;       // columns and rows of the grids
    uint8_t usable_bits;   // see `Map::is_usable`
    uint8_t refresh_bits;  // see `Map::is_refreshed`
    uint16_t particles;
    uint32_t frequency, bandwidth;  // Hz
    uint8_t spreading_factor, payload;
    uint16_t frames;  // cycles in one update
    uint32_t period_ms;
    float correlation;               // distance, m
    float noise;                     // variance of one update, dB²
    float offset_mean, offset_sd;    // of the receiver, dB
    float body1, body2;              // body loss, dB: its meaning depends on `Map::is_refreshed`
    float leg;                       // mean duration of a straight leg, s
    uint8_t unused[20];
};
static_assert(sizeof(MapHeader) == 128 && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__);

struct Map {
    MapHeader header;
    uint32_t id;  // the checksum of the file

    // The grids of the stations 1 to 4 one after the other, each row by row from y = 0: cell c of station s is number
    // (s - 1) * cells() + c. In steps of 0.01 dBm and 0.01 dB².
    const int16_t* rssi;
    const uint16_t* variance;
    void* rest;  // of the memory, behind the grids: room for PARTICLE_BYTES for each particle, placed for floats

    RadioSettings radio() const;  // of the stations; their power is not known
    uint32_t cells() const { return uint32_t{header.nx} * header.ny; }
    bool is_usable(uint8_t station) const { return (header.usable_bits >> (station - 1) & 1) != 0; }
    bool is_refreshed() const { return (header.refresh_bits & 1) != 0; }  // corrected by a refresh walk
};

constexpr uint32_t PARTICLE_BYTES = 66;  // 16 floats, and a count of 2 bytes
constexpr uint32_t CELL_BYTES = 16;
constexpr uint32_t MOST_PARTICLES = 10000, MOST_CELLS = 10000;
constexpr uint32_t LARGEST_MAP_MEMORY = PARTICLE_BYTES * MOST_PARTICLES + CELL_BYTES * MOST_CELLS;

// Reads a file just opened. `memory`, placed for floats, takes the grids, and the live position uses what is behind
// them, so there is no second copy: it must stay as long as the map is used. `site`: the one of the plan in use, if
// there is one. The result is why the map is refused, in the words of the document, or empty when it is good. Only then
// `map` can be used.
std::string read_map(OpenFile& file, std::optional<uint32_t> site, void* memory, uint32_t memory_bytes, Map& map);
