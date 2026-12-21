import os
import secrets
from pathlib import Path


def write_new(path: Path, setting: str, value: str) -> None:
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print(f"Keeping the existing {path.name} file.")
        return
    with os.fdopen(fd, "w") as env:
        print(f"{setting}={value}", file=env)
    print(f"Created a private {path.name} file.")


def configure(path: Path) -> None:
    write_new(path, "POSTGRES_PASSWORD", secrets.token_urlsafe(32))
    write_new(path.with_name(".env.vault"), "AIARENA_VAULT_PRIVATE_KEY", secrets.token_hex(32))


if __name__ == "__main__":
    configure(Path(__file__).resolve().parents[1] / ".env")
