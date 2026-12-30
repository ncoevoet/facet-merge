"""The settings file and the token."""

import os
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Literal, get_args

from facet_merge.places import settings_folder

Format = Literal["jpeg", "tiff"]
Developer = Literal["auto", "darktable", "rawpy"]
TOKEN_ENV = "FACET_MERGE_TOKEN"
TEMPLATE = """\
# Settings of facet-merge. Restart it after a change.

# Where Facet runs.
facet_url = "http://localhost:5000"

# The format of the merged photo: "jpeg", or "tiff" for 16 bits per colour (files of several hundred MB).
format = "jpeg"

# What develops RAW files: "auto" takes darktable when it is installed, else the built-in converter ("rawpy").
developer = "auto"

# Where merged photos go. Empty: beside the photos they were made from. Only there can Facet link them to these photos.
save_to = ''

# Only needed when Facet names your photos differently than this computer, for example because Facet runs on a NAS.
# Left: the folder as Facet shows it. Right: the same folder here. Use single quotes: they keep backslashes as they are.
[folders]
# '/photos' = 'Z:\\Photos'
# '\\\\nas\\photos' = '/mnt/photos'

# Only needed when a program is installed in an unusual place.
[programs]
# darktable-cli = 'D:\\Tools\\darktable\\bin\\darktable-cli.exe'
"""
_CHOICES = {"format": get_args(Format), "developer": get_args(Developer)}


class SettingsError(Exception):
    """A settings file or token that cannot be used."""


@dataclass(frozen=True)
class Settings:
    facet_url: str = "http://localhost:5000"
    format: Format = "jpeg"
    developer: Developer = "auto"
    save_to: str = ""
    folders: Mapping[str, str] = field(default_factory=dict)
    programs: Mapping[str, str] = field(default_factory=dict)


def settings_file() -> Path:
    return settings_folder() / "settings.toml"


def token_file() -> Path:
    return settings_folder() / "token.txt"


def write_template() -> bool:
    """Create the settings file with its comments; False when there is one already."""
    settings_folder().mkdir(parents=True, exist_ok=True)
    try:
        with settings_file().open("x", encoding="utf-8") as handle:
            handle.write(TEMPLATE)
    except FileExistsError:
        return False
    return True


def load() -> Settings:
    path = settings_file()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))  # Notepad may add a byte order mark
    except FileNotFoundError:
        return Settings()
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise SettingsError(f"{path} cannot be read: {error}") from error
    if unknown := data.keys() - {f.name for f in fields(Settings)}:
        raise SettingsError(f"{path}: unknown setting {', '.join(sorted(unknown))}")
    for name, value in data.items():
        if name in ("folders", "programs"):
            if not isinstance(value, dict) or not all(isinstance(v, str) and v for v in value.values()):
                raise SettingsError(f"{path}: every line of [{name}] needs a text on both sides")
        elif not isinstance(value, str) or value not in _CHOICES.get(name, (value,)):
            raise SettingsError(f"{path}: {name} must be {' or '.join(_CHOICES.get(name, ('a text',)))}")
    settings = Settings(**data)
    if settings.save_to and not Path(settings.save_to).is_absolute():
        raise SettingsError(f"{path}: save_to must be a full path")
    return settings


def load_token() -> str:
    """The add-on token, from the environment or its own file. Never printed."""
    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        try:
            token = token_file().read_text(encoding="utf-8-sig").strip()
        except FileNotFoundError:
            token = ""
        except (OSError, UnicodeDecodeError) as error:
            raise SettingsError(f"{token_file()} cannot be read. Store the token with facet-merge token.") from error
    if not token:
        raise SettingsError("There is no token. Mint one in Facet, then store it with facet-merge token.")
    if not token.isascii() or not token.isprintable() or " " in token:
        raise SettingsError(f"{token_file()} must hold the token and nothing else")
    return token


def save_token(token: str) -> None:
    """Store the token where only this account reads it (on Windows the user's own folder does that)."""
    settings_folder().mkdir(parents=True, exist_ok=True)
    path = token_file()
    path.touch(mode=0o600)
    if sys.platform != "win32":
        path.chmod(0o600)
    path.write_text(token.strip() + "\n", encoding="utf-8")
