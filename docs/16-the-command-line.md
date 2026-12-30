# 16. The command line

Everything the dashboard does, DunneFlow will also do from a terminal, and there are
a few things only the terminal does at all.

CLI tools are useful for automation. It is possible to script operations with DunneFlow
and then use the output in batch operations. It can be used to compare large collections
of applications for example, seeking common issues from a very large corpus of source
code, whether they are versions over time or just an Enterprise repository.

Every example below is `uv run dunneflow …` from a checkout, and every transcript is what
it printed against the map the screenshots in this guide were taken from: DunneFlow reading
its own source on 2026-11-13. If you have the application
binary, do not run the `uv run` portion, start with `dunneflow` 
From the installed application, the binary is:

| | |
|---|---|
| macOS | `/Applications/DunneFlow.app/Contents/MacOS/dunneflow` |
| Windows | `dunneflow-cli.exe`, beside `DunneFlow.exe` in the folder you unzipped |
| Linux | `~/.local/bin/dunneflow` once installed — or `dunneflow/dunneflow` in the folder you unpacked |

**On Windows use `dunneflow-cli.exe` and not `DunneFlow.exe`.** They are the same program,
but the one you double-click is built without a console, so from a terminal it does the work
and prints nothing at all. The `-cli` one is the same build with its output attached.

**Linux needs no such pair.** There is one executable and it prints, because a Linux program
is not built for a console or against one, it simply has whatever it was started with.
`./dunneflow/install.sh` puts that name on your `PATH` via `~/.local/bin`.

## The two arguments almost everything takes

```bash
uv run dunneflow <command> <path> --name <program> [--output <dir>]
```

`<path>` is the source tree. `--name` is the program directory the map lives in. Leave it
off and DunneFlow uses the directory's own name, which is why `touches src` looks for
`output/src`. `--output` says where maps go; with no `--output` from a checkout they go to
`output/`, and the command says so on the way past.

Two more that almost everything takes and no example below uses: **`--db`** names a graph
file directly, skipping the program lookup entirely, and **`--limit`** caps how many rows a
report prints.

## Making a map

```bash
uv run dunneflow analyze <path> --name <program>
```

