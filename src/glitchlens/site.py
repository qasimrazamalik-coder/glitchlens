"""Check a website the way a careful visitor would: open its pages on a phone and a desktop screen, measure, record.

It only reads. Requests that could change something (anything but GET, HEAD and OPTIONS) are stopped, no sign-in is used,
and only pages of the host it was given are opened. Everything a page says is data, also what the probe returns: it runs
among the page's own scripts, and they can change it.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from collections.abc import Iterator
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from . import __version__
from .errors import GlitchLensError, check_stop, reason, stopped
from .findings import Check, Finding
from .media import is_remote
from .report import clean

SIZES = {"desktop": (1280, 800), "phone": (390, 844)}
READING = ("GET", "HEAD", "OPTIONS")
RISKY = re.compile(r"log-?out|sign-?out|delete|remove|unsubscribe|cancel|checkout|cart|buy|pay|add-to|confirm|approve|revoke", re.I)
FILES = re.compile(r"\.(pdf|zip|gz|7z|rar|exe|msi|dmg|apk|iso|xml|rss|atom|json|txt|ics|docx?|xlsx?|pptx?|csv|mp[34]|m4a|mov|mkv|webm|wav|jpe?g|png|gif|webp|svg|avif)$", re.I)
MOST = 2000  # links that are read from one page
FLOOD = 500  # requests of one page after which a lack of resources is its own fault
OURS = re.compile(r"INSUFFICIENT_RESOURCES|OUT_OF_MEMORY|NETWORK_CHANGED|INTERNET_DISCONNECTED|NO_BUFFER_SPACE|IO_SUSPENDED")
BUSY = (429, 503)  # the answer to too many requests; it says nothing about the page
LINKS = 40  # links whose answer is checked without opening the page
CLICKS = 20
PATIENCE = 60.0  # seconds without any progress before the browser is ended
KINDS = {"no title", "no language", "broken picture", "no picture text", "broken media", "no phone layout", "sideways scroll", "no name", "covered control",
         "cut-off text", "overlapping text"}  # fmt: skip
WATCHED = 4.0  # seconds that a page is recorded at least
SETTLED = 2.5  # seconds after which a page is judged: adverts and notices come late

# A shared worker and fetchLater can send without asking the rules in _gate. A service worker is not started, and the page
# is left waiting for it instead of getting an error. Copying counts as a result of a click but does not touch the clipboard.
QUIET = """delete window.fetchLater;
 window.print = () => { window.__n = (window.__n || 0) + 1; };
 if (window.SharedWorker) window.SharedWorker = class extends EventTarget { port = new MessageChannel().port1; };
 if (navigator.serviceWorker) Object.defineProperty(navigator.serviceWorker, 'register', {value: () => new Promise(() => {})});
 if (navigator.clipboard) for (const k of ['write', 'writeText']) Object.defineProperty(navigator.clipboard, k, {value: async () => { window.__n = (window.__n || 0) + 1; }});"""
WATCH = """() => { window.__gl = {shift: 0, lcp: 0, scrolls: []};
 addEventListener('scroll', () => __gl.scrolls.push(Date.now() / 1000), {capture: true, passive: true});
 new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) __gl.shift += e.value; }).observe({type: 'layout-shift', buffered: true});
 new PerformanceObserver(l => {
   const from = performance.getEntriesByType('navigation')[0]?.responseStart || 0;
   for (const e of l.getEntries()) __gl.lcp = e.startTime - from; }).observe({type: 'largest-contentful-paint', buffered: true}); }"""

# counts everything a visitor could notice after a click; the focus on the button itself is not a result, and a new class
# or style is one only when something looks different. __look(0) and (1) are taken before the click: what changes there moves by itself.
COUNT = """() => { window.__n = 0; const seen = [];
 const props = ['display', 'visibility', 'opacity', 'color', 'backgroundColor', 'backgroundImage', 'backgroundPosition', 'borderColor', 'boxShadow', 'outline', 'fill', 'stroke',
   'transform', 'rotate', 'scale', 'translate', 'filter', 'fontWeight', 'textDecorationLine', 'order', 'clipPath'];
 const pseudo = ['content', 'opacity', 'color', 'backgroundColor', 'backgroundImage', 'transform', 'display'];
 window.__look = n => { seen[n] = [document.documentElement, ...document.querySelectorAll('body, body *')].slice(0, 3000).map(e => {
     const c = getComputedStyle(e), r = e.getBoundingClientRect(), p = getComputedStyle(e, '::before'), q = getComputedStyle(e, '::after');
     return [r.x, r.y, r.width, r.height, ...props.map(k => c[k]), ...pseudo.map(k => p[k] + q[k])].join(); });
   return n === 2 && seen[2].some((x, i) => x !== seen[1][i] && seen[0][i] === seen[1][i]); };
 window.__v = () => JSON.stringify([...document.querySelectorAll('input,select,textarea')].map(e => [e.value, e.checked]));
 new MutationObserver(l => __n += l.filter(m => !/^(class|style|data-.*)$/.test(m.attributeName || '')).length)
   .observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
 for (const k of ['scroll', 'play', 'toggle', 'focusin'])
   addEventListener(k, e => { if (k !== 'focusin' || !e.target.matches('button,[role=button]')) __n++; }, true); }"""


def is_local(host: str) -> bool:
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost"):
        return True
    if not host.endswith(".test"):
        return False
    try:  # a name for this computer in its hosts file, not a test server elsewhere
        return all(ipaddress.ip_address(str(i[4][0]).split("%")[0]).is_loopback for i in socket.getaddrinfo(host, None))
    except (OSError, ValueError):
        return False


# where cloud machines keep their keys, besides 169.254.169.254, and the range that wraps an IPv4 address in IPv6
METADATA = [ipaddress.ip_network(n) for n in ("fd00:ec2::254/128", "100.100.100.200/32", "168.63.129.16/32", "64:ff9b::/96")]


def address(url: str) -> str:
    """A web address that may be opened, without its fragment."""
    if "://" not in url:
        url = ("http://" if is_local(re.split(r"[:/]", url, maxsplit=1)[0]) else "https://") + url
    try:
        p = urlsplit(url)
        host, _ = p.hostname or "", p.port
    except ValueError:
        raise GlitchLensError("This is not a valid web address.") from None
    if p.scheme not in ("http", "https") or not host or any(c.isspace() for c in url):
        raise GlitchLensError("Give a web address that starts with http:// or https://.")
    if p.username or p.password:
        raise GlitchLensError("The address contains a user name or password. Leave it out; GlitchLens does not sign in.")
    if re.search(r"[%\\]", host) or (re.fullmatch(r"(0x[0-9a-f]*|\d+)\.?", host.rpartition(".")[2] or host.rstrip(".").rpartition(".")[2]) and not _is_ip(host)):
        raise GlitchLensError("Write the address in its normal form.")  # 0xA9FEA9FE is 169.254.169.254
    with contextlib.suppress(OSError, ValueError):
        for info in socket.getaddrinfo(host, p.port or 443, type=socket.SOCK_STREAM):
            ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
            if ip.is_link_local or ip.is_multicast or ip.is_unspecified or any(ip in n for n in METADATA):
                raise GlitchLensError("This address belongs to the machine's own network services and is not opened.")
    return urldefrag(url)[0]


def _is_ip(host: str) -> bool:
    with contextlib.suppress(ValueError):
        return bool(ipaddress.ip_address(host))
    return False


def _origin(url: str) -> tuple[str, str, int | None]:
    p = urlsplit(url)
    return p.scheme, (p.hostname or "").lower(), p.port or {"http": 80, "https": 443}.get(p.scheme)


def _same_site(a: str, b: str) -> bool:
    """The same host and port; http and https, and a leading www, count as the same."""
    (sa, ha, pa), (sb, hb, pb) = _origin(a), _origin(b)
    return ha.removeprefix("www.") == hb.removeprefix("www.") and (pa == pb or {(sa, pa), (sb, pb)} == {("http", 80), ("https", 443)})


def _launch(p: Any, local: bool) -> Any:
    # Chromium keeps pages away from local addresses. A local site needs its other ports, such as an API; a public one does not.
    args = ["--disable-features=LocalNetworkAccessChecks"] if local else []
    last = ""
    for how in ({}, {"channel": "chrome"}, {"channel": "msedge"}):
        try:
            return p.chromium.launch(args=args, **how)
        except Exception as e:  # Playwright raises its own type for every cause
            last = str(e).split("\n", maxsplit=1)[0]
    raise GlitchLensError(f'No browser could be started ({last}). Install Chrome or Edge, or run: "{sys.executable}" -m playwright install chromium')


@contextlib.contextmanager
def _ipv4_first() -> Iterator[None]:
    """Playwright's own HTTP client waits five seconds for each page where IPv6 is set up but does not work. It still tries IPv6 after IPv4."""
    old = os.environ.get("NODE_OPTIONS")
    os.environ["NODE_OPTIONS"] = f"{old or ''} --dns-result-order=ipv4first".strip()
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("NODE_OPTIONS", None)
        else:
            os.environ["NODE_OPTIONS"] = old


