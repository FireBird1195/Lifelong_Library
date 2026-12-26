"""API keys for cloud models, kept in the operating system's credential store.

A key never touches the archive, the repository or a log. ``lib model key <provider>``
reads it without echoing and saves it with ``keyring`` (Windows Credential Manager, macOS
Keychain, Linux Secret Service). An environment variable is accepted as a fallback, and
for Claude a ``ant auth login`` profile works with no key at all.
"""

import os
from urllib.parse import urlsplit

SERVICE = "lifelong-library"
ENVIRONMENT = {
    "anthropic": ("ANTHROPIC_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openai_compatible": ("LIFELONG_COMPATIBLE_API_KEY",),
}
NEEDS_KEY = tuple(ENVIRONMENT)


class KeyStoreMissing(RuntimeError):
    """keyring is not installed, or the system has no credential store."""


def account(provider: str, base_url: str | None = None) -> str:
    """The name a key is saved under: one per provider, one per host for compatible APIs."""
    if provider == "openai_compatible":
        host = urlsplit(base_url or "").hostname or ""
        return f"openai_compatible:{host}"
    return provider


def _keyring():
    try:
        import keyring
        from keyring.errors import KeyringError
    except ImportError as exc:
        raise KeyStoreMissing(
            "keys are kept in the credential store, which comes with each provider's extra:"
            " uv sync --extra anthropic (or openai, gemini)"
        ) from exc
    return keyring, KeyringError


def save(provider: str, key: str, base_url: str | None = None) -> None:
    keyring, error = _keyring()
    try:
        keyring.set_password(SERVICE, account(provider, base_url), key)
    except error as exc:
        raise KeyStoreMissing(f"the credential store refused the key: {exc}") from exc


def forget(provider: str, base_url: str | None = None) -> bool:
    keyring, error = _keyring()
    try:
        keyring.delete_password(SERVICE, account(provider, base_url))
    except error:
        return False
    return True


def find(provider: str, base_url: str | None = None) -> tuple[str | None, str]:
    """(key, where it came from). The credential store first, then the environment."""
    try:
        keyring, error = _keyring()
        try:
            stored = keyring.get_password(SERVICE, account(provider, base_url))
        except error:
            stored = None
        if stored:
            return stored, "credential store"
    except KeyStoreMissing:
        pass
    for name in ENVIRONMENT.get(provider, ()):
        if os.environ.get(name):
            return os.environ[name], f"environment variable {name}"
    return None, "none"
