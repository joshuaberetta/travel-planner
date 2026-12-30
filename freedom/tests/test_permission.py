"""The connector permission: offered only to the invited, on the consent page."""

import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

from django.test import override_settings
from oauth2_provider.models import AccessToken, Grant, get_application_model

from .base import Base

BACK = "https://claude.ai/api/mcp/auth_callback"


@override_settings(MCP_ENABLED=True)
class PermissionTests(Base):
    def setUp(self):
        super().setUp()
        self.app = get_application_model().objects.create(
            name="Claude",
            client_type="public",
            authorization_grant_type="authorization-code",
            redirect_uris=BACK,
        )

    def ask(self, user, scope="read write budget"):
        self.client.force_login(user)
        return self.client.get(
            "/o/authorize/",
            {
                "response_type": "code",
                "client_id": self.app.client_id,
                "redirect_uri": BACK,
                "scope": scope,
                "state": "xyz",
                "code_challenge": "a" * 43,
                "code_challenge_method": "S256",
            },
        )

    def answer(self, page, also):
        found = re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', page)
        form = {name: unescape(value) for name, value in found}
        done = self.client.post("/o/authorize/", {**form, "also": also, "allow": "Authorize"})
        return parse_qs(urlsplit(done.get("Location", "")).query)

    def test_it_is_a_box_for_the_invited_alone(self):
        page = self.ask(self.robin).content.decode()
        self.assertIn('name="also" value="private_money"', page)
        self.assertIn("net worth and freedom goal", page)
        code = self.answer(page, ["private_money"])["code"][0]
        self.assertEqual(Grant.objects.get(code=code).scope, "read write private_money")
        code = self.answer(page, [])["code"][0]
        self.assertEqual(Grant.objects.get(code=code).scope, "read write")
        page = self.ask(self.kit).content.decode()
        self.assertNotIn("private_money", page)
        self.assertNotIn("freedom", page)
        code = self.answer(page, ["private_money", "budget"])["code"][0]
        self.assertEqual(Grant.objects.get(code=code).scope, "read write budget")

    def test_nothing_public_names_it_and_asking_by_name_is_asking_for_nothing_known(self):
        for address in (
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-authorization-server",
        ):
            self.assertNotContains(self.client.get(address), "private_money")
        told = [
            self.ask(user, f"read {scope}")["Location"].replace(scope, "")
            for user in (self.robin, self.kit)
            for scope in ("private_money", "made_up")
        ]
        self.assertEqual(len(set(told)), 1, told)
        self.assertIn("invalid_scope", told[0])

    def test_a_token_with_it_is_worth_nothing_once_the_invitation_is_gone(self):
        from datetime import timedelta

        from django.utils import timezone

        AccessToken.objects.create(
            user=self.robin,
            application=self.app,
            token="made-up-token",
            scope="read private_money",
            expires=timezone.now() + timedelta(hours=1),
        )

        def names():
            reply = self.client.post(
                "/mcp",
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer made-up-token",
            )
            return {t["name"] for t in reply.json()["result"]["tools"]}

        self.assertIn("get_net_worth", names())
        self.robin.profile.invited = []
        self.robin.profile.save()
        self.assertNotIn("get_net_worth", names())
