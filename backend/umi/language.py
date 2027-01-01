"""Spanish / English detection for typed messages (turn rule 7, docs/CONTRACTS.md section 4).

A word-list detector, moved here from the Stage A persona test so the harness and the turn manager
use the same one. It counts common Spanish and English words (plus Spanish-only characters) and
returns ``"es"``, ``"en"`` or ``"?"`` when it can't tell (a tie, often a short greeting).
"""
from __future__ import annotations

import re

LANGS = ("es", "en")
UNKNOWN = "?"

ES_WORDS = frozenset("""el la los las un una que de y en es por para con no te me mi tu yo lo se
qué cómo pero muy sí está estás eres soy al del más ya también porque cuando hoy bueno vamos
aquí eso esto esa ese algo nada mucho poco tienes tengo hay ser estar hacer puedo quieres
estoy estamos están voy vas va llevo gracias buenas buenos noches días mañana tarde ahora
siempre nunca dónde donde quién cuál sus nos les como
hola oye porfa favor abre abres ábreme abrir cierra cierras ciérrame cerrar cambia cambiar pon ponme
minimiza minimizar todo todas todos ventanas apaga apágala silencia
inicia iniciar cámbiame cambiame sube súbele baja bájale volumen sierra
vos sos podés podes querés tenés hacés sabés andás acordás abrí abri abrime cerrá cerra cerrame poné poneme subí
subile bajá bajale apagá apagame dormite andá andate decime contame mirá vení recordame""".split())
# T3 PC check: typed commands ("Open Brave, please.", "Umi, cierra Brave.", "Minimiza todo, porfa.", "Hola Umi.")
# and, with Parakeet, "Umi, inicia Discord." and "Umi, sierra Spotify." ("cierra" as speech-to-text writes it)
# had no listed word, so she answered in the previous turn's language. The command words above and below fix that.
EN_WORDS = frozenset("""the and you to is it of in that i my your are what how but so really just
do be was with for not me we this have can it's i'm you're don't that's if or at on all
about they there here would will like know get got one good night morning thanks thank
today tonight has had been did does an as from by he she his her our im dont want going
hi hello hey please open close switch minimize windows everything turn mute""".split())
# "a" is left out of both lists: it is a word in both languages (C2 run: "Estoy aprendiendo a tocar
# la guitarra" tied 1-1 and got no hint).

_WORD = re.compile(r"[a-záéíóúñü']+")
_SPANISH_CHARS = re.compile(r"[ñ¿¡áéíóú]")


def detect_lang(text: str) -> str:
    low = text.lower()
    words = _WORD.findall(low)
    es = sum(w in ES_WORDS for w in words) + 2 * len(_SPANISH_CHARS.findall(low))
    en = sum(w in EN_WORDS for w in words)
    if es == en:
        return UNKNOWN
    return "es" if es > en else "en"


class LanguageTracker:
    """Works out which language to ask for on each user message (turn rule 7).

    Voice turns use the speech-to-text language; typed turns use ``detect_lang``. When neither gives
    ``es`` or ``en``, the last language seen is reused; with none yet, the answer is None (no hint).
    """

    def __init__(self) -> None:
        self.last: str | None = None

    def resolve(self, text: str, stt_lang: str | None = None, *, voice: bool = False) -> str | None:
        if voice:
            lang = (stt_lang or "").lower()[:2]
        else:
            lang = detect_lang(text)
        if lang in LANGS:
            self.last = lang
        return self.last
