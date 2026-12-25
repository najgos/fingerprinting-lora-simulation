// Which of the files in the flash are plans, maps and routes.
#pragma once

#include "store.h"

enum class FileKind : uint8_t { plan, map, route };
constexpr uint8_t FILE_KINDS = 3;

struct SiteFiles {
    std::vector<std::string> names[FILE_KINDS];  // in the order of the flash
    uint32_t recordings = 0;

    const std::vector<std::string>& of(FileKind kind) const { return names[static_cast<uint8_t>(kind)]; }
};

// Goes by the first bytes of the files, not by their names. Whether a file is good shows only when it is read.
Status find_site_files(Store& store, SiteFiles& found);