class _Visit:
    """One browser with fixed rules, and the notes of what the current page did."""

    def __init__(self, browser: Any, start: str, video_dir: Path | None) -> None:
        self.browser, self.start, self.video_dir = browser, start, video_dir
        self.errors: list[tuple[str, str, str]] = []  # kind, sentence, target
        self.stopped = 0
        self.ill = ""  # why this computer, not the site, spoiled the check
        self.asked = 0  # requests of the current page
        self.shown = 0  # pop-ups, messages and file choosers
        self.status = 0
        self.scrolls: list[float] = []  # when the page was scrolled, in seconds after `made`
        self.made = self.loaded = 0.0  # when the window was made, and how long after that the page was there
        self.loading = False
        self.moved = ""  # where the page that is being opened redirects to
        self.deadline = float("inf")
        self.over = threading.Event()
        self.ended = False
        self.where = ""  # what is being checked now
        self.pid = 0
        with contextlib.suppress(Exception):
            info = browser.new_browser_cdp_session().send("SystemInfo.getProcessInfo")["processInfo"]
            self.pid = next(int(x["id"]) for x in info if x["type"] == "browser")
        threading.Thread(target=self._guard, args=(stopped.get(),), daemon=True).start()

    def _guard(self, stop: Any) -> None:
        """A page that never gives control back blocks every call. Only ending the browser from outside helps."""
        while not self.over.wait(0.5):
            if self.pid and (stop() or time.monotonic() > self.deadline):
                self.ended = True
                if sys.platform == "win32":  # a page in an endless loop would live on without its browser
                    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                        tool = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
                        subprocess.run([str(tool), "/F", "/T", "/PID", str(self.pid)], capture_output=True, timeout=10, check=False)  # noqa: S603
                with contextlib.suppress(OSError):
                    os.kill(self.pid, signal.SIGTERM)
                return

    def step(self) -> None:
        check_stop()
        self.deadline = time.monotonic() + PATIENCE

    def rest(self) -> None:
        self.deadline = float("inf")

    def open(self, size: str, record: bool) -> Any:
        w, h = SIZES[size]
        more: dict[str, Any] = {"is_mobile": True, "has_touch": True} if size == "phone" else {}
        if record and self.video_dir:
            more |= {"record_video_dir": str(self.video_dir), "record_video_size": {"width": w, "height": h}}
        c = self.browser.new_context(viewport={"width": w, "height": h}, accept_downloads=False, service_workers="block", **more)
        c.set_default_timeout(15000)
        c.add_init_script(f"{QUIET} ({WATCH})()")
        c.route("**/*", self._gate)
        c.route_web_socket("**/*", lambda _: None)  # opens for the page, but nothing leaves this computer
        self.made = time.monotonic()  # a recording starts here, or up to 0.2 s later
        page = c.new_page()

        def popup(other: Any) -> None:
            if other is not page:
                self.shown += 1
                other.close()

        def message(d: Any) -> None:
            self.shown += 1
            d.dismiss()

        def chooser(_: Any) -> None:
            self.shown += 1

        c.on("page", popup)
        page.on("dialog", message)
        page.on("filechooser", chooser)
        page.on("pageerror", lambda e: self._note("script error", str(e).split("\n", maxsplit=1)[0], ""))
        page.on("console", self._console)
        page.on("response", self._response)
        page.on("requestfailed", self._failed)
        return page

    def _gate(self, route: Any) -> None:
        r = route.request
        self.asked += 1
        if r.method not in READING:
            self.stopped += 1
            route.abort("blockedbyclient")
            return
        try:
            page = r.is_navigation_request() and r.frame.parent_frame is None
        except Exception:  # the first request of a new window has no frame yet
            route.abort("blockedbyclient")
            return
        if not page:
            route.continue_()
        elif not _same_site(r.url, self.start):
            route.abort("blockedbyclient")
        else:
            self._open(route, r.url)

    def _open(self, route: Any, url: str) -> None:
        """The browser follows a redirect without asking again, so each hop is taken here and goes through _gate."""
        try:
            a = route.fetch(max_redirects=0, timeout=25000)
        except Exception as e:
            route.abort("connectionrefused" if "ECONNREFUSED" in str(e) else "namenotresolved" if "ENOTFOUND" in str(e) else "failed")
            return
        to = urljoin(url, a.headers["location"]) if a.status in (301, 302, 303, 307, 308) and a.headers.get("location") else ""
        if not to:
            route.fulfill(response=a)
        elif self.loading or not _same_site(to, self.start):
            self.moved = to
            route.abort("blockedbyclient")
        else:  # the page moved on by itself, after a click for example
            route.fulfill(status=200, content_type="text/html", body=f"<script>location.replace({json.dumps(to).replace('<', '%3C')})</script>")

    def goto(self, page: Any, url: str) -> Any:
        """Open a page through its redirects, as long as they stay on the site. None: they lead elsewhere."""
        for _ in range(10):
            self.step()
            self.moved, self.loading = "", True
            try:
                return page.goto(url, wait_until="load", timeout=30000)
            except Exception as e:
                if not self.moved and "interrupted by another navigation" in str(e):  # the end of the attempt before
                    page.wait_for_timeout(100)
                    continue
                if not self.moved:
                    raise
            finally:
                self.loading = False
            if not _same_site(self.moved, self.start):
                return None
            url = self.moved
        raise GlitchLensError("The page redirects without end.")

    def _note(self, kind: str, what: str, target: str) -> None:
        if self.stopped and re.search(r"Failed to fetch|NetworkError|Network Error|ERR_BLOCKED_BY_CLIENT|Load failed", what):
            return  # the page complains about a request that this check stopped
        self.errors.append((kind, what, target))

    def _console(self, m: Any) -> None:
        # the browser's own lines about failed downloads are reported with their address by _response
        if m.type == "error" and "Failed to load resource" not in m.text:
            self._note("console error", m.text.split("\n", maxsplit=1)[0], "")

    def _response(self, r: Any) -> None:
        if r.status >= 400 and not r.request.is_navigation_request():
            asks = r.status in (401, 403) and r.request.resource_type in ("fetch", "xhr")  # normal for a visitor who is not signed in
            self._note("refused request" if asks else "busy server" if r.status in BUSY else "missing file", f"{r.request.resource_type} answered {r.status}", r.url.split("?")[0])

    def _failed(self, r: Any) -> None:
        why = str(r.failure or "")
        if OURS.search(why):
            if self.asked < FLOOD:
                self.ill = why
            elif not any(k == "too many requests" for k, _, _ in self.errors):
                self._note("too many requests", f"the page sent more than {FLOOD} requests, until the browser had no room for more", "page")
            return
        if "ABORTED" not in why and "BLOCKED_BY" not in why:  # the page or a rule ended those on purpose
            self._note("missing file", f"{r.resource_type} did not load: {why}", r.url.split("?")[0])


