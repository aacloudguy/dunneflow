/* ════════════════════════════════════════════════════════════
   WHO THIS TAB IS

   The server answers nothing about a map without a token (`web/access.py`), and this is
   where a tab gets one and where every request is given it. **First script on both
   pages**, because the other scripts start asking as they load.

   A tab arrives one of two ways. Opened by DunneFlow, its address ends `#unlock=<ticket>`:
   the ticket is taken out of the address bar before anything else can read it, traded for
   a token at `/api/unlock`, and the token kept in `sessionStorage` -- this tab's alone,
   gone when it closes, and copied to the detached windows this page opens. Reloaded, or
   opened by this page, it already holds one.

   **A header and never a cookie.** A cookie for 127.0.0.1 goes to every port on 127.0.0.1.

   Every `fetch` to this server waits for the trade to finish and then carries the token.
   A 401 means the server no longer knows this tab -- it was restarted, or the tab was
   opened by typing the address -- and the page says how to get back in, once, in words
   set as text.
   ════════════════════════════════════════════════════════════ */
(() => {
  const KEY = "dunneflow.token";
  const ask = window.fetch.bind(window);
  const held = () => { try { return sessionStorage.getItem(KEY) || ""; } catch { return ""; } };
  const keep = (t) => { try { sessionStorage.setItem(KEY, t); } catch { /* private mode */ } };
  const drop = () => { try { sessionStorage.removeItem(KEY); } catch { /* private mode */ } };
  let token = held();

  const locked = (sentence) => {
    if (document.getElementById("locked")) return;
    const show = () => {
      if (document.getElementById("locked")) return;
      const el = document.createElement("div");
      el.id = "locked";
      el.setAttribute("role", "alert");
      el.style.cssText = "position:fixed;inset:0;z-index:2147483647;display:flex;"
        + "align-items:center;justify-content:center;padding:2rem;"
        + "background:Canvas;color:CanvasText;font:1rem/1.5 system-ui,sans-serif;";
      const p = document.createElement("p");
      p.style.cssText = "max-width:34rem;margin:0;";
      p.textContent = sentence;
      el.appendChild(p);
      document.body.appendChild(el);
    };
    if (document.body) show();
    else document.addEventListener("DOMContentLoaded", show);
  };

  const WHY = "This page is not unlocked. DunneFlow answers only the browser tab it opened: "
    + "start DunneFlow again, or run `dunneflow serve` again, and it will open one.";

  // The ticket, out of the address bar before any other script runs.
  const m = /(?:^#|&)unlock=([0-9a-f]+)/.exec(location.hash);
  let ready = Promise.resolve();
  if (m) {
    history.replaceState(null, "", location.pathname + location.search);
    ready = ask("/api/unlock", {
      method: "POST",
      headers: { "X-DunneFlow": "1", "X-DunneFlow-Ticket": m[1] },
    }).then(r => r.json().then(d => {
      if (r.ok && d && typeof d.token === "string") {
        token = d.token;
        keep(token);
      } else if (!token) {
        // A ticket that was spent by a reload of the opening address is not a lockout
        // when this tab already holds a token.
        locked((d && d.locked) || WHY);
      }
    })).catch(() => { if (!token) locked(WHY); });
  } else if (!token) {
    locked(WHY);
  }

  // A ticket that arrives in a tab already showing this page changes only the fragment,
  // and a fragment does not load anything. Seen in a browser on 2026-12-30: the locked
  // notice stayed up over a good ticket. Loading again runs the lines above.
  window.addEventListener("hashchange", () => {
    if (/(?:^#|&)unlock=[0-9a-f]+/.test(location.hash)) location.reload();
  });

  const ours = (input) => {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    if (url.startsWith("/")) return !url.startsWith("//");
    try { return new URL(url, location.href).origin === location.origin; } catch { return false; }
  };

  window.fetch = async (input, init) => {
    if (!ours(input)) return ask(input, init);
    await ready;
    const headers = new Headers((init && init.headers)
      || (typeof input !== "string" && input && input.headers) || {});
    if (token) headers.set("X-DunneFlow-Token", token);
    const r = await ask(input, { ...(init || {}), headers });
    if (r.status === 401) {
      drop();
      token = "";
      r.clone().json().then(d => locked((d && d.locked) || WHY)).catch(() => locked(WHY));
    }
    return r;
  };
})();
