"""Who may use camclips (batlab_common/accounts.py, shared with the other
apps): people signed in on the page, and apps with an API key. Here:
camclips' permissions, and the account compose names (CAMCLIPS_ADMIN_USER,
CAMCLIPS_ADMIN_PASSWORD) made on the first start, so nobody needs the setup
code. That one account's password is taken as given, short or not: it was
chosen on purpose, and the page is reached only from the home network."""

import json
import logging
import time
import uuid

from batlab_common.accounts import Accounts, Principal, hash_password  # noqa: F401 (the app's names for them)

log = logging.getLogger("camclips.accounts")

PERMISSIONS: dict[str, tuple[str, str]] = {
    "clips": ("Make videos", "Make videos from the recordings, download and remove them."),
    "admin": ("Admin", "Everything, and the people and API keys."),
}
KEY_DEFAULT: list[str] = []


def open_accounts(db) -> Accounts:
    return Accounts(db, "camclips", PERMISSIONS, key_prefix="cc_")


def make_first_admin(accounts: Accounts, db, username: str, password: str) -> bool:
    """The admin compose names, when nobody exists yet; whether it was made."""
    if not username or not password or not accounts.needs_setup():
        return False
    now = time.time()
    db.run("INSERT INTO users (id, username, name, password, permissions, enabled, created_at, updated_at, "
           "password_changed_at) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)",
           (uuid.uuid4().hex[:12], username, username, hash_password(password), json.dumps(["admin"]), now, now, now))
    log.info("made the admin account %r (CAMCLIPS_ADMIN_USER)", username)
    return True