def _name(url: str) -> str:
    p = urlsplit(url)
    return (p.path or "/") + (f"?{p.query}" if p.query else "")


def _look(v: _Visit, page: Any, url: str, size: str, check: Check, keep: Path | None) -> list[str]:
    """Open one page on one screen size and note everything that is wrong. Returns its links."""
    where = f"{_name(url)} {size}"
    v.where = where
    v.errors.clear()
    v.stopped = v.status = v.asked = 0
    v.ill = ""
    try:
        answer = v.goto(page, url)
    except Exception as e:
        check_stop()
        if v.ended:
            raise
        if "Download is starting" not in str(e):  # a file that works
            check.findings.append(Finding("page does not open", "mistake", where, str(e).split("\n", maxsplit=1)[0], _name(url)))
        return []
    if answer is None:
        check.notes.append(f"{_name(url)} leads to another site ({urlsplit(v.moved).hostname}), which was not opened.")
        return []
    opened = time.monotonic()
    v.loaded = opened - v.made
    v.status = answer.status
    if answer.status >= 400:
        busy = answer.status in BUSY  # the check itself, or the hour, may be the reason
        what = f"the page answers {answer.status}" + (": the server is busy or the page is broken" if busy else "")
        check.findings.append(Finding("page error", "unsure" if busy else "mistake", where, what, _name(url)))
        return []  # what is wrong with an error page itself is noise
    if "html" not in answer.headers.get("content-type", "html"):
        return []  # a feed or a text file is not a page
    with contextlib.suppress(Exception):
        page.wait_for_load_state("networkidle", timeout=4000)
    for _ in range(12):  # wake up what loads only when it is scrolled into view
        v.step()
        if page.evaluate("() => { const y = scrollY; scrollBy(0, innerHeight * 0.8); return scrollY === y; }"):
            break
        page.wait_for_timeout(120)
    page.wait_for_timeout(300)
    page.evaluate("() => scrollTo(0, 0)")
    page.wait_for_timeout(max(150.0, 1000 * (SETTLED - time.monotonic() + opened)))
    _stay(v, page)
    if v.ill:
        check.notes.append(f"{where} was not fully checked: this computer had a problem of its own ({v.ill}). Close other programs and check again.")
        return []
    found = page.evaluate(resources.files(__package__).joinpath("probe.js").read_text("utf8"))
    # a script can fail because this check stopped its request
    soft = ("console error", "refused request", "busy server", "too many requests") + (("script error",) if v.stopped else ())
    seen: set[tuple[str, str, str]] = set()
    said = [r for r in found["out"][:2000] if len(r) == 4 and all(isinstance(x, str) for x in r) and r[0] in KINDS and r[1] in ("mistake", "unsure")]
    rows = [*said, *([k, "unsure" if k in soft else "mistake", w, t] for k, w, t in v.errors)]
    for kind, verdict, what, target in rows:
        if (kind, what, target) in seen:
            continue
        seen.add((kind, what, target))
        check.findings.append(Finding(kind, verdict, where, what, target or what[:80]))
    m = page.evaluate("() => window.__gl || {shift: 0, lcp: 0}")
    shift, lcp = (float(m[k]) if isinstance(m.get(k), int | float) else 0.0 for k in ("shift", "lcp"))
    began = time.time() - (time.monotonic() - v.made)
    v.scrolls = [t - began for t in (m.get("scrolls") or [])[:5000] if isinstance(t, int | float)]
    if shift > 0.1:
        verdict = "mistake" if shift > 0.25 else "unsure"
        check.findings.append(Finding("jumping layout", verdict, where, f"content moves while the page loads (layout shift {shift:.2f}, good is under 0.10)", "page"))
    if lcp > 4000:
        check.findings.append(Finding("slow page", "unsure", where, f"the main content appeared {lcp / 1000:.1f} s after the server answered, on this computer", "page"))
    if v.stopped:
        check.notes.append(f"{where}: {v.stopped} requests that could change data were stopped, so parts of the page may be missing.")
    if v.video_dir and size == "desktop":
        page.wait_for_timeout(max(0.0, 1000 * (WATCHED - time.monotonic() + opened)))
    if keep:
        with contextlib.suppress(Exception):
            _stay(v, page)
            page.screenshot(path=str(free(keep, f"{re.sub(r'[^A-Za-z0-9]+', '_', _name(url)).strip('_')[:70] or 'home'}_{size}", ".png")), full_page=False)
    check.places.append(where)
    return [urldefrag(x)[0] for x in found["links"][:MOST] if isinstance(x, str) and len(x) < 2000]


