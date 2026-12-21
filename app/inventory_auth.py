"""
The sales inventory's program account (condo-inventory Supabase, 28 Nov 2026).

Until this, Emma read the inventory with the SERVICE-ROLE key: it bypasses RLS,
could write any row, and rode to the robot's .env with every `secrets`. The
inventory side then made a least-privilege account for programs (role
"customer"): it signs in with an email and a password (Supabase Auth, password
grant) and PostgREST reads its user JWT under RLS -- every project's units and
their statuses, no way to change one. With INVENTORY_SUPABASE_EMAIL /
_PASSWORD / _PUBLISHABLE_KEY all set, every live read goes through here
(`get`), and the service key is not used (scripts/robot_server.py then keeps
it off the robot). Any of the three missing = app/tools/units.py's service-key
path, byte for byte as before.

What this module promises, and why:

* **One token per process, behind a lock.** Tools run in worker threads
  (app/tool_io.run_blocking), the voice loop never waits on this; two tools at
  once must not sign in twice. Every wait on the lock has a timeout.
* **Refreshed before it runs out.** The token lasts an hour. In its last
  REFRESH_MARGIN_S the next read refreshes it (refresh grant). A refresh that
  fails while the old token still has time keeps the old token.
* **Only a refusal counts as a failure.** Supabase answering 4xx drops the
  refresh token (refresh grant) or starts FAIL_BACKOFF_S (password grant: a
  wrong password must not cost every guest seconds of silence before the same
  honest answer). A timeout, a 5xx, or a request never sent for lack of time
  (InventoryBudgetError) changes nothing: the next guest's call tries again
  with the refresh token still in hand. (Review 28 Nov: a refresh that timed
  out after a 401 dropped the refresh token, the password grant then had no
  time left, and that "failure" refused the next guest at once without asking.)
* **Expiry from `expires_in` on the monotonic clock**, never the token's
  `expires_at`: the robot's wall clock runs on China time and has been wrong.
* **401 = sign in again, once.** PostgREST answers 401 for an expired or
  revoked JWT; `get` forgets the token and retries a single time if the
  budget allows. Anything else (403, 5xx) is the caller's honest "ขอตรวจสอบ
  กับฝ่ายขาย" -- never a fall back to the service key or to the sample.
* **One deadline per tool call.** Inside a tool call (app/tool_io.call_started)
  every read and sign-in of that call ends by CALL_BUDGET_S after the call
  began -- find_units' second read shares the first one's clock. httpx's
  `timeout=` is per phase, not a total, so each request's phases are cut from
  the time left (`_phases`) and its body is streamed with the deadline checked
  between chunks: a request can outlast the deadline by at most one READ_GAP_S
  wait for bytes, so a call ends within CALL_BUDGET_S + READ_GAP_S, under the
  registry's 15 s ceiling. Outside a tool call (boot probe, the price tap) each
  `get` has BUDGET_S of its own.
* **No secret in any log or exception.** Messages carry the grant, the HTTP
  status and Supabase's `error_code` (a short slug), nothing else: not the
  password, not a token, not the response body.

Known and accepted (inventory side, 28 Nov): this account CAN read
base_price/promo_price -- an RLS gap shared by every customer account. Prices
still never leave this server: app/runtime_policy.py builds each card from a
field whitelist that has no price unless UNITS_SHOW_PRICE, and find_units uses
the price as a server-side filter only.
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import time

from app.config import settings

logger = logging.getLogger("condo_voice.inventory_auth")

#: One sign-in or refresh request, at most.
SIGN_IN_TIMEOUT_S = 5.0
#: One `get` outside a tool call, sign-in included.
BUDGET_S = 12.0
#: Everything one tool call reads, sign-ins included, from the call's start.
#: + READ_GAP_S stays under registry.TOOL_TIMEOUT_S (15 s; the units tools are
#: not paced) with room for the tool to build its answer -- a test holds it.
CALL_BUDGET_S = 10.5
#: Longest wait for the next bytes of an answer (httpx's read timeout is per
#: socket read): the most a request can run past its deadline.
READ_GAP_S = 3.0
#: Below this much time left, a request is not sent at all.
MIN_SEND_S = 0.5
#: An answer bigger than this is not an inventory page (1,000 rows ~ 0.4 MB).
MAX_BODY_BYTES = 16 * 1024 * 1024
#: Refresh this long before the token runs out (at most half its life).
REFRESH_MARGIN_S = 300.0
#: Treat the token as expired this long before Supabase does (latency).
EXPIRY_SLACK_S = 10.0
#: After Supabase refused a sign-in, refuse at once for this long.
FAIL_BACKOFF_S = 20.0

_TOKEN_SHAPE = re.compile(r"[A-Za-z0-9._~+/=-]{16,8192}\Z")
#: Supabase refresh tokens are short opaque strings (12 characters, measured 28 Nov) --
#: the access token's 16-character floor once rejected every one, and no refresh ever ran.
_REFRESH_SHAPE = re.compile(r"[A-Za-z0-9._~+/=-]{8,4096}\Z")
_ERROR_CODE = re.compile(r"[a-z0-9_]{1,64}\Z")


class InventoryAuthError(RuntimeError):
    """Signing in failed. The message holds no secret (see the module doc)."""


class InventoryBudgetError(InventoryAuthError):
    """Not enough of the deadline left -- nothing (more) was asked. Not a failure
    of the account: no backoff, the refresh token stays."""


class InventoryRefusedError(InventoryAuthError):
    """Supabase answered the grant with a 4xx: the one real "no"."""


_lock = threading.Lock()
_client_lock = threading.Lock()
_client = None
_state: dict = {}


def _fresh_state() -> dict:
    return {"fingerprint": None, "access": None, "refresh": None,
            "refresh_after": 0.0, "expires": 0.0, "failed_at": None, "failed_why": ""}


_state.update(_fresh_state())


def configured() -> bool:
    """All four set: the URL and the account's three. Anything less is the
    service-key path (units.live_configured decides whether there is a link)."""
    return bool(settings.inventory_url and settings.inventory_email
                and settings.inventory_password and settings.inventory_publishable_key)


def missing() -> list[str]:
    """The account settings that are blank, by .env name -- for the boot line
    when some but not all are set. Names only, never a value."""
    names = (("INVENTORY_SUPABASE_EMAIL", settings.inventory_email),
             ("INVENTORY_SUPABASE_PASSWORD", settings.inventory_password),
             ("INVENTORY_SUPABASE_PUBLISHABLE_KEY", settings.inventory_publishable_key))
    return [name for name, value in names if not value]


def reset() -> None:
    """Forget the token (tests; a settings change does this by itself)."""
    with _lock:
        _state.clear()
        _state.update(_fresh_state())


def _fingerprint() -> str:
    # A digest, so the password itself is never kept a second time here.
    material = "\0".join((settings.inventory_url, settings.inventory_email,
                          settings.inventory_password, settings.inventory_publishable_key))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _http():
    """The process's own client: keep-alive saves the TLS handshake on the
    robot's Wi-Fi between a guest's questions. Tests put a MockTransport one
    in `_client`."""
    global _client
    with _client_lock:
        if _client is None:
            import httpx

            _client = httpx.Client(follow_redirects=False)
        return _client


def _end(budget_s: float) -> float:
    """The deadline for work starting now: its own budget, and never past the
    current tool call's (app/tool_io.call_started)."""
    from app import tool_io

    end = time.monotonic() + budget_s
    started = tool_io.call_started()
    return end if started is None else min(end, started + CALL_BUDGET_S)


