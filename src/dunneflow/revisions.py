"""Where a revision's databases live, and how to find the newest.

A program directory holds one `source.db` -- the spine, never discarded (rule 25) --
and a graph and a document store **per revision**:

    output/lictores/
        source.db                       the revision index, and the bodies
        graph@2026-08-26T09-14-02Z.db
        docs@2026-08-26T09-14-02Z.db
        graph@2026-08-29T23-11-46Z.db
        docs@2026-08-29T23-11-46Z.db

Two points in time are then one `ATTACH` apart, which is the same join `docs.db` has
always used, and neither snapshot has to be moved, renamed or copied to be compared.

**The filename is a convenience; the identity is inside.** Every graph records its own
`meta.revision`, because a name is not an identity (rule 30) and a file someone renamed
must still be able to say what it is. The name is derived from the id by replacing the
colons, which are legal on this filesystem and a portability trap on others -- and the
replacement is order-preserving, so an ISO-8601 stamp still sorts lexically into
chronological order.

A directory written before this layout existed holds a bare `graph.db`. It is **read**
as the one revision it is, and never rewritten into the new shape: rule 20 says a read
may refuse but may never repair, and the same argument that stopped `Store.__init__`
discarding a stale graph stops this from quietly renaming someone's files. The next
`analyze` writes the new layout beside it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, datetime
from fnmatch import fnmatch
from pathlib import Path

GRAPH = "graph"
DOCS = "docs"
MAP = "map"
SEP = "@"
# What a map folder is called while it is being written. Rule 109: a folder of pages is an
# artefact, and it is finished only once it has been renamed into place -- so the name a
# half-written one carries can never be the name a finished one has.
UNFINISHED = ".unfinished"
# The note such a folder carries, saying which page it stopped on and what writes it again.
UNFINISHED_NOTE = "UNFINISHED.md"

# What a map is recognised by, in one place. The pattern matches `graph.db` -- the legacy
# bare name -- as well as `graph@<revision>.db`.
GRAPH_DB = f"{GRAPH}*.db"


def names_a_map(names: Iterable[str]) -> bool:
    """Does this listing hold a map's spine?

    **The graph, and never a directory called `output`.** Blacklisting the name was the
    obvious test and is the wrong one: `output/` is a fine name for a directory of
    hand-written documents, and nothing should silently drop one because a tool the author
    has never heard of writes there (rule 30). What identifies a map is the one file it
    cannot be a map without.

    Taking *names* rather than a path is what lets `discover_docs` ask at no cost: `os.walk`
    has already listed the directory, so the answer is in `filenames` and needs no `stat` --
    which is the same bargain rule 57's checkout marker strikes one test over.

    Two residues, both older than this function and neither changed by it. A stray 0-byte
    `graph.db` -- which `sqlite3.connect` will leave behind -- makes an empty directory look
    like a program, and `store.refuse_missing` is the other side of that. And a map
    directory whose `graph*.db` has been deleted by hand is **not** recognised, which is
    reachable through `GROUND-TRUTH.md`'s recipe for dropping a superseded sealed snapshot; its
    `map@<revision>/` would then be read as prose. Recognising a map by anything else means
    recognising it by a name, and that is what was rejected.
    """
    return any(fnmatch(n, GRAPH_DB) for n in names)


def holds_a_map(where: Path) -> bool:
    """`names_a_map` for a caller holding a path rather than a listing.

    The same question and the same answer; `glob` is the listing, taken here rather than
    handed in. Kept beside it so the two forms cannot drift into two answers (rule 51) --
    they were three separate spellings of `glob("graph*.db")` before this existed, two in
    `program_dirs` and one re-implemented in `serve.where`, whose own docstring called it
    "the same question `analyze` asks".
    """
    return any(where.glob(GRAPH_DB))


def stamp() -> str:
    """A revision id: when the source was captured, to the second."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


_NOT_IN_A_NAME = re.compile(r"[:/\\\x00]")


def as_filename(revision: str) -> str:
    """`2026-08-29T23:11:46Z` -> `2026-08-29T23-11-46Z`.

    Order-preserving, so filenames still sort into chronological order: `:` is 0x3A and
    `-` is 0x2D, and both are replaced everywhere they occur.

    **A label is one path segment, and this is where it becomes one.** A revision arrives
    from a request as often as from `stamp` -- `/api/base`, `/api/changes`, `mcp`'s `open`
    -- and every one of them hands it to `db_path` and asks whether the file exists. On
    Windows a label that climbed with `..` and backslashes to another directory's graph
    did exist: the path is normalised before it is opened, so the label walked out of the
    program directory and a map that was never in the listing was opened or attached. So
    a separator of either platform, and a NUL, are spelt `-` exactly as a colon already
    is, and the answer is a file name that is not there -- which every caller already
    refuses by name.
    """
    return _NOT_IN_A_NAME.sub("-", revision)


