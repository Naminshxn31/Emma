"""
The sales inventory's program account (app/inventory_auth.py, 28 Nov 2026).

A fake Supabase stands in for both halves the server talks to -- Auth
(`/auth/v1/token`, password and refresh grants) and PostgREST
(`/rest/v1/<table>`, which checks the user JWT) -- behind a real httpx client
on a MockTransport, so the headers, query and body checked here are the ones
httpx really sends. Nothing reaches the network.

What is held: the account replaces the service-role key when all three
settings are set (and only then); the token is cached, refreshed before it
runs out, and a 401 signs in again once; a failure is the honest
"ขอตรวจสอบกับฝ่ายขาย", never the service key or the sample; the project scope,
the exclusions and `status=eq.available` still reach the server; and no
price, password or token is in a tool result or a log line.
"""
from __future__ import annotations

import json
import logging
import sys
import threading
import time
import types

import httpx
import pytest

from app import inventory_auth
from app.config import settings
from app.tools import units

URL = "https://inv.test"
EMAIL = "program@example.test"
PASSWORD = "Pw-test-9f3k2m7q"
PUBLISHABLE = "sb_publishable_test_key_0123"
SERVICE_KEY = "sb_secret_service_role_key_xyz"

ROW = {
    "id": 11, "unit_no": "A-203", "size_sqm": 33.72, "msize": 34.0, "view": "POOLABC",
    "side": None, "collection": "LAGOON", "unit_option": None,
    "base_price": 3690000.0, "promo_price": 3290000.0, "status": "available",
    "note": None, "updated_at": "2026-11-28T03:45:47.222261+00:00",
    "floors": {"floor_number": 2, "buildings": {"code": "A", "projects": {"slug": "embassy-world"}}},
    "unit_types": {"name": "1 Bedroom"},
}


def _row(no, status="available", price=3290000.0):
    r = json.loads(json.dumps(ROW))
    r.update(unit_no=no, status=status, promo_price=price, base_price=price + 400000)
    return r


class FakeSupabase:
    """Auth + PostgREST in one MockTransport handler."""

    def __init__(self, rows=None):
        self.rows = rows if rows is not None else [ROW, _row("A-801", "sold"), _row("B-305", "reserved")]
        self.requests: list[httpx.Request] = []
        self.grants: list[tuple[str, dict]] = []
        self.serial = 0
        self.valid: set[str] = set()
        self.refresh_tokens: set[str] = set()
        self.expires_in = 3600
        self.password_ok = True
        self.refresh_ok = True
        self.always_401 = False
        self.auth_delay = 0.0
        #: (grant, request) -> None | Response; may raise (a transport error) or move a clock
        self.auth_hook = None
        #: (request) -> None; runs before PostgREST answers (moves a clock)
        self.rest_hook = None

    # -- the token endpoint
    def _issue(self) -> dict:
        self.serial += 1
        access = f"eyJhbGciOi.user-token-{self.serial:04d}.sig"
        refresh = f"rt{self.serial:06d}abcd"
        self.valid.add(access)
        self.refresh_tokens.add(refresh)
        return {"access_token": access, "token_type": "bearer", "expires_in": self.expires_in,
                "expires_at": 1, "refresh_token": refresh, "user": {"email": EMAIL}}

    def expire_all(self):
        self.valid.clear()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/auth/v1/token":
            if self.auth_delay:
                time.sleep(self.auth_delay)
            grant = request.url.params.get("grant_type")
            body = json.loads(request.content)
            self.grants.append((grant, body))
            if self.auth_hook:
                hooked = self.auth_hook(grant, request)
                if hooked is not None:
                    return hooked
            if request.headers.get("apikey") != PUBLISHABLE:
                return httpx.Response(401, json={"message": "Invalid API key"})
            if grant == "password":
                if not self.password_ok or body != {"email": EMAIL, "password": PASSWORD}:
                    return httpx.Response(400, json={"code": 400, "error_code": "invalid_credentials",
                                                     "msg": "Invalid login credentials"})
                return httpx.Response(200, json=self._issue())
            if grant == "refresh_token":
                token = body.get("refresh_token")
                if not self.refresh_ok or token not in self.refresh_tokens:
                    return httpx.Response(400, json={"code": 400, "error_code": "refresh_token_not_found",
                                                     "msg": "Invalid Refresh Token"})
                self.refresh_tokens.discard(token)          # single use, as Supabase rotates them
                return httpx.Response(200, json=self._issue())
            return httpx.Response(400, json={"error_code": "unsupported_grant_type"})
        if request.url.path.startswith("/rest/v1/"):
            auth = request.headers.get("authorization", "")
            if request.headers.get("apikey") != PUBLISHABLE or not auth.startswith("Bearer "):
                return httpx.Response(401, json={"message": "No API key found in request"})
            if self.always_401 or auth[len("Bearer "):] not in self.valid:
                return httpx.Response(401, json={"code": "PGRST301", "message": "JWT expired"})
            if self.rest_hook:
                self.rest_hook(request)
            q = request.url.params
            rows = list(self.rows)
            if q.get("unit_no", "").startswith("eq."):
                rows = [r for r in rows if r["unit_no"] == q["unit_no"][3:]]
            if q.get("status", "").startswith("eq."):
                rows = [r for r in rows if r["status"] == q["status"][3:]]
            if q.get("promo_price", "").startswith("lte."):
                rows = [r for r in rows if r["promo_price"] <= float(q["promo_price"][4:])]
            headers = {"content-range": f"0-0/{len(self.rows)}"} if request.headers.get("prefer") else {}
            return httpx.Response(200, json=rows, headers=headers)
        return httpx.Response(404)

    def rest(self):
        return [r for r in self.requests if r.url.path.startswith("/rest/v1/")]


