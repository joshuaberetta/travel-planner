"""Longer texts without their marks, for places that show plain text only:
emails, the offline page, search. In the app they are shown by
frontend/src/app/components/Markdown.tsx; the rules here follow it. What is
stored, exported and given to the connector is always the text as typed."""

import re

FENCE = re.compile(r"^\s*```.*$\n?", re.M)
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(\S.*?)\s*#*\s*$", re.M)
QUOTE = re.compile(r"^\s{0,3}>\s", re.M)
CODE = re.compile(r"`([^`\n]{1,500})`")
LINK = re.compile(r"!?\[([^\[\]\n]{0,300})\]\((https?://[^\s()]{1,1000}|/[^\s()]{0,1000})\)")
BOLD = re.compile(r"(?<![^\W_])(\*\*|__)(?=\S)([^\n]{1,1000}?)(?<=\S)\1(?![^\W_])")
ITALIC = re.compile(
    r"(?<![^\W_])(?<![*_])([*_])(?=[^\s*_])([^\n*]{1,1000}?)(?<=[^\s*_])\1(?![^\W_]|[*_])"
)
ADDRESS = re.compile(r"https?://\S+")


def _link(match) -> str:
    words, url = match[1].strip(), match[2]
    return f"{words} ({url})" if words and words != url else url


def plain(text: str) -> str:
    """The words of a text. Lists keep their "- ", which reads well as it is."""
    if not text:
        return ""
    for mark, keep in ((FENCE, ""), (HEADING, r"\1"), (QUOTE, ""), (CODE, r"\1"), (LINK, _link)):
        text = mark.sub(keep, text)
    # An address keeps its underscores and stars.
    out, at = [], 0
    for address in ADDRESS.finditer(text):
        out += [_unmarked(text[at : address.start()]), address[0]]
        at = address.end()
    return "".join([*out, _unmarked(text[at:])])


def _unmarked(text: str) -> str:
    return ITALIC.sub(r"\2", BOLD.sub(r"\2", text))
