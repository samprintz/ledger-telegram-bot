import datetime
import glob
import os
import re
import sys

import dateparser

# Default variables

DEFAULT_TRANSACTION_FILE_DIR = "/data/transactions"
DEFAULT_NOTE_FILE_DIR = "/data/notes"
TRANSACTION_FILE_SUFFIX = "-ledger-telegram-bot.tsv"
NOTE_FILE_SUFFIX = "-ledger-telegram-bot-notizen.tsv"

BUTTON_TO_NOTE = "to_note"
BUTTON_UNDO = "undo"
BUTTON_SAVE_NOTE = "save_note"

TRANSACTION_FILE_DIR = os.environ.get(
    "LEDGER_TRANSACTION_FILE_DIR", DEFAULT_TRANSACTION_FILE_DIR)
NOTE_FILE_DIR = os.environ.get("LEDGER_NOTE_FILE_DIR") or DEFAULT_NOTE_FILE_DIR
LEDGER_MAIN_TELEGRAM_USER_ID = os.environ.get("LEDGER_MAIN_TELEGRAM_USER_ID")


def create_get_transaction_file(directory, suffix=TRANSACTION_FILE_SUFFIX):
    expanded_dir = os.path.expanduser(directory)
    pattern = os.path.join(expanded_dir, f"*{suffix}")
    matches = glob.glob(pattern)

    if matches:
        return max(matches)

    os.makedirs(expanded_dir, exist_ok=True)
    today = datetime.date.today().strftime("%Y-%m-%d")
    return os.path.join(expanded_dir, f"{today}{suffix}")


class Transaction:
    """
    Representing an accounting transaction.
    """

    def __init__(self, date, desc, amount):
        self.date = date
        self.desc = desc
        self.amount = amount


def handle_message(update, context):
    """
    Telegram event handler to process a user message.
    """
    message_text = update.message.text
    reply_text = ""
    buttons = []

    try:
        if message_text.startswith("/"):
            if message_text == "/start":
                reply_text = "Welcome to Ledger Telegram Bot!"
            elif message_text == "/undo":
                tx = undo_last_transaction(TRANSACTION_FILE_DIR)
                reply_text = f"Deleted last transaction:\n{tx}"
                timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                tx_string = " ".join(tx.strip().split("\t"))
                print(f"{timestamp} Deleted last transaction: {tx_string}")
            else:
                reply_text = (
                    f"Unknown command '{message_text}'\n"
                    f"Available commands:\n/undo  Undo last transactions"
                )
        else:
            errors = validate_message(message_text)
            if len(errors):
                for error in errors:
                    reply_text = error + "\n"
                buttons = [("Als Notiz speichern", BUTTON_SAVE_NOTE)]
            else:
                tx = read_data(message_text)
                username = read_user(update.message.from_user)
                write_transaction(tx, username, TRANSACTION_FILE_DIR)
                if tx.date == datetime.date.today():
                    reply_text = f"Added {tx.desc}: {tx.amount} EUR"
                else:
                    date_string = datetime.datetime.strftime(tx.date, "%d.%m.%Y")
                    reply_text = f"Added {tx.desc}: {tx.amount} EUR ({date_string})"
                timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                print(f"{timestamp} {reply_text}")
                buttons = [("→ Notiz", BUTTON_TO_NOTE), ("Rückgängig", BUTTON_UNDO)]

        # Quote the message, so that a button can read it again
        update.message.reply_text(
            reply_text, quote=True, reply_markup=make_keyboard(buttons))

    except Exception as e:
        update.message.reply_text(f"Failed: {str(e)}")
        raise e


def make_keyboard(buttons):
    """
    Build an inline keyboard from (label, action) pairs.
    """
    if not buttons:
        return None
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(label, callback_data=action)
        for label, action in buttons
    ]])


def handle_button(update, context):
    """
    Telegram event handler to process a pressed inline button.
    """
    query = update.callback_query
    query.answer()
    message = query.message.reply_to_message
    if message is None:
        query.edit_message_text("Failed: Original message not found")
        return

    username = read_user(message.from_user)
    text = note_text(message.text)

    if query.data == BUTTON_SAVE_NOTE:
        write_note(datetime.date.today(), text, username, NOTE_FILE_DIR)
        reply_text = f"Notiz: {text}"
    else:
        tx = read_data(message.text)
        line = format_transaction_line(tx, username)
        if not remove_transaction(line, TRANSACTION_FILE_DIR):
            reply_text = f"Not found (already imported?): {tx.desc}"
        elif query.data == BUTTON_TO_NOTE:
            # Without the date line, the date is in the note's date column
            text = note_text("\n".join(message.text.split("\n")[:2]))
            write_note(tx.date, text, username, NOTE_FILE_DIR)
            reply_text = f"Notiz: {text}"
        else:
            reply_text = f"Deleted {tx.desc}: {tx.amount} EUR"

    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"{timestamp} {reply_text}")
    query.edit_message_text(reply_text)


