// Everything is calculated in 32 bits: the chip has no hardware for more, and the positions would not get better.
#include "live_position.h"

#include <algorithm>
#include <cmath>
#include <limits>

namespace {

constexpr float PI = 3.14159265f;

// How people walk: assumptions of the document.
constexpr float V_MIN = 0.5f, V_MAX = 1.5f;  // m/s
constexpr float STAND_START = 0.1f;          // share of the particles
constexpr float TURN_SD = 0.349066f;         // rad
constexpr float STAND_SHARE = 0.3f;          // of the legs
constexpr float STAND = 17.0f;               // s
constexpr float WANDER_POS = 0.15f;          // m, the straying after one second
constexpr float WANDER_DIR = 0.03f;          // rad
constexpr float WANDER_SPEED = 0.03f;        // m/s

// Settings of the method.
constexpr uint32_t STEP_MAX_MS = 5000, STEPS_MAX = 60;
constexpr float RESAMPLE = 0.5f;
constexpr float JITTER_OFFSET = 0.1f, JITTER_BODY = 0.1f;  // dB
constexpr float JITTER_TURN = 0.02f;                       // rad

constexpr float GRID_STEP = 0.01f;  // dBm or dB²

// Never infinite or not a number, whatever `value` is.
float clip(float value, float least, float most) {
    if (!(value > least)) return least;
    return value < most ? value : most;
}

}  // namespace

LivePosition::LivePosition(const Map& map, RandomNumbers& random) : LivePosition(map, random, map.header.particles) {
    for (uint32_t n = 0; n < count_; n++) particles_[n] = new_particle();
    is_first_ = true;
}

LivePosition::LivePosition(const Map& map, RandomNumbers& random, uint32_t count)
    : map_(map), random_(random), count_(count), particles_(static_cast<Particle*>(map.rest)),
      copies_(reinterpret_cast<uint16_t*>(particles_ + count)), is_first_(false) {
    const uint64_t update_ms = uint64_t{map.header.frames} * map.header.period_ms;
    steps_ = static_cast<uint32_t>(std::min<uint64_t>((update_ms + STEP_MAX_MS - 1) / STEP_MAX_MS, STEPS_MAX));
    dt_ = static_cast<float>(std::min<uint64_t>(update_ms, STEPS_MAX * STEP_MAX_MS)) / (1000.0f * steps_);
    p_leg_ = 1.0f - std::exp(-dt_ / map.header.leg);
    p_stand_ = 1.0f - std::exp(-dt_ / STAND);
    const float root = std::sqrt(dt_);
    w_pos_ = WANDER_POS * root;
    w_dir_ = WANDER_DIR * root;
    w_speed_ = WANDER_SPEED * root;
}

// Step 0.
Particle LivePosition::new_particle() {
    const MapHeader& h = map_.header;
    Particle p{};
    p.x = h.width * random_.uniform();
    p.y = h.height * random_.uniform();
    p.direction = (2.0f * random_.uniform() - 1.0f) * PI;
    const bool stands = random_.uniform() < STAND_START;
    if (!stands) p.speed = V_MIN + (V_MAX - V_MIN) * random_.uniform();
    p.turn = TURN_SD * random_.normal();
    p.offset = h.offset_mean + h.offset_sd * random_.normal();
    p.half = map_.is_refreshed() ? 0.5f * std::abs(h.body1 + h.body2 * random_.normal())
                                 : 0.5f * (h.body1 + (h.body2 - h.body1) * random_.uniform());
    return p;
}

// Steps 1 to 5.
Position LivePosition::update(const MeanRssi& rssi) {
    float largest = -std::numeric_limits<float>::infinity();
    for (uint32_t n = 0; n < count_; n++) {
        Particle p = particles_[n];  // a copy, because the particles lie in slow memory
        const float x0 = p.x, y0 = p.y;
        for (uint32_t step = 0; step < steps_ && !is_first_; step++) walk(p);

        // Step 2: the map error is partly forgotten by the way walked.
        const uint32_t cell = cell_of(p);
        float kept = 0;
        if (!is_first_) {
            const float dx = p.x - x0, dy = p.y - y0;
            kept = std::exp(-std::sqrt(dx * dx + dy * dy) / map_.header.correlation);
        }
        for (uint32_t s = 0; s < STATIONS; s++) {
            const float variance = GRID_STEP * map_.variance[s * map_.cells() + cell];
            p.error[s] *= kept;
            p.var[s] = kept * kept * p.var[s] + (1.0f - kept * kept) * variance;
        }

        compare(p, cell, rssi);
        largest = std::max(largest, p.logw);
        particles_[n] = p;
    }
    is_first_ = false;

    const Weights weights = weigh(largest);
    if (weights.sum * weights.sum < RESAMPLE * count_ * weights.sum_of_squares) copy_heavy_ones(weights.sum);

    Position position{std::isfinite(weights.x) && std::isfinite(weights.y), weights.x, weights.y, 0};
    for (uint8_t station = 1; station <= STATIONS; station++) {
        if (rssi[station - 1] && map_.is_usable(station)) position.heard++;
    }
    return position;
}

