from cryptography.fernet import Fernet
from django.test import TestCase, override_settings

from travel import mcp, plug
from travel.tests.factories import invite_to, make_user

KEY = Fernet.generate_key().decode()
OTHER_KEY = Fernet.generate_key().decode()
SCOPES = {"read", "write", "budget", "private_money"}


@override_settings(PRIVATE_MONEY_KEY=KEY)
class Base(TestCase):
    """robin is invited, kit isn't."""

    def setUp(self):
        self.robin, self.kit = make_user("robin"), make_user("kit")
        invite_to(self.robin, "freedom")
        self.client.force_login(self.robin)

    def rpc(self, user, method, scopes=SCOPES, **params):
        """As views_mcp.endpoint does: a permission that isn't theirs is dropped."""
        scopes = set(scopes) - (set(plug.all_scopes()) - set(plug.scopes(user)))
        return mcp.handle(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, user, scopes, "mcp:X"
        )

    def call(self, user, tool, /, scopes=SCOPES, **arguments):
        reply = self.rpc(user, "tools/call", scopes, name=tool, arguments=arguments)
        return reply["result"] if "result" in reply else reply["error"]

    def data(self, user, tool, /, **arguments):
        result = self.call(user, tool, **arguments)
        assert not result.get("isError") and "structuredContent" in result, result
        return result["structuredContent"]

    def tools(self, user, scopes=SCOPES):
        return {t["name"] for t in self.rpc(user, "tools/list", scopes)["result"]["tools"]}
