"""The settings.yaml the installer writes on another PC (tools/installer/setup/get_models.py)."""
import importlib.util
import shutil
from pathlib import Path

import pytest

from umi.settings import Settings

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    for name in ("HF_HOME", "HF_HUB_DISABLE_TELEMETRY", "HF_HUB_DISABLE_SYMLINKS_WARNING"):
        monkeypatch.setenv(name, "x")                    # the module sets them when they are missing
    monkeypatch.syspath_prepend(str(REPO / "tools" / "installer" / "setup"))      # it imports window.py next to it
    spec = importlib.util.spec_from_file_location("get_models", REPO / "tools" / "installer" / "setup" / "get_models.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "HOME", tmp_path)
    (tmp_path / "backend" / "presets").mkdir(parents=True)
    shutil.copy(REPO / "backend" / "presets" / "8gb.yaml", tmp_path / "backend" / "presets")
    module.file = tmp_path / "backend" / "settings.yaml"
    return module


def test_a_12_gb_card_gets_the_usual_umi(setup):
    setup.write_settings("Ana", "12")
    s = Settings.load(setup.file)
    assert (s.user_name, s.voice, s.run.start_timeout_s) == ("Ana", True, 900)
    assert s.run.llama_command == Settings().run.llama_command
    assert (s.tts.model, s.stt.model) == ("models/tts", "models/whisper-small")


def test_an_8_gb_card_gets_the_preset_with_her_voice(setup):
    setup.write_settings('Ana "la {grande}" ñ', "8")
    s, preset = Settings.load(setup.file), Settings.load(REPO / "backend" / "presets" / "8gb.yaml")
    assert s.user_name == 'Ana "la grande" ñ' and s.voice
    assert s.run.llama_command == preset.run.llama_command and "models/Qwen3.5-4B-Q4_K_M.gguf" in s.run.llama_command
    assert s.run.start_timeout_s == 900
    assert (s.turns, s.memory) == (preset.turns, preset.memory)


def test_an_update_gives_text_only_installs_their_voice(setup):
    setup.file.write_text(setup.first_settings("Ana", voice=False), encoding="utf-8")
    setup.write_settings("Ana", "8")
    assert Settings.load(setup.file).voice


@pytest.mark.parametrize("card", ["8", "12"])
def test_an_update_keeps_the_users_own_settings(setup, card):
    mine = setup.first_settings("Ana", voice=False) + "sleep:\n  after_min: 5\n"
    setup.file.write_text(mine, encoding="utf-8")
    setup.write_settings("Ana", card)
    assert setup.file.read_text(encoding="utf-8") == mine
