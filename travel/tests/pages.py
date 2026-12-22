"""Helpers for testing pages drawn by React (see travel/pages.py).

A plain `client.get(url)` returns the HTML shell with the page's data in
it as JSON, so `assertContains(response, "Lisbon")` still says whether the
page was sent that text. To look at the data itself, use `page()`.
"""

import json


def page(client, url, **extra) -> dict:
    """The page as the browser's router gets it: {component, props, title, shared, ...}."""
    response = client.get(url, HTTP_X_PAGE="1", **extra)
    assert response.status_code == 200, f"{url}: HTTP {response.status_code}"
    assert response["Content-Type"].startswith("application/json"), f"{url}: not a page"
    return response.json()


def props(client, url, **extra) -> dict:
    return page(client, url, **extra)["props"]


def post_page(client, url, data=None, **extra):
    """Post a form as the router does. Returns the response: a redirect when
    it worked, or the page again (status 422, JSON) with the form's errors."""
    return client.post(url, data or {}, HTTP_X_PAGE="1", **extra)


def text(data) -> str:
    """Everything in a page's data as one string, for `assertIn("Lisbon", text(p))`."""
    return json.dumps(data, ensure_ascii=False, default=str)
