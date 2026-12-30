"""The Claude connector end to end: discovery, client registration, the
OAuth code flow with PKCE, the MCP endpoint, refresh rotation, disconnect."""

import base64
import hashlib
import json
import re
import secrets
from datetime import date, timedelta
from html import unescape
from urllib.parse import parse_qs, urlsplit

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from oauth2_provider.models import Grant, RefreshToken

from travel import mcp_auth
from travel.models import Visibility

from .factories import make_place, make_stay, make_user, share
from .pages import props

CLAUDE = "https://claude.ai/api/mcp/auth_callback"
MCP_HEADERS = {"HTTP_ACCEPT": "application/json, text/event-stream"}


def pkce():
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


class ConnectorFlow(TestCase):
    """What Claude does, step by step."""

    def setUp(self):
        self.jody = make_user("jody", "pw-jody-123")
        self.eve = make_user("eve")
        make_stay(self.jody.person, title="Forum", visibility=Visibility.FRIENDS)
        make_stay(
            self.eve.person,
            make_place("Lisbon", 38.72, -9.14, "PT"),
            start=date(2027, 1, 18),
            end=date(2027, 1, 25),
            title="Secret retreat",
            visibility=Visibility.FRIENDS,
        )
        share(self.eve, self.jody, level="location")

    # --- helpers -----------------------------------------------------------

    def register(self, redirect_uris=(CLAUDE,)):
        return self.client.post(
            "/o/register/",
            json.dumps(
                {
                    "client_name": "Claude",
                    "redirect_uris": list(redirect_uris),
                    "grant_types": ["authorization_code", "refresh_token"],
                    "token_endpoint_auth_method": "none",
                }
            ),
            content_type="application/json",
        )

    def authorize(self, client_id, scope="read", grant=None):
        verifier, challenge = pkce()
        self.client.login(username="jody", password="pw-jody-123")
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": CLAUDE,
            "scope": scope,
            "state": "xyz",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "resource": "http://testserver/mcp",
        }
        page = self.client.get("/o/authorize/", params)
        self.assertContains(page, "Let Claude use Vagemo?")
        form = {k: v for k, v in page.context["form"].initial.items() if v is not None}
        self.consent_page = page
        if grant is not None:
            form["scope"] = grant  # what the page's hidden scope field posts
        done = self.client.post("/o/authorize/", {**form, "allow": "Authorize"})
        self.client.logout()
        self.assertEqual(done.status_code, 302)
        query = parse_qs(urlsplit(done["Location"]).query)
        self.assertEqual(query["state"], ["xyz"])
        self.assertIn("iss", query)
        return query["code"][0], verifier

    def token(self, **data):
        return self.client.post("/o/token/", data)

    def connect(self, scope="read", grant=None):
        client_id = self.register().json()["client_id"]
        code, verifier = self.authorize(client_id, scope, grant)
        tokens = self.token(
            grant_type="authorization_code",
            code=code,
            redirect_uri=CLAUDE,
            client_id=client_id,
            code_verifier=verifier,
            resource="http://testserver/mcp",
        ).json()
        return client_id, tokens

    def rpc(self, token, method, params=None, id_=1, **headers):
        body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if id_ is not None:
            body["id"] = id_
        return self.client.post(
            "/mcp",
            json.dumps(body),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
            **MCP_HEADERS,
            **headers,
        )

    # --- the flow ----------------------------------------------------------

    def test_budget_is_opt_in(self):
        _, tokens = self.connect("read write budget", grant="read write")
        page = self.consent_page.content.decode()
        self.assertIn('name="scope" value="read write"', page)
        self.assertIn("bookings, budgets and spending", page)
        self.assertEqual(tokens["scope"], "read write")
        names = [
            t["name"]
            for t in self.rpc(tokens["access_token"], "tools/list").json()["result"]["tools"]
        ]
        self.assertNotIn("add_booking", names)
        _, tokens = self.connect("read write budget", grant="read write budget")
        self.assertEqual(set(tokens["scope"].split()), {"read", "write", "budget"})
        names = [
            t["name"]
            for t in self.rpc(tokens["access_token"], "tools/list").json()["result"]["tools"]
        ]
        self.assertIn("add_booking", names)

    def test_ticking_the_box_is_enough_to_grant_the_budget(self):
        """What a browser posts: the page's own inputs, with the box ticked or not."""
        client_id = self.register().json()["client_id"]
        self.authorize(client_id, "read write budget")
        page = self.consent_page.content.decode()
        inputs = re.findall(r'<input type="(hidden|checkbox)" name="(\w+)" value="([^"]*)"', page)
        self.assertIn(("checkbox", "also", "budget"), inputs)
        self.client.login(username="jody", password="pw-jody-123")
        for ticked, granted in ((False, "read write"), (True, "read write budget")):
            form = {n: unescape(v) for kind, n, v in inputs if kind == "hidden" or ticked}
            done = self.client.post("/o/authorize/", {**form, "allow": "Authorize"})
            code = parse_qs(urlsplit(done["Location"]).query)["code"][0]
            self.assertEqual(Grant.objects.get(code=code).scope, granted)

    def test_a_box_that_is_not_on_the_page_grants_nothing(self):
        client_id = self.register().json()["client_id"]
        self.authorize(client_id, "read")
        self.client.login(username="jody", password="pw-jody-123")
        form = {k: v for k, v in self.consent_page.context["form"].initial.items() if v}
        done = self.client.post(
            "/o/authorize/", {**form, "also": ["office", "made-up"], "allow": "Authorize"}
        )
        code = parse_qs(urlsplit(done["Location"]).query)["code"][0]
        self.assertEqual(Grant.objects.get(code=code).scope, "read")

    def test_discovery(self):
        r = self.client.post("/mcp", "{}", content_type="application/json", **MCP_HEADERS)
        self.assertEqual(r.status_code, 401)
        prm_url = "http://testserver/.well-known/oauth-protected-resource/mcp"
        self.assertIn(f'resource_metadata="{prm_url}"', r["WWW-Authenticate"])

        prm = self.client.get(prm_url).json()
        self.assertEqual(prm["resource"], "http://testserver/mcp")
        self.assertEqual(prm["authorization_servers"], ["http://testserver"])
        self.assertEqual(prm["scopes_supported"], ["budget", "office", "read", "write"])

        meta = self.client.get("/.well-known/oauth-authorization-server").json()
        self.assertEqual(meta["issuer"], "http://testserver")
        self.assertEqual(meta["authorization_endpoint"], "http://testserver/o/authorize/")
        self.assertEqual(meta["token_endpoint"], "http://testserver/o/token/")
        self.assertEqual(meta["registration_endpoint"], "http://testserver/o/register/")
        self.assertEqual(meta["code_challenge_methods_supported"], ["S256"])
        self.assertEqual(meta["response_types_supported"], ["code"])
        self.assertIn("none", meta["token_endpoint_auth_methods_supported"])

    def test_registration_only_for_allowed_redirects(self):
        r = self.register()
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["token_endpoint_auth_method"], "none")
        self.assertNotIn("client_secret", r.json())
        self.assertEqual(self.register(["http://127.0.0.1:33418/callback"]).status_code, 201)
        self.assertEqual(self.register(["https://evil.example/callback"]).status_code, 401)
        self.assertEqual(self.register([CLAUDE, "https://evil.example/cb"]).status_code, 401)
        self.assertEqual(self.register([]).status_code, 401)

    def test_other_assistants_published_callbacks(self):
        for uri in (
            "https://chatgpt.com/connector_platform_oauth_redirect",
            "https://chatgpt.com/connector/oauth/abc_123-XYZ",
            "https://vscode.dev/redirect",
        ):
            self.assertEqual(self.register([uri]).status_code, 201, uri)
        for uri in (
            "https://chatgpt.com/connector/oauth/",
            "https://chatgpt.com/connector/oauth/abc/../../evil",
            "https://chatgpt.com/connector/oauth/abc?next=https://evil.example",
            "https://chatgpt.com.evil.example/connector/oauth/abc",
            "https://chatgpt.com/other",
            "https://vscode.dev/redirect/x",
        ):
            self.assertEqual(self.register([uri]).status_code, 401, uri)

    def test_pkce_is_required(self):
        client_id = self.register().json()["client_id"]
        self.client.login(username="jody", password="pw-jody-123")
        r = self.client.get(
            "/o/authorize/",
            {"response_type": "code", "client_id": client_id, "redirect_uri": CLAUDE},
        )
        self.assertNotIn("code=", r.get("Location", ""))

    def test_full_flow_and_tools(self):
        client_id, tokens = self.connect()
        access = tokens["access_token"]
        self.assertIn("refresh_token", tokens)
        self.assertEqual(tokens["scope"], "read")

        init = self.rpc(
            access,
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        ).json()["result"]
        self.assertEqual(init["protocolVersion"], "2025-06-18")
        self.assertIn("tools", init["capabilities"])

        r = self.rpc(access, "notifications/initialized", id_=None)
        self.assertEqual(r.status_code, 202)

        tools = self.rpc(access, "tools/list").json()["result"]["tools"]
        self.assertIn("get_overview", [t["name"] for t in tools])

        result = self.rpc(
            access,
            "tools/call",
            {"name": "get_overview", "arguments": {"start": "2027-01-01", "end": "2027-01-31"}},
            HTTP_MCP_PROTOCOL_VERSION="2025-06-18",
        ).json()["result"]
        data = result["structuredContent"]
        self.assertEqual(json.loads(result["content"][0]["text"]), data)
        titles = {s["title"] for s in data["stays"]}
        # Eve shares location only: her city, not her title.
        self.assertEqual(titles, {"Forum", "Lisbon, PT"})
        self.assertNotIn("Secret retreat", json.dumps(result))

    def test_bad_arguments_and_unknown_things(self):
        _, tokens = self.connect()
        access = tokens["access_token"]
        err = self.rpc(
            access, "tools/call", {"name": "get_overview", "arguments": {"start": "soon"}}
        ).json()["error"]
        self.assertEqual(err["code"], -32602)
        err = self.rpc(access, "tools/call", {"name": "delete_everything"}).json()["error"]
        self.assertEqual(err["code"], -32602)
        self.assertEqual(self.rpc(access, "resources/list").json()["error"]["code"], -32601)
        self.assertEqual(self.rpc(access, "ping").json()["result"], {})

    def test_transport_rules(self):
        _, tokens = self.connect()
        access = tokens["access_token"]
        auth = {"HTTP_AUTHORIZATION": f"Bearer {access}"}
        self.assertEqual(self.client.get("/mcp", **auth).status_code, 405)
        r = self.rpc(access, "ping", HTTP_ORIGIN="https://evil.example")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.rpc(access, "ping", HTTP_ORIGIN="https://claude.ai").status_code, 200)
        r = self.rpc(access, "ping", HTTP_MCP_PROTOCOL_VERSION="2026-07-28")
        self.assertEqual(r.status_code, 400)
        self.assertIn("2025-11-25", r.json()["error"]["data"]["supported"])
        r = self.client.post("/mcp", "{nope", content_type="application/json", **auth)
        self.assertEqual(r.json()["error"]["code"], -32700)
        batch = [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
        ]
        r = self.client.post("/mcp", json.dumps(batch), content_type="application/json", **auth)
        self.assertEqual(len(r.json()), 1)
        # A batch has an end, and each call in it counts towards the hour.
        many = [{"jsonrpc": "2.0", "id": n, "method": "ping"} for n in range(21)]
        r = self.client.post("/mcp", json.dumps(many), content_type="application/json", **auth)
        self.assertEqual(r.status_code, 400)
        with self.settings(MCP_CALLS_AN_HOUR=5):
            cache.clear()
            six = json.dumps(many[:6])
            r = self.client.post("/mcp", six, content_type="application/json", **auth)
            self.assertEqual(r.status_code, 429)
        cache.clear()
        # Tokens in the URL are refused.
        r = self.client.post(f"/mcp?access_token={access}", "{}", content_type="application/json")
        self.assertEqual(r.status_code, 401)

    def test_refresh_rotates_and_reuse_is_refused(self):
        client_id, tokens = self.connect()
        fresh = self.token(
            grant_type="refresh_token", refresh_token=tokens["refresh_token"], client_id=client_id
        ).json()
        self.assertNotEqual(fresh["refresh_token"], tokens["refresh_token"])
        self.assertEqual(self.rpc(fresh["access_token"], "ping").status_code, 200)

        # Past the grace period, reusing a rotated token is refused.
        RefreshToken.objects.filter(revoked__isnull=False).update(
            revoked=timezone.now() - timedelta(hours=1)
        )
        reuse = self.token(
            grant_type="refresh_token", refresh_token=tokens["refresh_token"], client_id=client_id
        )
        self.assertEqual(reuse.status_code, 400)
        self.assertEqual(reuse.json()["error"], "invalid_grant")

    def test_disconnect_from_profile(self):
        _, tokens = self.connect()
        self.client.login(username="jody", password="pw-jody-123")
        page = self.client.get("/profile/")
        self.assertContains(page, "Claude")
        (app,) = mcp_auth.connected_apps(self.jody)
        (shown,) = props(self.client, "/profile/")["apps"]
        self.assertEqual(shown["disconnect_url"], f"/profile/apps/{app.pk}/disconnect/")
        self.client.post(shown["disconnect_url"])
        self.assertEqual(list(mcp_auth.connected_apps(self.jody)), [])
        self.assertEqual(self.rpc(tokens["access_token"], "ping").status_code, 401)
        # Someone else cannot disconnect it for you.
        self.client.login(username="eve", password="pw-12345-test")
        self.assertEqual(self.client.post(f"/profile/apps/{app.pk}/disconnect/").status_code, 404)

    @override_settings(MCP_ENABLED=False)
    def test_off_switch(self):
        self.assertEqual(
            self.client.post("/mcp", "{}", content_type="application/json").status_code, 404
        )
        self.assertEqual(self.register().status_code, 401)
