"""The dashboard's accounts from the server's shell (batlab_common/admin.py):

    docker exec photoindex admin setup-code
    docker exec photoindex admin users
    docker exec -it photoindex admin reset-password <user name>
    docker exec photoindex admin add-key <name>
"""

import sys

from batlab_common.admin import run

from .accounts import KEY_DEFAULT, open_accounts
from .config import load


def main(argv=None) -> int:
    accounts, database = open_accounts(load().accounts)
    try:
        return run(accounts, KEY_DEFAULT, argv)
    finally:
        database.close()


if __name__ == "__main__":
    sys.exit(main())
