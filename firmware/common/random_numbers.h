// The random numbers of the live position.
#pragma once

#include <cstdint>

class RandomNumbers {
public:
    virtual ~RandomNumbers() = default;
    virtual float uniform() = 0;  // from 0 up to, but not including, 1
    virtual float normal() = 0;   // mean 0, standard deviation 1
};

// Their generator in the firmware: xoshiro128++ by D. Blackman and S. Vigna (public domain, prng.di.unimi.it). Every
// seed gives other numbers, also seeds that follow each other.
class RandomGenerator : public RandomNumbers {
public:
    explicit RandomGenerator(uint32_t seed);

    float uniform() override;
    float normal() override;

private:
    uint32_t next();

    uint32_t state_[4];
    float spare_ = 0;  // normal numbers are made in pairs
    bool has_spare_ = false;
};
