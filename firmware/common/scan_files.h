// The recordings of a scan, `scan-001.csv` and so on: reading them after a power-up, and the space they take.
#pragma once

#include <optional>

#include "measurements.h"
#include "text.h"

std::string scan_head(uint32_t site);  // the three lines at the beginning

// Finds out from all recordings of a site which measurements are complete, and which one was interrupted. They can have
// 6 MB, so they are read piece by piece, and other work can go on in between.
class ScanReader {
public:
    // Adds the complete measurements to `complete`.
    ScanReader(Store& store, uint32_t site, MeasurementSet& complete);

    bool read_some();  // false when all is read, and after an error, see `status`
    Status status() const { return status_; }

    // The rest is known when all is read.
    const FileInfo& last() const { return last_; }  // of the recordings of the site; without a name when there is none
    std::string next_name() const;                  // of a new recording; empty when no number is left
    const std::optional<Measurement>& interrupted() const { return last_start_; }  // the last one, if it did not end

private:
    void open(const FileInfo& file);
    void take(std::string_view line);

    Store& store_;
    std::string head_;  // the lines that make a file a recording of the site
    MeasurementSet& complete_;
    Status status_ = Status::ok;
    std::vector<FileInfo> files_;  // in the order of the recordings
    size_t next_ = 0;              // of them
    std::unique_ptr<OpenFile> file_;
    std::optional<LineReader> lines_;     // of a recording that is being read
    std::optional<Measurement> running_;  // started in this file, and has not ended so far
    std::optional<Measurement> last_start_;
    FileInfo last_{};
};

uint32_t file_blocks(uint32_t size);     // of the flash, for a file of so many bytes
uint32_t bytes_in_blocks(uint32_t blocks);  // the largest file that fits into so many
