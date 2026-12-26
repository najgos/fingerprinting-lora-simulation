// The USB disk: a copy of the files in the flash for the computer, and what of its changes is taken back.
#pragma once

#include "store.h"

// The disk is this much larger than the flash: the tables of the FAT and small files need more space there.
constexpr uint32_t DISK_EXTRA_BYTES = 256 * 1024;

// Makes the disk in `image` from all files. It does not change the flash. Status::no_space when the files do not fit:
// that takes a full flash and about 500 files of a few bytes, each of which fills 512 bytes on the disk.
Status make_disk(Store& store, uint8_t* image, uint32_t size);

// Takes the changes over into the flash. The image must not change meanwhile.
//  - It is checked first: a damaged one (Status::damaged_disk) or one that does not fit changes nothing.
//  - New files come over, and changed ones, except recordings: they stay as they are.
//  - With `deletions`, files that are gone from the disk are removed. But a recording stays when its content is still
//    in any file of the disk, also in a folder; files the flash already holds unchanged do not count: the content is
//    safe there. And all stay when the disk may hold one unseen: clusters that belong to no file, or a recording that
//    is not taken over (in a folder, hidden, under an impossible name) and whose content is not in the flash.
//  - A renamed file is renamed in the flash too, not deleted and written again: a power cut in between would lose it.
//  - Folders and files whose names begin with a dot are ignored.
struct TakenOver {
    std::vector<std::string> kept;  // recordings that stay against the disk, new files with impossible or long names
    bool has_files = false;  // the computer has written files that the flash holds now, also ones it held already
};
Status take_over(Store& store, const uint8_t* image, uint32_t size, bool deletions, TakenOver& result);
