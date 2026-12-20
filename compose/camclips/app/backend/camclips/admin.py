"""camclips' accounts from the server's shell (batlab_common/admin.py):

    docker exec camclips admin users
    docker exec -it camclips admin reset-password <user name>
    docker exec camclips admin add-key <name> [--can clips]
"""

import sys

from batlab_common.admin import run

from .accounts import KEY_DEFAULT, open_accounts
from .config import load
from .db import Database


def main(argv: list[str] | None = None) -> int:
    db = Database(load().database)
    try:
        return run(open_accounts(db), KEY_DEFAULT, argv)
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
