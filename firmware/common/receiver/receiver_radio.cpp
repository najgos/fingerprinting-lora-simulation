#include "receiver_radio.h"

#include <algorithm>

void ReceiverRadio::listen(const std::optional<RadioSettings>& settings) {
    const std::lock_guard<std::mutex> guard(lock_);
    if (has_begun_ && settings == settings_) return;
    has_begun_ = true;
    settings_ = settings;
    if (settings) radio_.use(*settings);
    else radio_.stop();
}

void ReceiverRadio::run() {
    const std::lock_guard<std::mutex> guard(lock_);
    ReceivedFrame received;
    while (radio_.take(received)) {
        if (frames_.size() == MOST) continue;
        HeardFrame frame = {received.end, received.intact, received.signal, received.size, {}};
        std::copy_n(received.bytes, std::min(received.size, FRAME_BYTES), frame.bytes);
        frames_.push_back(frame);
    }
}

int64_t ReceiverRadio::wake_at() const {
    const std::lock_guard<std::mutex> guard(lock_);
    return radio_.wake_at();
}

bool ReceiverRadio::does_not_answer() const {
    const std::lock_guard<std::mutex> guard(lock_);
    return radio_.does_not_answer();
}

bool ReceiverRadio::take(HeardFrame& frame) {
    const std::lock_guard<std::mutex> guard(lock_);
    if (frames_.empty()) return false;
    frame = frames_.front();
    frames_.pop_front();
    return true;
}
