"""What the page and its messages say, in the languages of Facet. The words are in ``translations``."""

import json
from collections.abc import Mapping
from functools import cache
from importlib.resources import files

# In the order of Facet's own menu. Each has a file in ``translations``.
LANGUAGES = {"en": "English", "fr": "Français", "de": "Deutsch", "it": "Italiano", "es": "Español", "pt": "Português",
             "zh": "简体中文", "ja": "日本語", "ko": "한국어"}
DEFAULT = "en"
COOKIE = "facet_lang"  # Facet's own page writes it too, and a browser sends it to every port of the same host name


@cache
def texts_in(language: str) -> Mapping[str, str]:
    """All texts in one of the ``LANGUAGES``."""
    return json.loads(files("facet_merge").joinpath("translations", f"{language}.json").read_text(encoding="utf-8"))


def language_of(*wanted: str) -> str:
    """The first of these that is one of the ``LANGUAGES``, else English. Each is a code, or a list of the browser: as
    in Facet, only its first one counts."""
    for one in wanted:
        code = one.partition(",")[0].partition(";")[0].partition("-")[0].strip().lower()
        if code in LANGUAGES:
            return code
    return DEFAULT


class Text(str):
    """A message for the user that can be translated. As a string it is English, as the command line prints it."""

    key: str
    values: Mapping[str, object]

    def __new__(cls, key: str, **values: object) -> "Text":
        text = super().__new__(cls, texts_in(DEFAULT)[key].format(**values))
        text.key, text.values = key, values
        return text


def in_language(message: str, language: str) -> str:
    """A message in another language. What Facet, the system or a program said stays as it is."""
    if not isinstance(message, Text):
        return message
    values = {name: in_language(one, language) if isinstance(one, str) else one for name, one in message.values.items()}
    return texts_in(language)[message.key].format(**values)
