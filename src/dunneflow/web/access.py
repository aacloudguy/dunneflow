"""Who may ask the dashboard for anything: the account that started it, and nobody else.

**Bound to loopback keeps other machines out and nobody on this one.** Until 2026-12-30
any program that could reach `127.0.0.1` on the port -- another account's, a sandboxed
one, a container's -- could read every route (a program's source, its documents, the maps
root's path on this disk) and start an analysis as the reader. `_Handler._may_ask` already
refused other *sites*; this refuses other *callers*.

The shape is DunneTurnstile's, which Tom pointed at, with one difference that is the whole
point: Turnstile lets anything on the machine look and claim, and guards only the owner's
controls. Here everything a map says is guarded, so **every route but the empty page and
the three below needs a token.**

Four secrets, and what each is for:

- **The owner key**: 32 random bytes in a file only the reader's account can read
  (`key_path`). It proves "I am the account that owns these maps" and it **never crosses a
  socket** -- not to the server, which a program squatting on the port could be
  impersonating, and not to a browser.
- **A ticket**: 128 random bits, good once, for a minute. It is how a browser gets in. The
  server mints one when it opens the page itself, and for a second launch that has proved
  it holds the key (below). It travels in the URL's *fragment*, which browsers do not send
  to anybody, and reaches the browser through a file that is the reader's alone, so it is
  never on a command line that `ps` shows to every account (`open_page`).
- **A token**: 256 random bits, one per browser tab that unlocked. The page keeps it in
  `sessionStorage` and sends it as `X-DunneFlow-Token` on every request. **Never a
  cookie**: a cookie for `127.0.0.1` is sent to every port on `127.0.0.1`, which is every
  other local server and every other account's.
- **A knock**: a nonce the server hands out, which a second launch signs with the key
  (`proof`). The signature covers the port, so a squatter that forwards a knock to the
  real server somewhere else gets a proof for the wrong port.

**Nothing here is written down but the key.** Tickets, tokens and knocks are held hashed,
in this process, and die with it: stopping the server revokes every tab. That was Tom's
choice on 2026-12-30 over tokens that survive a restart.

**What this does not stop is a program running as the reader.** It can read the key file,
as it can read the maps. `SECURITY.md` says so.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import os
import secrets
import tempfile
import threading
import time
import webbrowser
from html import escape
from pathlib import Path

from ..runtime import platform_output_root

HEADER = "X-DunneFlow-Token"
PROOF_HEADER = "X-DunneFlow-Proof"

TICKET_S = 60.0
# A ticket printed for the reader to paste (`serve --no-open`) is read by a person.
PRINTED_TICKET_S = 600.0
KNOCK_S = 30.0
# Tabs, not users. The oldest goes when a new one would be one too many, so a page that is
# reopened all day does not grow a list for ever (rule 107: a burst must end).
MAX_TOKENS = 64
MAX_KNOCKS = 16
# How long the file that carries a ticket to the browser is left on disk.
PAGE_FILE_S = 8.0


def _digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode("utf-8", "replace")).digest()


def key_path() -> Path:
    """The owner key's file. Beside the root pointer: the one place that never moves."""
    return platform_output_root() / "owner.key"


def owner_key(path: Path | None = None) -> bytes:
    """The owner key, made on first use, readable by this account alone.

    Created with `O_EXCL` and mode 0600 in one step, so there is no moment at which the
    file exists and is readable by anybody else. A file already there is used only when it
    is long enough to be one; a short or unreadable one is a refusal, never a quiet
    replacement, because replacing it would lock out a server that is running on the old
    one with nothing said (rule 20).

    **On Windows the mode means nothing** and the protection is the profile's own: files
    under `%LOCALAPPDATA%` inherit an access list that names the user, SYSTEM and
    Administrators. This tool installs no service and writes no access list of its own.
    """
    path = path or key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        held = path.read_bytes().strip()
        if len(held) < 64:
            raise ValueError(
                f"{path} is not an owner key: it is {len(held)} bytes and a key is 64. "
                f"Delete it and start DunneFlow again to have a new one made.") from None
        if os.name != "nt":
            # Tightened on every read, in case it was copied or restored loosely.
            with contextlib.suppress(OSError):
                os.chmod(path, 0o600)
        return held
    with os.fdopen(fd, "wb") as f:
        key = secrets.token_hex(32).encode("ascii")
        f.write(key + b"\n")
    return key


def proof(key: bytes, knock: str, port: int) -> str:
    """What a second launch sends in place of the key: the knock and the port, signed."""
    said = f"dunneflow-ticket|{port}|{knock}".encode()
    return hmac.new(key, said, hashlib.sha256).hexdigest()


