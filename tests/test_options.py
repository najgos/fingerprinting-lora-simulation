"""The table of the settings (``lorasim.options``) and the command-line options built from it."""
import dataclasses
import subprocess
import sys
from pathlib import Path

import pytest

from lorasim import Settings, preset_settings
from lorasim.arguments import Parser, UsageError, add_setting_options, evaluate_settings
from lorasim.options import (
    CHOICE,
    FLOAT,
    INT,
    OPTIONS_BY_FIELD,
    SETTING_OPTIONS,
    TEXT,
    name_settings,
    parse_count,
    parse_k_factor,
    parse_number,
    parse_payload,
    parse_station,
    read_k_factor,
    read_pl0,
    read_stations,
)
from lorasim.simulation import DEFAULT_SOURCES, PRESETS

ROOT = Path(__file__).resolve().parents[1]


def test_every_field_once_with_a_unique_option_and_a_source():
    fields = [row.field for row in SETTING_OPTIONS]
    assert sorted(fields) == sorted(f.name for f in dataclasses.fields(Settings))
    assert len(fields) == len(set(fields)) == len(OPTIONS_BY_FIELD)
    options = [row.option for row in SETTING_OPTIONS]
    assert len(options) == len(set(options)) and all(option.startswith("--") for option in options)
    assert set(DEFAULT_SOURCES) == set(fields)
    for row in SETTING_OPTIONS:
        assert row.kind in (FLOAT, INT, CHOICE, TEXT) and row.label and row.help and row.group
        if row.kind == CHOICE:
            assert row.choices and row.parse in (int, str)
        else:
            assert row.metavar
        if row.kind == TEXT:
            assert row.read is not None and row.show is not None


@pytest.mark.parametrize("preset", list(PRESETS))
def test_text_settings_read_back_what_they_show(preset):
    settings = preset_settings(preset)
    for row in SETTING_OPTIONS:
        value = getattr(settings, row.field)
        if row.kind == CHOICE:
            assert value in row.choices and row.parse(str(value)) == value
        elif row.kind == TEXT:
            assert row.read(row.show(value)) == value
    stations = ((-5.0, 50.25), (100.0, 0.0), (0.0, 100.0), (1e-3, 1e5))
    assert read_stations(OPTIONS_BY_FIELD["stations"].show(stations)) == stations


@pytest.mark.parametrize(("parse", "text", "message"), [
    (parse_number, "abc", "not a number: 'abc'"),
    (parse_number, "inf", "must be a finite number, got 'inf'"),
    (parse_count, "1.5", "must be a whole number, got '1.5'"),
    (parse_payload, "256", "must be between 0 and 255 bytes, got '256'"),
    (parse_payload, "x", "must be a whole number of bytes, got 'x'"),
    (parse_station, "1,2,3", "a station must be X,Y in m, got '1,2,3'"),
    (parse_k_factor, "Rayleigh", "must be a K-factor in dB, 'rayleigh' or 'none', got 'Rayleigh'"),
    (read_stations, "1,2 3,4", "stations: give 4 positions as 'x,y x,y x,y x,y' in m, got 2"),
    (read_stations, "1,2 3,4 5,6 7,x", "stations: not a number: 'x'"),
    (read_pl0, "nan", "loss at d0: must be a finite number, got 'nan'"),
    (read_k_factor, " x ", "K-factor: must be a K-factor in dB, 'rayleigh' or 'none', got 'x'"),
])
def test_parsers_refuse_with_english_messages(parse, text, message):
    with pytest.raises(ValueError) as refused:
        parse(text)
    assert str(refused.value) == message


def test_panel_texts():
    assert read_stations("") is None and read_pl0("  ") is None
    assert read_stations("(0, 0) (100,0) 0,100 100 , 100") == ((0.0, 0.0), (100.0, 0.0), (0.0, 100.0), (100.0, 100.0))
    assert read_k_factor(" none ") == "none" and read_k_factor("6") == 6.0
    assert parse_k_factor("-3") == -3.0 and parse_payload("0") == 0


def _settings(*argv):
    parser = Parser(prog="test", allow_abbrev=False)
    add_setting_options(parser)
    return evaluate_settings(parser.parse_args(list(argv)))


def test_options_from_the_table_set_every_kind():
    s = _settings("--width", "150", "--sf", "9", "--model", "log-distance", "--pl0", "40", "--k-factor", "rayleigh",
                  "--stations", "-5,50", "100,0", "0,100", "100,100", "--seed", "7", "--preset", "free-space")
    assert s == dataclasses.replace(preset_settings("free-space"), width_m=150.0, sf=9, model="log-distance",
                                    pl0_db=40.0, k_factor="rayleigh", seed=7,
                                    stations=((-5.0, 50.0), (100.0, 0.0), (0.0, 100.0), (100.0, 100.0)))
    assert _settings() == Settings()
    s = _settings("--drift-sigma", "2", "--facing-spread", "15", "--refresh-gap", "0", "--track-walks", "3",
                  "--track-minutes", "2.5", "--track-delay", "20")
    assert s == Settings(drift_sigma_db=2.0, facing_spread_deg=15.0, refresh_gap_m=0.0, track_walks=3,
                         track_minutes=2.5, track_delay_s=20.0)
    with pytest.raises(UsageError, match="--d0, --n apply only to --model log-distance"):
        _settings("--n", "3", "--d0", "2")


@pytest.mark.parametrize("message, with_labels, with_options", [
    ("use a refresh_gap_m of 0.94 m or more", "use a 'Refresh walk line gap (m)' of 0.94 m or more",
     "use a --refresh-gap of 0.94 m or more"),
    ("track_minutes must not exceed 60, got 61", "Length of a walk (min) must not exceed 60, got 61",
     "--track-minutes must not exceed 60, got 61"),
    ("|tx_dbm| + |gain_dbi| must not exceed 1000 dB", "|Tx power (dBm)| + |Antenna gain (dBi)| must not exceed 1000 dB",
     "|--tx| + |--gain| must not exceed 1000 dB"),
])
def test_a_label_inside_a_sentence_stands_in_quotation_marks(message, with_labels, with_options):
    assert name_settings(message, {row.field: row.label for row in SETTING_OPTIONS}) == with_labels
    assert name_settings(message, {row.field: row.option for row in SETTING_OPTIONS}) == with_options
    assert name_settings(message, {}) == message


def test_the_window_does_not_import_the_terminal_module():
    code = "import sys, lorasim.window; assert 'lorasim.__main__' not in sys.modules"
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=False,
                            timeout=60)
    assert result.returncode == 0, result.stderr
