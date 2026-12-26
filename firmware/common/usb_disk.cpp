#include "usb_disk.h"

#include <algorithm>
#include <cstring>

#include "fat_volume.h"

namespace {

constexpr uint32_t SPARE_ENTRIES = 2048;  // of the root folder, for the files the computer adds

constexpr uint32_t USABLE_BLOCK_BYTES = BLOCK_BYTES - 8;  // of a file in blocks of its own, at least

Status copy_to_disk(Store& store, const FileInfo& info, FatVolume& disk, bool& exists) {
    std::unique_ptr<OpenFile> source;
    const Status status = store.open(info.name, source);
    if (status != Status::ok) return status;
    const auto target = std::make_unique<FIL>();
    const FRESULT created = disk.create(info.name, *target);
    exists = created == FR_EXIST;
    if (created != FR_OK) return Status::no_space;
    std::vector<uint8_t> part(BLOCK_BYTES);
    int32_t size;
    while ((size = source->read(part.data(), part.size())) > 0) {
        UINT written = 0;
        if (f_write(target.get(), part.data(), size, &written) != FR_OK) return Status::failed;
        if (written != static_cast<UINT>(size)) return Status::no_space;
    }
    const bool good = size == 0 && f_close(target.get()) == FR_OK && disk.leave_unmarked(info.name);
    return good ? Status::ok : Status::failed;
}

// The blocks of its own a file takes: exact for most sizes, never less when `at_most`, never more otherwise.
int32_t own_blocks(uint32_t size, bool at_most) {
    if (size <= SMALL_FILE_BYTES) return 0;
    const uint32_t usable = at_most ? USABLE_BLOCK_BYTES : BLOCK_BYTES;
    return (size + usable - 1) / usable;
}

// The bytes a file takes in the blocks of the folder, at most.
uint32_t folder_bytes(const std::string& name, uint32_t size) {
    return 32 + name.size() + (size <= SMALL_FILE_BYTES ? size : 0);
}

bool can_be_taken_over(const DiskFile& file) {
    return !file.in_folder && !file.is_short_name && is_possible_name(file.name);
}

bool is_recording(const DiskFile& file, const FatVolume& disk) {
    if (is_recording_name(file.name)) return true;
    if (file.size == 0) return false;
    uint32_t cluster = file.cluster, size;
    const uint8_t* start = disk.read(cluster, file.size, size);
    return is_recording_start(start, size);
}

// What is to be done in the flash. Nothing is written before `carry_out`.
class Changes {
public:
    Changes(Store& store, const FatVolume& disk) : store_(store), disk_(disk) {}

    Status find(const std::vector<DiskFile>& files, bool deletions, bool lost_clusters);
    Status carry_out();  // Status::no_space, before anything is written, when the changes do not fit
    TakenOver result() const { return {kept_, comes_again_ || !copied_.empty()}; }

private:
    struct Copy {
        DiskFile from;
        std::string to;
        uint32_t replaced_size;
    };
    struct Renaming {
        std::string from, to;
        uint32_t size;
    };
    Status add_file(const DiskFile& file, bool& unchanged);
    // Looks for a recording that is not taken over and whose content is not in the flash.
    Status find_unknown_recording(bool& found) const;
    Status add_missing(const FileInfo& info, bool recordings_stay);
    // Whether a file in the flash has the same content as one on the disk. `stored` is the one in the flash, opened
    // here when it is needed: to compare it with several others, pass it on, because opening takes long.
    Status compare(const FileInfo& info, std::unique_ptr<OpenFile>& stored, const DiskFile& file, bool& same) const;
    bool fit(int32_t free_blocks) const;
    Status remove(const std::vector<std::string>& names);
    Status write(const Copy& copy);