class Clock:
    def __init__(self):
        self.t = 10_000.0

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.t += s


@pytest.fixture
def server(monkeypatch):
    fake = FakeSupabase()
    monkeypatch.setattr(settings, "inventory_url", URL)
    monkeypatch.setattr(settings, "inventory_key", SERVICE_KEY)        # present, and must lose
    monkeypatch.setattr(settings, "inventory_email", EMAIL)
    monkeypatch.setattr(settings, "inventory_password", PASSWORD)
    monkeypatch.setattr(settings, "inventory_publishable_key", PUBLISHABLE)
    monkeypatch.setattr(inventory_auth, "_client", httpx.Client(transport=httpx.MockTransport(fake)))
    inventory_auth.reset()
    units.reset()
    yield fake
    inventory_auth.reset()
    units.reset()


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(inventory_auth, "time", c)
    return c


def _no_price(obj) -> bool:
    text = json.dumps(obj, ensure_ascii=False, default=str)
    return not any(k in text for k in ("price_thb", "base_price", "promo_price")) and not any(
        n in text.replace(",", "") for n in ("3290000", "3690000", "3690", "3290"))


# ---- which path, which headers -------------------------------------------------------

def test_the_account_replaces_the_service_key_and_signs_in_once(server):
    out = units.show_unit("A203")
    assert out["ok"] is True and out["unit"]["status"] == "available"
    assert [g for g, _ in server.grants] == ["password"]
    assert server.grants[0][1] == {"email": EMAIL, "password": PASSWORD}
    sign_in = server.requests[0]
    assert sign_in.method == "POST" and sign_in.headers["apikey"] == PUBLISHABLE
    rest = server.rest()[0]
    assert rest.headers["apikey"] == PUBLISHABLE
    assert rest.headers["authorization"] == "Bearer eyJhbGciOi.user-token-0001.sig"
    # the service-role key is in settings and goes nowhere
    assert not any(SERVICE_KEY in str(r.headers) or SERVICE_KEY in str(r.url) for r in server.requests)
    # the next reads reuse the token
    units.reset()
    units.show_unit("A801")
    units.find_units(max_price_thb=4_000_000)
    assert [g for g, _ in server.grants] == ["password"]
    assert {r.headers["authorization"] for r in server.rest()} == {"Bearer eyJhbGciOi.user-token-0001.sig"}


def test_every_read_keeps_scope_availability_and_the_budget_filter(server):
    units.find_units(max_price_thb=3_500_000)
    q = server.rest()[0].url.params
    assert q["floors.buildings.projects.slug"] == "eq.embassy-world"
    assert "floors!inner" in q["select"]
    assert q["status"] == "eq.available"
    assert q["promo_price"] == "lte.3500000"


