"""What TinyUSB reports, made into the events that DiskSession expects ("What the board must report" there)."""
import pytest


@pytest.mark.parametrize("reports, events", [
    # A computer resets the device twice before it sets it up. Each of the 3 parts of the device is reported.
    (["1 sleep", "2 wake", "3 reset", "4 reset", "5 set-up", "5 set-up", "6 set-up"], ["5 connected"]),
    # Asleep, awake as before.
    (["1 set-up", "10 sleep", "11 sleep", "20 wake", "21 wake"], ["1 connected", "10 suspended", "20 resumed"]),
    # The cable is pulled and plugged in again: not awake before the device is set up.
    (["1 set-up", "10 sleep", "20 wake", "21 reset", "30 set-up"],
     ["1 connected", "10 suspended", "20 resumed", "21 suspended", "30 connected"]),
    (["1 set-up", "10 sleep", "20 reset", "21 wake", "30 set-up"], ["1 connected", "10 suspended", "30 connected"]),
    # Restarted, or configuration 0, without a sleep.
    (["1 set-up", "10 reset", "20 set-up"], ["1 connected", "10 suspended", "20 connected"]),
    # Many writes are one event with the last time, but stay in order with the others.
    (["1 set-up", *(f"{t} write" for t in range(100, 200)), "200 eject", "201 write"],
     ["1 connected", "199 written", "200 ejected", "201 written"]),
    (["1 set-up", "2 write", "3 take", "4 write", "5 write"], ["1 connected", "2 written", "5 written"]),
])
def test_order(host, reports, events):
    assert host.ok("usb-events", data="\n".join([*reports, "999 take"]).encode()).decode().splitlines() == events


def test_too_many_events(host):
    """Nobody takes them for a long time: the last one tells how things are now."""
    reports = [f"{t} {word}" for t in range(0, 1000, 10) for word in ("set-up", "reset")]
    events = host.ok("usb-events", data="\n".join([*reports, "999 set-up", "999 take"]).encode()).decode().splitlines()
    assert len(events) == 32 and events[0] == "0 connected" and events[-1] == "999 connected"
