"""Who may ask the dashboard for anything (`web/access.py`).

Until 2026-12-30 the dashboard answered every program that could reach 127.0.0.1 on its
port, under any account. These are the refusals that were answers then, each asked over a
real socket of a real server, and the three small promises the secrets make: a ticket
works once, a proof is for one port, and the key's file is the reader's alone.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from dunneflow.web import access
from dunneflow.web.serve import _Handler
from tests.test_cold_start import ACCESS, KEY, _ask, cold  # noqa: F401 -- `cold` is a fixture


def test_every_route_is_locked_but_the_ones_that_let_a_tab_in(cold) -> None:  # noqa: F811
    """Asked of the tables themselves, so a route added tomorrow is asked too: without a
    token every one of them is a 401, apart from the list of exceptions -- and that list
    holds nothing that says anything about a map."""
    base, _live, _root = cold
    for raw in sorted(_Handler.ROUTES):
        status, body, _ = _ask(base + raw, unlocked=False)
        if raw in _Handler.OPEN_TO_ALL:
            assert status != 401, raw
        else:
            assert status == 401 and "not unlocked" in json.loads(body)["locked"], raw
    for raw in sorted(_Handler.POST_ROUTES):
        status, _body, _ = _ask(base + raw, method="POST", unlocked=False,
                                headers={"X-DunneFlow": "1"})
        assert status == 401, raw
    # The scripts are this tool's own published files, and the page needs them to unlock.
    assert _ask(base + "/static/access.js", unlocked=False)[0] == 200
    assert {r for r in _Handler.OPEN_TO_ALL if r.startswith("/api/")} == {
        "/api/unlock", "/api/knock", "/api/ticket"}
    # A token that was never issued is no token.
    assert _ask(base + "/api/programs", unlocked=False,
                headers={access.HEADER: "0" * 64})[0] == 401


def test_a_ticket_opens_one_tab_once(cold) -> None:  # noqa: F811
    base, _live, _root = cold
    ticket = ACCESS.ticket()
    said = {"X-DunneFlow": "1", "X-DunneFlow-Ticket": ticket}
    status, body, _ = _ask(base + "/api/unlock", method="POST", unlocked=False, headers=said)
    token = json.loads(body)["token"]
    assert status == 200 and len(token) == 64
    assert _ask(base + "/api/programs", unlocked=False,
                headers={access.HEADER: token})[0] == 200
    # Spent. The second tab to present it is told so, and gets nothing.
    status, body, _ = _ask(base + "/api/unlock", method="POST", unlocked=False, headers=said)
    assert status == 401 and "used already" in json.loads(body)["locked"]
    # And one that has aged past its minute was never good.
    clock = [0.0]
    aged = access.Access(KEY, clock=lambda: clock[0])
    old = aged.ticket()
    clock[0] = access.TICKET_S + 1
    assert aged.unlock(old) is None


def test_a_second_launch_proves_the_key_without_sending_it(cold) -> None:  # noqa: F811
    """The proof covers the port, so one made for a squatter's port opens nothing here;
    a knock is spent by one try, right or wrong; and the root is said to nobody else."""
    base, _live, root = cold
    port = int(base.rsplit(":", 1)[1])

    def ticket_for(proved: str, knock: str) -> tuple[int, dict[str, str]]:
        status, body, _ = _ask(base + "/api/ticket", method="POST", unlocked=False, headers={
            "X-DunneFlow": "1", "X-DunneFlow-Knock": knock, access.PROOF_HEADER: proved})
        return status, json.loads(body)

    def knock() -> str:
        return str(json.loads(_ask(base + "/api/knock", unlocked=False)[1])["knock"])

    k = knock()
    status, said = ticket_for(access.proof(KEY, k, port), k)
    assert status == 200 and Path(said["root"]).resolve() == root.resolve()
    assert ticket_for(access.proof(KEY, k, port), k)[0] == 401, "a knock answered twice"
    k = knock()
    status, said = ticket_for(access.proof(KEY, k, port + 1), k)
    assert status == 401 and "root" not in said
    k = knock()
    assert ticket_for(access.proof(b"x" * 64, k, port), k)[0] == 401
    assert KEY.decode() not in json.dumps(said)


def test_the_owner_key_is_made_once_and_is_its_owner_s_alone(tmp_path: Path) -> None:
    where = tmp_path / "state" / "owner.key"
    key = access.owner_key(where)
    assert len(key) == 64 and access.owner_key(where) == key
    if sys.platform != "win32":
        assert stat.S_IMODE(where.stat().st_mode) == 0o600
        os.chmod(where, 0o644)
        access.owner_key(where)
        assert stat.S_IMODE(where.stat().st_mode) == 0o600, "a loosened key was left loose"
    # A file that is not a key is a refusal, never a quiet replacement (rule 20).
    where.write_bytes(b"short\n")
    with pytest.raises(ValueError, match="not an owner key"):
        access.owner_key(where)
    assert where.read_bytes() == b"short\n"


def test_the_ticket_reaches_the_browser_in_a_file_and_never_on_a_command_line(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every account can read a browser's command line with `ps`. What the browser is
    handed is a file of the reader's own, which is gone a moment later."""
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    handed: list[str] = []

    def browser(url: str) -> bool:
        handed.append(url)
        return True

    assert access.open_page("http://127.0.0.1:8787/", "ab12", keep=0.2, opener=browser)
    assert len(handed) == 1 and handed[0].startswith("file:") and "ab12" not in handed[0]
    made = next(tmp_path.glob("dunneflow-open-*.html"))
    assert "http://127.0.0.1:8787/#unlock=ab12" in made.read_text(encoding="utf-8")
    if sys.platform != "win32":
        assert stat.S_IMODE(made.stat().st_mode) == 0o600
    import time
    for _ in range(50):
        if not made.exists():
            break
        time.sleep(0.05)
    assert not made.exists()
    # No browser: said to the caller, who says the address at the reader's own terminal.
    assert access.open_page("http://127.0.0.1:8787/", "ab12", keep=0.1,
                            opener=lambda u: False) is False


def test_the_page_asks_with_a_header_and_keeps_nothing_past_the_tab() -> None:
    """A cookie for 127.0.0.1 is sent to every port on 127.0.0.1, and `localStorage`
    outlives the server that issued the token. Rule 37's shape: asserted on what the
    script does, and on its being the first script of both pages."""
    static = Path(access.__file__).parent / "static"
    js = (static / "access.js").read_text(encoding="utf-8")
    assert 'headers.set("X-DunneFlow-Token", token)' in js
    assert "sessionStorage.setItem(KEY" in js and "history.replaceState" in js
    assert "document.cookie" not in js and "localStorage" not in js
    assert "innerHTML" not in js
    for page in ("index.html", "start.html"):
        scripts = [ln for ln in (static / page).read_text(encoding="utf-8").splitlines()
                   if ln.startswith("<script")]
        assert scripts[0] == '<script src="/static/access.js"></script>', page
