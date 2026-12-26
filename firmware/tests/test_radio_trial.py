"""The trial of the radio: what it says when something is broken, and two played boards that ask each other.

The boards are played one after the other. The questions of the first one do not depend on answers, so the second one
hears them in a run of its own, and the first one hears the answers when it is played once more.
"""
import concurrent.futures
import re

import pytest
from conftest import CLOCK_MV, Trial, texts, typed
from test_transmitter import S, blinks, commands, times

# A frame of 10 bytes at 125 kHz, by hand: 40.25, 35.25 and 30.25 symbols of 1.024, 4.096 and 32.768 ms.
AIR = {7: 41_216, 9: 144_384, 12: 991_232}
LONGEST = 15 * S  # of a test
SUPPLIES = {1800: "02", 3000: "06"}  # what the chip is told, by its data sheet


@pytest.fixture
def board(fwhost, tmp_path):
    return Trial(fwhost, "radio-trial", tmp_path / "chips.txt")


def sent(shown, since=0):
    return [(t, rest) for t, word, rest in shown if word == "sent" and t >= since]


def result(shown, since=0):
    """The time and the text of the only result."""
    [found] = [(t, rest) for t, word, rest in shown if word == "text" and rest.startswith("RESULT: ") and t >= since]
    return found


@pytest.mark.parametrize("delay, ppm", [(0, 0), (300, 40), (1000, -40)])
def test_a_good_board(board, delay, ppm):
    shown = board.play([(30 * S, "off")], "--send-delay", delay, "--ppm", ppm)
    said = texts(shown)
    assert said[0] == "start: the power came on"
    facts = [line for line in said if re.match("chip|clock|end of|send delay|RESULT", line)]
    assert facts[:4] == ["chip: ok", "clock 1.8 V: ok", "clock 3.0 V: ok", "end of sending: ok"]
    assert abs(int(re.fullmatch(r"send delay: (\d+) us", facts[4])[1]) - delay) <= 50
    assert facts[5:] == ["RESULT: ok"]
    time, _ = result(shown)
    assert time < 5 * S and len(sent(shown)) == 3 and sent(shown)[-1][0] <= time
    log = board.pins()
    assert [w[-1] for w in log if w[1:3] == ("pin", "48")] == ["0", "1"]
    assert [c.hex()[2:4] for c in commands(log, 0x97)] == ["02", "06", SUPPLIES[CLOCK_MV]]
    assert times(log, "82")[-1] <= time and times(log, "42") == []


NO_CONTACT = "the board does not notice when a frame has been sent."
TWICE = ["clock 1.8 V: FAILED, the clock of the radio chip does not start with this voltage",
         "clock 3.0 V: FAILED, the clock of the radio chip does not start with this voltage"]


@pytest.mark.parametrize("fault, repair, facts, reason", [
    ("radio off", "radio on", ["chip: no answer"], "the radio chip does not answer."),
    ("clock 5000", "clock 1700", ["chip: ok", *TWICE], "the clock of the radio chip runs neither with 1.8 V nor with"),
    ("dio1 off", "dio1 on", ["chip: ok", "clock 1.8 V: ok", "clock 3.0 V: ok",
                             "end of sending: FAILED, the chip has told the end of 0 of 3 frames"], NO_CONTACT)])
def test_a_fault_and_its_repair(board, fault, repair, facts, reason):
    """The light tells it too, and the word `again` is enough after the repair."""
    shown = board.play([(0, fault), (20 * S, repair), (21 * S, typed("ping")), (22 * S, typed("again")),
                        (50 * S, "off")])
    said = texts(shown, until=20 * S)
    assert [line for line in said if re.match("chip|clock|end of|send delay", line)] == facts
    [failed] = [line for line in said if line.startswith("RESULT: ")]
    assert failed.startswith(f"RESULT: FAILED, {reason}")
    assert texts(shown, 21 * S, 22 * S) == ["ping: not possible, because the radio does not work"]
    time, text = result(shown, 22 * S)
    assert text == "RESULT: ok" and time < 27 * S
    log = board.pins()
    assert set(blinks(log, 5 * S, 22 * S)) == {100}
    assert blinks(log, 22 * S + 200_000, time - 1) == blinks(log, time + 200_000, 50 * S) == []
    assert len(sent(shown)) <= 6


