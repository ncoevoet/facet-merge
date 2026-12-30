"""Every text is there in every language, with the same gaps, and is used."""

import ast
import re
import string
from pathlib import Path

import pytest

from facet_merge.texts import LANGUAGES, Text, in_language, language_of, texts_in

ROOT = Path(__file__).parents[1]
ENGLISH = texts_in("en")


def gaps(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}


def messages() -> list[tuple[str, set[str]]]:
    """The key and the values of each message in the program."""
    calls = [node for path in (ROOT / "src" / "facet_merge").glob("*.py")
             for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Text"]
    return [(call.args[0].value, {str(one.arg) for one in call.keywords})
            for call in calls if isinstance(call.args[0], ast.Constant)]


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_language_has_every_text_with_the_same_gaps(language):
    texts = texts_in(language)
    assert list(texts) == list(ENGLISH)
    assert {key: gaps(text) for key, text in texts.items()} == {key: gaps(text) for key, text in ENGLISH.items()}
    assert all(text.strip() == text != "" for text in texts.values())


def test_no_file_is_left_out_of_the_languages():
    assert {path.stem for path in (ROOT / "src" / "facet_merge" / "translations").iterdir()} == set(LANGUAGES)


def test_each_message_of_the_program_has_a_text_and_fills_its_gaps():
    found = messages()
    assert len(found) > 50
    assert [(key, values) for key, values in found if values != gaps(ENGLISH.get(key, "{no text}"))] == []


def test_each_text_is_used():
    page = "".join(path.read_text(encoding="utf-8") for path in (ROOT / "client" / "src" / "app").rglob("*")
                   if path.suffix in (".ts", ".html") and not path.name.endswith(".spec.ts"))
    used = {key for key, _ in messages()} | set(re.findall(r"'([a-z]+\.[a-z_]+)'", page))
    assert set(ENGLISH) - used == set()


@pytest.mark.parametrize(("cookie", "accepted", "language"), [
    ("fr", "de-DE,de;q=0.9", "fr"), ("", "de-DE,de;q=0.9,en;q=0.8", "de"), ("", "zh-TW", "zh"), ("", "PT;q=0.5", "pt"),
    ("xx", "it", "it"), ("../en", "", "en"), ("", "nl,fr;q=0.9", "en"), ("", "", "en"),
])
def test_the_language_is_the_one_facet_shows(cookie, accepted, language):
    assert language_of(cookie, accepted) == language


def test_a_message_is_translated_with_the_message_inside_it():
    message = Text("program.failed", name=Text("preview.name"), reason="No such file: {x}")
    assert message == "The preview failed: No such file: {x}"
    assert in_language(message, "de") == "Die Vorschau ist fehlgeschlagen: No such file: {x}"
    assert in_language("Facet says no", "de") == "Facet says no"
