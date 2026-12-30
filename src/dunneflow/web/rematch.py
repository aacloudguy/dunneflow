"""A regular expression, run where it can be stopped.

Python's `re` backtracks, holds the interpreter while it does, and cannot be interrupted: a
pattern such as `(a+)+$` against forty `a`s and a `b` does not come back in a working day,
and the thread that asked is gone until the server is restarted. The pattern is the
reader's or an agent's, and an agent's may have been written by whatever it was reading
(SECURITY.md). A thread cannot be killed. A process can.

So a search by regular expression is matched by a second copy of this program, started
for that one search and stopped after `LIMIT_S` whatever it is doing. **Only the matching
moves.** The text stays where it was read -- the server's handles and its inflated bodies
are warm, and a second read-only handle onto a store this process holds open is rule 58 --
and is handed over a line at a time, in step: one request, one answer, so neither side can
be writing into a pipe the other has stopped reading.

A literal search does not come here. An escaped needle has nothing to backtrack over, and
it costs what `PERFORMANCE.md` says it costs.

The words on the wire are JSON, one object a line:

    -> {"q": "...", "flags": 2}                    once; the answer is {"ok": true}
    -> {"lines": [...], "spans": false}            <- {"hits": [3, 9]}
    -> {"lines": [...], "spans": true}             <- {"hits": [[3, [[1, 4]]], ...]}
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
from typing import Any, TextIO

from ..runtime import self_argv

# How long one search may hold a helper, start to finish. Ten seconds is a hundred times
# what a regex over Lictores costs (83 ms) and short enough to still be somebody waiting.
LIMIT_S = 10.0

COMMAND = "match-lines"

_NO_CONSOLE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Stopped(RuntimeError):
    """The helper was stopped, or died. Carries what to tell the reader."""


def spans_of(pattern: re.Pattern[str], text: str) -> list[list[int]]:
    """Where to mark on one line, one-based, as (column, length); never a zero width.

    Here because both sides must agree on it: `a*` matches at every position, and a mark
    with no text under it is a highlight over the character beside it.
    """
    return [[m.start() + 1, m.end() - m.start()]
            for m in pattern.finditer(text) if m.end() > m.start()]


def serve(stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> int:
    """The helper's whole life: one pattern, then lines until the pipe closes."""
    first = stdin.readline()
    if not first:
        return 0
    asked = json.loads(first)
    pattern = re.compile(str(asked["q"]), int(asked["flags"]))
    stdout.write('{"ok": true}\n')
    stdout.flush()
    search = pattern.search
    for line in stdin:
        req = json.loads(line)
        lines = req["lines"]
        hits: list[Any]
        if req.get("spans"):
            hits = [[i, spans_of(pattern, text)]
                    for i, text in enumerate(lines, 1) if search(text)]
        else:
            hits = [i for i, text in enumerate(lines, 1) if search(text)]
        stdout.write(json.dumps({"hits": hits}, separators=(",", ":")) + "\n")
        stdout.flush()
    return 0


class Helper:
    """One search's helper. Use as a context manager; it is stopped on the way out."""

    def __init__(self, pattern: re.Pattern[str], *, limit: float | None = None) -> None:
        self.limit = LIMIT_S if limit is None else limit
        self.timed_out = False
        self.proc = subprocess.Popen(
            self_argv(COMMAND), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            creationflags=_NO_CONSOLE)
        self._timer = threading.Timer(self.limit, self._expire)
        self._timer.daemon = True
        self._timer.start()
        self._ask({"q": pattern.pattern, "flags": pattern.flags})

    def _expire(self) -> None:
        self.timed_out = True
        self.proc.kill()

    def _ask(self, frame: dict[str, Any]) -> dict[str, Any]:
        proc = self.proc
        assert proc.stdin is not None and proc.stdout is not None
        try:
            # `ensure_ascii`, so a lone surrogate in a file read with `surrogateescape`
            # crosses a UTF-8 pipe as an escape and comes back as the offset it had.
            proc.stdin.write(json.dumps(frame, separators=(",", ":")) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
        except (BrokenPipeError, OSError, ValueError):
            line = ""
        if not line:
            raise Stopped(self._why())
        got = json.loads(line)
        assert isinstance(got, dict)
        return got

    def _why(self) -> str:
        if self.timed_out:
            return (f"that regular expression was stopped after {self.limit:g} seconds "
                    f"without finishing — one that repeats a repeat, such as (a+)+, can "
                    f"take longer than anybody will wait. Nothing was searched.")
        return "the search helper stopped before it answered, so nothing was searched"

    def hits(self, lines: list[str]) -> list[int]:
        return [int(n) for n in self._ask({"lines": lines, "spans": False})["hits"]]

    def marked(self, lines: list[str]) -> list[tuple[int, list[list[int]]]]:
        got = self._ask({"lines": lines, "spans": True})["hits"]
        return [(int(n), [[int(a), int(b)] for a, b in at]) for n, at in got]

    def close(self) -> None:
        self._timer.cancel()
        proc = self.proc
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if proc.stdout is not None:
            proc.stdout.close()

    def __enter__(self) -> Helper:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class Here:
    """The same two questions, answered in this process. For a needle that was escaped."""

    def __init__(self, pattern: re.Pattern[str]) -> None:
        self.pattern = pattern

    def hits(self, lines: list[str]) -> list[int]:
        search = self.pattern.search
        return [i for i, text in enumerate(lines, 1) if search(text)]

    def marked(self, lines: list[str]) -> list[tuple[int, list[list[int]]]]:
        search = self.pattern.search
        return [(i, spans_of(self.pattern, text))
                for i, text in enumerate(lines, 1) if search(text)]

    def __enter__(self) -> Here:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def matching(pattern: re.Pattern[str], *, regex: bool) -> Helper | Here:
    """Who answers for this pattern: a helper for the reader's own, this process otherwise."""
    return Helper(pattern) if regex else Here(pattern)


__all__ = ["COMMAND", "LIMIT_S", "Helper", "Here", "Stopped", "matching", "serve", "spans_of"]
