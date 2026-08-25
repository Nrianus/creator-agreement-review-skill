#!/usr/bin/env python3
"""Create, unlock, verify, and re-lock an authenticated company-profile package."""

from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path
import sys
import tempfile

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
except ImportError as exc:  # pragma: no cover - environment diagnostic
    raise SystemExit(
        "This command requires Python package 'cryptography'. Use the bundled Codex Python runtime or install cryptography."
    ) from exc


MAGIC = b"CARPKG1\x00"
SALT_BYTES = 16
NONCE_BYTES = 12
KEY_BYTES = 32
KEY_ENV = "CREATOR_AGREEMENT_PROFILE_KEY"
SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PACKAGE = SKILL_ROOT / "assets" / "company-profile.enc"
DEFAULT_ACTIVE = SKILL_ROOT / ".private" / "company-profile.md"


def _secret(*, confirm: bool) -> str:
    value = os.environ.get(KEY_ENV)
    if value:
        return value
    value = getpass.getpass("Profile package key: ")
    if not value:
        raise SystemExit("A non-empty package key is required.")
    if confirm and value != getpass.getpass("Confirm package key: "):
        raise SystemExit("Package keys do not match.")
    return value


def _derive(secret: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=KEY_BYTES, n=2**15, r=8, p=1).derive(secret.encode("utf-8"))


def _encrypt(plaintext: bytes, secret: str) -> bytes:
    salt = os.urandom(SALT_BYTES)
    nonce = os.urandom(NONCE_BYTES)
    key = _derive(secret, salt)
    aad = MAGIC + salt + nonce
    return aad + AESGCM(key).encrypt(nonce, plaintext, aad)


def _decrypt(package_data: bytes, secret: str) -> bytes:
    header_size = len(MAGIC) + SALT_BYTES + NONCE_BYTES
    if len(package_data) <= header_size or not package_data.startswith(MAGIC):
        raise SystemExit("Invalid or unsupported company-profile package.")
    salt_start = len(MAGIC)
    nonce_start = salt_start + SALT_BYTES
    cipher_start = nonce_start + NONCE_BYTES
    salt = package_data[salt_start:nonce_start]
    nonce = package_data[nonce_start:cipher_start]
    aad = package_data[:cipher_start]
    try:
        return AESGCM(_derive(secret, salt)).decrypt(nonce, package_data[cipher_start:], aad)
    except InvalidTag as exc:
        raise SystemExit("Unable to unlock package: the key is incorrect or the package was modified.") from exc


def _atomic_private_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".profile-", delete=False) as handle:
        temp_path = Path(handle.name)
        handle.write(data)
    os.chmod(temp_path, 0o600)
    temp_path.replace(path)
    os.chmod(path, 0o600)


def command_pack(args: argparse.Namespace) -> None:
    source = args.source.resolve()
    package = args.package.resolve()
    if not source.is_file():
        raise SystemExit(f"Profile source not found: {source}")
    if package.exists() and not args.force:
        raise SystemExit(f"Package already exists: {package}; pass --force to replace it.")
    package.parent.mkdir(parents=True, exist_ok=True)
    payload = _encrypt(source.read_bytes(), _secret(confirm=True))
    _atomic_private_write(package, payload)
    print(f"Encrypted profile package written: {package}")


def command_unlock(args: argparse.Namespace) -> None:
    package = args.package.resolve()
    output = args.output.resolve()
    if not package.is_file():
        raise SystemExit(f"Encrypted profile package not found: {package}")
    plaintext = _decrypt(package.read_bytes(), _secret(confirm=False))
    if not plaintext.lstrip().startswith(b"# Organization Profile"):
        raise SystemExit("Decrypted content is not a supported organization profile.")
    _atomic_private_write(output, plaintext)
    print(f"Organization profile unlocked locally: {output}")


def command_verify(args: argparse.Namespace) -> None:
    package = args.package.resolve()
    if not package.is_file():
        raise SystemExit(f"Encrypted profile package not found: {package}")
    plaintext = _decrypt(package.read_bytes(), _secret(confirm=False))
    if not plaintext.lstrip().startswith(b"# Organization Profile"):
        raise SystemExit("Decrypted content is not a supported organization profile.")
    print("Encrypted organization profile verified successfully.")


def command_status(args: argparse.Namespace) -> None:
    active = args.output.resolve()
    print("unlocked" if active.is_file() else "locked")


def command_lock(args: argparse.Namespace) -> None:
    active = args.output.resolve()
    if active.is_file():
        active.unlink()
        try:
            active.parent.rmdir()
        except OSError:
            pass
        print("Unlocked organization profile removed.")
    else:
        print("Organization profile is already locked.")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    subparsers = result.add_subparsers(dest="command", required=True)

    pack = subparsers.add_parser("pack", help="Encrypt a Markdown organization profile.")
    pack.add_argument("source", type=Path)
    pack.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    pack.add_argument("--force", action="store_true")
    pack.set_defaults(func=command_pack)

    unlock = subparsers.add_parser("unlock", help="Unlock the bundled profile to the local private directory.")
    unlock.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    unlock.add_argument("--output", type=Path, default=DEFAULT_ACTIVE)
    unlock.set_defaults(func=command_unlock)

    verify = subparsers.add_parser("verify", help="Verify the key and package without writing plaintext.")
    verify.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    verify.set_defaults(func=command_verify)

    status = subparsers.add_parser("status", help="Report whether a local unlocked profile exists.")
    status.add_argument("--output", type=Path, default=DEFAULT_ACTIVE)
    status.set_defaults(func=command_status)

    lock = subparsers.add_parser("lock", help="Remove the local unlocked profile.")
    lock.add_argument("--output", type=Path, default=DEFAULT_ACTIVE)
    lock.set_defaults(func=command_lock)
    return result


def main() -> int:
    args = parser().parse_args()
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
