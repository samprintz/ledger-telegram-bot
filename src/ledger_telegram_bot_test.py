import datetime
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "ledger_telegram_bot",
    Path(__file__).parent / "ledger-telegram-bot.py",
)
_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(_mod)

create_get_transaction_file = _mod.create_get_transaction_file


def test_create_get_transaction_file_returns_latest_of_existing(tmp_path):
    # Created newest-first so that filesystem order (reverse creation)
    # would give the OLDEST file as matches[0] — exposing the sort bug.
    (tmp_path / "2024-12-31-ledger-telegram-bot.tsv").touch()
    (tmp_path / "2023-06-01-ledger-telegram-bot.tsv").touch()
    (tmp_path / "2022-01-15-ledger-telegram-bot.tsv").touch()

    result = create_get_transaction_file(str(tmp_path))

    assert Path(result).name == "2024-12-31-ledger-telegram-bot.tsv"


def test_create_get_transaction_file_new_file_uses_today(tmp_path, monkeypatch):
    class FixedDate(datetime.date):
        @classmethod
        def today(cls):
            return cls(2024, 3, 15)

    monkeypatch.setattr(_mod.datetime, "date", FixedDate)

    result = create_get_transaction_file(str(tmp_path))

    assert Path(result).name == "2024-03-15-ledger-telegram-bot.tsv"

note_text = _mod.note_text
remove_transaction = _mod.remove_transaction
write_note = _mod.write_note
Transaction = _mod.Transaction


def test_note_text_multiline_message_joins_lines():
    message = "15,38\nDHL 2× Paket Märklin, Campinglaterne\n"

    result = note_text(message)

    assert result == "15,38 DHL 2× Paket Märklin, Campinglaterne"


def test_write_note_main_user_appends_date_and_text(tmp_path):
    (tmp_path / "2026-12-01-ledger-telegram-bot-notizen.tsv").write_text(
        "2026-12-01\tpp 6,80 Geschenkpapier\n")

    write_note(datetime.date(2026, 12, 13), "amz Windeln", None, str(tmp_path))

    content = (tmp_path / "2026-12-01-ledger-telegram-bot-notizen.tsv").read_text()
    assert content == (
        "2026-12-01\tpp 6,80 Geschenkpapier\n"
        "2026-12-13\tamz Windeln\n"
    )


def test_write_note_other_user_tags_username(tmp_path):
    write_note(datetime.date(2026, 12, 13), "amz Windeln", "Anne", str(tmp_path))

    (note_file,) = tmp_path.glob("*-ledger-telegram-bot-notizen.tsv")
    assert note_file.read_text() == "2026-12-13\tamz Windeln (Anne)\n"


def test_write_note_existing_transaction_file_leaves_it_unchanged(tmp_path):
    transaction_file = tmp_path / "2026-12-01-ledger-telegram-bot.tsv"
    transaction_file.write_text("2026-12-01\tBrot\t2.2\n")

    write_note(datetime.date(2026, 12, 13), "amz Windeln", None, str(tmp_path))

    assert transaction_file.read_text() == "2026-12-01\tBrot\t2.2\n"


def test_create_get_transaction_file_only_note_file_returns_new_file(
        tmp_path, monkeypatch):
    class FixedDate(datetime.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 13)

    monkeypatch.setattr(_mod.datetime, "date", FixedDate)
    (tmp_path / "2026-12-01-ledger-telegram-bot-notizen.tsv").touch()

    result = create_get_transaction_file(str(tmp_path))

    assert Path(result).name == "2026-12-13-ledger-telegram-bot.tsv"


def test_remove_transaction_matching_line_removes_only_it(tmp_path):
    transaction_file = tmp_path / "2026-12-01-ledger-telegram-bot.tsv"
    transaction_file.write_text(
        "2026-12-11\tDHL Paket\t15.38\n"
        "2026-12-12\tBrot (Anne)\t2.2\n"
    )

    remove_transaction("2026-12-11\tDHL Paket\t15.38\n", str(tmp_path))

    assert transaction_file.read_text() == "2026-12-12\tBrot (Anne)\t2.2\n"


def test_remove_transaction_missing_line_returns_false(tmp_path):
    transaction_file = tmp_path / "2026-12-01-ledger-telegram-bot.tsv"
    transaction_file.write_text("2026-12-12\tBrot\t2.2\n")

    result = remove_transaction("2026-12-11\tDHL Paket\t15.38\n", str(tmp_path))

    assert result is False

