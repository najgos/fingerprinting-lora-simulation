#include "usb_disk_by_hand.h"

namespace {

constexpr uint32_t KEPT_ROWS = 4;  // for the names of files that were not taken over

uint32_t milliseconds(int64_t time) {
    return static_cast<uint32_t>(time / 1000);
}

const char* reason_of(Status status) {
    switch (status) {
        case Status::interrupted: return "the copying was interrupted, copy again";
        case Status::damaged_disk: return "the disk is damaged, copy again";
        case Status::no_space: return "there is not enough room";
        default: return "the memory has failed";
    }
}

std::vector<Text> with_reason(const char* headline, const char* reason) {
    Screen screen;
    screen.add(headline, Tone::bad, Form::large);
    screen.add_long(reason);
    return std::move(screen.texts);
}

// As many of these files as there is room for.
void add_kept(Screen& screen, const std::vector<std::string>& kept) {
    const std::vector<std::string> names = shown_names(kept);
    uint32_t rows = 0;
    size_t named = 0;
    for (; named < names.size(); named++) {
        const std::string line = "kept " + names[named];
        const bool is_long = line.size() > Screen::CHARACTERS;
        rows += is_long ? 2 : 1;
        if (rows > KEPT_ROWS) break;
        if (is_long) screen.add("kept", Tone::attention);
        screen.add(is_long ? names[named] : line, Tone::attention);
    }
    if (named < names.size()) screen.add("and " + std::to_string(names.size() - named) + " more");
}

}  // namespace

// --- events ----------------------------------------------------------------------------------------------------------

void UsbDiskByHand::happened(UsbEvent::Kind kind, int64_t time) {
    now_ = time;
    const uint32_t now = milliseconds(time);
    switch (kind) {
        case UsbEvent::connected: return session_.connected(now);
        case UsbEvent::suspended: return session_.suspended(now);
        case UsbEvent::resumed: return session_.resumed(now);
        case UsbEvent::ejected:
            is_used_ = true;
            return session_.ejected(now);
        case UsbEvent::written:
            is_used_ = true;
            result_.clear();
            return session_.written(now);
    }
}

int64_t UsbDiskByHand::wake_at() const {
    const std::optional<uint32_t> wake = session_.wake_at();
    if (!wake) return NEVER;
    return (now_ / 1000 + static_cast<int32_t>(*wake - milliseconds(now_))) * 1000;  // the 32 bits may overflow
}

void UsbDiskByHand::run(int64_t now) {
    now_ = now;
    session_.run(milliseconds(now));
}

bool UsbDiskByHand::keep_away(int64_t now) {
    now_ = now;
    return session_.start_measurement(milliseconds(now));
}

void UsbDiskByHand::let_come(int64_t now) {
    now_ = now;
    session_.finish_measurement(milliseconds(now));
}

// --- what the session does -------------------------------------------------------------------------------------------

void UsbDiskByHand::making_disk() {
    state_ = State::making;
    keeper_.show_now();
    usb_.making_disk();
}

void UsbDiskByHand::show_disk() {
    state_ = State::there;
    is_used_ = false;
    result_.clear();
    keeper_.drop_disk_messages();  // or, when this disk goes, the result of an earlier one would come first
    usb_.show_disk();
}

void UsbDiskByHand::hide_disk() {
    usb_.hide_disk();
    state_ = State::leaving;
    keeper_.show_now();
}

void UsbDiskByHand::hold_writes(bool held) {
    usb_.hold_writes(held);
    is_saving_ = held;
    if (held) keeper_.show_now();
}

void UsbDiskByHand::saved(const std::vector<std::string>& kept) {
    usb_.saved(kept);
    if (is_used_) has_lost_copy_ = false;  // a sleeping computer lets an untouched disk go too
    Screen screen;
    screen.add("SAVED", Tone::good, Form::large);
    add_kept(screen, kept);
    show_result(std::move(screen.texts));
}

void UsbDiskByHand::failed(Status status) {
    usb_.failed(status);
    if (state_ != State::making) {
        has_lost_copy_ = has_lost_copy_ || state_ == State::leaving;
        return show_result(with_reason("NOT SAVED", reason_of(status)));
    }
    state_ = State::gone;
    if (status != Status::no_space) return tell(memory_failed("NO DISK"));
    tell({"USB", with_reason("NO DISK", "too many small files")});
}

void UsbDiskByHand::show_result(std::vector<Text> result) {
    result_ = std::move(result);
    if (state_ == State::there) return;
    state_ = State::gone;
    tell({"DISK REMOVED", result_});
}

void UsbDiskByHand::tell(Message message) {
    message.is_about_disk = true;
    keeper_.tell(message);
}

// --- the screen ------------------------------------------------------------------------------------------------------

View UsbDiskByHand::view() const {
    View view;
    Screen& screen = view.screen;
    screen.is_centred = true;
    screen.title = state_ == State::making ? "READING" : state_ == State::there ? "USB DISK" : "DISK REMOVED";
    if (state_ == State::leaving || is_saving_) {
        screen.add("SAVING", Tone::attention, Form::large);
    } else if (state_ == State::making) {
        screen.add("reading the files", Tone::quiet);
    } else if (state_ == State::there && !result_.empty()) {
        screen.texts = result_;
        if (result_.front().tone == Tone::good) screen.add("eject, then unplug", Tone::quiet);
    } else if (state_ == State::there) {
        if (has_lost_copy_) {  // a computer that slept makes a new disk by itself, before anybody has seen the message
            screen.add("an earlier copy", Tone::bad);
            screen.add("was not saved", Tone::bad);
        }
        screen.add("copy your files", Tone::attention);
        screen.add("then eject the disk", Tone::quiet);
    }
    view.no_buttons();
    return view;
}
