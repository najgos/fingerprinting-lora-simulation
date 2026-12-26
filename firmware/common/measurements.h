// The measurements of a site, one bit for each, and the marks of those the person has skipped.
#pragma once

#include <vector>

#include "store.h"

struct Measurement {
    uint32_t node;      // from 1
    uint8_t direction;  // 1 to 4

    bool operator==(const Measurement& other) const { return node == other.node && direction == other.direction; }
    bool operator!=(const Measurement& other) const { return !(*this == other); }
};

constexpr uint8_t DIRECTIONS = 4;

// 20 kB for 40,000 nodes.
class MeasurementSet {
public:
    explicit MeasurementSet(uint32_t nodes) : nodes_(nodes), bits_((nodes + 1) / 2) {}

    bool can_have(Measurement m) const;  // whether the site has this node and direction
    bool has(Measurement m) const { return (bits_[(m.node - 1) / 2] & place(m)) != 0; }
    void add(Measurement m) { bits_[(m.node - 1) / 2] |= place(m); }
    void remove(Measurement m) { bits_[(m.node - 1) / 2] &= ~place(m); }
    uint32_t count_with(const MeasurementSet& other) const;  // those in this set, in the other one, or in both
    void clear() { bits_.assign(bits_.size(), 0); }
    bool operator==(const MeasurementSet& other) const { return bits_ == other.bits_; }

    std::vector<uint8_t>& bytes() { return bits_; }  // two nodes in each, for the flash
    const std::vector<uint8_t>& bytes() const { return bits_; }

private:
    static uint8_t place(Measurement m) { return 1 << ((m.node - 1) % 2 * DIRECTIONS + m.direction - 1); }

    uint32_t nodes_;
    std::vector<uint8_t> bits_;
};

// The marks of a site lie in an internal file, whose name holds the site id.
// `stored`: whether there is a good file. Without one nothing is marked.
Status read_marks(Store& store, uint32_t site, MeasurementSet& skipped, bool& stored);
Status write_marks(Store& store, uint32_t site, const MeasurementSet& skipped);  // all of them, at once or not at all
Status remove_marks(Store& store, uint32_t site);

// The size of the file. It is never small: small ones lie in the folder, which would grow while they are replaced.
uint32_t marks_bytes(const MeasurementSet& skipped);