def db_path(out_dir: Path, stem: str, revision: str) -> Path:
    return out_dir / f"{stem}{SEP}{as_filename(revision)}.db"


def map_dir(out_dir: Path, revision: str) -> Path:
    """Where the written map for one revision goes.

    A **directory** rather than sixteen `01-entrypoints@<revision>.md`, and the reason is
    the links: the map's own README points at its fifteen siblings by bare name, and every
    one of those would have to be rewritten per revision to say the same thing. Inside a
    directory of its own they are already right, and the program directory stays something
    a person can look at.

    The same `@` idiom as the databases beside it, so a listing of the program directory
    reads as one layout rather than two, and the same order-preserving replacement of the
    colons -- see `as_filename`.
    """
    return out_dir / f"{MAP}{SEP}{as_filename(revision)}"


def staging_dir(final: Path) -> Path:
    """Where the map that will become `final` is written until its last page is down.

    A sibling, so the rename that finishes it is a rename within one directory and
    therefore one filesystem -- `os.replace` across two is a copy, and a copy can be
    interrupted half way, which is the state this exists to make impossible (rule 109).
    """
    return final.with_name(final.name + UNFINISHED)


def known_maps(out_dir: Path) -> dict[str, Path]:
    """Every written map in a program directory, by the revision its name claims.

    A *claim*, like `revision_of`'s: the authority for what a map describes is the
    `analysed_at` and the counts inside it, and nothing renames one on the reader's behalf.
    Directories only -- a file called `map@…` is not a map and is left where it is rather
    than reported as one.

    **A map still being written is not a map** (rule 109). `map@<rev>.unfinished/` is
    skipped by name, and it has to be by name: `revision_of` takes `Path.stem`, which strips
    `.unfinished` as though it were a suffix, so the half-written folder claims exactly the
    revision of the finished one. A crashed render left `README.md` and `01-entrypoints.md`
    in a folder this function counted, and `dunneflow render` -- the one command that could
    repair it -- answered *every revision already has a map*.
    """
    return {rev: p for rev, p in _map_folders(out_dir) if not p.name.endswith(UNFINISHED)}


def unfinished_maps(out_dir: Path) -> dict[str, Path]:
    """Every map folder whose writing stopped before its last page, by revision."""
    return {rev: p for rev, p in _map_folders(out_dir) if p.name.endswith(UNFINISHED)}


def _map_folders(out_dir: Path) -> list[tuple[str, Path]]:
    if not out_dir.is_dir():
        return []
    found = []
    for child in sorted(out_dir.glob(f"{MAP}{SEP}*")):
        if not child.is_dir():
            continue
        named = child.name.removesuffix(UNFINISHED)
        rev = revision_of(child.with_name(named))
        if rev:
            found.append((rev, child))
    return found


def known(out_dir: Path, stem: str) -> list[Path]:
    """Every revision-named database for `stem`, newest first."""
    return sorted(out_dir.glob(f"{stem}{SEP}*.db"), key=lambda p: p.name, reverse=True)


def newest(out_dir: Path, stem: str) -> Path | None:
    """The database a reader should open when nobody has said which revision.

    Revision-named files first, newest by name; then the bare legacy file. Returns None
    when there is nothing to read at all, which the caller must report rather than
    silently answering out of an empty store -- `(no rows)` and "no such program" are
    different answers (rule 20).
    """
    for p in known(out_dir, stem):
        return p
    legacy = out_dir / f"{stem}.db"
    return legacy if legacy.exists() else None


def resolve(out_dir: Path, stem: str, revision: str | None = None) -> Path | None:
    """The database for one named revision, or the newest when none is named."""
    if revision is None:
        return newest(out_dir, stem)
    p = db_path(out_dir, stem, revision)
    return p if p.exists() else None