    Store& store_;
    const FatVolume& disk_;
    std::vector<FileInfo> stored_;
    std::vector<bool> shown_;  // for each stored file, whether the disk has it
    std::vector<std::string> removed_, removed_recordings_;
    std::vector<Renaming> renamed_;
    std::vector<Copy> copied_;
    std::vector<DiskFile> changed_;  // every file of the disk, also in folders, but those the flash holds unchanged
    std::vector<std::string> kept_;
    bool comes_again_ = false;  // a file the computer has written as the flash holds it
    int32_t free_blocks_ = 0;       // without the files in `removed_`
    int32_t recording_blocks_ = 0;  // of `removed_recordings_`
};

Status Changes::find(const std::vector<DiskFile>& files, bool deletions, bool lost_clusters) {
    Status status = store_.list(stored_);
    if (status == Status::ok) status = store_.free_blocks(free_blocks_);
    shown_.assign(stored_.size(), false);
    for (size_t i = 0; i < files.size() && status == Status::ok; i++) {
        bool unchanged = false;
        if (!files[i].in_folder && files[i].name[0] != '.') status = add_file(files[i], unchanged);
        if (!unchanged) changed_.push_back(files[i]);
    }
    if (status != Status::ok || !deletions) return status;
    bool recordings_stay = lost_clusters;
    if (!recordings_stay) status = find_unknown_recording(recordings_stay);
    for (size_t i = 0; i < stored_.size() && status == Status::ok; i++) {
        if (!shown_[i]) status = add_missing(stored_[i], recordings_stay);
    }
    return status;
}

Status Changes::find_unknown_recording(bool& found) const {
    found = false;
    for (size_t i = 0; i < changed_.size() && !found; i++) {
        const DiskFile& file = changed_[i];
        if (can_be_taken_over(file) || !is_recording(file, disk_)) continue;
        bool known = false;
        for (size_t k = 0; k < stored_.size() && !known; k++) {
            std::unique_ptr<OpenFile> stored;
            const Status status = compare(stored_[k], stored, file, known);
            if (status != Status::ok) return status;
        }
        found = !known;
    }
    return Status::ok;
}

Status Changes::add_file(const DiskFile& file, bool& unchanged) {
    unchanged = false;
    if (!can_be_taken_over(file)) {
        kept_.push_back(file.name);
        for (char& c : kept_.back()) {
            if (static_cast<uint8_t>(c) < ' ') c = '?';  // it could be a line end
        }
        return Status::ok;
    }
    for (const Copy& copy : copied_) {
        if (same_name(copy.to, file.name)) return Status::damaged_disk;  // two files with one name
    }
    size_t i = 0;
    while (i < stored_.size() && !same_name(stored_[i].name, file.name)) i++;
    if (i == stored_.size()) {
        copied_.push_back({file, file.name, 0});
        return Status::ok;
    }
    if (shown_[i]) return Status::damaged_disk;
    shown_[i] = true;

    bool recording = false;
    std::unique_ptr<OpenFile> stored;
    Status status = compare(stored_[i], stored, file, unchanged);
    comes_again_ = comes_again_ || (unchanged && file.is_written);
    if (unchanged || status != Status::ok) return status;
    status = store_.is_recording(stored_[i].name, recording);
    if (recording) {
        kept_.push_back(stored_[i].name);
    } else {
        copied_.push_back({file, stored_[i].name, stored_[i].size});
    }
    return status;
}

// A file that is gone from the disk was renamed, if a new or changed one has its content. Otherwise it was deleted, but
// a recording goes only on the evidence described at `take_over`. `recordings_stay`: the disk may hold one unseen.
Status Changes::add_missing(const FileInfo& info, bool recordings_stay) {
    std::unique_ptr<OpenFile> stored;
    Status status = Status::ok;
    for (size_t i = 0; i < copied_.size(); i++) {
        bool same = false;
        status = compare(info, stored, copied_[i].from, same);
        if (status != Status::ok) return status;
        if (same) {
            free_blocks_ += own_blocks(copied_[i].replaced_size, false);
            renamed_.push_back({info.name, copied_[i].to, info.size});
            copied_.erase(copied_.begin() + i);
            return Status::ok;
        }
    }
    bool recording = false, stays = recordings_stay;
    status = store_.is_recording(info.name, recording);
    for (size_t i = 0; i < changed_.size() && status == Status::ok && recording && !stays; i++) {
        if (info.size > 0) status = compare(info, stored, changed_[i], stays);  // an empty one has no content to lose
    }
    if (status != Status::ok) return status;
    if (!recording) {
        removed_.push_back(info.name);
        free_blocks_ += own_blocks(info.size, false);
    } else if (stays) {
        kept_.push_back(info.name);
    } else {
        removed_recordings_.push_back(info.name);
        recording_blocks_ += own_blocks(info.size, false);
    }
    return Status::ok;
}

Status Changes::compare(const FileInfo& info, std::unique_ptr<OpenFile>& stored, const DiskFile& file,
                        bool& same) const {
    same = false;
    if (info.size != file.size) return Status::ok;
    const Status status = stored ? stored->seek(0) : store_.open(info.name, stored);
    if (status != Status::ok) return status;
    std::vector<uint8_t> part(BLOCK_BYTES);
    for (uint32_t left = file.size, cluster = file.cluster; left > 0;) {
        uint32_t size;
        const uint8_t* data = disk_.read(cluster, left, size);
        left -= size;
        while (size > 0) {
            const int32_t count = stored->read(part.data(), std::min<uint32_t>(size, part.size()));
            if (count <= 0) return Status::failed;
            if (std::memcmp(part.data(), data, count) != 0) return Status::ok;
            data += count;
            size -= count;
        }
    }
    same = true;
    return Status::ok;
}

// Whether the files can be copied one after the other, each beside the one it replaces.
bool Changes::fit(int32_t free_blocks) const {
    if (renamed_.empty() && copied_.empty()) return true;  // removing always works
    uint32_t there = 0, added = 0;                         // bytes in the folder
    for (const FileInfo& info : stored_) there += folder_bytes(info.name, info.size);
    for (const Renaming& renaming : renamed_) added += folder_bytes(renaming.to, renaming.size);
    for (const Copy& copy : copied_) added += folder_bytes(copy.to, copy.from.size);
    // The folder consists of pairs of blocks. littlefs divides a full pair, so each holds about a quarter block or
    // more. Every pair may be full now and divide when something is written to it, also the one with the temporary
    // file. Then it takes a quarter block of new bytes until one divides again.
    constexpr uint32_t QUARTER = BLOCK_BYTES / 4;
    const uint32_t written = renamed_.size() + copied_.size() + 1;
    const uint32_t new_pairs = std::min<uint32_t>(written, 1 + there / QUARTER) + added / QUARTER;
    free_blocks -= 2 * new_pairs;
    if (free_blocks < 0) return false;
    for (const Copy& copy : copied_) {
        free_blocks -= own_blocks(copy.from.size, true);
        if (free_blocks < 0) return false;
        free_blocks += own_blocks(copy.replaced_size, false);
    }
    return true;
}

// A recording renamed and edited on the disk is a deleted one and a new one here. So that a power cut does not lose
// both, recordings are deleted at the end if the new files fit beside them.
Status Changes::carry_out() {
    const bool recordings_last = fit(free_blocks_);
    if (!recordings_last && !fit(free_blocks_ + recording_blocks_)) return Status::no_space;
    Status status = remove(removed_);
    if (status == Status::ok && !recordings_last) status = remove(removed_recordings_);
    for (size_t i = 0; i < renamed_.size() && status == Status::ok; i++) {
        status = store_.rename(renamed_[i].from, renamed_[i].to);
    }
    for (size_t i = 0; i < copied_.size() && status == Status::ok; i++) status = write(copied_[i]);
    if (status == Status::ok && recordings_last) status = remove(removed_recordings_);
    return status;
}

Status Changes::remove(const std::vector<std::string>& names) {
    Status status = Status::ok;
    for (size_t i = 0; i < names.size() && status == Status::ok; i++) status = store_.remove(names[i]);
    return status;
}

Status Changes::write(const Copy& copy) {
    std::unique_ptr<Writer> writer;
    Status status = store_.replace(copy.to, writer);
    for (uint32_t left = copy.from.size, cluster = copy.from.cluster; status == Status::ok && left > 0;) {
        uint32_t size;
        const uint8_t* data = disk_.read(cluster, left, size);
        status = writer->write(data, size);
        left -= size;
    }
    return status == Status::ok ? writer->commit() : status;
}

}  // namespace

