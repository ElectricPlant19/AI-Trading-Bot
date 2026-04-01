"""
Kite Connect daily access-token refresher.

Run once each trading day BEFORE starting the bot:

    python scripts/kite_login.py

What it does
------------
1. Reads KITE_API_KEY and KITE_API_SECRET from .env
2. Opens the Kite login URL in your browser
3. Waits for you to paste the redirect URL (contains the request_token)
4. Exchanges the request_token for an access_token
5. Writes KITE_ACCESS_TOKEN=<token> back into .env automatically

Security notes
--------------
- Your api_secret is used only here, once, to generate the session.
  It is never passed to KiteDataClient or stored anywhere except .env.
- The access_token expires at midnight IST each day — run this again the next morning.
- Never commit your .env file.
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# ---------------------------------------------------------------------------
# Locate .env relative to this script (project root)
# ---------------------------------------------------------------------------
_ROOT = Path(__file__).resolve().parent.parent
_ENV_PATH = _ROOT / ".env"


def _read_env() -> dict[str, str]:
    """Parse .env into a plain dict (key=value, ignoring comments)."""
    env: dict[str, str] = {}
    if not _ENV_PATH.exists():
        return env
    for line in _ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip()
    return env


def _write_token(token: str) -> None:
    """Update (or insert) KITE_ACCESS_TOKEN in .env, in-place."""
    content = _ENV_PATH.read_text(encoding="utf-8") if _ENV_PATH.exists() else ""
    pattern = re.compile(r"^KITE_ACCESS_TOKEN=.*$", re.MULTILINE)
    new_line = f"KITE_ACCESS_TOKEN={token}"
    if pattern.search(content):
        content = pattern.sub(new_line, content)
    else:
        content = content.rstrip("\n") + f"\n{new_line}\n"
    _ENV_PATH.write_text(content, encoding="utf-8")
    print(f"[OK] KITE_ACCESS_TOKEN written to {_ENV_PATH}")


def _checksum(api_key: str, request_token: str, api_secret: str) -> str:
    raw = f"{api_key}{request_token}{api_secret}"
    return hashlib.sha256(raw.encode()).hexdigest()


def main() -> None:
    env = _read_env()
    api_key = env.get("KITE_API_KEY", "").strip()
    api_secret = env.get("KITE_API_SECRET", "").strip()

    if not api_key or not api_secret:
        print(
            "ERROR: KITE_API_KEY and KITE_API_SECRET must be set in .env before running this script.\n"
            "Add them like this:\n"
            "    KITE_API_KEY=your_api_key\n"
            "    KITE_API_SECRET=your_api_secret\n"
        )
        sys.exit(1)

    login_url = f"https://kite.zerodha.com/connect/login?api_key={api_key}&v=3"
    print(f"\nOpening Kite login in your browser:\n  {login_url}\n")
    webbrowser.open(login_url)

    print(
        "After you log in, Kite will redirect your browser to a URL like:\n"
        "  https://127.0.0.1?request_token=XXXXXXXX&action=login&status=success\n"
        "(The URL will fail to load — that is expected.)\n"
    )
    redirect = input("Paste the full redirect URL here: ").strip()

    # Extract request_token from the URL query string
    parsed = urlparse(redirect)
    params = parse_qs(parsed.query)
    tokens = params.get("request_token", [])
    if not tokens:
        print("ERROR: Could not find 'request_token' in the URL. Did you paste the correct URL?")
        sys.exit(1)
    request_token = tokens[0]

    # Exchange request_token for access_token using kiteconnect library
    try:
        from kiteconnect import KiteConnect  # noqa: PLC0415
    except ImportError:
        print("ERROR: kiteconnect is not installed. Run: pip install kiteconnect")
        sys.exit(1)

    kite = KiteConnect(api_key=api_key)
    try:
        session = kite.generate_session(request_token, api_secret=api_secret)
    except Exception as exc:
        print(f"ERROR: Failed to generate session: {exc}")
        sys.exit(1)

    access_token: str = session["access_token"]
    user_name: str = session.get("user_name", "unknown")
    print(f"\n[OK] Logged in as: {user_name}")

    _write_token(access_token)
    print(
        "\nYou can now start the bot:\n"
        "    python -m trading_bot.main --mode once\n"
        "\nRemember: this token expires at midnight IST. Run this script again tomorrow."
    )


if __name__ == "__main__":
    main()
