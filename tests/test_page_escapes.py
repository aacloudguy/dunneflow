"""What the page prints from a map is escaped text, a forced number, or markup it built itself.

`shell.js` builds its markup in template literals, and a map is a SQLite file: its columns
hold whatever was put in them, so a map edited by hand can carry `<a href=...>` where the
page expects a line number or a severity, and `.toLocaleString()` returns a string as it
found it. This walks every `${...}` that reaches markup, and everything assigned to
`innerHTML`, and fails on any that is not `esc(...)`, `cnt(...)`, `plainNum(...)`, or
provably made of those and of the page's own literals.
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

SHELL = Path(__file__).resolve().parents[1] / "src" / "dunneflow" / "web" / "static" / "shell.js"

# ── the allowlist ───────────────────────────────────────────────────────────────────────
# Everything else has to be proven from the source. Each entry is something the judge
# below cannot follow, read by hand on 2026-12-30.

# Escapes its argument first and then only inserts `<wbr>`, through a `.replace` the judge
# does not read.
ESCAPES_ITSELF = {"jointed"}

# Object literals at the top level whose every value is a literal: `TABLE[key]` and
# `TABLE[key].field` print nothing the page did not write.
TABLES = {"BKIND_GLYPH", "MARK_GLYPH", "TRIAGE_LABELS", "NEED_LABEL"}

# Functions kept as object properties and called as `g.note()` and `g.body()`. Each is
# judged as a function that returns markup, which is what lets those two calls be allowed.
PROPERTY_FUNCS = {"NAV_GROUPS": ("note", "body")}

# Expressions allowed as written, by the top-level declaration they appear in.
ALLOWED: dict[str, set[str]] = {
    # Markup made elsewhere. Graphviz's SVG, laid out in the page from the DOT the server
    # wrote with every string quoted; and a document as markdown-it rendered it with
    # `html: false`, in `prose.js`. Neither can be escaped here without ceasing to be drawn.
    "renderDiagram": {"c.svg"},
    "docReaderBody": {"DOCFILE.html"},
    # The functions `PROPERTY_FUNCS` judges, called through the object that holds them.
    "buildNav": {"g.note()", "g.body()"},
    # A proven function's markup with its leading separator taken off.
    "codeList": {"readThroughHtml().replace(__R__, __S__)"},
    # Fields of the page's own tables: `CHANGE_FILE_BANDS` and `CHANGE_STRUCT_BANDS` write
    # their `why` as markup, and `OVERLAY_SWITCHES` names an attribute.
    "modband": {"b.why"},
    "modgroup": {"b.why"},
    "overlaySwitchHtml": {"spec.attr"},
    # Item fields in the navigator's table, which `navItemHtml` escapes when it prints them.
    "NAV_GROUPS": {"p.id", "b.kind"},
    # Counted in the page (`+= 1`, `findIndex`, a sum of `Number()`s) or by the server's
    # own `len()`, never read from a column -- and each is spelled the way a guard in
    # `test_web_controls.py` pins it, so it cannot be wrapped without failing that guard.
    "viewTable": {"TABLE_COLS.reduce((n, k) => n + Number(cw[k]), 0)",
                  "(at + 1).toLocaleString()"},
    "routineChangeNote": {"c.behaves.toLocaleString()"},
    "anomalyChangeNote": {"c.moved.toLocaleString()"},
    "changeKeyHtml": {"tally.edited.toLocaleString()"},
    "changeNote": {"c.behaves"},
}


# ── reading the script ──────────────────────────────────────────────────────────────────


@dataclass
class Region:
    """A stretch of code: a top-level declaration, or the inside of one `${...}`."""

    start: int
    end: int = 0
    line: int = 0
    children: list[Template] = field(default_factory=list)
    sk: str = ""


@dataclass
class Template:
    start: int
    end: int = 0
    text: str = ""
    holes: list[Region] = field(default_factory=list)


REGEX_BEFORE = "(,=:[!&|?{};+-*%<>~^"
OPEN, CLOSE = "([{", ")]}"


def tokenise(src: str, top: Region, newlines: list[int]) -> None:
    """Fill `top.children` with its template literals, and every region's skeleton:
    its code with each template as `__T<offset>__`, each string as `__S__`, no comments."""
    n = len(src)

    def template(i: int, into: list[Template]) -> int:
        tpl = Template(start=i)
        into.append(tpl)
        i += 1
        text: list[str] = []
        while i < n and src[i] != "`":
            if src[i] == "\\":
                text.append(src[i : i + 2])
                i += 2
            elif src.startswith("${", i):
                hole = Region(start=i + 2, line=bisect.bisect_left(newlines, i) + 1)
                i = code(hole, True)
                tpl.holes.append(hole)
                text.append("\0")
            else:
                text.append(src[i])
                i += 1
        tpl.text = "".join(text)
        tpl.end = i + 1
        return i + 1

    def code(region: Region, in_hole: bool) -> int:
        out: list[str] = []
        depth = 0
        i = region.start
        stop = n if in_hole else region.end
        while i < stop:
            c = src[i]
            if c == "`":
                out.append(f"__T{i}__")
                i = template(i, region.children)
            elif c in "'\"":
                i += 1
                while i < n and src[i] != c and src[i] != "\n":
                    i += 2 if src[i] == "\\" else 1
                i += 1
                out.append("__S__")
            elif src.startswith("//", i):
                j = src.find("\n", i)
                i = n if j < 0 else j
            elif src.startswith("/*", i):
                i = src.find("*/", i) + 2
            elif c == "/" and regex_starts(i):
                i += 1
                cls = False
                while i < n and (src[i] != "/" or cls) and src[i] != "\n":
                    if src[i] == "\\":
                        i += 1
                    elif src[i] == "[":
                        cls = True
                    elif src[i] == "]":
                        cls = False
                    i += 1
                i += 1
                out.append("__R__")
            else:
                if c == "{":
                    depth += 1
                elif c == "}":
                    if in_hole and depth == 0:
                        break
                    depth -= 1
                out.append(c)
                i += 1
        region.end = i
        region.sk = re.sub(r"\s+", " ", "".join(out)).strip()
        return i + 1

    def regex_starts(i: int) -> bool:
        k = i - 1
        while k >= 0 and src[k] in " \t\n":
            k -= 1
        return k < 0 or src[k] in REGEX_BEFORE or src[max(0, k - 5) : k + 1].endswith("return")

    code(top, False)


def tops_of(e: str, ops: tuple[str, ...]) -> list[tuple[int, str]]:
    """Each occurrence of one of `ops` outside every bracket, as (index, op)."""
    found: list[tuple[int, str]] = []
    depth = 0
    i = 0
    while i < len(e):
        c = e[i]
        if c in OPEN:
            depth += 1
        elif c in CLOSE:
            depth -= 1
        elif depth == 0:
            for op in ops:
                if e.startswith(op, i):
                    found.append((i, op))
                    i += len(op) - 1
                    break
        i += 1
    return found


def split_top(e: str, op: str) -> list[str]:
    parts: list[str] = []
    last = 0
    for i, _ in tops_of(e, (op,)):
        parts.append(e[last:i])
        last = i + len(op)
    parts.append(e[last:])
    return parts


def match_close(e: str, i: int) -> int:
    """Index of the bracket closing the one at `i`, or -1."""
    depth = 0
    for j in range(i, len(e)):
        if e[j] in OPEN:
            depth += 1
        elif e[j] in CLOSE:
            depth -= 1
            if depth == 0:
                return j
    return -1


def last_open(e: str) -> int:
    """Index of the bracket the final character closes, or -1."""
    depth = 0
    for j in range(len(e) - 1, -1, -1):
        if e[j] in CLOSE:
            depth += 1
        elif e[j] in OPEN:
            depth -= 1
            if depth == 0:
                return j
    return -1


def clause(sk: str, i: int) -> str:
    """The expression starting at `i`: up to a `;` or `,` outside brackets, or the bracket
    that closes around it."""
    depth = 0
    j = i
    while j < len(sk):
        c = sk[j]
        if c in OPEN:
            depth += 1
        elif c in CLOSE:
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and c in ";,":
            break
        j += 1
    return sk[i:j].strip()


def statement(sk: str, i: int) -> str:
    """As `clause`, but a comma does not end it."""
    depth = 0
    j = i
    while j < len(sk):
        c = sk[j]
        if c in OPEN:
            depth += 1
        elif c in CLOSE:
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and c == ";":
            break
        j += 1
    return sk[i:j].strip()


SINK = re.compile(r"\.(?:innerHTML|outerHTML) ?\+?= ?(?!=)|\.(insertAdjacentHTML)\(")
LITERALS = re.compile(r"^\[(?:__S__|[\[\]\s,.\d-])*\]$")  # an array of nothing but literals
ITERATES = re.compile(r"\.(map|forEach|filter|some|every|find|findIndex|flatMap)\( ?\(?$")
WRAPPERS = ("esc", "cnt", "plainNum")
NUMERIC = re.compile(r"^(Number|parseInt|parseFloat|Math\.\w+)$")
T_RE = re.compile(r"^__T(\d+)__$")
IDENT = re.compile(r"^[A-Za-z_$][\w$]*$")
NUMBER = re.compile(r"^\d+(\.\d+)?$")
WORD = r"(?<![\w$.])%s(?![\w$])"
Scope = tuple[tuple[str, "int | None"], ...]  # (skeleton, where in it the use is), innermost last


def block_of(sk: str, i: int) -> tuple[int, int]:
    """The innermost `{...}` around `i`, as (open, close); the whole text if none."""
    depth = 0
    for j in range(i - 1, -1, -1):
        if sk[j] in CLOSE:
            depth += 1
        elif sk[j] in OPEN:
            if depth == 0:
                if sk[j] == "{":
                    c = match_close(sk, j)
                    return j, (c if c >= 0 else len(sk))
            else:
                depth -= 1
    return -1, len(sk)


@dataclass
class Binding:
    """One thing that gives a name its value, and how far inside the code it sits."""

    depth: int  # where its scope opens: the larger, the nearer the use
    kind: str  # "decl", "function", "param", "index", "element" or "opaque"
    at: int = 0
    expr: str = ""
    owner: str | None = None  # for a parameter: the function it belongs to
    index: int | None = None
    top: bool = False  # ... and whether that is the top-level function itself


def bindings(sk: str, name: str, pos: int | None) -> list[Binding]:
    """Every declaration of `name` in `sk` whose scope holds `pos` (all of them if None)."""
    n = re.escape(name)
    word = re.compile(WORD % n)
    out: list[Binding] = []

    def holds(a: int, b: int) -> bool:
        return pos is None or a <= pos <= b

    for m in re.finditer(rf"\b(?:const|let|var) {n} ?(=(?!=)|;|,)", sk):
        o, c = block_of(sk, m.start())
        if holds(o, c):
            expr = clause(sk, m.end()) if m.group(1) == "=" else ""
            out.append(Binding(o, "decl", m.end(), expr))
    for m in re.finditer(rf"\bfunction {n} ?\(", sk):
        o, c = block_of(sk, m.start())
        if holds(o, c) and m.start() > 9:  # past `async function` at the very start: itself
            out.append(Binding(o, "function", m.start(), sk[m.start() :]))
    for m in re.finditer(r"=>", sk):
        k = m.start() - 1
        while k >= 0 and sk[k] == " ":
            k -= 1
        if k >= 0 and sk[k] == ")":
            p0 = last_open(sk[: k + 1])
            ptext = sk[p0 + 1 : k]
        else:
            j = k
            while j >= 0 and re.match(r"[\w$]", sk[j]):
                j -= 1
            p0 = j + 1
            ptext = sk[p0 : k + 1]
        if not word.search(ptext):
            continue
        b = m.end()
        while b < len(sk) and sk[b] == " ":
            b += 1
        end = match_close(sk, b) if b < len(sk) and sk[b] == "{" else b + len(clause(sk, b))
        if not holds(b, end):
            continue
        owner = re.search(r"\b(?:const|let|var) ([\w$]+) = (?:async )?$", sk[:p0])
        names = [re.sub(r" ?=.*$", "", p.strip()) for p in split_top(ptext, ",")]
        over = ITERATES.search(sk[:p0])
        if over and names[1:2] == [name]:
            out.append(Binding(b, "index"))  # the position an array method counts
            continue
        if over and word.search(split_top(ptext, ",")[0]):
            # an element of whatever is being walked
            recv = sk[: over.start()]
            a = last_open(recv) if recv.endswith("]") else len(re.sub(r"[\w$]*$", "", recv))
            out.append(Binding(b, "element", b, recv[a:]))
            continue
        out.append(Binding(b, "param", b, "", owner.group(1) if owner else None,
                           names.index(name) if name in names else None))
    for m in re.finditer(r"\bfunction\b\*? ?([\w$]*) ?\(", sk):
        p0 = m.end() - 1
        c = match_close(sk, p0)
        if c < 0 or not word.search(sk[p0 + 1 : c]):
            continue
        b = sk.find("{", c)
        end = match_close(sk, b) if b >= 0 else len(sk)
        if not holds(b, end):
            continue
        names = [re.sub(r" ?=.*$", "", p.strip()) for p in split_top(sk[p0 + 1 : c], ",")]
        out.append(Binding(b, "param", b, "", m.group(1) or None,
                           names.index(name) if name in names else None, m.start() <= 6))
    # a loop variable, or a name taken out of something by destructuring
    for m in re.finditer(r"\b(?:const|let|var) ?([\[{][^=;]*?[\]}]) ?(?:=(?!=)|of\b|in\b)"
                         r"|\bfor ?\( ?(?:const|let|var) ([\w$]+) (?:of|in)\b", sk):
        if word.search(m.group(1) or m.group(2)):
            o, c = block_of(sk, m.start())
            if holds(o, c):
                out.append(Binding(max(o, m.start() if m.group(2) else o), "opaque"))
    return out


# ── judging an expression ───────────────────────────────────────────────────────────────


class Judge:
    """Decides whether an expression can only print markup the page built, escaped text,
    or a number.

    Safe: a literal, a template, `esc()`, `cnt()`, `plainNum()`, a comparison, arithmetic
    that cannot concatenate, a `.length`; a choice or a concatenation of safe things; a
    name whose every assignment is safe; a parameter whose every caller passes something
    safe; a call to a function whose every `return` is safe. Anything it cannot follow --
    a property, a method it does not know, a value handed on -- is not safe."""

    def __init__(self, src: str) -> None:
        self.forced: set[int] = set()  # templates whose value reaches markup
        self.memo: dict[tuple[str, ...], bool] = {}
        self.open: set[tuple[str, ...]] = set()  # being decided now
        self.relied: list[set[tuple[str, ...]]] = []  # what each of those took on trust
        self.global_kind = {m.group(2): m.group(1)
                            for m in re.finditer(r"(?m)^(const|let|var) ([\w$]+) = ", src)}
        self.global_sk: dict[str, str] = {}
        self.fn_of: dict[str, str] = {}  # a top-level skeleton -> the name it declares
        self.sites: list[Scope] = []  # every stretch of code, with what encloses it

    def here(self, scope: Scope) -> str:
        return self.fn_of.get(scope[0][0], "")

    # -- names --------------------------------------------------------------------------
    def resolve(self, name: str, mode: str, scope: Scope) -> bool:
        """`name` as a value, a list or a function: is everything it can hold safe?"""
        fn = self.here(scope)
        if mode == "fn" and name in ESCAPES_ITSELF:
            return True
        for depth in range(len(scope) - 1, -1, -1):
            sk, pos = scope[depth]
            found = bindings(sk, name, pos)
            if not found:
                continue
            nearest = max(b.depth for b in found)
            mine = [b for b in found if b.depth == nearest] if pos is not None else found
            outer = scope[:depth]

            def local(mine: list[Binding] = mine, sk: str = sk, outer: Scope = outer) -> bool:
                ok = all([self.binding_safe(name, mode, b, sk, outer) for b in mine])
                if ok and any(b.kind == "decl" for b in mine):
                    ok = self.updates_safe(name, mode, sk, outer)
                return ok

            return self.once((name, mode, fn, str(depth), str(nearest), str(len(sk)), sk[:60]),
                             local)
        if name not in self.global_sk:
            return False
        sk = self.global_sk[name]

        def top_level() -> bool:
            if name not in self.global_kind:  # a top-level function
                b = sk.find("{", match_close(sk, sk.index("(")))
                return mode in ("fn", "listfn") and self.returns(
                    sk[b : match_close(sk, b) + 1], ((sk, b + 1),),
                    "list" if mode == "listfn" else "value")
            if self.global_kind[name] != "const":
                return False  # reassigned from anywhere, a fetch included
            first = [b for b in bindings(sk, name, None) if b.kind == "decl"][:1]
            return bool(first) and self.binding_safe(name, mode, first[0], sk, ()) \
                and self.updates_safe(name, mode, sk, ())

        return self.once((name, mode, "<global>"), top_level)

    def once(self, key: tuple[str, ...], decide: Callable[[], bool]) -> bool:
        """`decide()`, remembered. A name met again while it is still being decided is
        taken on trust, and a yes that leant on such trust is not remembered: it is only
        as good as an answer that has not been given yet."""
        if key in self.memo:
            return self.memo[key]
        if key in self.open:
            self.relied[-1].add(key)
            return True
        self.open.add(key)
        self.relied.append(set())
        ok = decide()
        self.open.discard(key)
        leant = self.relied.pop() - {key}
        if not ok or not leant:
            self.memo[key] = ok
        if self.relied:
            self.relied[-1] |= leant
        return ok

    def binding_safe(self, name: str, mode: str, b: Binding, sk: str, outer: Scope) -> bool:
        scope: Scope = (*outer, (sk, b.at))
        if b.kind == "opaque":
            return False
        if b.kind == "index":
            return mode == "value"
        if b.kind == "element":
            lit = b.expr
            if IDENT.match(lit) and self.global_kind.get(lit) == "const":
                lit = clause(self.global_sk[lit], self.global_sk[lit].index("=") + 1)
            return mode == "value" and bool(LITERALS.match(lit))
        if b.kind == "param":
            if b.owner is None or b.index is None:
                return False
            return self.param_safe(b.owner, b.index, mode, scope, b.top)
        if b.kind == "function":
            o = b.expr.index("(")
            at = b.expr.find("{", match_close(b.expr, o))
            body = b.expr[at : match_close(b.expr, at) + 1]
            return mode in ("fn", "listfn") and self.returns(
                body, (*outer, (sk, b.at + at + 1)), "list" if mode == "listfn" else "value")
        if not b.expr:
            return True  # declared with no value: whatever it is given is judged below
        if mode == "fn":
            return self.safe_fn(b.expr, scope)
        if mode == "listfn":
            return self.safe_fn(b.expr, scope, "list")
        if mode == "list":
            return self.safe_list(b.expr, scope)
        return self.safe(b.expr, scope)

    def updates_safe(self, name: str, mode: str, sk: str, outer: Scope) -> bool:
        """Every later `name = ...`, `name += ...` and `name.push(...)` in `sk`."""
        n = re.escape(name)
        ok = True
        for m in re.finditer(rf"(?<![\w$.]){n} ?\+?=(?![=>])", sk):
            if re.search(r"\b(const|let|var) $", sk[max(0, m.start() - 6) : m.start()]):
                continue
            expr, scope = statement(sk, m.end()), (*outer, (sk, m.end()))
            ok = (self.safe_list(expr, scope) if mode == "list" else
                  self.safe_fn(expr, scope) if mode == "fn" else self.safe(expr, scope)) and ok
        for m in re.finditer((WORD % n) + r"\.(?:push|unshift)\(", sk):
            scope = (*outer, (sk, m.end()))
            args = sk[m.end() : match_close(sk, m.end() - 1)]
            good = mode == "list" and all(
                [self.safe_list(p.strip()[3:], scope) if p.strip().startswith("...")
                 else self.safe(p, scope) for p in split_top(args, ",") if p.strip()])
            ok = ok and good
        return ok

    def bound(self, sk: str, name: str) -> bool:
        key = ("bound", name, str(len(sk)), sk[:60])
        if key not in self.memo:
            self.memo[key] = bool(bindings(sk, name, None))
        return self.memo[key]

    def param_safe(self, owner: str, index: int, mode: str, scope: Scope, top: bool) -> bool:
        """A parameter is as safe as what every caller passes for it."""
        fn = "" if top else self.here(scope)
        return self.once(("param", owner, str(index), mode, fn),
                         lambda: self.callers_safe(owner, index, mode, fn, top))

    def callers_safe(self, owner: str, index: int, mode: str, fn: str, top: bool) -> bool:
        ok = True
        calls = 0
        word = re.compile((WORD % re.escape(owner)) + r" ?(\(|=(?!=)|.|$)")
        for site in self.sites:
            if not top and self.here(site) != fn:
                continue
            if top and any(self.bound(rsk, owner) for rsk, _ in site):
                continue  # another thing of the same name
            sk = site[-1][0]
            for m in word.finditer(sk):
                before = sk[max(0, m.start() - 9) : m.start()]
                if m.group(1) == "=" or re.search(r"\bfunction\*? ?$", before):
                    continue  # where it is declared
                if m.group(1) != "(":
                    ok = False  # handed on as a value: its callers cannot be seen
                    continue
                args = split_top(sk[m.end() : match_close(sk, m.end() - 1)], ",")
                calls += 1
                if index >= len(args) or not args[index].strip():
                    continue  # left to its default
                arg, at = args[index].strip(), (*site[:-1], (sk, m.end()))
                good = (not arg.startswith("...")) and (
                    self.safe_list(arg, at) if mode == "list" else
                    self.safe_fn(arg, at) if mode == "fn" else self.safe(arg, at))
                ok = ok and good
        return ok and calls > 0  # never called by name: nothing vouches for it

    # -- expressions --------------------------------------------------------------------
    def safe(self, e: str, scope: Scope) -> bool:
        e = e.strip()
        if not e:
            return False
        if e in ALLOWED.get(self.here(scope), ()):
            return True
        while e[0] == "(" and match_close(e, 0) == len(e) - 1:
            e = e[1:-1].strip()
            if not e:
                return False
        q = [i for i, op in tops_of(e, ("=>", "??", "?.", "?")) if op == "?"]
        arrows = tops_of(e, ("=>",))
        if q and not (arrows and arrows[0][0] < q[0]):
            first = q[0]
            depth = 0
            for i, op in tops_of(e[first + 1 :], ("??", "?.", "?", ":")):
                if op == "?":
                    depth += 1
                elif op == ":":
                    if depth == 0:
                        a = self.safe(e[first + 1 : first + 1 + i], scope)
                        b = self.safe(e[first + 2 + i :], scope)
                        return a and b
                    depth -= 1
            return False
        if arrows:
            return False
        for op in ("||", "??"):
            parts = split_top(e, op)
            if len(parts) > 1:
                return all([self.safe(p, scope) for p in parts])
        parts = split_top(e, "&&")
        if len(parts) > 1:
            return self.safe(parts[-1], scope)  # a falsy left side prints no markup
        if tops_of(e, ("===", "!==", "==", "!=", "<=", ">=", "<", ">")):
            return True  # a boolean
        if re.match(r"^[\w$.]+(\+\+|--)$", e):
            return True  # a number
        plus = split_top(e, "+")
        if len(plus) > 1 and plus[0].strip():
            return all([self.safe(p, scope) for p in plus])
        if e[0] in "!+-":
            return True  # a boolean or a number
        if tops_of(e[1:], (" - ", " * ", " / ", " % ")):
            return True  # arithmetic that cannot concatenate
        return self.atom(e, scope)

    def atom(self, e: str, scope: Scope) -> bool:
        if NUMBER.match(e) or e in ("__S__", "true", "false", "null", "undefined"):
            return True
        m = T_RE.match(e)
        if m:
            self.forced.add(int(m.group(1)))
            return True
        if IDENT.match(e):
            return self.resolve(e, "value", scope)
        if re.search(r"\.(length|size)$", e) or e.endswith(".length.toLocaleString()"):
            return True
        if re.search(r"\.toFixed\(\d*\)$", e):
            return True  # a string has no toFixed: it throws, it does not print
        m = re.match(r"^([A-Z][A-Z0-9_]*)\[[^\[\]]*\](\.[\w$]+)?$", e)
        if m and m.group(1) in TABLES:
            return True
        if not e.endswith(")"):
            return False
        o = last_open(e)
        if o < 0:
            return False
        head, args = e[:o].strip(), e[o + 1 : -1]
        if head in WRAPPERS or NUMERIC.match(head):
            return True
        if IDENT.match(head):
            return self.resolve(head, "fn", scope)
        if head.endswith(".join"):
            sep = self.safe(args, scope) if args.strip() else True
            return self.safe_list(head[: -len(".join")], scope) and sep
        if head.endswith(".trim") and not args.strip():
            return self.safe(head[: -len(".trim")], scope)
        if re.search(r"\.(has|includes|some|every|startsWith|endsWith)$", head):
            return True  # a boolean
        if head.startswith("(") and match_close(head, 0) == len(head) - 1 and not args.strip():
            return self.safe_fn(head[1:-1], scope)  # a function called where it is written
        return False

    def safe_list(self, e: str, scope: Scope) -> bool:
        e = e.strip()
        while e and e[0] == "(" and match_close(e, 0) == len(e) - 1:
            e = e[1:-1].strip()
        if not e:
            return False
        q = [i for i, op in tops_of(e, ("=>", "??", "?.", "?")) if op == "?"]
        if q and not tops_of(e[: q[0]], ("=>",)):
            colon = [i for i, op in tops_of(e[q[0] + 1 :], ("??", "?.", "?", ":")) if op == ":"]
            # one condition deep is all a list is ever chosen by here
            return bool(colon) and self.safe_list(e[q[0] + 1 : q[0] + 1 + colon[0]], scope) \
                and self.safe_list(e[q[0] + 2 + colon[0] :], scope)
        parts = split_top(e, "||")
        if len(parts) > 1:
            return all([self.safe_list(p, scope) for p in parts])
        if e[0] == "[" and match_close(e, 0) == len(e) - 1:
            return all([self.safe_list(p.strip()[3:], scope) if p.strip().startswith("...")
                        else self.safe(p, scope) for p in split_top(e[1:-1], ",") if p.strip()])
        if IDENT.match(e):
            return self.resolve(e, "list", scope)
        if e.endswith(")"):
            o = last_open(e)
            head, args = e[:o].strip(), e[o + 1 : -1]
            if head.endswith(".map"):
                return self.safe_fn(args, scope)
            if re.search(r"\.(filter|slice|sort|reverse)$", head):
                return self.safe_list(head.rsplit(".", 1)[0], scope)
            if head.endswith(".split"):
                return self.safe(head[: -len(".split")], scope)
            if head.endswith(".concat"):
                return self.safe_list(head[: -len(".concat")], scope) \
                    and self.safe_list(args, scope)
            if IDENT.match(head):
                return self.resolve(head, "listfn", scope)
        return False

    def safe_fn(self, f: str, scope: Scope, want: str = "value") -> bool:
        f = f.strip()
        if IDENT.match(f):
            return f in WRAPPERS or self.resolve(f, "fn" if want == "value" else "listfn", scope)
        arrows = tops_of(f, ("=>",))
        if not arrows:
            return False
        body = f[arrows[0][0] + 2 :].strip()
        sk, pos = scope[-1]
        at = sk.find(body, pos or 0)
        inner: Scope = (*scope[:-1], (sk, at if at >= 0 else None))
        if body.startswith("{") and match_close(body, 0) == len(body) - 1:
            return self.returns(body, inner, want)
        return self.safe(body, inner) if want == "value" else self.safe_list(body, inner)

    def returns(self, body: str, scope: Scope, want: str = "value") -> bool:
        """Every `return` in a function body, judged where it stands."""
        sk, base = scope[-1]
        ok, seen = True, 0
        opens = re.finditer(r"=> ?\{|\bfunction\b[^(]*\([^)]*\) ?\{", body)
        inner = [(m.end(), match_close(body, m.end() - 1)) for m in opens if m.start() > 0]
        for m in re.finditer(r"\breturn\b", body):
            if any(a <= m.start() <= b for a, b in inner):
                continue  # a function inside this one answers for itself
            expr = statement(body, m.end())
            at = sk.find(expr, base or 0) if expr else -1
            here: Scope = (*scope[:-1], (sk, at if at >= 0 else base))
            seen += 1
            if expr:
                good = self.safe(expr, here) if want == "value" else self.safe_list(expr, here)
                ok = ok and good
        return ok and seen > 0




FUNC_AT = re.compile(r"(?m)^(?:async )?function\*? ([\w$]+)|^(?:const|let|var) ([\w$]+) = ")
# A tag, or an attribute written as one. `[attr="x"]` is a selector, not markup.
MARKUP = re.compile(r"<[a-zA-Z/!]|(?:^|[\s\0\"'])[a-z][a-z-]*=[\"']")
Finding = tuple[int, str, str]


def unproven(src: str) -> tuple[list[Finding], dict[str, int]]:
    """(line, enclosing declaration, expression) for everything that reaches markup and is
    not provably escaped text, a number, or markup the page built -- and how much was read."""
    marks = [(m.start(), m.group(1) or m.group(2)) for m in FUNC_AT.finditer(src)]
    bounds = [0] + [s for s, _ in marks] + [len(src)]
    names = [""] + [nm for _, nm in marks]
    judge = Judge(src)
    newlines = [m.start() for m in re.finditer("\n", src)]
    line_of = {nm: bisect.bisect_left(newlines, bounds[k]) + 1 for k, nm in enumerate(names)}
    tops: list[tuple[str, Region]] = []
    for k, nm in enumerate(names):
        region = Region(start=bounds[k], end=bounds[k + 1])
        tokenise(src, region, newlines)
        tops.append((nm, region))
        judge.global_sk.setdefault(nm, region.sk)
        judge.fn_of[region.sk] = nm

    def inside(t: Template, h: Region, scope: Scope) -> Scope:
        sk, _ = scope[-1]
        return (*scope[:-1], (sk, sk.find(f"__T{t.start}__")), (h.sk, None))

    def sites(tpls: list[Template], scope: Scope) -> None:
        for t in tpls:
            for h in t.holes:
                judge.sites.append(inside(t, h, scope))
                sites(h.children, judge.sites[-1])

    for _, region in tops:
        judge.sites.append(((region.sk, None),))
        sites(region.children, judge.sites[-1])

    bad: dict[tuple[object, ...], Finding] = {}
    seen = {"interpolations": 0, "sinks": 0}

    def note(key: tuple[object, ...], ok: bool, finding: Finding) -> None:
        if ok:
            bad.pop(key, None)
        else:
            bad[key] = finding

    def walk(fn: str, tpls: list[Template], scope: Scope) -> None:
        for t in tpls:
            markup = bool(MARKUP.search(t.text)) or t.start in judge.forced
            for h in t.holes:
                here = inside(t, h, scope)
                if markup:
                    seen["interpolations"] += 1
                    note(("hole", h.start), judge.safe(h.sk, here), (h.line, fn, h.sk))
                head = re.match(r"^(\w+) ?\(", h.sk)
                if head and head.group(1) in WRAPPERS and last_open(h.sk) == head.end() - 1:
                    continue  # whatever is inside a wrapper comes out as text
                walk(fn, h.children, here)

    # Round again while new templates turn out to reach markup: one assigned to a name and
    # printed three functions away has no tag in it to be recognised by.
    while True:
        before = len(judge.forced)
        seen = dict.fromkeys(seen, 0)
        for site in judge.sites:
            sk, fn = site[-1][0], judge.here(site)
            for m in SINK.finditer(sk):
                expr = statement(sk, m.end())
                if m.group(1):  # insertAdjacentHTML(where, markup)
                    args = split_top(sk[m.end() : match_close(sk, m.end() - 1)], ",")
                    expr = ",".join(args[1:])
                seen["sinks"] += 1
                note(("sink", sk, m.end()), judge.safe(expr, (*site[:-1], (sk, m.end()))),
                     (line_of.get(fn, 0), fn, "innerHTML = " + expr))
        for decl, props in PROPERTY_FUNCS.items():
            sk = judge.global_sk[decl]
            for m in re.finditer(rf"\b({'|'.join(props)}): ?", sk):
                text = clause(sk, m.end())
                note(("property", decl, m.end()), judge.safe_fn(text, ((sk, m.end()),)),
                     (line_of[decl], decl, f"{m.group(1)}: {text}"))
        for nm, region in tops:
            walk(nm, region.children, ((region.sk, None),))
        if len(judge.forced) == before:
            return sorted(bad.values()), seen


# ── the guard ───────────────────────────────────────────────────────────────────────────


def _say(found: list[Finding]) -> str:
    return "\n".join(f"  shell.js:{line} in {fn}: ${{{expr[:120]}}}" for line, fn, expr in found)


def test_nothing_from_a_map_reaches_the_page_as_markup() -> None:
    """Every interpolation into markup, and every `innerHTML`, is escaped, forced to a
    number, or built by the page -- so a map edited by hand cannot put its own markup on
    screen through a field the page took for a count, a line or a fixed word. Wrap what is
    named below in `esc()`, `cnt()` or `plainNum()`; add to the allowlist only what was
    read and cannot be wrapped."""
    found, seen = unproven(SHELL.read_text(encoding="utf-8"))
    # Rule 38: an instrument that cannot see cannot report. 2,500 and 70 when written.
    assert seen["interpolations"] > 2000 and seen["sinks"] > 50, (
        f"the scan read {seen}: it has lost its subject, and passing would mean nothing"
    )
    assert not found, (
        "printed into markup without being escaped or forced to a number:\n" + _say(found)
    )


def test_the_scan_catches_what_it_is_for() -> None:
    """Rule 59: a guard is only known to work once it has been seen to fail. Each of these
    takes one protection out of the real page, and each must be reported."""
    src = SHELL.read_text(encoding="utf-8")
    for protected, bare, why in (
        ("${esc(i.label)}<span", "${i.label}<span", "text printed bare in a row"),
        ('<span class="rib-line">${plainNum(b.line_start)}</span>',
         '<span class="rib-line">${b.line_start}</span>', "a line number printed bare"),
        ("[esc(state.revNote)]", "[state.revNote]", "text pushed onto a list that is joined"),
        ('sec("calls", "Call sites", calls.length, callBody)',
         'sec("calls", "Call sites", calls.length, id.name)', "text passed where markup goes"),
    ):
        assert src.count(protected) == 1, f"{protected!r} moved; this guard has lost its subject"
        found, _ = unproven(src.replace(protected, bare))
        assert found, f"not caught: {why}"