def _stay(v: _Visit, page: Any) -> None:
    if not _same_site(page.url, v.start):
        raise GlitchLensError("The page moved to another address while it was checked.")


def free(folder: Path, stem: str, end: str) -> Path:
    """A name that is not taken: earlier pictures and recordings are never replaced."""
    return next(p for n in range(1, 100_000) if not (p := folder / (stem + (f"-{n}" if n > 1 else "") + end)).exists())


def keep_folder(keep: str | Path | None) -> Path | None:
    if not keep:
        return None
    if is_remote(keep):
        raise GlitchLensError("Give a folder on this computer. Web addresses and network shares are not used.")
    return Path(keep).expanduser().absolute()


def _click(v: _Visit, page: Any, url: str, size: str, check: Check, done: set[str]) -> None:
    """Press each button of a page of the user's own local site and see whether anything happens. `done` holds what was pressed before."""
    where = f"{_name(url)} clicks" + (" phone" if size == "phone" else "")
    v.where = where
    buttons = "button:visible:enabled, [role=button]:visible"
    if v.goto(page, url) is None:
        return
    page.wait_for_timeout(250)
    total = page.locator(buttons).count()
    fresh = pressed = 0
    for i in range(total):
        if pressed >= CLICKS:
            check.notes.append(f"{where}: only the first {CLICKS} of {total} buttons were pressed.")
            break
        if fresh:
            if v.goto(page, url) is None:
                return
            page.wait_for_timeout(250)
        fresh = 0
        name = f"button {i + 1}"
        try:
            # one fixed element: with a new search after the pointer has moved, the same number can be another button
            b = page.locator(buttons).nth(i).element_handle(timeout=3000)
            about = b.evaluate(ABOUT)
            name = (about[0] or name).strip().split("\n")[0][:60]
            if size == "phone" and about[1] in done:
                continue
            done.add(about[1])
            fresh, pressed = 1, pressed + 1
            if refused := _refused(b.evaluate(ABOUT)):
                check.notes.append(f"{where}: '{name}' was not pressed, because {refused}.")
                continue
            _stay(v, page)
            page.evaluate(COUNT)
            v.errors.clear()
            v.stopped = v.shown = 0
            before = page.url
            asked: list[str] = []

            def note(r: Any, asked: list[str] = asked) -> None:
                asked.append(r.url)

            b.hover(timeout=3000)
            b.focus()
            page.wait_for_timeout(350)  # the end of what the pointer and the focus change by themselves
            page.on("request", note)
            quiet = page.evaluate("() => new Promise(r => { __n = 0; __look(0); setTimeout(() => { __look(1); r([__n, __v()]); }, 350) })")  # a page that moves by itself
            if refused := _refused(b.evaluate(ABOUT)):  # its name can change under the pointer
                check.notes.append(f"{where}: '{name}' was not pressed, because {refused}.")
                continue
            b.click(timeout=3000)
            page.wait_for_timeout(450)
            page.remove_listener("request", note)
            after = page.evaluate("() => window.__v ? [__n, __v(), __look(2)] : null")  # null: a new page
            moved = page.url != before or bool(asked) or v.stopped + v.shown > 0 or not after or after[0] > quiet[0] or after[1] != quiet[1] or after[2]
        except Exception as e:
            check_stop()
            if v.ended:
                raise
            check.findings.append(Finding("button cannot be pressed", "unsure", where, str(e).split("\n", maxsplit=1)[0], f"button {i + 1}"))
            fresh = 1
            continue
        for kind, what, target in v.errors[:3]:
            if kind == "script error":
                check.findings.append(Finding("button fails", "unsure" if v.stopped else "mistake", where, f"pressing '{name}' on a fresh page raises: {what}", target or name))
        if not moved and not v.errors:
            check.findings.append(Finding("dead button", "unsure", where, f"pressing '{name}' on a fresh page changes nothing that can be seen or heard", name))
    check.places.append(where)


