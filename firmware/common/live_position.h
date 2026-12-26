// The live position on a walk: the particle filter described in docs/device-files.md under "Live position". The names
// are those of the document, and so is the order in which random numbers are drawn.
#pragma once

#include <array>
#include <optional>

#include "map.h"
#include "random_numbers.h"

struct Particle {  // one guess of where the person is, how they walk, and what the map says wrongly there
    float x, y;             // m
    float direction;        // rad, in which it walks: 0 along +x, pi / 2 along +y
    float speed;            // m/s, 0 while standing
    float turn;             // rad, the body against the direction
    float offset;           // of the receiver, dB
    float half;             // of the body loss, dB
    float logw;             // natural logarithm of the weight, up to a constant that all particles share
    float error[STATIONS];  // dB, how much more is received here than the map says
    float var[STATIONS];    // dB², of that error
};
static_assert(sizeof(Particle) + sizeof(uint16_t) == PARTICLE_BYTES);

using MeanRssi = std::array<std::optional<float>, STATIONS>;  // dBm; none of a station not heard in the update

struct Position {
    bool is_known;  // false only with absurd numbers in the map
    float x, y;     // m, inside the area
    uint8_t heard;  // stations heard in the update that the map knows
};

// One walk. Made anew for each, because the particles then begin anew. Its particles lie in `map.rest`, so there is one
// at a time, and the map and the random numbers must stay as long as it is used.
class LivePosition {
public:
    LivePosition(const Map& map, RandomNumbers& random);  // draws the particles

    // Goes on with `count` particles (1 to MOST_PARTICLES) that lie in `map.rest`, for tests: the next update is not
    // the first one.
    LivePosition(const Map& map, RandomNumbers& random, uint32_t count);

    // To be called once for each update of the walk, in order, also when no station was heard. It may take a good part
    // of a second, so on the board another task goes on receiving meanwhile.
    Position update(const MeanRssi& rssi);

    const Particle* particles() const { return particles_; }

private:
    struct Weights {
        float sum, sum_of_squares;
        float x, y;  // the weighted mean
    };

    Particle new_particle();
    void walk(Particle& particle);
    uint32_t cell_of(const Particle& particle) const;
    void compare(Particle& particle, uint32_t cell, const MeanRssi& rssi) const;
    Weights weigh(float largest_logw);
    void copy_heavy_ones(float sum);

    const Map& map_;
    RandomNumbers& random_;
    const uint32_t count_;
    Particle* const particles_;
    uint16_t* const copies_;  // of each particle, only used by `copy_heavy_ones`; behind the particles
    bool is_first_;           // no update yet

    // Prepared once per walk.
    uint32_t steps_;                 // of one update
    float dt_;                       // s, of one step
    float p_leg_, p_stand_;          // that a straight leg or a stop ends in one step
    float w_pos_, w_dir_, w_speed_;  // m, rad, m/s: the straying in one step
};