def test_a_clock_that_needs_the_higher_voltage(board):
    shown = board.play([(0, "clock 3000"), (30 * S, "off")])
    said = texts(shown)
    assert TWICE[0] in said and "clock 3.0 V: ok" in said and "chip: ok" in said
    _, text = result(shown)
    if CLOCK_MV == 3000:
        assert text == "RESULT: ok"
        assert "the devices give the clock 3.0 V, so they do not need the other voltage" in said
    else:
        assert text.startswith("RESULT: FAILED, the clock of the radio chip runs only with 3.0 V, ")
        assert not sent(shown)


def test_a_clock_that_has_failed_by_chance(board):
    """The chip restarts twice while it is tried with its own voltage: its clock is good, so nothing is to be changed
    at once, and the word that repeats the test is enough."""
    begin = S // 2 + (CLOCK_MV == 3000) * 1_120_000
    shown = board.play([(begin, "radio restart"), (begin + 1_100_000, "radio restart"), (15 * S, typed("again")),
                        (30 * S, "off")])
    own, other = ("1.8", "3.0") if CLOCK_MV == 1800 else ("3.0", "1.8")
    said = texts(shown, until=15 * S)
    assert f"clock {other} V: ok" in said and any(x.startswith(f"clock {own} V: FAILED, the radio chip") for x in said)
    [failed] = [x for x in said if x.startswith("RESULT: ")]
    assert failed.startswith(f"RESULT: FAILED, the radio chip has worked with {other} V, but not with {own} V")
    assert "That can be chance: repeat the test with the word again" in failed
    assert result(shown, 15 * S)[1] == "RESULT: ok"


def test_a_failed_test_leaves_the_chip_quiet(board):
    """It neither listens nor sends any more."""
    shown = board.play([(0, "dio1 off"), (20 * S, "off")])
    time, text = result(shown)
    assert text.startswith("RESULT: FAILED, ")
    log = board.pins()
    assert times(log, "80")[-1] > times(log, "82")[-1] and times(log, "80")[-1] <= time + 1000


def test_a_chip_that_dies_at_any_moment(board, tmp_path):
    """The test always ends, with a result that is right, and words are obeyed soon."""
    def one(i):
        own = Trial(board.program, "radio-trial", tmp_path / f"{i}.txt")
        off = 7_001 + i * 80_021
        shown = own.play([(off, "radio off"), (off + 1_000, typed("hello")), (20 * S, "off")])
        time, text = result(shown)
        assert time < LONGEST
        assert (text == "RESULT: ok") == (off > time) or abs(off - time) < 10_000, off
        answered = next(t for t, _, rest in shown if rest.startswith("not possible: hello"))
        assert answered < off + S // 4, off
        assert set(blinks(own.pins(), max(time, off) + 5 * S, 20 * S)) == {100}

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(one, range(40)))


