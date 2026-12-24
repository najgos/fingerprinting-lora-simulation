// fwhost: the code of the firmware on a simulated flash. See "Interface" in .autopilot/DECISIONS.md.
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <string>
#include <vector>

#include "littlefs_files.h"
#include "store.h"

namespace {

// Prints why a command is refused; its result is the exit code.
int refuse(const std::string& reason) {
    std::cout << "error: " << reason << "\n";
    return 1;
}

int finish(Status status, Store& store, const std::string& name) {
    switch (status) {
        case Status::ok: return 0;
        case Status::not_found: return refuse("there is no file " + name);
        case Status::bad_name: return refuse("a file cannot have this name");  // not repeated: it may hold line ends
        case Status::no_space: {
            uint32_t bytes = 0;
            store.free_bytes(bytes);
            return refuse("not enough space for " + name + ", " + std::to_string(bytes) + " bytes are free");
        }
        case Status::failed: break;
    }
    return refuse("the flash could not be read or written");
}

Status list(Store& store) {
    std::vector<FileInfo> files;
    const Status status = store.list(files);
    if (status != Status::ok) return status;
    for (const FileInfo& file : files) std::cout << file.size << " " << file.name << "\n";
    return Status::ok;
}

Status get(Store& store, const std::string& name) {
    std::unique_ptr<OpenFile> file;
    const Status status = store.open(name, file);
    if (status != Status::ok) return status;
    std::vector<char> part(BLOCK_BYTES);
    int32_t size;
    while ((size = file->read(part.data(), part.size())) > 0) std::cout.write(part.data(), size);
    return size < 0 ? Status::failed : Status::ok;
}

Status put(Store& store, const std::string& name) {
    std::unique_ptr<Writer> writer;
    Status status = store.replace(name, writer);
    std::vector<char> part(BLOCK_BYTES);
    while (status == Status::ok && std::cin) {
        std::cin.read(part.data(), part.size());
        status = writer->write(part.data(), std::cin.gcount());
    }
    return status == Status::ok ? writer->commit() : status;
}

Status append(Store& store, const std::string& name) {
    std::unique_ptr<Writer> writer;
    Status status = store.append(name, writer);
    std::string line;
    for (int count = 1; status == Status::ok && std::getline(std::cin, line); count++) {
        if (!std::cin.eof()) line += '\n';
        status = writer->write(line.data(), line.size());
        if (status == Status::ok) status = writer->commit();
        if (status == Status::ok) std::cout << "synced " << count << std::endl;
    }
    return status;
}

bool parse_number(const std::string& text, uint32_t& number) {
    if (text.empty() || text.size() > 9 || text.find_first_not_of("0123456789") != std::string::npos) return false;
    number = std::stoul(text);
    return true;
}

int format(SimulatedFlash& flash, const std::string& size_text) {
    uint32_t size = 0;
    // Two blocks for the folder and some for a file and its successor.
    if (!parse_number(size_text, size) || size % BLOCK_BYTES != 0 || size < 8 * BLOCK_BYTES) {
        return refuse("the size must be a multiple of 4096 bytes, at least 32768");
    }
    flash.create(size);
    return LittlefsFiles(flash).format() == Status::ok ? 0 : refuse("the flash could not be formatted");
}

int run_on_files(const std::string& command, SimulatedFlash& flash, const std::string& name) {
    if (!flash.load()) return refuse("the file of the flash cannot be read");
    LittlefsFiles files(flash);
    if (flash.size() % BLOCK_BYTES != 0 || files.mount() != Status::ok) return refuse("this flash is not formatted");
    Store store(files);
    const Status status = command == "list"  ? list(store)
                          : command == "get" ? get(store, name)
                          : command == "put" ? put(store, name)
                                             : append(store, name);
    return finish(status, store, name);
}

}  // namespace

int main(int count, char** values) {
    std::vector<std::string> args(values + 1, values + count);
    uint32_t cut_at = 0;
    bool show_operations = false;
    while (!args.empty() && args[0].rfind("--", 0) == 0) {
        size_t used = 1;
        if (args[0] == "--count") {
            show_operations = true;
        } else if (args[0] == "--cut" && args.size() > 1 && parse_number(args[1], cut_at) && cut_at > 0) {
            used = 2;
        } else {
            return refuse("wrong option " + args[0]);
        }
        args.erase(args.begin(), args.begin() + used);
    }
    const std::string command = args.empty() ? "" : args[0];
    const bool takes_two = command == "format" || command == "put" || command == "get" || command == "append";
    if (args.size() != (takes_two ? 3 : 2) || (!takes_two && command != "list")) {
        return refuse("usage: fwhost [--cut N] [--count] format FLASH SIZE | list FLASH | (put|get|append) FLASH NAME");
    }

    SimulatedFlash flash(args[1], cut_at);
    const std::string last = takes_two ? args[2] : "";
    int code = command == "format" ? format(flash, last) : run_on_files(command, flash, last);
    if (flash.operations() > 0 && !flash.save()) code = refuse("the file of the flash cannot be written");
    if (show_operations) std::cerr << "operations " << flash.operations() << "\n";
    std::cout.flush();
    return std::cout ? code : 1;
}
