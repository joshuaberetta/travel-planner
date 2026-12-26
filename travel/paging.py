"""Long lists, a page at a time.

A page shows the newest part of a list and links to the rest, so a year of
expenses or a pot that has run for years opens as fast as a new one. Totals
are worked out from the whole list before it is cut.
"""

from urllib.parse import urlencode

SIZE = 50


def cut(request, items, size: int = SIZE, param: str = "page", anchor: str = ""):
    """The part of `items` for the page asked for, and what the page needs to
    link to the others: None when everything fits on one. A page number that
    doesn't exist gives the nearest one that does. Links keep whatever else is
    in the address, and land on `anchor` (the list's id) when given."""
    items = list(items)
    total = len(items)
    pages = max(1, -(-total // size))
    if pages == 1:
        return items, None
    asked = request.GET.get(param, "")
    number = min(max(int(asked), 1), pages) if asked.isdigit() and len(asked) < 7 else 1
    start = (number - 1) * size
    query = request.GET.copy()

    def link(n):
        query.pop(param, None)
        if n > 1:
            query[param] = n
        said = urlencode(sorted(query.items()))
        return request.path + (f"?{said}" if said else "") + (f"#{anchor}" if anchor else "")

    return items[start : start + size], {
        "page": number,
        "pages": pages,
        "total": total,
        "first": start + 1,
        "last": min(start + size, total),
        "prev": link(number - 1) if number > 1 else None,
        "next": link(number + 1) if number < pages else None,
    }