def note_text(message_text):
    """
    Join the lines of a message to the single line text of a note.
    """
    lines = [line.strip() for line in message_text.split("\n")]
    return " ".join(line for line in lines if line)


def validate_message(inp):
    errors = []

    # validate message structure
    data = inp.split("\n")
    if len(data) < 2 or len(data) > 3:
        error = "Invalid message. No transaction Added.\n\n Usage:\n2.20\nBread"
        errors.append(error)
    else:
        # validate amount
        try:
            extract_desc_and_amount(data)
        except ValueError as e:
            errors.append(str(e))

        # validate date
        if len(data) == 3:
            date = dateparser.parse(data[2], settings={"DATE_ORDER": "DMY"})
            if not date:
                error = f'Invalid date: "{data[2]}"'
                errors.append(error)

    return errors


def read_data(inp):
    """
    Read the from message text.
    """
    data = inp.split("\n")
    desc, amount = extract_desc_and_amount(data)
    date = datetime.date.today()
    if len(data) == 3:  # 3 lines -> date specified
        date = dateparser.parse(data[2], settings={"DATE_ORDER": "DMY"}).date()
    return Transaction(date, desc, amount)


def read_user(inp):
    """
    Read information about the user.
    """
    user_id = inp.id
    username = None
    if not str(user_id) == str(LEDGER_MAIN_TELEGRAM_USER_ID):
        username = inp.first_name  # inp.username

    return username


def extract_desc_and_amount(data):
    """
    Extract amount and description from the input data, accept both orders:
    Amount first or description first.
    """
    amount = None
    desc = None

    pattern = r"(-?\d+([\.,]\d+)?)"

    # Search for a match in the first line
    match = re.search(pattern, data[0])
    if match:
        amount = float(match.group().replace(",", "."))
        desc = data[1]

    # If amount is not found in the first line, search in the second line
    if amount is None:
        match = re.search(pattern, data[1])
        if match:
            amount = float(match.group().replace(",", "."))
            desc = data[0]

    if amount is None:
        data_string = "\n".join(data[0:2])
        raise ValueError(f"No amount found in\n\n{data_string}")

    return desc, amount


def write_transaction(tx, username, directory):
    """
    Write data to (temporary) text file.
    """
    transaction_file = create_get_transaction_file(directory)
    with open(transaction_file, "a") as f:
        f.write(format_transaction_line(tx, username))


def format_transaction_line(tx, username):
    """
    Format a transaction as a line of the transaction file.
    """
    if username:
        return f"{tx.date}\t{tx.desc} ({username})\t{tx.amount}\n"
    return f"{tx.date}\t{tx.desc}\t{tx.amount}\n"


def write_note(date, text, username, directory):
    """
    Write a note to the note file. Notes are no transactions, but hints
    for transactions imported from other sources, e.g. the bank account.
    """
    note_file = create_get_transaction_file(directory, NOTE_FILE_SUFFIX)
    with open(note_file, "a") as f:
        if username:
            f.write(f"{date}\t{text} ({username})\n")
        else:
            f.write(f"{date}\t{text}\n")


def remove_transaction(line, directory):
    """
    Delete the last occurrence of a line from the transaction file.
    Return whether it was found.
    """
    transaction_file = create_get_transaction_file(directory)
    if not os.path.exists(transaction_file):
        return False
    with open(transaction_file, "r") as file:
        lines = file.readlines()
    if line not in lines:
        return False
    index = len(lines) - 1 - lines[::-1].index(line)
    with open(transaction_file, "w") as file:
        file.writelines(lines[:index] + lines[index + 1:])
    return True


def undo_last_transaction(directory):
    """
    Delete the last transaction from the text file.
    """
    # TODO prevent deletion of transactions also of other users?
    transaction_file = create_get_transaction_file(directory)
    with open(transaction_file, "r") as file:
        lines = file.readlines()
    with open(transaction_file, "w") as file:
        file.writelines(lines[:-1])
    return lines[-1]


if __name__ == "__main__":
    from telegram.ext import Updater, MessageHandler, CallbackQueryHandler
    from telegram.ext.filters import Filters

    try:
        TOKEN = os.environ["LEDGER_BOT_TOKEN"]
    except KeyError:
        sys.exit(
            "Please export environment variable LEDGER_BOT_TOKEN="
            "<Token ID of Telegram bot> and run again"
        )

    updater = Updater(TOKEN)
    updater.dispatcher.add_handler(MessageHandler(Filters.text, handle_message))
    updater.dispatcher.add_handler(CallbackQueryHandler(handle_button))
    updater.start_polling()
    updater.idle()
