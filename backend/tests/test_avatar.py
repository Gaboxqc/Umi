"""Her Live2D model for the app (Stage D; contract sections 1, 3 and 5)."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from test_session import fake_loader

from umi import avatar as avatar_mod
from umi.avatar import AvatarError, AvatarModel
from umi.prompt import EMOTIONS


def make_model(folder, motions=(), expressions=(), banks=None, model3=None):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Doll.model3.json").write_text(json.dumps(model3 or {
        "Version": 3, "FileReferences": {"Moc": "Doll.moc3", "Textures": ["tex/t0.png"]}}), encoding="utf-8")
    (folder / "Doll.moc3").write_bytes(b"moc")
    for m in motions:
        (folder / f"{m}.motion3.json").write_text("{}", encoding="utf-8")
    for e in expressions:
        (folder / f"{e}.exp3.json").write_text("{}", encoding="utf-8")
    if banks is not None:
        (folder / "banks.json").write_text(json.dumps(banks), encoding="utf-8")
    return folder


def card(model="avatar/placeholder", banks=None):
    spec = {"type": "live2d", "model": model}
    if banks:
        spec["banks"] = banks
    return {"avatar": spec}


def names(entry):
    return [m["name"] for m in entry["movements"]]


def test_a_model_made_for_openamika_plays_her_emotions(tmp_path):
    make_model(tmp_path / "avatar/placeholder", motions=[
        "idle1", "idle2", "casual_happy", "casual_happy.2", "casual_very_happy", "casual_sad", "listen1", "think1"])
    m = AvatarModel.from_card(card(), tmp_path)
    banks = m.summary()["banks"]
    assert set(banks) == set(EMOTIONS) | {"__idle__", "__listening__", "__thinking__", "__sleeping__"}
    assert names(banks["happy"]) == ["casual_happy", "casual_happy.2"]
    assert names(banks["excited"]) == ["casual_very_happy"]
    assert names(banks["sad"]) == ["casual_sad"]
    assert names(banks["__idle__"]) == ["idle1", "idle2"]
    assert names(banks["__listening__"]) == ["listen1"] and names(banks["__thinking__"]) == ["think1"]
    assert names(banks["__sleeping__"]) == ["idle1", "idle2"]                 # nothing named sleep*
    assert names(banks["neutral"]) == ["idle1", "idle2"]                      # no casual_neutral: idle
    assert banks["worried"] == {"emotes": [], "movements": []}                # nothing: she keeps her motion


def test_banks_json_wins_and_umi_names_come_first(tmp_path):
    make_model(tmp_path / "avatar/placeholder", motions=["happy", "casual_happy", "wave", "idle"],
               expressions=["smile"],
               banks={"config": {"display_name": "Doll", "scale": 0.7},
                      "banks": {"teasing": {"emotes": [{"name": "smile", "likelihood": 150}],
                                            "movements": [{"name": "wave"}, {"bad": 1}]}}})
    s = AvatarModel.from_card(card(), tmp_path).summary()
    assert s["name"] == "Doll" and s["config"]["scale"] == 0.7
    assert s["banks"]["teasing"] == {"emotes": [{"name": "smile", "likelihood": 100.0}],
                                     "movements": [{"name": "wave", "likelihood": 100.0}]}
    assert names(s["banks"]["happy"]) == ["happy"]                            # her own name before casual_happy
    assert s["expressions"] == ["smile"] and s["model3_url"] == "/avatar/files/Doll.model3.json"


def test_no_model_says_why(tmp_path):
    with pytest.raises(AvatarError, match="setup_avatar"):
        AvatarModel.from_card(card(), tmp_path)
    (tmp_path / "avatar/placeholder").mkdir(parents=True)
    with pytest.raises(AvatarError, match="model3.json"):
        AvatarModel.from_card(card(), tmp_path)
    with pytest.raises(AvatarError, match="names no avatar"):
        AvatarModel.from_card({}, tmp_path)


def test_the_model3_json_gets_its_motions_and_files_stay_inside(tmp_path):
    folder = make_model(tmp_path / "avatar/placeholder", motions=["idle1", "casual_happy"], expressions=["smile"])
    m = AvatarModel.from_card(card("avatar/placeholder/Doll.model3.json"), tmp_path)
    target, doc = m.file("Doll.model3.json")
    refs = doc["FileReferences"]
    assert [x["File"] for x in refs["Motions"]["Idle"]] == ["casual_happy.motion3.json", "idle1.motion3.json"]
    assert refs["Expressions"] == [{"Name": "smile", "File": "smile.exp3.json"}]
    assert m.file("Doll.moc3") == (folder.resolve() / "Doll.moc3", None)
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    with pytest.raises(PermissionError):
        m.file("../../secret.txt")
    with pytest.raises(FileNotFoundError):
        m.file("nope.png")


def test_endpoints(tmp_path, monkeypatch):
    from umi.app import create_app
    from umi.settings import Settings

    monkeypatch.setattr(avatar_mod, "REPO_DIR", tmp_path)
    app = create_app(Settings(), loader=fake_loader({}))
    with TestClient(app) as c:
        missing = c.get("/avatar").json()
        assert missing["ok"] is False and "setup_avatar" in missing["reason"]
        make_model(tmp_path / "avatar/placeholder", motions=["idle1"])
        r = c.get("/avatar", headers={"Origin": "http://tauri.localhost"})
        assert r.json()["ok"] and r.headers["access-control-allow-origin"] == "http://tauri.localhost"
        assert "Motions" in c.get("/avatar/files/Doll.model3.json").json()["FileReferences"]
        assert c.get("/avatar/files/Doll.moc3").content == b"moc"
        assert c.get("/avatar/files/nope.png").status_code == 404
        r = c.get("/avatar", headers={"Origin": "http://evil.example"})
        assert "access-control-allow-origin" not in r.headers


def test_a_banks_json_made_for_openamika_works_as_it_is(tmp_path):
    make_model(tmp_path / "avatar/placeholder", motions=["happy1", "happy1.1", "idle1", "sad2"],
               expressions=["Blush"],
               banks={"banks": {"casual_happy": {"emotes": [{"name": "Blush", "likelihood": 40}],
                                                 "movements": [{"name": "happy1", "likelihood": 100},
                                                               {"name": "happy1.1", "likelihood": 60}]},
                                "__idle__": {"movements": [{"name": "idle1", "likelihood": 100}]}}})
    banks = AvatarModel.from_card(card(), tmp_path).summary()["banks"]
    assert names(banks["happy"]) == ["happy1", "happy1.1"] and banks["happy"]["emotes"][0]["name"] == "Blush"
    assert names(banks["__idle__"]) == ["idle1"]


def test_the_cards_banks_file_goes_on_top_field_by_field(tmp_path):
    make_model(tmp_path / "avatar/placeholder", motions=["sad1", "idle1"], expressions=["Tears", "Blush"],
               banks={"config": {"display_name": "Doll", "scale": 0.8},
                      "banks": {"casual_sad": {"emotes": [], "movements": [{"name": "sad1", "likelihood": 100}]}}})
    (tmp_path / "avatar/placeholder/umi_banks.json").write_text(json.dumps({
        "config": {"scale": 0.7},
        "banks": {"sad": {"emotes": [{"name": "Tears", "likelihood": 100}]},
                  "__idle__": {"movements": [{"name": "idle1", "likelihood": 50}]}, "nonsense": {}}}), encoding="utf-8")
    s = AvatarModel.from_card(card(banks="avatar/placeholder/umi_banks.json"), tmp_path).summary()
    assert s["config"] == {"display_name": "Doll", "scale": 0.7}
    assert s["banks"]["sad"] == {"emotes": [{"name": "Tears", "likelihood": 100.0}],
                                 "movements": [{"name": "sad1", "likelihood": 100.0}]}   # the model's motions stay
    assert s["banks"]["__idle__"]["movements"] == [{"name": "idle1", "likelihood": 50.0}]
    assert "nonsense" not in s["banks"]
    missing = AvatarModel.from_card(card(banks="avatar/placeholder/nope.json"), tmp_path).summary()
    assert missing["banks"]["sad"]["emotes"] == [] and missing["config"]["scale"] == 0.8
