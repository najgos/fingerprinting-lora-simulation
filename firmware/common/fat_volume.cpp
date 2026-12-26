#include "fat_volume.h"

#include <algorithm>
#include <cstring>

#include "diskio_impl.h"

namespace {

constexpr BYTE DRIVE = 0;
const std::string ROOT = "0:/";  // the same drive for FatFs
constexpr uint32_t ENTRY_BYTES = 32;
constexpr uint32_t ENTRIES_PER_SECTOR = SECTOR_BYTES / ENTRY_BYTES;
constexpr uint32_t FAT12_CLUSTERS = 4085;  // with fewer clusters it is FAT12, with as many or more FAT16
constexpr size_t MOST_FILES = 1024;        // that are in the root folder or empty: a damaged disk could show 65535

constexpr uint8_t VOLUME_LABEL = 0x08;
constexpr uint8_t LONG_NAME = 0x0F;  // the attributes of an entry that holds a part of a long name
constexpr uint32_t NO_LONG_NAME = 0xFFFFFFFF;
constexpr size_t LONGEST_SHORT_NAME = 12;

// The image FatFs works on: its functions for the drive know only the number of the drive.
uint8_t* writable = nullptr;
const uint8_t* readable = nullptr;
uint32_t sector_count = 0;

bool is_inside(uint32_t sector, uint32_t count) {
    return count <= sector_count && sector <= sector_count - count;
}

DSTATUS drive_status(BYTE) {
    return writable ? 0 : STA_PROTECT;
}

DRESULT drive_read(BYTE, BYTE* data, uint32_t sector, UINT count) {
    if (!is_inside(sector, count)) return RES_PARERR;
    std::memcpy(data, readable + sector * SECTOR_BYTES, count * SECTOR_BYTES);
    return RES_OK;
}

DRESULT drive_write(BYTE, const BYTE* data, uint32_t sector, UINT count) {
    if (!writable) return RES_WRPRT;
    if (!is_inside(sector, count)) return RES_PARERR;
    std::memcpy(writable + sector * SECTOR_BYTES, data, count * SECTOR_BYTES);
    return RES_OK;
}

DRESULT drive_control(BYTE, BYTE command, void* value) {
    switch (command) {
        case CTRL_SYNC: return RES_OK;
        case GET_SECTOR_COUNT: *static_cast<LBA_t*>(value) = sector_count; return RES_OK;
        case GET_SECTOR_SIZE: *static_cast<WORD*>(value) = SECTOR_BYTES; return RES_OK;
        case GET_BLOCK_SIZE: *static_cast<DWORD*>(value) = 1; return RES_OK;
        default: return RES_PARERR;
    }
}

uint32_t word(const uint8_t* at) {
    return at[0] | at[1] << 8;
}

}  // namespace

FatVolume::FatVolume(uint8_t* image, uint32_t size) : FatVolume(const_cast<const uint8_t*>(image), size) {
    writable = image;
}

FatVolume::FatVolume(const uint8_t* image, uint32_t size) : image_(image), fat_(std::make_unique<FATFS>()) {
    writable = nullptr;
    readable = image;
    sector_count = size / SECTOR_BYTES;
    const ff_diskio_impl_t drive = {drive_status, drive_status, drive_read, drive_write, drive_control};
    ff_diskio_register(DRIVE, &drive);
    f_mount(fat_.get(), ROOT.c_str(), 0);
}

FatVolume::~FatVolume() {
    f_mount(nullptr, ROOT.c_str(), 0);
    ff_diskio_unregister(DRIVE);
}

