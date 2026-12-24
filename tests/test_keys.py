import pytest

from netlab.keys import KeyFileError, load_or_create_key


def test_creates_a_key_once_and_then_reuses_it(tmp_path):
    path = tmp_path / "secrets" / "ospf.key"
    key = load_or_create_key(path)
    assert len(key) == 16  # the most FRR uses for message-digest keys
    assert load_or_create_key(path) == key
    assert load_or_create_key(tmp_path / "other.key") != key


def test_reads_a_key_with_windows_line_ending(tmp_path):
    path = tmp_path / "ospf.key"
    path.write_bytes(b"my-own-key\r\n")
    assert load_or_create_key(path) == "my-own-key"


@pytest.mark.parametrize("text", ["", "\n", "two words", "x" * 17, "line1\nline2", "k\u00e9y"])
def test_unusable_key_is_rejected_without_showing_it(tmp_path, text):
    path = tmp_path / "ospf.key"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(KeyFileError, match="1 to 16") as error:
        load_or_create_key(path)
    assert not text.strip() or text not in str(error.value)
