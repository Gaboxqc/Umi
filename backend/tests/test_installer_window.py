"""What the first start on another PC tells its window (tools/installer/setup: window.py, install_libraries.py,
get_models.py)."""
import importlib
import json
from pathlib import Path

import pytest

SETUP = Path(__file__).resolve().parents[2] / "tools" / "installer" / "setup"


@pytest.fixture
def load(monkeypatch):
    monkeypatch.syspath_prepend(str(SETUP))
    for name in ("HF_HOME", "HF_HUB_DISABLE_TELEMETRY", "HF_HUB_DISABLE_SYMLINKS_WARNING"):
        monkeypatch.setenv(name, "x")                    # get_models sets them when they are missing
    window = importlib.import_module("window")
    monkeypatch.setattr(window, "ON", True)
    return importlib.import_module


def told(capsys) -> list[dict]:
    return [json.loads(line[5:]) for line in capsys.readouterr().out.splitlines() if line.startswith("@umi ")]


def test_nothing_is_told_without_the_window(load, monkeypatch, capsys):
    window = load("window")
    monkeypatch.setattr(window, "ON", False)
    window.tell("step", n=1)
    assert capsys.readouterr().out == ""


def test_the_bar_never_goes_back_or_past_the_end(load, capsys):
    meter = load("window").Meter(100, every_s=0)
    for done in (10, 50, 30, 130):
        meter.show(done, "her brain")
    assert [e["done"] for e in told(capsys)] == [10, 50, 50, 100]


def test_pip_downloads_add_up(load, capsys):
    libraries = load("install_libraries")
    error = libraries.follow([
        "Collecting torch==2.11.0+cu128 (from -r requirements-lock.txt (line 9))\n",
        "  Downloading https://download.pytorch.org/whl/cu128/torch-2.11.0%2Bcu128-cp312-cp312-win_amd64.whl (2.0 MB)\n",
        "Progress 0 of 2000000\n", "Progress 1500000 of 2000000\n", "Progress 2000000 of 2000000\n",
        "  Using cached numpy-2.5.5-cp312-cp312-win_amd64.whl (12.0 MB)\n",
        "  Downloading six-1.17.0-py2.py3-none-any.whl (11 kB)\n",
        "Installing collected packages: torch, numpy, six\n",
    ], load("window").Meter(20_000_000, every_s=0))
    events = told(capsys)
    assert error == ""
    assert [(e["what"], e["done"]) for e in events if e["t"] == "bytes"] == [
        ("torch", 0), ("torch", 0), ("torch", 1_500_000), ("torch", 2_000_000), ("numpy", 2_000_000), ("six", 14_000_000)]
    assert events[-1]["t"] == "busy"


def test_pips_last_error_is_kept(load):
    libraries = load("install_libraries")
    lines = ["ERROR: Could not find a version\n", "ERROR: No matching distribution found for x\n"]
    assert libraries.follow(lines, load("window").Meter(1)) == "No matching distribution found for x"


def test_the_models_are_one_download(load, monkeypatch, capsys):
    get_models = load("get_models")
    sizes = {"a": {"x.bin": 60, "y.bin": 20}, "b": {"z.bin": 20}}
    monkeypatch.setattr(get_models, "sizes", lambda entry: sizes[entry["repo"]])
    monkeypatch.setattr(get_models, "bars_for", lambda *args: None)
    monkeypatch.setattr(get_models, "hugging_face", lambda entry, bars: None)
    get_models.models([{"repo": "a", "to": "m", "what": "her brain"}, {"repo": "b", "to": "m", "what": "her voice"}])
    events = [e for e in told(capsys) if e["t"] == "bytes"]
    assert (events[0]["what"], events[0]["done"], events[0]["total"]) == ("her brain", 0, 100)
    assert (events[-1]["what"], events[-1]["done"]) == ("her voice", 100)


def test_a_failed_download_says_why(load, monkeypatch, capsys):
    get_models = load("get_models")
    monkeypatch.setattr(get_models.time, "sleep", lambda s: None)

    def broken():
        raise OSError("no route")

    with pytest.raises(SystemExit):
        get_models.retry("her brain", broken)
    assert [e["text"] for e in told(capsys) if e["t"] == "why"] == [
        "Couldn't download her brain. Check the internet and try again: it goes on from here."]


def test_every_pinned_download_has_its_size(load):
    pins = json.loads((SETUP / "downloads.json").read_text(encoding="utf-8"))
    for item in (pins["python"], pins["libraries"], *pins["llama_cpp"]["files"]):
        assert item["bytes"] > 1_000_000
