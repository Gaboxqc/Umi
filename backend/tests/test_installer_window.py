"""What the first start on another PC tells its window (tools/installer/setup: window.py, install_libraries.py,
get_models.py)."""
import gzip
import hashlib
import importlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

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
        "  Downloading six-1.17.0-py2.py3-none-any.whl.metadata (1.7 kB)\n",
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


def test_the_big_libraries_come_from_the_files_that_are_here(load, tmp_path):
    libraries = load("install_libraries")
    pins = json.loads((SETUP / "downloads.json").read_text(encoding="utf-8"))
    lock = (SETUP.parents[2] / "backend" / "requirements-lock.txt").read_text(encoding="utf-8")
    files = [tmp_path / "Ana Maria" / wheel["name"] for wheel in pins["wheels"]]
    text = libraries.with_wheels(lock, files)
    changed = {old: new for old, new in zip(lock.splitlines(), text.splitlines(), strict=True) if old != new}
    # every pinned file is the version the list asks for
    assert changed == {f"{name.replace('_', '-')}=={version}": f"{name.replace('_', '-')} @ {file.as_uri()}"
                       for file in files for name, version in [file.name.split("-")[:2]]}


class Shelf(BaseHTTPRequestHandler):
    """A server with one file that cuts the first ``cuts`` replies halfway."""
    data = bytes(range(256)) * 4096                     # 1 MB
    cuts = 0
    ranges: ClassVar[list] = []

    def do_GET(self):
        asked = self.headers.get("Range")
        self.ranges.append(asked)
        start = int(asked.removeprefix("bytes=").rstrip("-")) if asked else 0
        body = self.data[start:]
        self.send_response(206 if asked else 200)
        if self.headers.get("Accept-Encoding") != "identity":     # as Hugging Face does with small text files
            body = gzip.compress(body)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if type(self).cuts:
            type(self).cuts -= 1
            body = body[:len(body) // 2]
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def shelf(load, monkeypatch, tmp_path):
    get_models = load("get_models")
    monkeypatch.setattr(get_models, "HOME", tmp_path)
    monkeypatch.setattr(get_models.time, "sleep", lambda s: None)
    monkeypatch.setattr(Shelf, "ranges", [])
    monkeypatch.setattr(Shelf, "cuts", 0)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Shelf)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    get_models.file = get_models.File(f"http://127.0.0.1:{server.server_port}/x", tmp_path / "models" / "x.bin",
                                      len(Shelf.data), "sha256:" + hashlib.sha256(Shelf.data).hexdigest())
    yield get_models
    server.shutdown()
    server.server_close()


def test_a_cut_download_goes_on_from_there(shelf, monkeypatch):
    monkeypatch.setattr(Shelf, "cuts", 2)
    seen: list[int] = []
    shelf.fetch(shelf.file, seen.append)
    half = len(Shelf.data) // 2
    assert Shelf.ranges == [None, f"bytes={half}-", f"bytes={half + half // 2}-"]
    assert shelf.file.path.read_bytes() == Shelf.data and seen == sorted(seen) and seen[-1] == len(Shelf.data)


def test_a_file_left_half_by_another_start_goes_on(shelf):
    part = shelf.file.path.with_name("x.bin.part")
    part.parent.mkdir()
    part.write_bytes(Shelf.data[:1000])
    shelf.fetch(shelf.file, lambda have: None)
    assert Shelf.ranges == ["bytes=1000-"] and not part.exists()


def test_a_damaged_file_starts_again(shelf):
    part = shelf.file.path.with_name("x.bin.part")
    part.parent.mkdir()
    part.write_bytes(b"?" * len(Shelf.data))
    shelf.fetch(shelf.file, lambda have: None)
    assert Shelf.ranges == [None] and shelf.file.path.read_bytes() == Shelf.data


def test_a_file_that_is_always_wrong_ends_with_the_reason(shelf, monkeypatch, capsys):
    wrong = shelf.file._replace(size=len(Shelf.data) + 1000)      # cut, then damaged, then cut... without end
    with pytest.raises(SystemExit):
        shelf.fetch(wrong, lambda have: None)
    assert len(Shelf.ranges) < 20 and any(e["t"] == "why" for e in told(capsys))


def test_no_internet_gives_up_and_says_why(shelf, capsys):
    gone = shelf.file._replace(url="http://127.0.0.1:9/x")
    with pytest.raises(SystemExit):
        shelf.fetch(gone, lambda have: None)
    assert [e["text"] for e in told(capsys) if e["t"] == "why"] == [
        "Couldn't download x.bin. Check the internet and try again: it goes on from here."]


def test_the_models_are_one_download_and_are_not_fetched_twice(shelf, monkeypatch, capsys):
    small = b"{}"
    other = shelf.file._replace(path=shelf.HOME / "models" / "config.json", size=2,
                                digest="git:" + hashlib.sha1(b"blob 2\0" + small).hexdigest())
    other.path.parent.mkdir()
    other.path.write_bytes(small)                       # there from before, and complete
    (shelf.HOME / "models" / ".cache").mkdir()
    monkeypatch.setattr(shelf, "files_of", lambda entry: [other, shelf.file])
    entry = {"repo": "a/b", "license": "MIT", "to": "models", "what": "her brain"}
    shelf.file.path.with_name("x.bin.part").write_bytes(Shelf.data[:5000])
    shelf.models([entry])
    events = [e for e in told(capsys) if e["t"] == "bytes"]
    assert events[0]["done"] == 2 + 5000                # what was here isn't shown as just downloaded
    assert events[-1] == {"t": "bytes", "done": 2 + len(Shelf.data), "total": 2 + len(Shelf.data), "what": "her brain"}
    assert len(Shelf.ranges) == 1 and not (shelf.HOME / "models" / ".cache").exists()
    monkeypatch.setattr(shelf, "digest", None)          # their digests are kept: nothing is read again
    shelf.models([entry])
    assert len(Shelf.ranges) == 1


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
    for item in (pins["python"], *pins["wheels"], pins["libraries"], *pins["llama_cpp"]["files"]):
        assert item["bytes"] > 1_000_000