// One step of step 1.
void LivePosition::walk(Particle& p) {
    const float width = map_.header.width, height = map_.header.height;
    const bool walks = p.speed > 0;
    float vx = 0, vy = 0;
    if (walks) {
        p.direction += w_dir_ * random_.normal();
        p.speed = clip(p.speed + w_speed_ * random_.normal(), V_MIN, V_MAX);
        vx = p.speed * std::cos(p.direction);
        vy = p.speed * std::sin(p.direction);
    }
    float x = p.x + dt_ * vx, y = p.y + dt_ * vy;
    const bool outside = x < 0 || x > width || y < 0 || y > height;
    const float u = random_.uniform();
    if (walks ? u < p_leg_ || outside : u < p_stand_) {
        // The leg or the stop ends: until then the particle goes on as before.
        const float part = dt_ * random_.uniform();
        x = clip(p.x + part * vx, 0, width);
        y = clip(p.y + part * vy, 0, height);
        if (!walks || random_.uniform() >= STAND_SHARE) {
            // Now it walks towards a random point of the area.
            const float to_x = width * random_.uniform();
            const float to_y = height * random_.uniform();
            p.direction = std::atan2(to_y - y, to_x - x);
            p.speed = V_MIN + (V_MAX - V_MIN) * random_.uniform();
            x += (dt_ - part) * p.speed * std::cos(p.direction);
            y += (dt_ - part) * p.speed * std::sin(p.direction);
        } else {
            p.speed = 0;
        }
    }
    if (p.speed > 0) {  // it does not walk quite straight
        x += w_pos_ * random_.normal();
        y += w_pos_ * random_.normal();
    }
    p.x = clip(x, 0, width);
    p.y = clip(y, 0, height);
}

// The nearest cell of the grids.
uint32_t LivePosition::cell_of(const Particle& p) const {
    const MapHeader& h = map_.header;
    const uint32_t column = static_cast<uint32_t>(p.x / h.width * (h.nx - 1) + 0.5f);
    const uint32_t row = static_cast<uint32_t>(p.y / h.height * (h.ny - 1) + 0.5f);
    return row * h.nx + column;
}

// Step 3: every station heard changes the weight and the map error.
void LivePosition::compare(Particle& p, uint32_t cell, const MeanRssi& rssi) const {
    const float facing = p.direction + p.turn;
    const float along = p.half * std::cos(facing), across = p.half * std::sin(facing);
    for (uint32_t s = 0; s < STATIONS; s++) {
        if (!rssi[s] || !map_.is_usable(s + 1)) continue;
        const float dx = map_.header.stations[s].x - p.x, dy = map_.header.stations[s].y - p.y;
        const float dist = std::sqrt(dx * dx + dy * dy);
        const float body = dist > 0 ? (dx * along + dy * across) / dist : 0;
        const float expected = GRID_STEP * map_.rssi[s * map_.cells() + cell] + p.offset + body + p.error[s];
        const float surprise = *rssi[s] - expected;
        const float total = p.var[s] + map_.header.noise;
        const float gain = p.var[s] / total;
        p.error[s] += gain * surprise;
        p.var[s] *= 1.0f - gain;
        p.logw -= 0.5f * (surprise * surprise / total + std::log(total));
    }
}

// Step 4. The largest weight becomes 1.
LivePosition::Weights LivePosition::weigh(float largest_logw) {
    Weights weights{};
    for (uint32_t n = 0; n < count_; n++) {
        Particle& p = particles_[n];
        p.logw -= largest_logw;
        const float w = std::exp(p.logw);
        weights.sum += w;
        weights.sum_of_squares += w * w;
        weights.x += w * p.x;
        weights.y += w * p.y;
    }
    // The rounding of a mean at the edge may not lead out of the area.
    weights.x = std::min(weights.x / weights.sum, map_.header.width);
    weights.y = std::min(weights.y / weights.sum, map_.header.height);
    return weights;
}

// Step 5. `sum`: of the weights.
void LivePosition::copy_heavy_ones(float sum) {
    // As many marks as particles stand at equal distances on a line of the length `sum`, and every particle owns a
    // stretch as long as its weight. It gets one copy for each mark in it.
    const float first = random_.uniform();
    const float distance = sum / count_;
    uint32_t marks = 0;  // used so far
    float reach = 0;
    for (uint32_t n = 0; n < count_; n++) {
        reach += std::exp(particles_[n].logw);
        const uint32_t before = marks;
        while (marks < count_ && (marks + first) * distance < reach) marks++;
        copies_[n] = marks - before;
    }
    copies_[count_ - 1] += count_ - marks;  // left over by rounding

    // Who has copies to give overwrites the next one that gets none.
    uint32_t free = 0;
    for (uint32_t n = 0; n < count_; n++) {
        for (; copies_[n] > 1; copies_[n]--) {
            while (copies_[free] != 0) free++;
            particles_[free] = particles_[n];
            copies_[free] = 1;
        }
    }

    // So that copies differ and the guesses do not run out.
    for (uint32_t n = 0; n < count_; n++) {
        Particle& p = particles_[n];
        p.logw = 0;
        p.offset += JITTER_OFFSET * random_.normal();
        p.half = std::abs(p.half + JITTER_BODY * random_.normal());
        p.turn += JITTER_TURN * random_.normal();
    }
}
