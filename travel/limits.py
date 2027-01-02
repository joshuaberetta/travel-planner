"""Ceilings on what one account can make the site do to other people: mail
to addresses outside it, and lookups that cost money or lean on a free
service. Far above what anyone planning a trip does; there to stop an account
being used to send spam under the site's name or to use up a shared allowance.

Counted in the cache, which every worker shares in production.
"""

import hashlib
import re

from django.core.cache import cache

MAIL_A_DAY = 30  # to addresses that aren't accounts, per account
MAIL_TO_ONE_A_DAY = 3  # to the same address, per account
PUSH_TESTS_AN_HOUR = 6  # "send a test notification", per account
OFFICE_TOLD_A_DAY = 30  # notifications about the waiting list or partners, each
SEARCHES_AN_HOUR = 300  # place lookups typed in, per account

DAY, HOUR = 86400, 3600
_ADDRESS = re.compile(r"(?i)\b(?:https?://|www\.)\S+")


def _over(key: str, most: int, seconds: int) -> bool:
    cache.add(key, 0, seconds)
    try:
        return cache.incr(key) > most
    except ValueError:  # expired in between
        return False


def mail_allowed(user, email: str) -> bool:
    """May this account have one more email sent to this outside address
    today? Counts it when the answer is yes."""
    to = hashlib.sha256((email or "").strip().lower().encode()).hexdigest()[:20]
    if _over(f"mail-to:{user.pk}:{to}", MAIL_TO_ONE_A_DAY, DAY):
        return False
    return not _over(f"mail:{user.pk}", MAIL_A_DAY, DAY)


def search_allowed(user) -> bool:
    return not _over(f"search:{user.pk}", SEARCHES_AN_HOUR, HOUR)


def push_test_allowed(user) -> bool:
    return not _over(f"push-test:{user.pk}", PUSH_TESTS_AN_HOUR, HOUR)


def office_told(what: str) -> bool:
    """Has the owner been told enough about this list today? Counts one."""
    return _over(f"office-told:{what}", OFFICE_TOLD_A_DAY, DAY)


def no_addresses(text: str) -> str:
    """A name or title as it goes into an email to someone who didn't ask
    for it: without web addresses, which the email would turn into links."""
    return " ".join(_ADDRESS.sub("", str(text or "")).split())