bool FatVolume::format(uint32_t clusters, uint32_t entries) {
    const auto fat_sectors = [] { return (sector_count * 2 + 4 + SECTOR_BYTES - 1) / SECTOR_BYTES; };  // for FAT16
    const auto root_sectors = [&]() -> uint32_t {
        const uint32_t others = 1 + fat_sectors() + clusters;
        return std::min((entries + ENTRIES_PER_SECTOR - 1) / ENTRIES_PER_SECTOR,
                        sector_count > others ? sector_count - others : 0);
    };
    uint32_t root = root_sectors();
    // Some systems draw the line between FAT12 and FAT16 a few clusters off, so the volume stays away from it.
    if (sector_count >= FAT12_CLUSTERS && sector_count < FAT12_CLUSTERS + 16 + 1 + fat_sectors() + root) {
        sector_count = FAT12_CLUSTERS - 16;
        root = root_sectors();
    }
    if (root == 0) return false;
    const MKFS_PARM options = {FM_FAT | FM_SFD, 1, 1, root * ENTRIES_PER_SECTOR, SECTOR_BYTES};  // one FAT
    std::vector<uint8_t> buffer(8 * SECTOR_BYTES);
    return f_mkfs(ROOT.c_str(), &options, buffer.data(), buffer.size()) == FR_OK;
}

FRESULT FatVolume::create(const std::string& name, FIL& file) {
    return f_open(&file, (ROOT + name).c_str(), FA_WRITE | FA_CREATE_NEW);
}

bool FatVolume::leave_unmarked(const std::string& name) {
    return f_chmod((ROOT + name).c_str(), 0, AM_ARC) == FR_OK;
}

bool FatVolume::read_files(std::vector<DiskFile>& files, bool& lost_clusters) {
    files.clear();
    // FatFs checks the boot sector, but not whether the volume ends inside the image.
    if (f_mount(fat_.get(), ROOT.c_str(), 1) != FR_OK) return false;
    if (fat_->fs_type != FS_FAT12 && fat_->fs_type != FS_FAT16) return false;
    if (fat_->database + (fat_->n_fatent - 2) * fat_->csize > sector_count) return false;
    const uint8_t media = image_[fat_->volbase * SECTOR_BYTES + 21];
    if ((next(0) & 0xFF) != media) return false;  // the first entry of every FAT repeats this byte

    taken_.assign(fat_->n_fatent, false);
    folders_.assign(1, 0);
    limited_files_ = 0;
    bool last = false;
    if (!check_entries(image_ + fat_->dirbase * SECTOR_BYTES, fat_->n_rootdir, true, files, last)) return false;
    for (size_t i = 1; i < folders_.size(); i++) {  // the list grows meanwhile
        if (!check_folder(folders_[i], files)) return false;
    }
    lost_clusters = false;
    for (uint32_t cluster = 2; cluster < fat_->n_fatent; cluster++) {
        if (next(cluster) != 0 && !taken_[cluster]) lost_clusters = true;
    }
    size_t count = 0;
    for (uint32_t folder : folders_) {
        if (!read_names(folder, files, count)) return false;
    }
    return count == files.size();
}

const uint8_t* FatVolume::read(uint32_t& cluster, uint32_t left, uint32_t& size) const {
    const uint8_t* start = content(cluster);
    uint32_t last;
    size = 0;
    do {
        size += cluster_bytes();
        last = cluster;
        cluster = next(cluster);
    } while (size < left && cluster == last + 1);
    size = std::min(size, left);
    return start;
}

// The entry of a cluster in the FAT: the next cluster of the file, an end mark, or 0 for a free cluster.
uint32_t FatVolume::next(uint32_t cluster) const {
    const uint8_t* fat = image_ + fat_->fatbase * SECTOR_BYTES;
    if (fat_->fs_type == FS_FAT16) return word(fat + 2 * cluster);
    const uint32_t both = word(fat + cluster + cluster / 2);
    return cluster % 2 == 0 ? both & 0x0FFF : both >> 4;
}

bool FatVolume::is_end(uint32_t number) const {
    return number >= (fat_->fs_type == FS_FAT16 ? 0xFFF8 : 0x0FF8);
}

