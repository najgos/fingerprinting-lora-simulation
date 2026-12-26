// The part of a station that must be on time: it hears the other stations and sends at its moment. On the board it runs
// in a task of its own, before all others, so that nothing but the erasing of the flash holds it up.
#pragma once

#include <mutex>
#include <optional>

#include "flash.h"
#include "radio.h"
#include "station.h"

// Two tasks use it, that of the radio and that of the files.
class StationRadio {
public:
    explicit StationRadio(Hardware& hardware) : hardware_(hardware), radio_(hardware) {}

    void use(const StationFiles& files);  // begins anew as this station, unless it is that already
    void stop();                          // without good files nothing is sent
    void set_battery(uint16_t millivolts);  // before the first call nothing is sent
    bool does_not_answer() const;           // the chip, see `Radio`

    void run();  // does what is due. To be called at `wake_at()` and whenever something has happened
    int64_t wake_at() const;

    // Whether nothing will be due for so long, so that the flash can stop the whole chip. After a turn has passed since
    // `turns` the answer is always yes: there is no longer pause than the one that begins then.
    bool has_pause(int64_t length, uint32_t turns) const;
    uint32_t turns() const;  // so far

private:
    int64_t next() const;  // when something is due

    mutable std::mutex lock_;  // for everything here
    Hardware& hardware_;
    Radio radio_;
    std::optional<StationFiles> files_;
    std::optional<Station> station_;  // since the radio was set up last
    uint32_t starts_ = 0;             // of the radio, when `station_` was made
    uint32_t turns_ = 0;
    std::optional<uint16_t> battery_;
};

// The flash, but it waits for a pause of the radio before each operation during which the chip stands still.
class PatientFlash : public Flash {
public:
    PatientFlash(Flash& flash, StationRadio& radio, Hardware& hardware)
        : flash_(flash), radio_(radio), hardware_(hardware) {}

    uint32_t size() const override { return flash_.size(); }
    bool read(uint32_t address, void* data, uint32_t size) override { return flash_.read(address, data, size); }
    bool program(uint32_t address, const void* data, uint32_t size) override;
    bool erase(uint32_t address) override;

private:
    void wait_for_pause(int64_t length);

    Flash& flash_;
    StationRadio& radio_;
    Hardware& hardware_;
};
