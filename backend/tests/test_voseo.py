"""The user may speak with voseo ("abrí", "cerrame", "¿podés...?"), as Gabox does (Guatemala). Whisper and Parakeet may
drop the accents, so most of this is read without them."""
from __future__ import annotations

import pytest

from umi.commands import read
from umi.confirm import is_cancel, is_yes
from umi.language import detect_lang
from umi.tools import asked_for
from umi.turns import asks_to_recall, wants_time

APPS = {"steam", "brave", "spotify", "word", "discord", "notepad"}


def known(name: str) -> bool:
    return name.lower() in APPS


ORDERS = [
    ("Umi, abrí Steam.", "open", "steam"), ("Umi abri Steam", "open", "steam"), ("Abrime Brave, porfa.", "open", "brave"),
    ("¿Podés abrir Spotify?", "open", "spotify"), ("¿Me abrís Brave?", "open", "brave"), ("Vos, abrí Word.", "open", "word"),
    ("Poné Spotify.", "open", "spotify"), ("Iniciá Discord.", "open", "discord"), ("Quiero que abrás Brave", "open", "brave"),
    ("Umi, cerrá Brave.", "close", "brave"), ("Cerrame el Notepad.", "close", "notepad"), ("¿Me cerrás Word?", "close", "word"),
    ("Cambiá a Steam.", "switch", "steam"), ("Andá a Steam.", "switch", "steam"), ("Pasame a Brave", "switch", "brave"),
    ("Minimizá todo.", "minimize_all", ""), ("Cerrá todas las ventanas.", "close_all", ""), ("Cerrame todo", "close_all", ""),
    ("Umi, apagá la compu.", "shutdown", ""), ("¿Me apagás la compu?", "shutdown", ""),
    ("Abrí Steam cuando puedas", "open", "steam"), ("Abrí Steam porque quiero jugar", "open", "steam"),
    ("Abrí Steam y me cerrás Brave", "open", "steam"), ("Abrí Steam. Ayer no pude jugar.", "open", "steam"),
    ("Umi, dormite.", "sleep", ""), ("Andate a dormir", "sleep", ""),
]


@pytest.mark.parametrize("words, action, app", ORDERS)
def test_orders(words, action, app):
    command = read(words, known)
    assert command is not None and (command.action, command.app) == (action, app)


@pytest.mark.parametrize("words, amount", [
    ("Subí el volumen.", "up"), ("Subile al volumen", "up"), ("Bajale al volumen", "down"), ("Poné el volumen a treinta.", "30"),
    ("Ponele volumen 30", "30"), ("Dejá el volumen en 40", "40"),
])
def test_the_volume(words, amount):
    command = read(words, known)
    assert command is not None and (command.action, command.amount) == ("volume", amount)


@pytest.mark.parametrize("words, action, seconds", [
    ("Silenciá mi micrófono por quince minutos.", "mute_mic", 900), ("Muteá el micro 10 minutos", "mute_mic", 600),
    ("Apagá el micrófono", "mute_mic", 0), ("Encendé el micrófono", "unmute_mic", 0), ("Prendé el micro", "unmute_mic", 0),
])
def test_the_mic(words, action, seconds):
    command = read(words, known)
    assert command is not None and (command.action, command.seconds) == (action, seconds)


@pytest.mark.parametrize("words", [
    # "abrí" and "subí" are also "I opened" and "I turned up"
    "Ayer abrí Steam y se trabó.", "Abrí Steam ayer y se trabó.", "Ya abrí Steam.", "Yo abrí Brave y no cargó",
    "Abrí Steam hace rato", "Subí el volumen ayer y casi me quedo sordo", "Subí el volumen a 80 ayer", "Abrí Steam y me dio error",
    "Abrí Steam pero no cargó", "Subí de nivel en el juego", "Abrí regalos toda la tarde",
    "¿Vos abrís Steam seguido?", "¿Querés abrir Steam?", "Ya cerré Brave", "No abrás Steam", "No cerrés Brave", "Abrí la puerta",
    "Cerrá los ojos", "Bajá la voz", "Vos sos muy linda",
])
def test_not_orders(words):
    assert read(words, known) is None


@pytest.mark.parametrize("heard, action, app", [
    ("Umi, abrís Team.", "open", "steam"), ("Umi, abristim.", "open", "steam"), ("Umi, abristiam.", "open", "steam"),
    ("¿Me abrís team vos?", "open", "steam"), ("Aprime Brave, porfa.", "open", "brave"), ("Umi, abrís Brave.", "open", "brave"),
    ("Umi, serra brave.", "close", "brave"), ("Umi será Brave.", "close", "brave"), ("Umi, sera brave.", "close", "brave"),
    ("Cambias Steam", "switch", "steam"), ("Cambia, Steam!", "switch", "steam"), ("Minimizad todo, porfa.", "minimize_all", ""),
    ("Silencié mi micrófono por 15 minutos.", "mute_mic", ""),
])
def test_as_parakeet_writes_them(heard, action, app):
    """PC test 2026-12-31: her synthetic voice, heard by Parakeet."""
    command = read(heard, known)
    assert command is not None and (command.action, command.app) == (action, app)


@pytest.mark.parametrize("words", [
    "Será Brave el mejor navegador", "Umi, será Brave el mejor navegador", "¿Será Steam?", "Umi, será todo por hoy",
    "Umi, será mejor mañana", "Cambia Spotify de canción", "Umi, abrís los ojos", "Ayer abristi se trabó.",
    "Silencié mi micrófono ayer", "Ya silencié el micro",
])
def test_sound_alikes_that_are_not_orders(words):
    assert read(words, known) is None


def test_an_app_she_does_not_have():
    command = read("Umi, abrí Photoshop", known)
    assert command is not None and (command.app, command.known) == ("Photoshop", False)


@pytest.mark.parametrize("tool, words", [
    ("timer", "Recordame comprar leche en 10 minutos"), ("timer", "Avisame en 5 minutos"), ("timer", "Despertame a las 6"),
    ("timer", "Poneme 10 minutos"), ("forget", "Olvidate de eso"), ("open", "abrí Steam"), ("open", "andá a Steam"),
    ("open", "poné Spotify"), ("close", "cerrá Brave"), ("close", "cerrame Brave"), ("close_all", "cerrá todo"),
    ("shutdown", "apagá la compu"), ("mute_mic", "silenciá el micro"),
])
def test_her_tool_lines_are_asked_for(tool, words):
    assert asked_for(tool, words)


def test_the_browser_was_closed_is_not_an_order():
    assert not asked_for("close", "Brave se cerró solo") and not asked_for("close", "el local está cerrado")


def test_yes_cancel_recall_time_and_language():
    assert is_yes("hacelo") and not is_yes("sí... no, esperá")
    assert all(is_cancel(w) for w in ("Umi, cancelá", "pará", "Para.", "esperá", "detenete", "paralo"))
    assert not is_cancel("sí, para siempre")
    assert asks_to_recall("¿Te acordás de mi gato?") and wants_time("Recordame llamar a mi mamá")
    assert all(detect_lang(w) == "es" for w in ("Vos sos linda", "Umi, abri Discord", "Cerra Word", "Dormite"))