const uint8_t* FatVolume::content(uint32_t cluster) const {
    return image_ + (fat_->database + (cluster - 2) * fat_->csize) * SECTOR_BYTES;
}

// Marks the clusters from `first` on as taken and counts them. False if one is taken already or does not exist.
bool FatVolume::take_chain(uint32_t first, uint32_t& count) {
    count = 0;
    for (uint32_t cluster = first; !is_end(cluster); cluster = next(cluster)) {
        if (cluster < 2 || cluster >= fat_->n_fatent || taken_[cluster]) return false;
        taken_[cluster] = true;
        count++;
    }
    return count > 0;
}

// Checks the entries of a folder, or of a part of it, and adds its files to `files`, still without names. It skips the
// same entries as FatFs: deleted ones, "." and "..", parts of long names and the volume label.
bool FatVolume::check_entries(const uint8_t* entries, uint32_t count, bool in_root, std::vector<DiskFile>& files,
                              bool& last) {
    for (const uint8_t* entry = entries; entry < entries + count * ENTRY_BYTES; entry += ENTRY_BYTES) {
        const uint8_t attributes = entry[11] & 0x3F;
        last = entry[0] == 0;
        if (last) return true;
        if (entry[0] == 0xE5 || entry[0] == '.' || attributes == LONG_NAME) continue;
        if ((attributes & ~AM_ARC) == VOLUME_LABEL) continue;
        if (attributes & VOLUME_LABEL) return false;

        const uint32_t first = word(entry + 26), size = word(entry + 28) | word(entry + 30) << 16;
        uint32_t clusters = 0;
        if (attributes & AM_DIR) {
            if (!take_chain(first, clusters)) return false;
            folders_.push_back(first);
            continue;
        }
        if (first != 0 && !take_chain(first, clusters)) return false;
        if (clusters != size / cluster_bytes() + (size % cluster_bytes() != 0)) return false;
        if ((in_root || size == 0) && ++limited_files_ > MOST_FILES) return false;
        files.push_back({"", !in_root, size, first});
        files.back().is_written = (attributes & AM_ARC) != 0;
    }
    return true;
}

bool FatVolume::check_folder(uint32_t cluster, std::vector<DiskFile>& files) {
    for (bool last = false; !last && !is_end(cluster); cluster = next(cluster)) {
        if (!check_entries(content(cluster), cluster_bytes() / ENTRY_BYTES, false, files, last)) return false;
    }
    return true;
}

// Lets FatFs read the names in a folder, 0 for the root folder. It finds the files in the same order as
// `check_entries`. `count` is the number of files that have their name already.
bool FatVolume::read_names(uint32_t folder, std::vector<DiskFile>& files, size_t& count) {
    const uint8_t* root_entries = image_ + fat_->dirbase * SECTOR_BYTES;
    FF_DIR directory;
    const auto found = std::make_unique<FILINFO>();
    if (f_opendir(&directory, ROOT.c_str()) != FR_OK) return false;
    // FatFs opens other folders only by their path, which can be longer than it accepts.
    directory.obj.sclust = folder;
    if (f_rewinddir(&directory) != FR_OK) return false;
    for (;;) {
        if (f_readdir(&directory, found.get()) != FR_OK) return false;
        if (found->fname[0] == 0) return true;
        if (found->fattrib & AM_DIR) continue;
        if (count == files.size()) return false;
        DiskFile& file = files[count++];
        if (file.in_folder != (folder != 0) || file.size != found->fsize) return false;
        file.name = found->fname;
        // The first entry of a long name tells how many there are, for 13 characters each. FatFs gives the short name
        // instead when the long one does not fit into 255 bytes of UTF-8.
        file.is_short_name = folder == 0 && directory.blk_ofs != NO_LONG_NAME &&
                             (root_entries[directory.blk_ofs] & 0x3F) > 1 && file.name.size() <= LONGEST_SHORT_NAME;
    }
}
