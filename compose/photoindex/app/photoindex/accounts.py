"""Who may open the dashboard (batlab_common/accounts.py, as subfeed and
clipseerr): people with a user name and a password, signed in on the page,
and API keys for apps (Homepage). Everyone signed in may read everything;
admins also manage the people and keys. The accounts live in their own
SQLite file beside the index (/config/accounts.db), so the index stays the
library's alone."""

from pathlib import Path

from batlab_common.accounts import Accounts, Database

PERMISSIONS: dict[str, tuple[str, str]] = {
    "admin": ("Admin", "Everything, and the people and API keys."),
    "changes": ("Report edits", "Say which files were just edited, so they are read again (the photo tools)."),
}
KEY_DEFAULT: list[str] = []


def open_accounts(path) -> tuple[Accounts, Database]:
    database = Database(Path(path))
    return Accounts(database, "photoindex", PERMISSIONS, key_prefix="pi_"), database