def test_statuses_come_through_and_prices_stay_on_the_server(server):
    """The account can read base_price/promo_price (an RLS gap on the inventory
    side, 28 Nov). The tool results still carry none: the card is a field
    whitelist, the budget a server-side filter."""
    seen = {}
    for spoken in ("A203", "A801", "B305"):
        out = units.show_unit(spoken)
        seen[out["unit"]["room"]] = out["unit"]["status"]
        assert _no_price(out), spoken
    assert seen == {"A-203": "available", "A-801": "sold", "B-305": "reserved"}
    lst = units.find_units(max_price_thb=4_000_000)
    assert lst["ok"] and {u["status"] for u in lst["units"]} == {"available"}
    assert _no_price(lst)
    assert "ห้ามพูดหรือเดาราคา" in lst["instruction"]


def test_the_exclusions_still_apply_on_the_account_path(server):
    server.rows = [ROW, _row("C-727")]       # in the sales system, not in the drawings
    lst = units.find_units()
    assert [u["room"] for u in lst["units"]] == ["A-203"]
    assert units.show_unit("C727")["error"] == "unknown room"


def test_half_an_account_is_the_service_key_path_unchanged(monkeypatch, caplog):
    """Any of the three blank = exactly the old read: one GET with the service
    key, no sign-in. The boot line names what is missing, never a value."""
    monkeypatch.setattr(settings, "inventory_url", URL)
    monkeypatch.setattr(settings, "inventory_key", SERVICE_KEY)
    monkeypatch.setattr(settings, "inventory_email", EMAIL)
    monkeypatch.setattr(settings, "inventory_password", PASSWORD)
    monkeypatch.setattr(settings, "inventory_publishable_key", "")
    assert not inventory_auth.configured() and units.live_configured()
    calls = []

    class R:
        status_code = 200
        headers = {"content-range": "0-0/1082"}

        def raise_for_status(self):
            pass

        def json(self):
            return [ROW]

    fake = types.ModuleType("httpx")
    fake.get = lambda url, **kw: calls.append((url, kw)) or R()
    monkeypatch.setitem(sys.modules, "httpx", fake)
    monkeypatch.setattr(inventory_auth, "_client", None)
    units._live_get({"unit_no": "eq.A-203"})
    assert calls[0][1]["headers"] == {"apikey": SERVICE_KEY, "Authorization": f"Bearer {SERVICE_KEY}"}
    assert calls[0][1]["timeout"] == 8
    assert inventory_auth._client is None, "no client was even made"
    with caplog.at_level(logging.WARNING):
        ok, msg = units.live_probe()
    assert ok and "LIVE" in msg and "program account" not in msg
    assert "INVENTORY_SUPABASE_PUBLISHABLE_KEY" in caplog.text and PASSWORD not in caplog.text


def test_no_service_key_and_a_full_account_is_still_a_live_link(server, monkeypatch):
    monkeypatch.setattr(settings, "inventory_key", "")
    assert units.live_configured()
    assert units.show_unit("A203")["ok"] is True


# ---- the token's life ----------------------------------------------------------------

def test_the_token_is_refreshed_before_it_runs_out(server, clock):
    units.show_unit("A203")
    first = server.rest()[-1].headers["authorization"]
    clock.t += 3600 - 400                    # still valid, outside the refresh window
    units.reset()
    units.show_unit("A203")
    assert [g for g, _ in server.grants] == ["password"]
    clock.t += 200                           # inside the last REFRESH_MARGIN_S
    units.reset()
    out = units.show_unit("A203")
    assert out["ok"] is True
    assert [g for g, _ in server.grants] == ["password", "refresh_token"]
    assert server.grants[1][1] == {"refresh_token": "rt000001abcd"}
    assert server.rest()[-1].headers["authorization"] != first


def test_a_refused_refresh_falls_back_to_the_password(server, clock):
    units.show_unit("A203")
    server.refresh_ok = False
    server.expire_all()
    clock.t += 3600                          # past expiry
    units.reset()
    out = units.show_unit("A203")
    assert out["ok"] is True
    assert [g for g, _ in server.grants] == ["password", "refresh_token", "password"]


def test_a_failed_refresh_keeps_a_token_that_still_has_time(server, clock):
    units.show_unit("A203")
    server.refresh_ok = False
    clock.t += 3600 - 200                    # refresh window, token still valid
    units.reset()
    assert units.show_unit("A203")["ok"] is True
    assert [g for g, _ in server.grants] == ["password", "refresh_token"], "no password grant needed"
    units.reset()
    units.show_unit("A203")
    assert [g for g, _ in server.grants] == ["password", "refresh_token"], "a refused refresh is not retried"


