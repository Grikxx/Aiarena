import os
import secrets
from pathlib import Path


def configure(path: Path) -> None:
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print("Keeping the existing environment file.")
        return
    with os.fdopen(fd, "w") as env:
        print(f"POSTGRES_PASSWORD={secrets.token_urlsafe(32)}", file=env)
    print("Created a private environment file.")


if __name__ == "__main__":
    configure(Path(__file__).resolve().parents[1] / ".env")
