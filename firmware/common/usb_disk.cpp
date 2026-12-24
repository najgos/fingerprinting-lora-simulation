#include "usb_disk.h"

#include <algorithm>
#include <cstring>

#include "fat_volume.h"

namespace {

constexpr uint32_t SPARE_ENTRIES = 2048;  // of the root folder, for the files the computer adds

// littlefs keeps files up to this size in the blocks of the folder. Larger ones fill blocks of their own, except for
// 8 bytes per block at most.
constexpr uint32_t INLINE_BYTES = 512;
constexpr uint32_t USABLE_BLOCK_BYTES = BLOCK_BYTES - 8;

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
    return size == 0 && f_close(target.get()) == FR_OK ? Status::ok : Status::failed;
}

// The blocks of its own a file takes: exact for most sizes, never less when `at_most`, never more otherwise.
int32_t own_blocks(uint32_t size, bool at_most) {
    if (size <= INLINE_BYTES) return 0;
    const uint32_t usable = at_most ? USABLE_BLOCK_BYTES : BLOCK_BYTES;
    return (size + usable - 1) / usable;
}

// What is to be done in the flash. Nothing is written before `carry_out`.
class Changes {
public:
    Changes(Store& store, const FatVolume& disk) : store_(store), disk_(disk) {}

    Status find(const std::vector<DiskFile>& files, bool deletions);
    bool fit() const;
    Status carry_out();
    const std::vector<std::string>& kept() const { return kept_; }

private:
    struct Copy {
        DiskFile from;
        std::string to;
        uint32_t replaced_size;
    };
    struct Renaming {
        std::string from, to;
    };
    Status add_file(const DiskFile& file);
    Status add_missing(const FileInfo& info);
    Status compare(const FileInfo& info, const DiskFile& file, bool& same) const;
    Status write(const Copy& copy);

    Store& store_;
    const FatVolume& disk_;
    std::vector<FileInfo> stored_;
    std::vector<bool> shown_;  // for each stored file, whether the disk has it
    std::vector<std::string> removed_;
    std::vector<Renaming> renamed_;
    std::vector<Copy> copied_;
    std::vector<DiskFile> spoiled_;  // recordings changed on the disk
    std::vector<std::string> kept_;  // their names in the flash
    int32_t free_blocks_ = 0;        // after the removals
};

Status Changes::find(const std::vector<DiskFile>& files, bool deletions) {
    Status status = store_.list(stored_);
    if (status == Status::ok) status = store_.free_blocks(free_blocks_);
    shown_.assign(stored_.size(), false);
    for (size_t i = 0; i < files.size() && status == Status::ok; i++) {
        if (files[i].name[0] != '.') status = add_file(files[i]);
    }
    for (size_t i = 0; i < stored_.size() && status == Status::ok && deletions; i++) {
        if (!shown_[i]) status = add_missing(stored_[i]);
    }
    return status;
}

Status Changes::add_file(const DiskFile& file) {
    if (!is_possible_name(file.name)) return Status::damaged_disk;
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

    bool same = false, recording = false;
    Status status = compare(stored_[i], file, same);
    if (same || status != Status::ok) return status;
    status = store_.is_recording(stored_[i].name, recording);
    if (recording) {
        spoiled_.push_back(file);
        kept_.push_back(stored_[i].name);
    } else {
        copied_.push_back({file, stored_[i].name, stored_[i].size});
    }
    return status;
}

// A file that is gone from the disk was renamed, if its content is there under another name.
Status Changes::add_missing(const FileInfo& info) {
    bool same = false;
    for (size_t i = 0; i < copied_.size(); i++) {
        const Status status = compare(info, copied_[i].from, same);
        if (status != Status::ok) return status;
        if (same) {
            free_blocks_ += own_blocks(copied_[i].replaced_size, false);
            renamed_.push_back({info.name, copied_[i].to});
            copied_.erase(copied_.begin() + i);
            return Status::ok;
        }
    }
    for (size_t i = 0; i < spoiled_.size() && info.size > 0; i++) {
        const Status status = compare(info, spoiled_[i], same);
        if (status != Status::ok) return status;
        if (same) {  // renamed to a recording that is kept: both stay
            kept_.push_back(info.name);
            return Status::ok;
        }
    }
    free_blocks_ += own_blocks(info.size, false);
    removed_.push_back(info.name);
    return Status::ok;
}

// Whether a file in the flash has the same content as one on the disk.
Status Changes::compare(const FileInfo& info, const DiskFile& file, bool& same) const {
    same = false;
    if (info.size != file.size) return Status::ok;
    std::unique_ptr<OpenFile> stored;
    const Status status = store_.open(info.name, stored);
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
bool Changes::fit() const {
    if (renamed_.empty() && copied_.empty()) return true;  // removing always works
    uint32_t in_folder = 0;                                // bytes the new names and small files take there
    for (const Renaming& renaming : renamed_) in_folder += 32 + renaming.to.size();
    for (const Copy& copy : copied_) {
        in_folder += 32 + copy.to.size() + (copy.from.size <= INLINE_BYTES ? copy.from.size : 0);
    }
    // The folder grows by pairs of blocks; littlefs divides a full pair, so a new one holds about a quarter at first.
    const int32_t folder_blocks = 2 + 2 * (in_folder / (BLOCK_BYTES / 4));
    int32_t free_blocks = free_blocks_ - folder_blocks;
    if (free_blocks < 0) return false;
    for (const Copy& copy : copied_) {
        free_blocks -= own_blocks(copy.from.size, true);
        if (free_blocks < 0) return false;
        free_blocks += own_blocks(copy.replaced_size, false);
    }
    return true;
}

Status Changes::carry_out() {
    Status status = Status::ok;
    for (size_t i = 0; i < removed_.size() && status == Status::ok; i++) status = store_.remove(removed_[i]);
    for (size_t i = 0; i < renamed_.size() && status == Status::ok; i++) {
        status = store_.rename(renamed_[i].from, renamed_[i].to);
    }
    for (size_t i = 0; i < copied_.size() && status == Status::ok; i++) status = write(copied_[i]);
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

Status take_over(Store& store, const uint8_t* image, uint32_t size, bool deletions, std::vector<std::string>& kept) {
    FatVolume disk(image, size);
    std::vector<DiskFile> files;
    if (!disk.read_files(!deletions, files)) return Status::damaged_disk;
    Changes changes(store, disk);
    const Status status = changes.find(files, deletions);
    if (status != Status::ok) return status;
    if (!changes.fit()) return Status::no_space;
    kept = changes.kept();
    return changes.carry_out();
}