def test_expiry_is_read_from_expires_in_on_the_monotonic_clock(server, clock):
    """Not the token's expires_at (the robot's wall clock runs on China time)."""
    server.expires_in = 120
    units.show_unit("A203")
    state = inventory_auth._state
    assert state["expires"] - clock.t == pytest.approx(110.0)        # 120 - EXPIRY_SLACK_S
    assert 0 < state["refresh_after"] - clock.t <= 110


def test_a_401_signs_in_again_once_and_reads(server):
    units.show_unit("A203")
    server.expire_all()                      # revoked / expired server-side, still "valid" here
    units.reset()
    out = units.show_unit("A801")
    assert out["ok"] is True and out["unit"]["status"] == "sold"
    codes = [r.url.path for r in server.requests]
    assert codes.count("/rest/v1/units") == 3, "first read, the 401, the retry"
    assert [g for g, _ in server.grants] == ["password", "refresh_token"]


def test_a_second_401_is_an_honest_failure_not_a_fallback(server, monkeypatch):
    monkeypatch.setattr(settings, "units_sample", True)      # armed, and ignored
    server.always_401 = True
    out = units.show_unit("A203")
    assert out["ok"] is False and out["error"] == "inventory unreachable"
    assert "unit" not in out and "ห้ามบอกสถานะหรือราคาจากความจำ" in out["instruction"]
    assert len(server.rest()) == 2, "retried once, not in a loop"
    assert not any(SERVICE_KEY in str(r.headers) for r in server.requests), "never the service key"


def test_a_wrong_password_is_said_and_not_asked_again_at_once(server, clock, caplog):
    server.password_ok = False
    with caplog.at_level(logging.DEBUG):
        out = units.show_unit("A203")
        assert out["ok"] is False and out["error"] == "inventory unreachable"
        units.find_units(max_price_thb=1_000_000)
        assert [g for g, _ in server.grants] == ["password"], "backed off: no second sign-in"
        assert server.rest() == []
        clock.t += inventory_auth.FAIL_BACKOFF_S + 1
        server.password_ok = True
        units.reset()
        assert units.show_unit("A203")["ok"] is True
    assert "invalid_credentials" in caplog.text
    assert PASSWORD not in caplog.text and EMAIL not in caplog.text


def test_the_boot_probe_signs_in_and_says_which_way(server, monkeypatch):
    ok, msg = units.live_probe()
    assert ok and "LIVE" in msg and "3 units" in msg and "program account" in msg
    assert server.rest()[0].headers["prefer"] == "count=exact"
    assert server.rest()[0].url.params["floors.buildings.projects.slug"] == "eq.embassy-world"
    inventory_auth.reset()
    server.password_ok = False
    ok, msg = units.live_probe()
    assert not ok and "SIGN-IN FAILED" in msg and "HTTP 400 invalid_credentials" in msg
    assert PASSWORD not in msg and EMAIL not in msg


