import stat
import sys
import tomllib

import pytest

from facet_merge import settings
from facet_merge.settings import SettingsError


def _write(text: str, encoding: str = "utf-8") -> None:
    settings.write_template()
    settings.settings_file().write_text(text, encoding=encoding)


def test_the_template_is_valid_and_is_never_written_over():
    assert settings.write_template() is True
    assert settings.load() == settings.Settings()
    _write("format = 'tiff'")
    assert settings.write_template() is False
    assert settings.load().format == "tiff"


def test_the_examples_in_the_template_work_when_their_comment_sign_is_removed():
    lines = settings.TEMPLATE.splitlines()
    text = "\n".join(line.removeprefix("# ") if line.startswith(("# '", "# darktable-cli")) else line for line in lines)
    data = tomllib.loads(text)
    assert data["folders"] == {"/photos": "Z:\\Photos", "\\\\nas\\photos": "/mnt/photos"}
    assert data["programs"]["darktable-cli"].startswith("D:\\Tools")


def test_a_file_saved_by_notepad_is_read():
    _write("facet_url = 'http://nas:5000'", "utf-8-sig")
    assert settings.load().facet_url == "http://nas:5000"


@pytest.mark.parametrize("text", ["format = 'png'", "formt = 'jpeg'", "facet_url = 5", "save_to = 'here'",
                                  "[folders]\na = 1", "folders = 'x'", "format = [", "developer = ''"])
def test_a_wrong_setting_is_refused_with_the_name_of_the_file(text):
    _write(text)
    with pytest.raises(SettingsError, match=r"settings\.toml"):
        settings.load()


def test_the_token_is_stored_for_this_account_only():
    settings.save_token(" abc \n")
    assert settings.load_token() == "abc"
    if sys.platform != "win32":
        assert stat.S_IMODE(settings.token_file().stat().st_mode) == 0o600


def test_the_token_of_the_environment_wins(monkeypatch):
    settings.save_token("stored")
    monkeypatch.setenv(settings.TOKEN_ENV, " given ")
    assert settings.load_token() == "given"


def test_a_token_file_in_another_encoding_is_said_without_showing_it():
    settings.save_token("x")
    settings.token_file().write_text("secret", encoding="utf-16")
    with pytest.raises(SettingsError, match="cannot be read") as error:
        settings.load_token()
    assert "secret" not in str(error.value)


@pytest.mark.parametrize("token", ["", "two words", "secret-ü"])
def test_a_token_that_cannot_be_one_is_refused_without_showing_it(token):
    settings.save_token(token)
    with pytest.raises(SettingsError) as error:
        settings.load_token()
    assert not token or token not in str(error.value)
