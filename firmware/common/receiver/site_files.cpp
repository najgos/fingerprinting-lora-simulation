#include "site_files.h"

#include <string_view>

namespace {

// Without the version: a file for a newer firmware is refused with the reason, not overlooked.
constexpr std::string_view STARTS[FILE_KINDS] = {"#lorasim-plan,", "LMAP", "#lorasim-route,"};
constexpr std::string_view BYTE_ORDER_MARK = "\xEF\xBB\xBF";  // an editor has put it there: refused too

}  // namespace

Status find_site_files(Store& store, SiteFiles& found) {
    found = SiteFiles{};
    std::vector<FileInfo> files;
    Status status = store.list(files);
    if (status != Status::ok) return status;
    for (const FileInfo& info : files) {
        std::unique_ptr<OpenFile> file;
        status = store.open(info.name, file);
        if (status != Status::ok) return status;
        char bytes[20];
        const int32_t size = file->read(bytes, sizeof bytes);
        if (size < 0) return Status::failed;
        if (is_recording_name(info.name) || is_recording_start(bytes, size)) found.recordings++;
        std::string_view start(bytes, size);
        if (start.substr(0, BYTE_ORDER_MARK.size()) == BYTE_ORDER_MARK) start.remove_prefix(BYTE_ORDER_MARK.size());
        for (uint8_t kind = 0; kind < FILE_KINDS; kind++) {
            if (start.substr(0, STARTS[kind].size()) == STARTS[kind]) found.names[kind].push_back(info.name);
        }
    }
    return Status::ok;
}
