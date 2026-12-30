"""The packaged application's presence in the Dock.

**The symptom, because it is not obvious that this is a code problem at all.** A
double-clicked DunneFlow showed a Dock icon with **no running indicator** — the dot every
other application has under it. Reported by Tom, with the consequence stated better than the
cause: *"Most users will not understand how to find a running process and will just continue
launching it over and over."*

He was right, and it was worse than that. `lsappinfo` gives the reason exactly:

    pid = 26269 !cgsConnection !signalled type="Foreground" ... fileType="APPL"

`type="Foreground"` — LaunchServices already considered it a foreground application, and
`LSBackgroundOnly` was already false, so the plist was not the problem. **`!cgsConnection`**
is: the process had no connection to the window server. A command line tool inside a bundle
never touches AppKit, so nothing ever registers it, and the Dock has nothing to draw an
indicator for. No amount of `Info.plist` fixes that; a process has to *connect*.

`[NSApplication sharedApplication]` is what connects. Measured in isolation before anything
was built on it: a bare Python process that makes that one call loses its `!cgsConnection`.

**Why the event loop, and not just the connection.** The one-line version buys the dot and a
Dock icon that cannot be quit — no run loop means the quit Apple Event is never handled, so
Dock → Quit and ⌘Q hang and offer Force Quit instead. That is a worse place to leave a
reader than no dot at all: the icon now *looks* like an ordinary application and then breaks
the two gestures every ordinary application has. So the server moves to a background thread
and `[NSApp run]` takes the main one. Quit is then `NSApplication`'s own default handling of
`kAEQuitApplication`, which terminates the process — no delegate, no subclass.

**No delegate, and that is load-bearing rather than minimal.** Installing one means creating
an Objective-C class with Python method implementations, which means `ctypes.CFUNCTYPE`
callbacks, which means executable closures — and `packaging/entitlements.plist` asks for
nothing precisely because *"CPython 3.12 has no JIT and nothing builds a ctypes closure"*.
Everything here is a call *out* to functions that already exist; nothing is compiled at
runtime, so that file stays empty and stays earned.

**One library handle per signature, for the same reason.** `objc_msgSend` is called with
half a dozen signatures, and on arm64 the argument registers depend on the declared types
— a single `_FuncPtr` cannot carry them all, and `ctypes.CFUNCTYPE` is the usual way round
that. It is avoided here for the paragraph above: another `CDLL` gives another, independently
typed handle to the same symbol and builds nothing.

**Opened again while it is running, and still no delegate.** macOS starts no second process
for a double-click on a running application: it wakes the one there is and sends it a
*reopen* Apple Event. So `already_serving`, which answers a second launch on Windows and
Linux, never runs here, and the double-click did nothing at all. That became a lockout on
2026-12-30, when the page was locked to the tab it opened: a reader who closed the tab had no
way back but to quit. The usual answer is `applicationShouldHandleReopen:`, which is a
delegate. This one hands `NSAppleEventManager` an `NSMutableArray` and the selector
`addObject:` as the handler, so the event is delivered into the array by code that already
exists, and a thread of ours reads the array's count (`_answer_reopens`).

**`run` has the last word on that handler, so ours is set after `run` has started.** AppKit
installs its own as the application starts, over whatever was there: set before `run`, with
or without `finishLaunching` first, ours never fired, and nothing said so (2026-12-30). The
registration is an `NSInvocation` queued for the main thread, which the event loop performs
once it is turning.

**Frozen and macOS only.** A checkout serves from a terminal where Ctrl-C is the way out and
a Dock icon would be an intrusion; `runtime`'s Windows and Linux branches are exercised
now, and what a running application should look like there is not this module's to guess.

Not in `runtime.py` despite being one of its questions. That module is four short answers
about *what this build is*, read by everything; this is one long answer about what an
application looks like on one operating system, read by `serve` alone. Keeping it here is
what stops `runtime` from becoming the place where anything platform-shaped goes.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import signal
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from .runtime import frozen

# `NSApplicationActivationPolicyRegular`. The application appears in the Dock and can own
# the menu bar -- which is the whole request. `Accessory` (1) is a menu-bar-only agent and
# `Prohibited` (2) is what this process effectively was.
_REGULAR = 0

# `kCoreEventClass` and `kAEReopenApplication`: what a running application is sent when its
# icon is double-clicked, or clicked in the Dock.
_CORE_EVENTS = int.from_bytes(b"aevt", "big")
_REOPENED = int.from_bytes(b"rapp", "big")

# How often the array is looked at. A reader who has just double-clicked waits this long at
# most, and one `objc_msgSend` four times a second costs nothing worth measuring.
_LOOK_EVERY_S = 0.25


def available() -> bool:
    """Should this build take the main thread and become a Dock application?

    Frozen and macOS. A checkout is a terminal program whose way out is Ctrl-C, and taking
    its main thread for an event loop would be an intrusion into somebody's shell for a
    Dock icon they did not ask for.
    """
    return frozen() and sys.platform == "darwin"


def _appkit() -> str | None:
    """Where the Objective-C runtime is, with AppKit loaded; `None` if it is not loadable.

    `None` rather than an exception: this is a presentation nicety, and an application that
    refused to start because a framework could not be found would have traded the whole
    tool for a dot. Every caller falls back to serving on the main thread.
    """
    objc_path = ctypes.util.find_library("objc")
    appkit_path = ctypes.util.find_library("AppKit")
    if not objc_path or not appkit_path:
        return None
    try:
        ctypes.CDLL(objc_path)
        # Loaded for its side effect: the `NSApplication` class does not exist until
        # AppKit is in the process, and `objc_getClass` would answer NULL.
        ctypes.CDLL(appkit_path)
    except OSError:
        return None
    return objc_path


def _sender(objc_path: str, restype: Any, *argtypes: Any) -> Callable[..., Any]:
    """`objc_msgSend` for one signature: a receiver, a selector, then `argtypes`.

    Its own handle each time. See the module docstring.
    """
    send = ctypes.CDLL(objc_path).objc_msgSend
    send.restype = restype
    send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, *argtypes]
    return send


def _answer_reopens(count: Callable[[], int], again: Callable[[], None],
                    pause: Callable[[float], None] = time.sleep) -> None:
    """Call `again` whenever `count` has grown, for as long as the process lives.

    Once per look and not once per event: three impatient double-clicks inside a quarter of
    a second want one tab.
    """
    seen = count()
    while True:
        pause(_LOOK_EVERY_S)
        now = count()
        if now == seen:
            continue
        seen = now
        try:
            again()
        except Exception as exc:  # noqa: BLE001 -- one failed tab must not end the thread
            # Said, because the next double-click is the reader's only other way in.
            print(f"the page could not be opened again: {exc}", file=sys.stderr)


def _hear_reopens(objc: ctypes.CDLL, objc_path: str, again: Callable[[], None]) -> None:
    """Have `again` called when the running application is opened again.

    Queues the registration for the main thread and starts the thread that watches for what
    it delivers. See the module docstring for why it is queued, and why it is an array.
    """
    pointer = ctypes.c_void_p
    sel = objc.sel_registerName
    send = _sender(objc_path, pointer)
    send_id = _sender(objc_path, pointer, pointer)
    set_argument = _sender(objc_path, None, pointer, ctypes.c_long)
    perform = _sender(objc_path, None, pointer, pointer, ctypes.c_bool)

    # `new` hands us the reference and it is never let go: the event manager keeps none.
    reopened = send(objc.objc_getClass(b"NSMutableArray"), sel(b"new"))
    events = send(objc.objc_getClass(b"NSAppleEventManager"), sel(b"sharedAppleEventManager"))
    register = sel(b"setEventHandler:andSelector:forEventClass:andEventID:")
    if not reopened or not events:
        return
    signature = send_id(events, sel(b"methodSignatureForSelector:"), register)
    if not signature:
        return
    call = send_id(objc.objc_getClass(b"NSInvocation"),
                   sel(b"invocationWithMethodSignature:"), signature)
    send_id(call, sel(b"setTarget:"), events)
    send_id(call, sel(b"setSelector:"), register)
    # 0 and 1 are the receiver and the selector, so the arguments start at 2. Each is
    # copied out of the address it is given.
    for at, value in enumerate((
            pointer(reopened), pointer(sel(b"addObject:")),
            ctypes.c_uint32(_CORE_EVENTS), ctypes.c_uint32(_REOPENED)), start=2):
        set_argument(call, sel(b"setArgument:atIndex:"), ctypes.byref(value), at)
    perform(call, sel(b"performSelectorOnMainThread:withObject:waitUntilDone:"),
            sel(b"invoke"), None, False)

    count = sel(b"count")
    threading.Thread(target=_answer_reopens,
                     args=(lambda: send(reopened, count) or 0, again),
                     name="dunneflow-reopen", daemon=True).start()


def run_as_application(serve_forever: Callable[[], None],
                       stop: Callable[[], None],
                       again: Callable[[], None]) -> bool:
    """Become a Dock application, run `serve_forever` on a thread, and take the main one.

    Returns `False` having done nothing if the window server cannot be reached -- which is
    a real state rather than a defensive one: a build run over SSH, or in a session with no
    `WindowServer`, has no Dock to appear in and must still serve.

    `again` is what a double-click on the running application does, called on a thread.

    `stop` is what makes quitting orderly. The server thread is a daemon, so terminating
    would work without it; calling `shutdown()` first means the socket closes and the stores
    are released rather than being reclaimed by the process dying, which is the difference
    between a clean exit and one that merely looks like it from outside.
    """
    objc_path = _appkit()
    if objc_path is None:
        return False
    objc = ctypes.CDLL(objc_path)

    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]

    send = _sender(objc_path, ctypes.c_void_p)
    send_i = _sender(objc_path, ctypes.c_bool, ctypes.c_long)

    cls = objc.objc_getClass(b"NSApplication")
    if not cls:
        return False
    app = send(cls, objc.sel_registerName(b"sharedApplication"))
    if not app:
        # **The connection is the thing, and it can fail.** `sharedApplication` returns NULL
        # where there is no window server to connect to, and pressing on would run an event
        # loop over nothing -- a server that appears to start and answers no requests.
        return False
    send_i(app, objc.sel_registerName(b"setActivationPolicy:"), _REGULAR)

    worker = threading.Thread(target=serve_forever, name="dunneflow-http", daemon=True)
    worker.start()

    _hear_reopens(objc, objc_path, again)

    # **Ctrl-C is handed back to the operating system, and only on this path.** Python's own
    # SIGINT handler runs between bytecodes on the main thread, and this main thread is
    # about to be inside `[NSApp run]` -- so a `KeyboardInterrupt` would not be raised until
    # some unrelated event woke the loop, which reads as Ctrl-C doing nothing. The default
    # disposition ends the process at once. Nothing is lost by that: every store this
    # process holds is open read-only (rule 20), so there is no write to interrupt.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    try:
        send(app, objc.sel_registerName(b"run"))
    finally:
        # Reached when the reader quits from the Dock or the menu bar. `NSApplication`
        # handles `kAEQuitApplication` itself and usually ends the process before this line,
        # so it is the orderly path rather than the only one.
        stop()
    return True