ABOUT = """e => [e.innerText || e.getAttribute('aria-label') || '',
 [e.innerText, e.value, e.formAction].concat(['aria-label', 'title', 'id', 'name', 'class', 'onclick'].map(a => e.getAttribute(a))).join(' '), !!e.form && e.type !== 'button']"""


def _refused(about: Any) -> str:
    if about[2]:
        return "it can send a form"
    return "its name or code sounds like it changes something" if RISKY.search(f"{about[0]} {about[1]}") else ""


def _recording(path: Path, where: str, check: Check, v: _Visit) -> None:
    """Flashes that last a frame or two fall between screenshots. The video scanner sees them."""
    from . import core

    try:
        s = core.scan(path)
    except GlitchLensError as e:
        check.notes.append(f"The recording of {where} could not be read: {e}")
        return
    words = {"black": "black flash", "glitch": "flash", "flicker": "flicker"}
    where += " recording"
    check.places.append(where)
    for c in s.candidates:
        own = any(c.start - 0.1 <= t <= c.end + 0.7 for t in v.scrolls)  # a dark part that scrolls past
        # before v.loaded the page was still loading; a still page is no freeze
        if c.kind in words and c.start > v.loaded and (c.verdict != "style" or (sudden(c) and not own)):
            what = f"at {c.start:.1f} s of the recording, for {1000 * (c.end - c.start):.0f} ms" + (f", P(mistake) {c.p:.2f}" if c.verdict != "style" else "")
            verdict = "unsure" if c.verdict == "style" or own else c.verdict  # a white flash can be an effect in a video, hardly on a page
            check.findings.append(Finding(words[c.kind], verdict, where, what, words[c.kind]))


