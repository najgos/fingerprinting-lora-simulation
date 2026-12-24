// A FAT volume in memory: the USB disk. FatFs makes it and reads the names on it.
#pragma once

#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include "ff.h"

constexpr uint32_t SECTOR_BYTES = 512;

struct DiskFile {
    std::string name;
    uint32_t size;
    uint32_t cluster;  // the first one, 0 for an empty file
};

// Only one at a time, and nobody else may change the image while it exists.
class FatVolume {
public:
    FatVolume(uint8_t* image, uint32_t size);
    FatVolume(const uint8_t* image, uint32_t size);  // read only
    ~FatVolume();
    FatVolume(const FatVolume&) = delete;
    FatVolume& operator=(const FatVolume&) = delete;

    // Makes an empty volume with clusters of one sector, so many of them at least. The root folder gets the entries
    // asked for if there is space for them: a file takes one, and one more per 13 characters of its name.
    bool format(uint32_t clusters, uint32_t entries);
    FRESULT create(const std::string& name, FIL& file);

    // Checks the whole volume and gives the files of the root folder. False if it is damaged: a wrong boot sector, a
    // file whose clusters do not agree with its size, clusters that belong to two files or, unless they are allowed, to
    // none, or more than 1024 files. The image may hold any bytes.
    bool read_files(bool allow_lost_clusters, std::vector<DiskFile>& files);

    // The next bytes of a file given by `read_files`, of which `left` are left. Moves `cluster` on.
    const uint8_t* read(uint32_t& cluster, uint32_t left, uint32_t& size) const;

private:
    void attach(uint8_t* writable, const uint8_t* image, uint32_t size);
    uint32_t next(uint32_t cluster) const;
    bool is_end(uint32_t number) const;
    const uint8_t* content(uint32_t cluster) const;
    uint32_t cluster_bytes() const { return fat_->csize * SECTOR_BYTES; }
    bool take_chain(uint32_t first, uint32_t& count);
    bool check_entries(const uint8_t* entries, uint32_t count, std::vector<DiskFile>* files, bool& last);
    bool check_folder(uint32_t cluster);
    bool read_names(std::vector<DiskFile>& files);

    const uint8_t* image_ = nullptr;
    std::unique_ptr<FATFS> fat_;
    std::vector<bool> taken_;        // the clusters that belong to a file or folder
    std::vector<uint16_t> folders_;  // the first clusters of all folders found so far
};
