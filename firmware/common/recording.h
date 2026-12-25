// A recording of the receiver, `scan-001.csv` or `walk-001.csv` and so on: what scans and walks have in common. The rows
// are up to them.
#pragma once

#include <optional>

#include "store.h"

struct Signal {  // as the radio chip reports it
    uint8_t rssi;  // RssiPkt, in steps of -0.5 dBm
    int8_t snr;    // SnrPkt, in steps of 0.25 dB
};

std::string signal_text(const Signal& signal);  // `-61.5,9.25`, as in a row

// `start` is `scan-` or `walk-`.
std::optional<uint32_t> number_of(const std::string& name, const std::string& start);  // 12 of `scan-012.csv`

constexpr uint32_t HIGHEST_NUMBER = 999'999'999;  // that a recording can have

// Of a new recording: one above the highest number among the files. Empty when no number is left.
std::string next_name(const std::vector<FileInfo>& files, const std::string& start);

// How many bytes of rows are sure to fit into a new recording after a head of so many bytes. The folder may take blocks
// for that now, or 0 is the result.
Status room_of_new(Store& store, uint32_t head_bytes, uint32_t& bytes);

uint32_t file_blocks(uint32_t size);  // of the flash, for a file of so many bytes

// One recording at a time, a new one or an older one that goes on. While it is open no other file may be appended.
class Recording {
public:
    explicit Recording(Store& store) : store_(store) {}

    // A new file, which appears only with its whole head. The recording before it is closed. After an error there is
    // none.
    Status create(const std::string& name, const std::string& head);

    // After a power-up, instead of `create`: its last line may be cut, so a line end comes before the next row.
    void go_on_with(const FileInfo& file);

    bool exists() const { return !name_.empty(); }
    const std::string& name() const { return name_; }  // empty when there is none

    // Needed for all below. Gives the recording its room: from now on the free blocks are those for its rows, as long as
    // no other file is written. Without a free block the result is `no_space`.
    Status open();
    bool is_open() const { return writer_ != nullptr; }
    Status close();  // commits before

    // After an error the recording is closed and what was not committed is lost. It can be opened again.
    Status write(const std::string& rows);  // whole lines; may already reach the flash
    Status commit();                        // when it returns ok, everything written so far survives a power cut

    // The blocks for anything new, without the reserve. Rows not yet committed are committed first, or the recording
    // would count twice.
    Status free_blocks(uint32_t& blocks);

    // How many bytes of rows are sure to fit into so many free blocks; none while the recording is not open.
    uint32_t room(uint32_t free_blocks) const;

private:
    void drop();

    Store& store_;
    std::string name_;            // empty while there is no recording
    uint32_t size_ = 0;           // with what is not committed
    uint32_t committed_size_ = 0;
    std::unique_ptr<Writer> writer_;
    bool needs_line_end_ = false;  // the last line may be cut
};