Status make_disk(Store& store, uint8_t* image, uint32_t size) {
    std::vector<FileInfo> files;
    Status status = store.list(files);
    if (status != Status::ok) return status;
    uint32_t clusters = 0, entries = SPARE_ENTRIES;
    for (const FileInfo& file : files) {
        clusters += (file.size + SECTOR_BYTES - 1) / SECTOR_BYTES;
        entries += 2 + file.name.size() / 13;
    }

    FatVolume disk(image, size);
    size_t copied = 0;
    for (size_t attempt = 0; attempt <= files.size(); attempt++) {
        if (!disk.format(clusters, entries)) return Status::no_space;
        bool exists = false;
        for (copied = 0; copied < files.size() && status == Status::ok; copied++) {
            status = copy_to_disk(store, files[copied], disk, exists);
        }
        if (!exists) return status;
        // The name is the short one FatFs has made up for another file, like REFRES~1.CSV. When this file comes first,
        // FatFs finds a different one for the other.
        std::rotate(files.begin(), files.begin() + copied - 1, files.begin() + copied);
        status = Status::ok;
    }
    return Status::failed;
}

Status take_over(Store& store, const uint8_t* image, uint32_t size, bool deletions, TakenOver& result) {
    FatVolume disk(image, size);
    std::vector<DiskFile> files;
    bool lost_clusters = false;
    if (!disk.read_files(files, lost_clusters)) return Status::damaged_disk;
    Changes changes(store, disk);
    const Status status = changes.find(files, deletions, lost_clusters);
    if (status != Status::ok) return status;
    result = changes.result();
    return changes.carry_out();
}