def program_dirs(out_root: Path) -> frozenset[Path]:
    """Every directory under `out_root` that holds a DunneFlow map, `out_root` included.

    Written for one job: keeping a program's own output out of its own document corpus.
    Analysing DunneFlow itself read 46 of 54 documents out of `output/` -- its own generated
    reports, including 369,684 words about a *different* program -- and every rule it then
    claimed came from them. That is rule 57 with the tool's own output in place of a stale
    worktree.

    **A directory holding a graph, never a directory called `output`** -- see
    `names_a_map`, which is where that test and its residues now live.

    One level down and no deeper, and that bound is honest here while the sentence which
    used to defend it was not. It read: *a recursive search of a documentation root for
    databases would cost every project a walk to protect against a layout nobody uses.*
    **That layout is what an installed application does.** Frozen, the output root is
    `~/Library/Application Support/DunneFlow`, so it is nowhere near the tree being read
    and this function has nothing of that tree to enumerate -- and a checkout's own
    `output/` full of maps went into the corpus of every analysis the packaged build made.
    Measured on DunneFlow's own map, 2026-09-10: **122 of 147 documents** came out of
    `output/`, and **all 122** of the naming rules it then stated were about a different
    program. Rule 92.

    The walk it declined to pay for was one `discover_docs` was already making, so that is
    where the question is asked of the tree now. What is left here is the job this can do
    that a walk cannot: answer for the **output root**, cheaply and before any walk starts,
    which is what `serve` and `roots` ask it for.

    **Every path comes back resolved, and that is a correctness property rather than
    tidiness.** A program directory is a *key* here before it is a location: `_r_programs`
    unions this set with the directory it is serving to mark which row is open, and two
    `Path` objects naming one directory through a symlink are unequal, so the served
    program was listed twice and the duplicate was the row *not* marked. `/tmp` and
    `/var/folders` are both symlinks on macOS, which is how the ordering probe met it.
    Rule 60's argument about a stored path, one question over: the same directory reached
    two ways must compare equal or a set cannot do the job a set is here for.

    The cost is one `readlink` per root rather than per caller, and it is the reason this
    is the only place the resolution happens (rule 51) -- a caller resolving one side of a
    comparison and not the other is exactly the defect.
    """
    if not out_root.is_dir():
        return frozenset()
    # Resolved **before** anything is listed, so the children are resolved by
    # construction rather than one at a time. `iterdir` of a resolved directory yields
    # resolved paths unless a child is itself a symlink -- which `resolve()` on the child
    # would follow out of this root entirely, and a program that lives somewhere else is
    # still this root's program. So the root is canonicalised and the children are named
    # under it.
    root = out_root.resolve()
    found = {root} if holds_a_map(root) else set()
    for child in root.iterdir():
        # `is_dir()` rather than a `try`: an unreadable entry is not a program directory,
        # and an analysis must not fail because something odd sits beside its output.
        if child.is_dir() and holds_a_map(child):
            found.add(child)
    return frozenset(found)


def programs_under(out_root: Path) -> list[Path]:
    """The programs under `out_root`, in order, **not counting the root itself**.

    `program_dirs` answers *which directories here hold a map* and includes `out_root`
    when it holds one, because the served program can be the root (`serve` takes a
    program directory or a root, and tells them apart by asking that question). Five
    callers wanted the other set -- the start page's listing, the two refusals that name
    what a root holds, `roots.check`'s note and `roots.move`'s work list -- and every one
    of them spelled it `if d != out_root`.

    **Five spellings of one exclusion is how the symlink defect would come back.** Against
    an unresolved `out_root` that comparison is false for the very directory it is meant
    to exclude, so the root lists itself as one of its own programs; the resolution now
    lives in `program_dirs` and this is where the comparison that depends on it lives, so
    a caller cannot get one without the other (rule 51).
    """
    root = out_root.resolve()
    return sorted(d for d in program_dirs(root) if d != root)


def revision_of(path: Path) -> str | None:
    """The revision a filename claims, or None for a legacy bare name.

    A *claim*, and only that: the authority is `meta.revision` inside the file. This
    exists so a listing can be built without opening several hundred megabytes.
    """
    # `Path.stem` on a map directory is its whole name, because a revision has no dot in
    # it, and a database has a suffix that must go. The one map folder that *does* carry a
    # dot is the staging one, and `_map_folders` removes it before asking (rule 109).
    stem = path.stem
    if SEP not in stem:
        return None
    named = stem.split(SEP, 1)[1]
    if not named:
        return None
    # Only the *time* separators were replaced; the date's own dashes are part of it.
    date, sep, clock = named.partition("T")
    return f"{date}T{clock.replace('-', ':')}" if sep else named