| Flag | |
|---|---|
| `--docs <path>` | where the documentation is (defaults to the package root) |
| `--no-docs` | skip documentation entirely |
| `--recheck-docs` | hash every document rather than trusting its modification time |
| `--standards <dir>` | admit somebody else's naming standard, into its own store. Repeatable. |
| `--include-tests` | include test files |
| `--without <lang>` | do not read that language, and say so. Repeatable, refused for a language this build has no reader for, and refused if it would decline them all. For a machine that lacks a language's toolchain — see [installing](01-installing.md#which-languages-it-reads-and-the-one-thing-you-may-have-to-install) |
| `--part-of <tree>` | this is a part of `<tree>`, so judge what to skip and what is a test from there. A directory read on its own is judged by a path that no longer contains the component that hid something — see [when it refuses](15-when-it-refuses.md) |
| `--parts` | print the tree cut into parts small enough to read, and stop |
| `--any-size` | start without asking, however long the estimate says it will take |
| `--warn-after <minutes>` | ask before a run estimated to take longer than this (default 10; 1–600) |
| `--allow-unfinished` | on `check`, `touches`, `impact`, `glossary`, `naming`, `mirror`, `serve` and `mcp`: read a map whose analysis never finished, with a warning — see [when it refuses](15-when-it-refuses.md#was-never-finished) |
| `--jobs <n>` | parallel workers |
| `--timings` | print what each phase of the run cost, in time and CPU, with peak memory and the machine's load and swap at the start and the end |
| `--no-render` | build the graph, write no Markdown |
| `--flow-inventory full\|omitted\|count` | how the flows page lists what each way in reaches: every routine (the default), only what its diagram leaves out, or how many. The page says which was written and what the other two would have taken. Left unchosen and over 256 MB, a terminal is asked. `render` takes it too |
| `--no-source` / `--no-doc-source` | do not keep the bodies of the code / the documents |
| `--quiet` | say nothing but failures |
| `--progress-json` | one JSON object per line on stdout instead of the summary |

It is incremental. Unchanged files are not re-parsed, so running it again after an edit
costs a fraction of the first run.

## Asking questions

**What does this reach?**

```bash
uv run dunneflow touches src/dunneflow --name dunneflow --routine cmd_serve
```

```
cli.cmd_serve  (cli.py:2437)
  reaches 64 routines
  CRYPTO     hashlib.sha256
  DATABASE   DOC_SCHEMA_SQL, INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, INSERT INTO revisions(revision, state, captured_at, note) VALUES(?, ?, '', ?), SCHEMA_SQL, SELECT 1 FROM paths WHERE revision = ? LIMIT 1, SELECT 1 FROM revisions WHERE revision = ?, SELECT 1 FROM revisions WHERE state = ? LIMIT 1, SELECT COUNT(*) FROM documents
  ENV        LOCALAPPDATA, XDG_DATA_HOME
  FILE       *.yaml, GRAPH_DB, child.is_dir, chosen.is_dir, f'{stem}{SEP}*.db', given.mkdir, graph_db.exists, legacy.exists
  NETWORK    f'{url}api/programs', socket.socket
  STDIO      msg
  leaves the program by 131 calls: str 39 · re.compile 13 · pathlib.Path 9 · len 8 · sorted 6 · frozenset 4 · FileNotFoundError 3 · ctypes.CDLL 3 · 32 more
  no edge, and why: 69 the reader could not tell what it calls · 15 a closure or function value the routine holds
```

**What breaks if I change it?**

```bash
uv run dunneflow impact src/dunneflow --name dunneflow --routine _emit
```

```
cli._emit  (cli.py:92)
  27 routines depend on this, directly or transitively
  ways in affected (18):
    - analyze [CLI]
    - check [CLI]
    - dunneflow [CLI]
    …
```

The second one is the question worth asking before you touch anything: not who calls it,
but **which ways into the program stop working**.

**A call that several bodies may answer is followed into all of them.** In Java, a call to
an interface method or to one a subclass overrides is decided by the object at run time,
so there is no single routine to draw an edge to. Both questions go on into every body that
could answer it, and say so. This is `touches` on `Json.write`, in DunneFlow's own Java
reader:

```
  goes on by dispatch at 1 call, into 43 bodies any of which may run: w.writeJson
```

and on the `impact` side, *reached by dispatch from …*. Those routines are counted in the
reach and among the dependents, because a change to one of them can be what runs. The map
never draws a dispatched call as an edge, because the program runs one of the bodies and the
map cannot say which.

**What do its words mean, and who says so?**

```bash
uv run dunneflow glossary src/dunneflow --name dunneflow
```

```
89 of 367 terms are defined somewhere (24%)

calls  (17 uses)
  Call sites, their arguments as written, and the boundaries the rules recognise.
  [DECLARED_CODE] extractors/kotlin/calls.py:1
```

Every definition carries where it came from and the line that proves it.

**What is its naming standard?**

```bash
uv run dunneflow naming src/dunneflow --name dunneflow
```

```
STATED — nothing in this program's documentation states a naming rule

MEASURED — counted against the code
  [B] 1,286/1,303  Python routines are named in snake_case.  (17 exceptions)
  [B] 615/622  Python routines marked private are called only from their own module.  (7 exceptions)
  [B] 484/486  Python parameters are named in snake_case.  (2 exceptions)
  [E] 249/281  Java routines are named in camelCase.  (32 exceptions)
  [B] 273/276  Python database tables are named in snake_case.  (3 exceptions)
  [C] 239/245  C and C++ routines are named in snake_case.  (6 exceptions)
  [A] 233/233  Rust routines are named in snake_case.
  [D] 180/199  Python classes are named in PascalCase.  (19 exceptions)
  …
```

**Stated** quotes rules somebody wrote.
**Measured** counts what the code actually does.

A leading underscore counts against a spelling by default, which is the strict reading:
`_Handler` does not begin with a capital. `--allow-leading-underscore` reads it as a
privacy mark instead, and every claim it changed says so:

```bash
uv run dunneflow naming src/dunneflow --name dunneflow --allow-leading-underscore
```

```
  [B] 196/199  Python classes are named in PascalCase (a leading underscore allowed).  (3 exceptions)
  [B] 169/172  Python data structures are named in PascalCase (a leading underscore allowed).  (3 exceptions)
```

It is the same choice as the dashboard's **A leading underscore in a name** setting — see
[Settings](13-settings.md).

**What does the documentation define that the code never uses?**

```bash
uv run dunneflow mirror src/dunneflow --name dunneflow
```

```
2 definitions read, 2 set aside as not a word, 0 terms carried forward
  Named       0   Something in the program is called this: a package, a class, a table, a way in, a constant, or a file the program names. The word is load-bearing.
  Borne       0   A routine, a parameter or a field carries the word, but nothing is called it. The program uses the term without naming a thing after it.
  Spoken      0   The word appears only in comments and docstrings. The program talks about it; nothing is named for it.
  Absent      0   Defined in documentation, and nowhere in the code at all. The strongest signal of drift the two stores can produce together.

only C and C++, Go, Java, Python, Rust and TypeScript are extracted: absent from this graph is not absent from the product.
```

Four bands — Named, Borne, Spoken, Absent — where **Absent** is the strongest
signal of drift the two stores can produce together.

**What looks wrong?**

```bash
uv run dunneflow check src/dunneflow --name dunneflow
```

```
[SUSPECT/PROBABLE] LOST_EDGE: `self._live.note` could not be connected: 2 definitions share the name  web/serve.py
[SUSPECT/PROBABLE] LOST_EDGE: `self._live.out_dir.resolve` could not be connected: 5 definitions share the name  web/serve.py
…
0 broken, 19 suspect, 19 informational
```

Exits non-zero **only on BROKEN**, so it can gate CI without failing your build over
things that merely look odd. `--all` includes informational findings, `--broken-only`
narrows to the ones that fail, `--verbose` prints each finding's detail and its blind spot.

**Ask the graph directly.**

```bash
uv run dunneflow query src/dunneflow --name dunneflow \
  --sql "select kind, count(*) n from boundaries group by kind order by n desc"
```

```
kind | n
DATABASE | 309
FILE | 218
STDIO | 84
PROCESS | 23
ENV | 16
CRYPTO | 5
NETWORK | 3
```

`--docs` attaches the document store as `docs`, which is what makes the cross-store claims
in the traceability report reproducible. Every query the dashboard offers you under *show
the query* runs here verbatim.

## Managing snapshots

**What does this program hold?**

```bash
uv run dunneflow revisions output/dunneflow
```

```
revision               state            captured                files  label
2026-11-13T03:56:51Z   WORKING          2026-11-13T03:56:51Z      181
2026-11-13T03:56:47Z   FOR_COMPARISON   2026-11-13T03:56:47Z      141  DunneFlow at 1017ef4 - before the Windows fix
2026-11-13T03:56:43Z   FOR_COMPARISON   2026-11-13T03:56:43Z      141  DunneFlow at 0804aa7 - before parts
```

**Keep the current one**, so the next analysis lands beside it rather than on it:

```bash
uv run dunneflow revisions output/dunneflow --seal --label "a name you will recognise"
```

**Rewrite a map's Markdown** without re-analysing anything:

```bash
uv run dunneflow render output/dunneflow [--revision <rev>]
```

Read-only, from the stores already on disk. With no `--revision` it writes every revision
that has a graph and no map; naming one rewrites that one's. This is how a sealed snapshot
whose Markdown was lost gets it back. It is not analysis, so the rule against re-analysing a sealed
snapshot never arises.

**Migrate stored paths** from absolute to relative, in place:

```bash
uv run dunneflow migrate output/dunneflow
```

## Serving

```bash
uv run dunneflow serve [dir] [--revision <rev>] [--port 8787] [--no-open]
```

`serve` takes a program directory, an output root, or **nothing at all** and tells a
program from a root by asking whether the directory holds a map, never by its name.

It opens a browser tab, and that tab is the only thing the server answers: the page is
[locked](15-when-it-refuses.md) to everything else on the machine. `--no-open` prints an
address that works once, within ten minutes, for you to open yourself. Running `serve`
again on the same maps opens another tab on the server already running.

With nothing open it serves [the start page](03-the-start-page.md). `--revision` chooses
which point in time opens as the base; it defaults to the newest, and you can change it
from the toolbar afterwards.

## Answering an agent

```bash
uv run dunneflow mcp [dir] [--revision <rev>]
```

The same map, answered to a program instead of to you. `mcp` speaks
[MCP](https://modelcontextprotocol.io) on its standard input and output, so a coding agent
can ask the questions the dashboard answers — and make a map of a tree it has just been
pointed at.

It takes the same argument `serve` does, and asks the same question of it: a program
directory or an output root, decided by whether the directory holds a map rather than by
what it is called.

**Thirteen tools.** `macros` says what the program's macros do and what could not be seen of them. `overview` is the cover and is where to start. `touches`, `impact` and
`routine` are one routine's three questions. `find` searches names and the text of the
source together. `glossary` is what the program's words mean and who says so. `query` runs
SQL against the graph — reads only, and the schema is offered as a resource so an agent can
write its own. `programs` and `open` are the topbar's two controls. `analyze`,
`analysis_status` and `analysis_stop` read a new tree into a map, report on it, and end it.

**It cannot change a map.** Every store it opens is read-only, which since 2026-09-17 means
the SQLite connection itself refuses a write rather than merely intending not to. `query`
refuses anything that is not a read by name, before the connection gets the chance.

Registering it with Claude Code:

```bash
claude mcp add dunneflow -- uv run dunneflow mcp output
```

This repository carries a `.mcp.json` doing the same thing, so a session started here finds
it without being told.

## Cleaning up

A superseded sealed snapshot is dropped **by hand**, deliberately. DunneFlow owns no
command that deletes a snapshot. Remove its `graph@….db` and `docs@….db`, then its rows in
`paths` and `revisions` in both sidecars. Bodies are shared by content and are left alone.

---

Back to [the index](README.md).