def test_a_chip_that_restarts_during_the_test(board):
    """Once is no fault. When it never listens for a second, it is one."""
    shown = board.play([(S, "radio restart"), (20 * S, "off")])
    assert result(shown)[1] == "RESULT: ok"
    shown = board.play([*((i * S // 2, "radio restart") for i in range(40)), (20 * S, "off")])
    assert "chip: ok" in texts(shown) and any(x.startswith("clock 1.8 V: FAILED, the radio chip does not go on")
                                              for x in texts(shown))
    assert result(shown)[1].startswith("RESULT: FAILED, ")


def test_a_chip_that_dies_after_the_test(board):
    shown = board.play([(10 * S, "radio off"), (15 * S, typed("ping")), (20 * S, "radio on"), (30 * S, "off")])
    failed, = (t for t, _, rest in shown if rest.startswith("radio: FAILED since the test, the radio chip does not an"))
    again, = (t for t, _, rest in shown if rest == "radio: works again")
    assert 10 * S < failed < 14 * S and 20 * S < again < 22 * S
    assert texts(shown, 15 * S, 20 * S) == ["ping: not possible, because the radio does not work"]
    log = board.pins()
    assert set(blinks(log, failed + 200_000, again)) == {100} and blinks(log, again + 200_000, 30 * S) == []


# --- words -----------------------------------------------------------------------------------------------------------

def test_words_end_with_cr_or_lf_or_both(board):
    events = [(10 * S, typed("a")), (11 * S, typed("b", "\n")), (12 * S, typed("c", "\r\n")), (13 * S, typed("d", "")),
              (14 * S, typed("e", "\r")), (15 * S, typed("\r\n", "\n")), (16 * S, typed("@0 1 list 0", "\n")),
              (17 * S, typed("x" * 30)), (18 * S, typed("f", "\ng\r")), (20 * S, "off")]
    said = texts(board.play(events), 9 * S)
    assert [re.match(r"not possible: (\w+)\. Words, each with Enter: again .* ping .* sf 7 to sf 12 .* log", x)[1]
            for x in said] == ["a", "b", "c", "de", "f", "g"]


def test_the_log_shows_everything_again(board):
    shown = board.play([(10 * S, typed("log")), (20 * S, "off")])
    assert len(texts(shown, 0, 10 * S)) > 8 and texts(shown, 10 * S) == texts(shown, 0, 10 * S)
    words = [f"w{i}" for i in range(150)]
    shown = board.play([*((10 * S + i, typed(word)) for i, word in enumerate(words)), (15 * S, typed("log")),
                        (20 * S, "off")])
    again = texts(shown, 15 * S)
    assert again == texts(shown, 0, 15 * S)[-len(again):] and len(again) >= 100


def test_words_during_the_test(board):
    """A new test would need more time than there is; the others are kept."""
    shown = board.play([(S, typed("sf 7")), (S, typed("again")), (S, typed("ping")), (S, typed("nothing")),
                        (20 * S, "off")])
    time, text = result(shown)
    assert text == "RESULT: ok" and len(sent(shown, time)) == 10
    assert texts(shown, S, S + 1000)[:3] == ["sf 7: comes after the test", "again: the test is still running",
                                            "ping: comes after the test"]
    assert commands(board.pins(), 0x8B)[-1][1] == 7


def test_words_while_it_asks(board):
    shown = board.play([(10 * S, typed("ping")), (12 * S, typed("ping")), (13 * S, typed("sf 11")),
                        (14 * S, typed("ping")), (20 * S, typed("again")), (39 * S, "off")])
    assert texts(shown, 12 * S, 12 * S + 50_000) == ["ping: is still running"]
    assert texts(shown, 13 * S, 13 * S + 50_000)[0] == "PING: stopped"
    assert texts(shown, 20 * S, 20 * S + 50_000)[0] == "PING: stopped"
    assert len([x for x in texts(shown) if x.startswith("PING")]) == 2
    log = board.pins()
    assert [c[1] for c in commands(log, 0x8B)][-1] == 11  # it stays so for the new test
    assert result(shown, 20 * S)[1] == "RESULT: ok"


@pytest.mark.parametrize("events, options", [
    (["0 connect"], []), (["0 frame 00 1"], []), (["0 low"], []), ([], ["--late", 100_001]), ([], ["--late", "x"]),
    ([], ["--erase", 45]), ([], ["--send-delay", 1001])])
def test_what_the_host_refuses(board, events, options):
    r = board.run([(0, line.split(" ", 1)[1]) for line in events], *options)
    assert r.returncode == 1 and r.stdout.startswith("error: ")


# --- two boards ------------------------------------------------------------------------------------------------------

def set_factor(sf):
    return [(5 * S, typed(f"sf {sf}"))] if sf != 9 else []


def ask(board, sf, answers=(), *options, more=()):
    """`answers`: [(time, event)]."""
    end = 7 * S + 130 * AIR[sf]
    return board.play([*set_factor(sf), (6 * S, typed("ping")), *answers, *more, (end, "off")], "--seed", 1, *options)


def answers_to(board, sf, questions, *options, signal="151 -20", word="frame"):
    end = 7 * S + 130 * AIR[sf]
    return board.play([*set_factor(sf), *((t, f"{word} {x} {signal}") for t, x in questions), (end, "off")],
                      "--seed", 2, *options)


def arriving(frames, signal="101 24"):
    return [(t, f"frame {x} {signal}") for t, x in frames]


@pytest.mark.parametrize("sf", [7, 9, 12])
def test_asking_alone(board, sf):
    shown = ask(board, sf)
    asked = sent(shown, 6 * S)
    assert len({x for _, x in asked}) == 10
    gaps = [b[0] - a[0] for a, b in zip(asked, asked[1:], strict=False)]
    assert all(10 * AIR[sf] <= gap <= 12 * AIR[sf] for gap in gaps)
    said = [x for x in texts(shown, 6 * S) if x.lower().startswith("ping")]
    assert said[1:] == [*(f"ping {n}: no answer" for n in range(1, 11)), "PING: 0 of 10 answered"]


@pytest.mark.parametrize("sf", [7, 9, 12])
@pytest.mark.parametrize("late", [(0, 0), (1600, 1600), (31_200, 0), (100_000, 100_000)])
@pytest.mark.parametrize("ppm, delay", [((0, 0), (300, 300)), ((40, -40), (0, 1000)), ((-40, 40), (1000, 0))])
def test_two_boards(board, sf, late, ppm, delay):
    """The clocks of the boards, and what they do not know of their chips, spoil the measurement by less than 100 us."""
    own, other = (("--late", late[i], "--ppm", ppm[i], "--send-delay", delay[i]) for i in (0, 1))
    questions = sent(ask(board, sf, (), *own), 6 * S)
    heard = answers_to(board, sf, questions, *other)
    answers = sent(heard, 6 * S)
    assert len(answers) == 10
    assert len([x for x in texts(heard) if re.fullmatch(r"question \d+ of another board: -76 dBm, -5\.0 dB, answered",
                                                        x)]) == 10
    shown = ask(board, sf, arriving(answers[:3] + answers[4:]), *own)
    assert sent(shown, 6 * S) == questions
    said = [x for x in texts(shown, 6 * S) if x.startswith("ping ")]
    good = "here -51 dBm, 6.0 dB, there -76 dBm, -5.0 dB"
    assert said == [f"ping {n}: {good if n != 4 else 'no answer'}" for n in range(1, 11)]
    [total] = [x for x in texts(shown) if x.startswith("PING")]
    told = re.fullmatch(r"PING: 9 of 10 answered, a frame is told (-?\d+) us late", total)
    assert abs(int(told[1]) - sum(late) / 2) <= 100


@pytest.mark.parametrize("rssi, snr, text", [(150, 0, "-75 dBm, 0.0 dB"), (151, -1, "-76 dBm, -0.2 dB"),
                                             (0, 127, "0 dBm, 31.8 dB"), (255, -128, "-128 dBm, -32.0 dB")])
def test_the_signal_in_words(board, rssi, snr, text):
    """The chip tells it in steps of -0.5 dBm and 0.25 dB."""
    [question, *_] = sent(ask(board, 7), 6 * S)
    heard = answers_to(board, 7, [question], signal=f"{rssi} {snr}")
    assert f"question 1 of another board: {text}, answered" in texts(heard)
    shown = ask(board, 7, arriving(sent(heard, 6 * S), f"{rssi} {snr}"))
    assert f"ping 1: here {text}, there {text}" in texts(shown)


def test_it_answers_only_questions_and_seldom(board):
    [first, second, *_] = sent(ask(board, 7), 6 * S)
    station = "32a93ba703000001f4b9"
    noise = [(t + i * 100_000, f"{word} {x} 100 20") for i, (t, word, x) in enumerate([
        (6 * S, "frame", station), (6 * S, "damaged", first[1]), (6 * S, "frame", first[1][:-2]),
        (6 * S, "frame", first[1][:8] + "41" + first[1][10:])])]  # the last one: an answer that nobody waits for
    shown = board.play([(5 * S, typed("sf 7")), *noise, (20 * S, "off")])
    assert not sent(shown, 5 * S) and not texts(shown, 6 * S)
    # Three boards at a place, two of them ask at the same time.
    questions = [(8 * S, first[1]), (8 * S + 2 * AIR[7] + 50_000, second[1]), (8 * S + 11 * AIR[7], first[1])]
    shown = answers_to(board, 7, questions)
    assert len(sent(shown, 7 * S)) == 2
    assert any("not answered, or this board would send for more than a tenth of the time" in x for x in texts(shown))


def test_two_boards_that_ask_at_the_same_time(board):
    questions = sent(ask(board, 9), 6 * S)
    others = [(t + 5 * AIR[9], x[:10] + "7777" + x[14:]) for t, x in questions]
    shown = ask(board, 9, arriving(others))
    assert sent(shown, 6 * S) == questions
    said = texts(shown, 6 * S)
    assert said.count("another board is asking too and gets no answer. Only one board at a time can ask") == 1
    assert said[-1] == "PING: 0 of 10 answered"


def test_answers_that_do_not_belong_to_the_question(board):
    questions = sent(ask(board, 9), 6 * S)
    answers = sent(answers_to(board, 9, questions), 6 * S)
    wrong = [(t, x[:10] + "7777" + x[14:]) for t, x in answers[:1]]  # of other ten questions
    wrong += [(answers[2][0], answers[1][1])]                        # to the question before
    wrong += [(answers[3][0] + 5 * AIR[9], answers[3][1])]           # much too late
    shown = ask(board, 9, arriving(wrong))
    assert "PING: 0 of 10 answered" in texts(shown)


def test_a_chip_that_dies_while_it_asks(board):
    shown = ask(board, 9, more=[(10 * S, "radio off"), (16 * S, "radio on")])
    said = [x for x in texts(shown) if x.startswith("ping ")]
    assert "no answer, because this board could not send the question" in said[4]
    assert said[-1] == "ping 10: no answer" and "radio: works again" in texts(shown)
    assert len(sent(shown, 6 * S)) < 10 and "PING: 0 of 10 answered" in texts(shown)


def test_the_first_question_waits_after_an_own_frame(board):
    """The last frame of the test is just over, and a board sends for a tenth of the time at most."""
    shown = board.play([(S, typed("ping")), (20 * S, "off")])
    last_of_test, first = [t for t, _ in sent(shown)[2:4]]
    assert result(shown)[0] < last_of_test + 50_000
    assert 10 * AIR[9] <= first - last_of_test <= 12 * AIR[9]


def test_an_answer_to_a_question_whose_end_was_not_told(board):
    """The wire of the interrupt fails for a moment. Without the end of the question nothing can be measured."""
    [(end, question), *_] = sent(ask(board, 9), 6 * S)
    answer = question[:8] + "41" + question[10:16] + "9218"  # to this question
    told_late = end + AIR[9] + 100_000
    good = ask(board, 9, arriving([(told_late, answer)]))
    assert "PING: 1 of 10 answered, a frame is told 40000 us late" in texts(good)
    shown = ask(board, 9, arriving([(told_late, answer)]), more=[(end - 50_000, "dio1 off"), (end + 5_000, "dio1 on")])
    assert sent(shown, 6 * S)[0] == (end, question)
    assert "ping 1: no answer" in texts(shown) and "PING: 0 of 10 answered" in texts(shown)