def test_concurrent_tools_sign_in_once(server):
    server.auth_delay = 0.05
    errors = []

    def read():
        try:
            inventory_auth.headers()
        except Exception as exc:          # pragma: no cover -- reported below
            errors.append(exc)

    threads = [threading.Thread(target=read) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert not errors
    assert [g for g, _ in server.grants] == ["password"]


def test_waiting_on_another_tools_sign_in_is_bounded(server):
    """A tool must not sit past its budget behind another one's sign-in."""
    assert inventory_auth._lock.acquire(timeout=1)
    try:
        started = time.monotonic()
        with pytest.raises(inventory_auth.InventoryAuthError):
            inventory_auth.headers(budget_s=0.2)
        assert time.monotonic() - started < 1.5
    finally:
        inventory_auth._lock.release()
    assert server.grants == []


def test_every_network_call_has_a_timeout_inside_the_tool_budget(server):
    from app.tools import registry

    units.show_unit("A203")
    auth, rest = server.requests[0], server.rest()[0]
    # httpx's timeout is per phase: the phases together fit the request's own cap,
    # and a read waits at most READ_GAP_S for the next bytes
    assert 0 < sum(auth.extensions["timeout"].values()) <= inventory_auth.SIGN_IN_TIMEOUT_S + 1e-6
    assert 0 < sum(rest.extensions["timeout"].values()) <= 8 + 1e-6
    assert rest.extensions["timeout"]["read"] <= inventory_auth.READ_GAP_S
    assert inventory_auth.BUDGET_S < registry.TOOL_TIMEOUT_S
    # one tool call's reads end by CALL_BUDGET_S, + one read gap, + room to answer
    assert inventory_auth.CALL_BUDGET_S + inventory_auth.READ_GAP_S + 1.0 <= registry.TOOL_TIMEOUT_S
    # and the tools run off the voice loop (a worker thread, app/tool_io.run_blocking)
    from app.tools import load_tools

    load_tools()
    for name in ("show_unit", "find_units", "show_plan", "compare_unit_types", "show_room_type"):
        assert registry._REGISTRY[name].blocking is True, name


def test_no_password_or_token_in_any_log_line_or_result(server, clock, caplog):
    with caplog.at_level(logging.DEBUG):
        results = [units.show_unit("A203")]
        clock.t += 3600 - 100                     # refresh
        units.reset()
        results.append(units.show_unit("A801"))
        server.expire_all()                       # 401 -> again
        units.reset()
        results.append(units.find_units(max_price_thb=4_000_000))
        results.append(units.live_probe())
    tokens = server.valid | server.refresh_tokens | {
        f"eyJhbGciOi.user-token-{i:04d}.sig" for i in range(1, server.serial + 1)}
    text = caplog.text + json.dumps(results, ensure_ascii=False, default=str)
    for secret in [PASSWORD, SERVICE_KEY, *tokens]:
        assert secret not in text
    assert "rt000001abcd" not in text
    assert "inventory account: signed in" in caplog.text     # it does say what it did
    assert PASSWORD not in repr(settings), "the password field is repr=False"


def test_the_suite_never_signs_in_by_itself():
    """conftest pins the three settings blank: this PC's .env has the account."""
    assert not inventory_auth.configured()
    assert settings.inventory_email == settings.inventory_password == settings.inventory_publishable_key == ""


# ---- review 28 Nov: only a refusal is a failure; nothing waits past the call ----------

@pytest.fixture
def in_tool_call(clock):
    """Inside a blocking tool call that began now (app/tool_io.run_blocking sets this)."""
    from app import tool_io

    token = tool_io._started.set(clock.t)
    yield clock
    tool_io._started.reset(token)


def test_no_time_left_is_not_a_failed_sign_in(server, clock):
    """Reproduced by review: a 401 late in the call, a refresh that times out, and
    the password grant left with no time. Before: the timeout dropped the refresh
    token and "no time left" started the backoff, so the next guest was refused at
    once ("sign-in failed 0 s ago") with no request. Now the next call refreshes."""
    from app import tool_io

    units.show_unit("A203")                                  # token 1, outside any call
    server.expire_all()

    def slow_refresh(grant, request):
        if grant == "refresh_token":
            clock.t += inventory_auth.CALL_BUDGET_S - 0.2   # the refresh ate the call's time...
            raise httpx.ReadTimeout("timed out", request=request)   # ...and timed out

    server.auth_hook = slow_refresh
    token = tool_io._started.set(clock.t)
    try:
        units.reset()
        out = units.show_unit("A801")
    finally:
        tool_io._started.reset(token)
    assert out["ok"] is False and out["error"] == "inventory unreachable"
    assert [g for g, _ in server.grants] == ["password", "refresh_token"], "the starved password grant was never sent"
    assert inventory_auth._state["failed_at"] is None, "not a failed sign-in"
    assert inventory_auth._state["refresh"], "a timeout is not Supabase refusing the refresh token"

    server.auth_hook = None                                  # the next guest, the network fine again
    units.reset()
    again = units.show_unit("A801")
    assert again["ok"] is True and again["unit"]["status"] == "sold"
    assert [g for g, _ in server.grants] == ["password", "refresh_token", "refresh_token"]


def test_a_5xx_from_auth_is_not_a_refusal(server, clock):
    server.auth_hook = lambda grant, request: httpx.Response(503, json={"msg": "upstream down"})
    assert units.show_unit("A203")["ok"] is False
    assert units.show_unit("A801")["ok"] is False
    assert [g for g, _ in server.grants] == ["password", "password"], "no backoff: asked again"
    assert inventory_auth._state["failed_at"] is None


def test_a_refused_refresh_token_is_dropped_but_a_timed_out_one_kept(server, clock):
    units.show_unit("A203")
    clock.t += 3600 - 200                                    # refresh window
    server.auth_hook = lambda grant, request: (_ for _ in ()).throw(
        httpx.ConnectTimeout("timed out", request=request))
    units.reset()
    assert units.show_unit("A203")["ok"] is True             # the old token still had time
    assert inventory_auth._state["refresh"] == "rt000001abcd"
    server.auth_hook = None
    server.refresh_ok = False                                # now Supabase says no
    units.reset()
    assert units.show_unit("A203")["ok"] is True
    assert inventory_auth._state["refresh"] is None


def test_invalidate_never_waits_on_a_sign_in_in_progress():
    """Review: two 401s at once -- one tool re-signs in holding the lock (~10 s),
    the other waited here after its own read: ~19 s, past the 15 s ceiling.
    Busy lock = someone is signing in again already: skip."""
    inventory_auth._state.update(access="eyJhbGciOi.user-token-0007.sig", expires=time.monotonic() + 999)
    assert inventory_auth._lock.acquire(timeout=1)
    try:
        started = time.monotonic()
        inventory_auth.invalidate("Bearer eyJhbGciOi.user-token-0007.sig", time.monotonic() + 0.2)
        assert time.monotonic() - started < 1.0
    finally:
        inventory_auth._lock.release()
    assert inventory_auth._state["access"] == "eyJhbGciOi.user-token-0007.sig", "skipped, not waited"
    inventory_auth.invalidate("Bearer eyJhbGciOi.user-token-0007.sig", time.monotonic() + 0.2)
    assert inventory_auth._state["access"] is None, "free lock: forgotten as before"


def test_find_units_two_reads_share_one_deadline(server, in_tool_call):
    """The second read of a full budget page (units.py) gets what is left of the
    call, not a fresh budget -- and its failure is the first page, not a bare
    "tool unavailable" from the registry."""
    clock = in_tool_call
    server.rows = [_row(f"A-{300 + i}", price=2_000_000.0 + i * 1000) for i in range(48)]
    inventory_auth._state.update(access="eyJhbGciOi.user-token-0099.sig", expires=clock.t + 3000,
                                 refresh_after=clock.t + 3000)
    server.valid.add("eyJhbGciOi.user-token-0099.sig")
    server.rest_hook = lambda request: setattr(clock, "t", clock.t + 7.0)      # each read takes 7 s
    out = units.find_units(max_price_thb=4_000_000)
    first, second = server.rest()
    left = inventory_auth.CALL_BUDGET_S - 7.0
    assert sum(second.extensions["timeout"].values()) <= left + 1e-6, "cut from what the call has left"
    assert out["ok"] is True and out["capped"] is True and out["count"] == 8, "the first page answers"
    assert all(u["status"] == "available" for u in out["units"])


def test_no_request_is_sent_once_the_call_is_out_of_time(server, in_tool_call):
    clock = in_tool_call
    server.rows = [_row(f"A-{300 + i}", price=2_000_000.0 + i * 1000) for i in range(48)]
    inventory_auth._state.update(access="eyJhbGciOi.user-token-0099.sig", expires=clock.t + 3000,
                                 refresh_after=clock.t + 3000)
    server.valid.add("eyJhbGciOi.user-token-0099.sig")
    clock.t += 3.0                                           # 3 s of this call already spent
    server.rest_hook = lambda request: setattr(clock, "t", clock.t + inventory_auth.CALL_BUDGET_S - 3.3)
    out = units.find_units(max_price_thb=4_000_000)
    assert len(server.rest()) == 1, "the second read was not sent (0.3 s left)"
    assert out["ok"] is True
    # and a single slow answer is cut at its deadline, not read to the end (a new call)
    from app import tool_io

    token = tool_io._started.set(clock.t)
    try:
        server.rest_hook = lambda request: setattr(clock, "t", clock.t + 20.0)
        units.reset()
        late = units.show_unit("A300")
    finally:
        tool_io._started.reset(token)
    assert late["ok"] is False and late["error"] == "inventory unreachable"
    assert len(server.rest()) == 2


def test_the_tool_calls_start_reaches_the_worker_thread():
    import asyncio

    from app import tool_io

    assert tool_io.call_started() is None
    seen = asyncio.run(tool_io.run_blocking(tool_io.call_started))
    assert isinstance(seen, float)
    assert tool_io.call_started() is None, "reset after the call"
