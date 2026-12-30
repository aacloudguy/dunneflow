# Security

DunneFlow reads source it did not write, on the reader's own machine, and serves what it
found to their browser and to their agent. This says what it defends against, what it does
not, and how to report a problem. `ARCHITECTURE.md` says how each surface works;
`RULES.md` carries the false results the rules came from.

## What is trusted, and what is not

| | |
|---|---|
| **The tree being read** | **Not trusted.** Its file names, comments, strings, documents, build files and `compile_commands.json` are somebody else's text. Reading it must never run it, never fetch for it, and never let it say what is read from outside it. |
| **Other pages in the reader's browser** | **Not trusted.** The dashboard is on `127.0.0.1`, and so is every page the browser has open. |
| **The agent on the far side of `dunneflow mcp`** | Trusted to act for the reader, **and assumed to repeat what it reads.** Every tool result quotes the program, so the handshake says those words are data. |
| **The toolchains on `PATH`** (`go`, `cargo`, `java`, `node`, `clang++`, and libclang) | Trusted. A reader for a language is built and run with that language's own toolchain as this machine has it. A hostile `PATH` is outside what this tool can defend. |
| **A map** (`graph@….db` and its sidecars) | Trusted as the reader's own file. Opening a map somebody else made is opening their database. |

## What is defended, and where

- **Reading a tree does not run it.** No reader imports, builds or executes the program
  it reads; no annotation processor, build script or plugin runs (`-proc:none`, cgo off,
  `--offline --locked`). A compilation database may give clang include paths, defines, the
  language, the target and warnings, and nothing else; what it held beyond that is left out
  and named in the run's notes. A flag that takes the next argument as its value is left
  out with it, no debug flag is passed, a forced include is an ordinary file of the tree
  with no precompiled header beside it, and `-x` names a source language.
- **Nothing is fetched.** No reader, probe or build opens a network connection. Every
  toolchain is started in the reader's own directory with `GOTOOLCHAIN=local` and its
  manifest's environment, so a tree cannot ask for a toolchain to be downloaded.
- **Only files of the tree are read.** A symbolic link is followed only to a regular
  file inside the tree. A pipe, a socket or a device is never opened. Each one passed over
  is counted in the summary. The build files a reader finds for itself
  (`compile_commands.json`, `go.mod`, `tsconfig.json` and what it extends) are held to the
  same rule, and a Go import path names a directory under its own module.
- **The dashboard answers this machine's reader only.** It binds loopback, refuses a
  request whose `Host` is not its own address and port, and refuses a `POST` that did not
  come from its own page. A read that another site's page caused is refused too, so it
  cannot be timed. Every response carries a content security policy that loads
  script from the server alone, and forbids framing.
- **A program's text is shown as text.** Everything from the tree is escaped before it
  reaches the page, Markdown is rendered with raw HTML off and images never fetched.
- **A read does not write.** Read commands open stores `mode=ro`; `mcp`'s `query`
  classifies the statement as well, lets SQLite authorise nothing but reading, counts rows
  without holding them, bounds an answer in bytes, and stops a statement after twenty
  seconds. `mcp`'s `open` takes a program name from the listing, never a path, and its
  `analyze` refuses a tree over the size bound unless the call says the reader agreed.
- **A link cannot retype a file.** A symbolic link inside the tree is read only when its
  target has the suffix the link has, and never when the target is under `.git`.
- **A program's directory is its owner's.** `analyze` makes it readable by the account
  that ran it and nobody else. One that already existed keeps the permissions it had.
- **Stop signals only a run it has seen running.** A run found by its `analysis.json` is
  signalled only after that file's heartbeat has been seen to move.

- **The dashboard answers the browser tab it opened, and nobody else.** Every route that
  says anything about a map needs a token. DunneFlow opens the page with a ticket that
  works once, for a minute, and reaches the browser through a file that is yours alone,
  never a command line; the page trades it for a token it keeps for that tab and sends as
  a header, never a cookie. Starting DunneFlow again while it runs proves it holds your
  owner key without sending it. Nothing but the key is stored, so stopping the server
  revokes every tab. `serve --no-open` prints an address that works once.
- **Documents come from the tree's own repository.** A tree with no manifest of its own
  takes its name and its documents from the nearest directory above it that has one, and
  that search stops at the repository the tree is in, never reaches a home directory, and
  does not leave a tree that is in no repository. A manifest above that is named and not
  taken; `--part-of` or `--docs` says otherwise.
- **A search by regular expression can be stopped.** It is matched by a second process,
  in the dashboard and through `mcp`, which is stopped after ten seconds; the answer is
  then a refusal and never part of a result.

## What is not defended

- **Files a toolchain opens by name.** A header an `#include` reaches, or a module an
  `import` resolves to, is read by that language's own compiler, which follows links as it
  always does. What is stored from outside the tree is a name, not the file.
- **A reader that stops answering.** The host waits for a reader for as long as it takes,
  because one file of a large program can honestly take minutes. A file that makes a
  compiler loop holds the analysis until it is stopped.
- **`dunneflow query --sql`.** It is the reader's own escape hatch on their own maps. The
  stores are read-only, and a statement may still `ATTACH` another database, creating the
  file if it is not there, or copy the map somewhere with `VACUUM INTO`.
- **A program running as you.** The dashboard's owner key is a file your account can
  read, so anything that runs as you can read it, as it can read the maps themselves. The
  lock keeps out other accounts, sandboxes, containers and anything that only reaches the
  port. On Windows the key is protected by your profile's own access list, not by one this
  tool writes.
- **A map somebody else made.** It is their database, and what it says about a program
  is theirs to have written. What it cannot do is put markup on the page: every value from
  a map is escaped or forced to a number before it is drawn, and a test holds every such
  place in the main page.
- **A rendered `.md` map in a Markdown viewer.** The map quotes the program. What a viewer
  does with raw HTML inside a quotation is the viewer's.
- **Resource exhaustion by a very large tree.** `analyze` refuses a tree over 20,000 files
  and says how to split it. There is no cap on one file's size.
- **Windows and Linux builds are not signed.** The macOS application is signed and
  notarised. Check a download against the SHA-256 published beside it.

## Before you share a map

A program's output directory is made to be read on the machine that wrote it. Its stores
hold paths relative to the tree that was read, and its sidecars hold that tree's source
and documents in full: sharing the directory is sharing the program.

One file in it names this machine: **`analysis.json`**, the record of the last run, holds
the absolute path of the tree and the command line that read it, because *Analyse it
again* fills its dialog from them. It is written `0600`. Leave it out of anything you
hand on.

## Reporting a problem

Open a private security advisory on the repository
(`https://github.com/aacloudguy/dunneflow/security/advisories/new`) rather than a public
issue. Say what you ran, on which platform, and what happened; a tree that reproduces it
is worth more than a description.