def _phases(t: float):
    """httpx timeouts for a request that has `t` seconds: the phases are cut
    from `t` (they add up to it), the read is a gap between bytes."""
    import httpx

    pool = min(0.5, t * 0.1)
    write = min(1.0, t * 0.1)
    connect = min(3.0, t * 0.3)
    read = max(0.2, min(READ_GAP_S, t - pool - write - connect))
    return httpx.Timeout(connect=connect, read=read, write=write, pool=pool)


def _request(method: str, url: str, *, end: float, cap: float, **kw):
    """One request that ends by `end` (+ at most one READ_GAP_S wait): never
    sent with less than MIN_SEND_S left, body streamed with the deadline
    checked between chunks, returned fully read."""
    import httpx

    t = min(cap, end - time.monotonic())
    if t < MIN_SEND_S:
        raise InventoryBudgetError("no time left for the request")
    stop = time.monotonic() + t
    with _http().stream(method, url, timeout=_phases(t), **kw) as live:
        body = bytearray()
        for chunk in live.iter_bytes():           # decoded (gzip off), so the size cap is real
            body += chunk
            if len(body) > MAX_BODY_BYTES:
                raise InventoryAuthError("answer larger than any inventory page")
            if time.monotonic() > stop:
                raise InventoryBudgetError("answer still arriving at the deadline")
        # The body is decoded already: its encoding/length headers no longer describe it.
        kept = [(k, v) for k, v in live.headers.multi_items()
                if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")]
        return httpx.Response(live.status_code, headers=kept, content=bytes(body),
                              request=live.request)


def _error_code(response) -> str:
    try:
        data = response.json()
    except Exception:
        return ""
    if not isinstance(data, dict):
        return ""
    code = data.get("error_code") or data.get("error") or ""
    return code if isinstance(code, str) and _ERROR_CODE.fullmatch(code) else ""


def _grant(grant: str, body: dict, end: float) -> None:
    """One token request; on success the state holds the new token. Caller holds _lock."""
    issued = time.monotonic()
    try:
        r = _request("POST", f"{settings.inventory_url}/auth/v1/token", end=end,
                     cap=SIGN_IN_TIMEOUT_S, params={"grant_type": grant}, json=body,
                     headers={"apikey": settings.inventory_publishable_key})
    except InventoryAuthError as exc:
        raise type(exc)(f"{grant} grant: {exc}") from None
    except Exception as exc:
        # The exception's own text is the transport's (host, timeout) -- no body, no header.
        raise InventoryAuthError(f"{grant} grant: {type(exc).__name__}") from None
    if r.status_code != 200:
        code = _error_code(r)
        error = InventoryRefusedError if 400 <= r.status_code < 500 else InventoryAuthError
        raise error(f"{grant} grant refused: HTTP {r.status_code}" + (f" {code}" if code else ""))
    try:
        data = r.json()
        access = data["access_token"]
        life = float(data["expires_in"])
    except Exception:
        raise InventoryAuthError(f"{grant} grant: unreadable answer") from None
    refresh = data.get("refresh_token")
    if not (isinstance(access, str) and _TOKEN_SHAPE.fullmatch(access)) or not 0 < life <= 86400:
        raise InventoryAuthError(f"{grant} grant: unexpected token shape")
    usable = max(life - EXPIRY_SLACK_S, life / 2)
    _state.update(access=access,
                  refresh=refresh if isinstance(refresh, str) and _REFRESH_SHAPE.fullmatch(refresh) else None,
                  expires=issued + usable,
                  refresh_after=issued + max(usable - REFRESH_MARGIN_S, usable / 2),
                  failed_at=None, failed_why="")
    logger.info("inventory account: %s (token good for %d s)",
                "signed in" if grant == "password" else "token refreshed", int(usable))


def headers(budget_s: float = SIGN_IN_TIMEOUT_S * 2) -> dict[str, str]:
    """`apikey` + `Authorization: Bearer <user token>` for one PostgREST read,
    signing in or refreshing first when needed. Raises InventoryAuthError."""
    return _headers(_end(budget_s))


def _headers(end: float) -> dict[str, str]:
    if not configured():
        raise InventoryAuthError("program account not configured")
    # Bounded even while another tool's sign-in holds the lock.
    if not _lock.acquire(timeout=max(0.05, end - time.monotonic())):
        raise InventoryBudgetError("sign-in still running in another tool")
    try:
        return _headers_locked(end)
    finally:
        _lock.release()


def _headers_locked(end: float) -> dict[str, str]:
    """_headers() with _lock held."""
    fp = _fingerprint()
    if _state["fingerprint"] != fp:
        _state.clear()
        _state.update(_fresh_state(), fingerprint=fp)
    now = time.monotonic()
    valid = _state["access"] is not None and now < _state["expires"]
    if not (valid and now < _state["refresh_after"]) and _state["refresh"]:
        try:
            _grant("refresh_token", {"refresh_token": _state["refresh"]}, end)
        except InventoryRefusedError as exc:
            # Supabase said no: single use, a refused one stays refused.
            logger.warning("inventory account: %s", exc)
            _state["refresh"] = None
        except InventoryAuthError as exc:
            # Timed out, 5xx, or never sent: the token may still be good.
            logger.warning("inventory account: %s (refresh token kept)", exc)
    # The old token, if it still has time, is what this hands out.
    now = time.monotonic()
    if not (_state["access"] is not None and now < _state["expires"]):
        failed = _state["failed_at"]
        if failed is not None and now - failed < FAIL_BACKOFF_S:
            raise InventoryAuthError("sign-in refused %d s ago (%s)"
                                     % (now - failed, _state["failed_why"]))
        try:
            _grant("password", {"email": settings.inventory_email,
                                "password": settings.inventory_password}, end)
        except InventoryRefusedError as exc:
            _state.update(access=None, failed_at=time.monotonic(), failed_why=str(exc))
            logger.warning("inventory account: %s", exc)
            raise
        except InventoryAuthError as exc:
            logger.warning("inventory account: %s", exc)
            raise
    return _auth()


def _auth() -> dict[str, str]:
    return {"apikey": settings.inventory_publishable_key,
            "Authorization": f"Bearer {_state['access']}"}


def invalidate(authorization: str, end: float | None = None) -> None:
    """PostgREST refused this token (401): forget it if it is still the one
    held. The refresh token stays: it can mint a new one without the password.
    Lock busy = another tool is signing in again already: skip, do not wait
    (review 28 Nov: two 401s at once, the second waited ~10 s here on top of
    its own read -- past the 15 s tool ceiling)."""
    wait = SIGN_IN_TIMEOUT_S if end is None else end - time.monotonic()
    if not _lock.acquire(timeout=max(0.0, wait)):
        logger.info("inventory account: token refused while another tool signs in -- skipped")
        return
    try:
        if _state["access"] is not None and authorization == f"Bearer {_state['access']}":
            _state.update(access=None, expires=0.0, refresh_after=0.0)
    finally:
        _lock.release()


def get(url: str, params: dict, *, extra_headers: dict | None = None,
        timeout: float = 8.0, budget_s: float = BUDGET_S):
    """One PostgREST GET as the program account; returns the fully read httpx
    response (the caller raises for status). A 401 signs in again and retries
    once. Ends by the tool call's deadline (module doc)."""
    end = _end(budget_s)
    for attempt in (1, 2):
        auth = _headers(end)
        r = _request("GET", url, end=end, cap=timeout, params=params,
                     headers={**auth, **(extra_headers or {})})
        if r.status_code == 401 and attempt == 1 and end - time.monotonic() >= 3.0:
            logger.info("inventory account: token refused (401) -- signing in again")
            invalidate(auth["Authorization"], end)
            continue
        return r
    return r  # pragma: no cover -- the loop returns
