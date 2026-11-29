import base64

import pytest

from app import memory


@pytest.fixture(autouse=True)
def tmp_data(monkeypatch, tmp_path):
    monkeypatch.setattr(memory, "DATA_DIR", tmp_path)


def test_profile_defaults_and_save():
    assert memory.load_profile()["pincode"] == ""
    p = memory.save_profile({"name": "Asha", "pincode": " 400057 ", "cards": "HDFC, SBI ,", "unknown": "x"})
    assert p["pincode"] == "400057" and p["cards"] == ["HDFC", "SBI"] and "unknown" not in p
    assert memory.load_profile()["name"] == "Asha"


def test_chats_roundtrip_and_listing():
    c = memory.new_chat()
    memory.add_message(c, {"role": "user", "text": "good coffee"})
    c["title"] = "Coffee for French press"
    memory.save_chat(c)
    listed = memory.list_chats()
    assert listed[0]["id"] == c["id"] and listed[0]["title"] == "Coffee for French press"
    assert memory.load_chat(c["id"])["messages"][0]["text"] == "good coffee"
    assert memory.delete_chat(c["id"]) and memory.load_chat(c["id"]) is None


def test_chat_ids_cannot_escape_the_data_folder():
    assert memory.load_chat("../profile") is None
    assert memory.delete_chat("..\\..\\x") is False


def test_prefs_save_and_clear():
    memory.save_prefs({"summary": "Prefers Nike, UK 8", "facts": [{"key": "shoe size", "value": "UK 8"}]})
    assert memory.load_prefs()["summary"].startswith("Prefers Nike")
    assert memory.clear_prefs()["summary"] == ""


def test_save_image_checks_type_and_returns_url():
    url, media, b64 = memory.save_image("data:image/png;base64," + base64.b64encode(b"\x89PNG").decode())
    assert url.startswith("/images/img-") and media == "image/png"
    with pytest.raises(ValueError):
        memory.save_image("data:text/html;base64,PGh0bWw+")
