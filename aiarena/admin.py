"""Manage administrator access from the operator's terminal."""

import argparse

from aiarena.db import connect


def set_admin(username: str, enabled: bool) -> bool:
    with connect() as db:
        row = db.execute(
            "SELECT id, is_admin FROM accounts WHERE username = %s FOR UPDATE",
            (username.lower(),),
        ).fetchone()
        if not row:
            raise ValueError("Register the account before changing its access.")
        if row["is_admin"] == enabled:
            return False
        db.execute("UPDATE accounts SET is_admin = %s WHERE id = %s", (enabled, row["id"]))
        # A session issued before the change must not inherit new privileges.
        db.execute("DELETE FROM sessions WHERE account_id = %s", (row["id"],))
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("grant", "revoke"))
    parser.add_argument("username", help="An existing Aiarena username")
    args = parser.parse_args()
    try:
        changed = set_admin(args.username, args.operation == "grant")
    except ValueError as error:
        parser.error(str(error))
    print("Access updated. Sign in again." if changed else "Access already set.")


if __name__ == "__main__":
    main()