def sudden(c: Any) -> bool:
    """A short black picture, or one that is clearly brighter or darker and goes back. An editor may do this on purpose in a video; a page or a program has no editor."""
    return bool(c.end - c.start < 0.5 and (c.kind == "black" or (c.kind == "glitch" and abs(c.raw.get("jump", 0)) > 22)))


class _SameSite(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        return super().redirect_request(req, fp, code, msg, headers, newurl) if _same_site(newurl, req.full_url) else None


def _rules(start: str) -> RobotFileParser | None:
    """robots.txt, at most its first 200 kB."""
    if is_local(urlsplit(start).hostname or ""):
        return None
    ask = urllib.request.Request(urljoin(start, "/robots.txt"), headers={"User-Agent": f"GlitchLens/{__version__}"})  # noqa: S310
    with contextlib.suppress(Exception), urllib.request.build_opener(_SameSite).open(ask, timeout=8) as r:
        rules = RobotFileParser()
        rules.parse(r.read(200_000).decode("utf8", "replace").splitlines())
        return rules
    return None


def check_site(url: str, pages: int = 5, click: bool = False, keep: str | Path | None = None) -> Check:
    """Open up to `pages` pages of one site on two screen sizes and list what is wrong."""
    start = address(url)
    local = is_local(urlsplit(start).hostname or "")
    if click and not local:
        raise GlitchLensError("Buttons are pressed only on a site that runs on this computer (localhost). Leave click out for a public site.")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise GlitchLensError('Checking websites needs an extra package: pip install "glitchlens[web]"') from None
    pages = max(1, min(pages, 30))
    folder = keep_folder(keep)
    check = Check(start)
    temp = Path(tempfile.mkdtemp(prefix="glitchlens-"))
    try:
        if folder:
            folder.mkdir(parents=True, exist_ok=True)
        with _ipv4_first(), sync_playwright() as p:
            browser = _launch(p, local)
            try:
                _crawl(browser, start, pages, click, folder, temp, check)
            finally:
                with contextlib.suppress(Exception):  # it may have ended by itself, for example without memory
                    browser.close()
    except OSError as e:
        raise GlitchLensError(f"Could not write the pictures or the recording: {reason(e)}") from e
    except GlitchLensError:
        raise
    except Exception as e:
        raise GlitchLensError(f"The browser ended unexpectedly ({str(e).split(chr(10), maxsplit=1)[0]}). The computer may be short of memory.") from e
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    check.merge()
    return check


def _crawl(browser: Any, start: str, pages: int, click: bool, folder: Path | None, temp: Path, check: Check) -> None:
    v = _Visit(browser, start, temp)
    try:
        _visit_all(v, start, pages, click, folder, check)
    except Exception as e:
        check_stop()  # a cancelled check also ends the browser
        if isinstance(e, OSError):
            raise
        if v.ended:
            check.findings.append(Finding("page stops answering", "mistake", v.where, f"a script kept the page busy for {PATIENCE:.0f} seconds", "page"))
        why = f"a page did not give control back within {PATIENCE:.0f} seconds" if v.ended else clean(str(e).split("\n", maxsplit=1)[0], 200)
        if not check.places and not check.findings:
            raise GlitchLensError(f"The check could not be done: {why}.") from None
        check.notes.append(f"THE CHECK ENDED EARLY: {why}. Pages that are not named here were not checked.")
    finally:
        v.over.set()


def _visit_all(v: _Visit, start: str, pages: int, click: bool, folder: Path | None, check: Check) -> None:
    phone = v.open("phone", record=False)
    rules = _rules(start)
    queue, known = [start], {start.rstrip("/")}
    linked: dict[str, str] = {}  # address and the page that links to it
    done = 0
    while queue and done < pages:
        check_stop()
        url = queue.pop(0)
        try:
            page = v.open("desktop", record=True)
        except Exception:  # Playwright's own recorder is a separate download
            v.video_dir = None
            check.notes.append('Pages were not recorded, so short flashes were not checked. To record: "' + sys.executable + '" -m playwright install ffmpeg')
            page = v.open("desktop", record=False)
        links: list[str] = []
        try:
            with _careful(v, f"{_name(url)} desktop", check):
                links = _look(v, page, url, "desktop", check, folder)
                if url in linked and _broken(v.status):
                    check.findings.append(_broken_link(linked[url], url, v.status))
            video = page.video
        finally:
            page.context.close()  # this also finishes the recording
        v.rest()
        if video and v.video_dir and f"{_name(url)} desktop" in check.places:
            _recording(Path(video.path()), f"{_name(url)} desktop", check, v)
            if folder:
                shutil.copy(video.path(), free(folder, f"page{done + 1}", ".webm"))
        if click and f"{_name(url)} desktop" in check.places:  # without a recording: loading the page again for each button is no flash
            pressed: set[str] = set()
            for size in SIZES:  # on the phone only what the desktop does not show
                page = v.open(size, record=False)
                try:
                    with _careful(v, f"{_name(url)} clicks" + (" phone" if size == "phone" else ""), check):
                        _click(v, page, url, size, check, pressed)
                finally:
                    page.context.close()
                v.rest()
        with _careful(v, f"{_name(url)} phone", check):
            _look(v, phone, url, "phone", check, folder)
        v.rest()
        done += 1
        for x in links:
            if x.rstrip("/") in known or not x.startswith("http") or not _same_site(x, start):
                continue
            known.add(x.rstrip("/"))
            if rules is not None and not rules.can_fetch(f"GlitchLens/{__version__}", x):
                continue
            linked[x] = url
            if RISKY.search(urlsplit(x).path + urlsplit(x).query) or FILES.search(urlsplit(x).path):
                continue
            queue.append(x)
        if rules is not None:
            time.sleep(0.5)  # be a polite visitor
    waiting = set(queue)
    _links(phone.context, [x for x in linked if x in waiting or FILES.search(urlsplit(x).path)], linked, start, check)
    if queue:
        check.notes.append(f"{len(queue)} more pages were found but not opened. Raise pages to include them.")
    check.notes.append("Links to other sites were not checked. A finding is measured in one browser (Chromium).")


@contextlib.contextmanager
def _careful(v: _Visit, where: str, check: Check) -> Iterator[None]:
    """A page that breaks the check, for example by moving on in the middle of it, costs that page only."""
    try:
        yield
    except Exception as e:
        check_stop()
        if v.ended or isinstance(e, OSError):
            raise
        if where in check.places:
            check.places.remove(where)
        check.notes.append(f"{where} was not fully checked: {clean(str(e).split(chr(10), maxsplit=1)[0], 200)}")


def _broken(status: int) -> bool:
    return status in (404, 410) or (status >= 500 and status not in BUSY)


def _broken_link(page: str, link: str, status: int) -> Finding:
    return Finding("broken link", "mistake", f"{_name(page)} desktop", f"the link to {_name(link)} answers {status}", _name(link))


def _links(context: Any, todo: list[str], linked: dict[str, str], start: str, check: Check) -> None:
    busy = 0  # refusals in a row
    pause = 0.0 if is_local(urlsplit(start).hostname or "") else 0.1
    check.untried += [_name(x) for x in todo[LINKS:]]
    for n, x in enumerate(todo[:LINKS]):
        check_stop()
        with contextlib.suppress(Exception):
            r = context.request.head(x, timeout=8000, max_redirects=0)
            for wait in (pause, 2, 5):  # some servers answer HEAD wrongly, and some ask a quick visitor to wait
                if r.status < 400 or (wait > 1 and r.status not in BUSY):
                    break
                time.sleep(wait)
                r = context.request.get(x, timeout=8000, max_redirects=0)
            if r.status in BUSY:
                check.untried.append(_name(x))
                busy += 1
                if busy < 3:
                    continue
                check.notes.append(f"The server asked to slow down (it answered {r.status}), so the other links were not tried.")
                check.untried += [_name(y) for y in todo[n + 1 : LINKS]]
                return
            busy = 0
            if _broken(r.status):
                check.findings.append(_broken_link(linked[x], x, r.status))
        time.sleep(pause)
    if busy:
        check.notes.append("The server was busy for some links, so nothing is known about them.")
    if len(todo) > LINKS:
        check.notes.append(f"{len(todo) - LINKS} links were not tried.")