class Access:
    """One server's tickets, tokens and knocks. Thread-safe; nothing is persisted."""

    def __init__(self, key: bytes, *, clock: object = None) -> None:
        self._key = key
        self._now = clock if callable(clock) else time.monotonic
        self._lock = threading.Lock()
        self._tickets: dict[bytes, float] = {}
        self._tokens: dict[bytes, float] = {}
        self._knocks: dict[str, float] = {}

    # -- tickets ------------------------------------------------------------ #

    def ticket(self, *, lasts: float = TICKET_S) -> str:
        made = secrets.token_hex(16)
        with self._lock:
            now = self._now()
            self._tickets = {h: t for h, t in self._tickets.items() if t > now}
            # A handful at most: the page this server opened, and a relaunch or two.
            while len(self._tickets) >= 4:
                self._tickets.pop(min(self._tickets, key=self._tickets.__getitem__))
            self._tickets[_digest(made)] = now + lasts
        return made

    def unlock(self, ticket: str) -> str | None:
        """A token for a ticket that is good, once. `None` for anything else."""
        if not ticket:
            return None
        want = _digest(ticket)
        with self._lock:
            now = self._now()
            found = None
            for held, until in self._tickets.items():
                # Every one compared, in constant time each, whichever matches.
                if hmac.compare_digest(held, want) and until > now:
                    found = held
            if found is None:
                return None
            del self._tickets[found]
            token = secrets.token_hex(32)
            while len(self._tokens) >= MAX_TOKENS:
                self._tokens.pop(min(self._tokens, key=self._tokens.__getitem__))
            self._tokens[_digest(token)] = now
        return token

    # -- tokens ------------------------------------------------------------- #

    def allows(self, token: str) -> bool:
        if not token:
            return False
        want = _digest(token)
        ok = False
        with self._lock:
            for held in self._tokens:
                if hmac.compare_digest(held, want):
                    ok = True
                    self._tokens[held] = self._now()
        return ok

    # -- a second launch ---------------------------------------------------- #

    def knock(self) -> str:
        made = secrets.token_hex(16)
        with self._lock:
            now = self._now()
            self._knocks = {k: t for k, t in self._knocks.items() if t > now}
            while len(self._knocks) >= MAX_KNOCKS:
                self._knocks.pop(min(self._knocks, key=self._knocks.__getitem__))
            self._knocks[made] = now + KNOCK_S
        return made

    def proved(self, knock: str, said: str, port: int) -> bool:
        """Did whoever sent `said` hold the key? The knock is spent either way."""
        with self._lock:
            until = self._knocks.pop(knock, None)
            alive = until is not None and until > self._now()
        want = proof(self._key, knock, port)
        return hmac.compare_digest(want, said or "") and alive


def unlock_url(url: str, ticket: str) -> str:
    """The page's address with a ticket in its fragment, which no browser sends anywhere."""
    return f"{url.split('#', 1)[0]}#unlock={ticket}"


def open_page(url: str, ticket: str, *, opener: object = None,
              keep: float = PAGE_FILE_S) -> bool:
    """Open the page in the reader's browser, with a ticket nobody else can see.

    **Not on the browser's command line**, where every account on the machine can read it
    with `ps` for as long as the browser runs. The address goes into a file that is this
    account's alone (`mkstemp`, mode 0600), the browser is handed the *file*, and the file
    sends it on. It is removed a few seconds later; the ticket in it is good once, for a
    minute, whichever comes first.

    Returns whether a browser was started. When none was, the caller says the address
    instead -- to a terminal that is the reader's own.
    """
    target = unlock_url(url, ticket)
    fd, name = tempfile.mkstemp(prefix="dunneflow-open-", suffix=".html")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write('<!doctype html><meta charset="utf-8"><title>DunneFlow</title>'
                f'<meta http-equiv="refresh" content="0;url={escape(target, quote=True)}">'
                f'<p><a href="{escape(target, quote=True)}">Open DunneFlow</a></p>\n')

    def remove() -> None:
        with contextlib.suppress(OSError):
            os.unlink(name)

    timer = threading.Timer(keep, remove)
    timer.daemon = True
    timer.start()
    launch = opener if callable(opener) else webbrowser.open
    try:
        return bool(launch(Path(name).as_uri()))
    except Exception:  # noqa: BLE001 -- a browser that cannot start is said, not raised
        return False


__all__ = [
    "HEADER", "PRINTED_TICKET_S", "PROOF_HEADER", "Access", "key_path", "open_page",
    "owner_key", "proof", "unlock_url",
]
