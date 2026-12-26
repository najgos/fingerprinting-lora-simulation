// fwhost: the code of the firmware on a simulated flash. See "Interface" in .autopilot/DECISIONS.md.
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <iterator>
#include <string>
#include <vector>

#include "chips_player.h"
#include "hand_player.h"
#include "littlefs_files.h"
#include "position_command.h"
#include "scan_player.h"
#include "serial_files.h"
#include "session_player.h"
#include "site_commands.h"
#include "station_player.h"
#include "store.h"
#include "text.h"
#include "transmitter_player.h"
#include "trial_player.h"
#include "usb_disk.h"
#include "usb_events.h"
#include "walk_player.h"

namespace {

int finish(Status status, Store& store, const std::string& name) {
    switch (status) {
        case Status::ok: return 0;
        case Status::not_found: return refuse("there is no file " + name);
        case Status::bad_name: return refuse("a file cannot have this name");  // not repeated: it may hold line ends
        case Status::no_space: {
            int32_t blocks = 0;
            store.free_blocks(blocks);
            const std::string bytes = std::to_string(std::max<int32_t>(blocks, 0) * BLOCK_BYTES);
            return refuse("not enough space for " + name + ", " + bytes + " bytes are free");
        }
        case Status::damaged_disk: return refuse("the disk is damaged, nothing was taken over");
        case Status::interrupted:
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

Status get(Store& store, const std::string& name, bool internal) {
    std::unique_ptr<OpenFile> file;
    const Status status = internal ? store.open_internal(name, file) : store.open(name, file);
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

int disk_export(Store& store, uint32_t flash_size, const std::string& path) {
    std::vector<uint8_t> image(flash_size + DISK_EXTRA_BYTES);
    const Status status = make_disk(store, image.data(), image.size());
    if (status == Status::no_space) return refuse("the files do not fit on the disk");
    if (status != Status::ok) return finish(status, store, "");
    std::ofstream file(path, std::ios::binary);
    file.write(reinterpret_cast<const char*>(image.data()), image.size());
    file.close();
    return file ? 0 : refuse("the file of the disk cannot be written");
}

int disk_import(Store& store, const std::string& path, bool deletions) {
    std::ifstream file(path, std::ios::binary);
    if (!file) return refuse("the file of the disk cannot be read");
    const std::vector<uint8_t> image(std::istreambuf_iterator<char>(file), {});
    TakenOver result;
    const Status status = take_over(store, image.data(), image.size(), deletions, result);
    if (status != Status::ok) return finish(status, store, "the changes on the disk");
    for (const std::string& name : result.kept) std::cout << "kept " << name << "\n";
    std::cout << "Saved\n";
    return 0;
}

int disk_session(Store& store, uint32_t flash_size) {
    std::vector<SessionEvent> events;
    std::string error;
    if (!read_events(std::cin, flash_size + DISK_EXTRA_BYTES, events, error)) return refuse(error);
    play_session(store, flash_size + DISK_EXTRA_BYTES, events);
    return 0;
}

// Reads lines `MS WORD`: what TinyUSB reports, or `take`, which prints all events for the session as `MS EVENT`.
int usb_events() {
    const char* const names[] = {"connected", "suspended", "resumed", "written", "ejected"};
    UsbEvents events;
    uint32_t time;
    std::string word;
    while (std::cin >> time >> word) {
        if (word == "set-up") events.set_up(time);
        if (word == "reset") events.reset(time);
        if (word == "sleep") events.sleep(time);
        if (word == "wake") events.wake(time);
        if (word == "write") events.write(time);
        if (word == "eject") events.eject(time);
        if (word != "take") continue;
        const bool writes = events.has_writes();
        bool found = false;
        UsbEvent event;
        while (events.take(event)) {
            std::cout << event.time << " " << names[event.kind] << "\n";
            found = found || event.kind == UsbEvent::written;
        }
        if (writes != found) return refuse("has_writes is wrong");
    }
    return 0;
}

class StandardOutput : public SerialPort {
public:
    void send(const std::string& bytes) override { std::cout << bytes << std::flush; }
};

int serial(Store& store) {
    std::signal(SIGPIPE, SIG_IGN);  // the flash must be written back also when nobody listens any more
    StandardOutput port;
    SerialFiles files(store, port, nullptr);
    char bytes[4096];
    ssize_t size;
    while ((size = read(STDIN_FILENO, bytes, sizeof bytes)) > 0) files.receive(bytes, size, 0);
    return 0;
}

int format(SimulatedFlash& flash, const std::string& size_text) {
    uint32_t size = 0;
    // Two blocks for the folder and some for a file and its successor.
    if (!read_number(size_text, size) || size % BLOCK_BYTES != 0 || size < 8 * BLOCK_BYTES) {
        return refuse("the size must be a multiple of 4096 bytes, at least 32768");
    }
    flash.create(size);
    return LittlefsFiles(flash).format() == Status::ok ? 0 : refuse("the flash could not be formatted");
}

int run_on_files(SimulatedFlash& flash, const std::vector<std::string>& args) {
    if (!flash.load()) return refuse("the file of the flash cannot be read");
    ScanPlayer scan(flash);
    WalkPlayer walk(flash);
    HandPlayer hand(flash);
    ReceiverPlayer* const player = args[0] == "scan"       ? &scan
                                   : args[0] == "walk"     ? static_cast<ReceiverPlayer*>(&walk)
                                   : args[0] == "receiver" ? &hand
                                                           : nullptr;
    if (player != nullptr) {
        const std::string problem = player->read({args.begin() + (player == &scan ? 3 : 2), args.end()}, std::cin);
        if (!problem.empty()) return refuse(problem);
        flash.set_timer(player);
    }
    LittlefsFiles files(flash);
    if (flash.size() % BLOCK_BYTES != 0 || files.mount() != Status::ok) return refuse("this flash is not formatted");
    Store store(files);
    const std::string& command = args[0];
    if (command == "list") return finish(list(store), store, "");
    if (command == "disk-session") return disk_session(store, flash.size());
    if (command == "serial") return serial(store);
    if (command == "usb-events") return usb_events();
    if (command == "station") return show_station(store);
    if (command == "radio") return radio();
    if (command == "walk") return walk.play(store);
    if (command == "receiver") return hand.play(store, flash.size());
    const std::string& name = args[2];
    if (command == "scan") return scan.play(store, name);
    if (command == "plan" || command == "map" || command == "route") {
        std::unique_ptr<OpenFile> file;
        const Status status = store.open(name, file);
        if (status != Status::ok) return finish(status, store, name);
        if (command == "route") return show_route(*file, args[4]);
        const std::vector<std::string> more(args.begin() + 3, args.end());
        return command == "plan" ? show_plan(*file, more) : show_map(store, *file, more);
    }
    if (command == "get" || command == "get-internal") {
        return finish(get(store, name, command == "get-internal"), store, name);
    }
    if (command == "put") return finish(put(store, name), store, name);
    if (command == "append") return finish(append(store, name), store, name);
    if (command == "disk-export") return disk_export(store, flash.size(), name);
    return disk_import(store, name, args[3] == "--eject");
}

// Whether the command exists and has the right number of arguments.
bool is_complete(const std::vector<std::string>& args) {
    if (args.empty()) return false;
    for (const char* command : {"list", "disk-session", "serial", "usb-events", "station", "radio"}) {
        if (args[0] == command) return args.size() == 2;
    }
    if (args[0] == "walk" || args[0] == "receiver" || args[0] == "transmitter") return args.size() >= 2;
    if (args[0] == "plan" || args[0] == "map" || args[0] == "scan") return args.size() >= 3;
    if (args[0] == "route") return args.size() == 5 && args[3] == "--site";
    if (args[0] == "disk-import") return args.size() == 4 && (args[3] == "--eject" || args[3] == "--unplug");
    for (const char* command : {"format", "put", "get", "get-internal", "append", "disk-export"}) {
        if (args[0] == command) return args.size() == 3;
    }
    return false;
}

}  // namespace

int refuse(const std::string& reason) {
    std::cout << "error: " << reason << "\n";
    return 1;
}

int main(int count, char** values) {
    std::vector<std::string> args(values + 1, values + count);
    uint32_t cut_at = 0;
    bool show_operations = false;
    while (!args.empty() && args[0].rfind("--", 0) == 0) {
        size_t used = 1;
        if (args[0] == "--count") {
            show_operations = true;
        } else if (args[0] == "--cut" && args.size() > 1 && read_number(args[1], cut_at) && cut_at > 0) {
            used = 2;
        } else {
            return refuse("wrong option " + args[0]);
        }
        args.erase(args.begin(), args.begin() + used);
    }
    if (args.size() >= 2 && args[0] == "stations") return play_stations(args[1], {args.begin() + 2, args.end()});
    if (args.size() >= 2 && args[0] == "position") return show_positions(args[1], {args.begin() + 2, args.end()});
    if (!args.empty() && is_trial(args[0])) return play_trial(args[0], {args.begin() + 1, args.end()}, std::cin);
    if (!is_complete(args)) {
        return refuse("usage: fwhost [--cut N] [--count] format FLASH SIZE | list FLASH | (put|get|append) FLASH NAME"
                      " | disk-export FLASH IMAGE | disk-import FLASH IMAGE (--eject|--unplug)"
                      " | (disk-session|serial|station) FLASH | plan FLASH NAME [NODE...]"
                      " | map FLASH NAME [--plan NAME] [--memory BYTES] | route FLASH NAME --site ID"
                      " | scan FLASH NAME [--ppm P] [--erase MS] [--program MS]"
                      " | walk FLASH [--map NAME] [--plan NAME] [--route NAME] [--seed N] [--ppm P] [--erase MS]"
                      " [--program MS] [--calculate MS]"
                      " | receiver FLASH [--seed N] [--ppm P] [--erase MS] [--program MS] [--calculate MS]"
                      " [--shots DIR] [--chips LOG [--read MS]]"
                      " | transmitter FLASH [--seed N] [--ppm P] [--erase MS] [--program MS] [--send-delay US]"
                      " [--read MS] --chips LOG"
                      " | radio-trial [--seed N] [--ppm P] [--send-delay US] [--late US] --chips LOG"
                      " | (screen-trial|buttons-trial) --chips LOG"
                      " | stations PLAN [--seed N] [--ppm A,B,C,D] [--battery MV]"
                      " | position MAPFILE [--seed N] [--numbers FILE] [--particles FILE] [--dump FILE]");
    }

    const bool is_on_chips = args[0] == "receiver" && std::find(args.begin(), args.end(), "--chips") != args.end();
    SimulatedFlash flash(args[1], cut_at);
    int code = args[0] == "format"        ? format(flash, args[2])
               : is_on_chips              ? play_receiver_on_chips(flash, {args.begin() + 2, args.end()}, std::cin)
               : args[0] == "transmitter" ? play_transmitter(flash, {args.begin() + 2, args.end()}, std::cin)
                                          : run_on_files(flash, args);
    if (flash.operations() > 0 && !flash.save()) code = refuse("the file of the flash cannot be written");
    if (show_operations) std::cerr << "operations " << flash.operations() << "\n";
    std::cout.flush();
    return std::cout ? code : 1;
}
