"""Every email goes out twice in one message: the plain text the templates
write (templates/travel/email/*.txt), and the same words as HTML in the look
of the site: ink on off-white paper, typewriter titles, one red ink.

The HTML is made from the text, so there is one template per email and the
two can't drift apart. What it understands:

  a blank line          ends a paragraph
  "- " at the start     a list item; indented lines after it belong to it
  a link on its own     a button if the sender named it, else the link
  "words: link"         the words become the link
  a line the sender     a typewriter heading
  listed as a heading

`EmailMessage` and `send_mail` stand in for Django's, so sending code reads
the same.

Every email is signed off by the assistant, by name, above the housekeeping
links (`signed`).
"""

import re

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils import translation
from django.utils.html import escape
from django.utils.translation import gettext as _

INK, TEXT, MUTED = "#1f1b16", "#3a342b", "#665d4e"
PAPER, CARD, LINE, RED = "#f3eee1", "#faf6ec", "#d5cbb4", "#a3311f"
TYPE = "'Courier Prime', 'Courier New', Courier, monospace"
SANS = "'IBM Plex Sans', -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"

LINK = re.compile(r"https?://[^\s<>]+")
LABELLED = re.compile(r"^(?P<label>.*?\S)\s*:\s+(?P<url>https?://\S+)$")
SMALL = ("unsubscribe", "/profile")  # housekeeping links: smaller and quieter


def _link(url: str, label: str = "") -> str:
    shown = escape(label) if label else escape(re.sub(r"^https?://", "", url))
    return f'<a href="{escape(url)}" style="color:{RED};text-decoration:underline;">{shown}</a>'


def _inline(line: str) -> str:
    """One line of text as HTML, with its links made to work."""
    labelled = LABELLED.match(line.strip())
    if labelled:
        return _link(labelled["url"], labelled["label"])
    out, at = [], 0
    for found in LINK.finditer(line):
        url = found.group().rstrip(".,;)")
        out += [escape(line[at : found.start()]), _link(url), escape(found.group()[len(url) :])]
        at = found.end()
    return "".join(out) + escape(line[at:])


def _button(url: str, label: str) -> str:
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'style="margin:6px 0 22px;"><tr>'
        f'<td style="background:{INK};border-radius:6px;">'
        f'<a href="{escape(url)}" style="display:inline-block;padding:12px 22px;'
        f"font-family:{SANS};font-size:16px;font-weight:600;color:{CARD};"
        f'text-decoration:none;">{escape(label)}</a></td></tr></table>'
    )


def _blocks(body: str, buttons: dict, headings: frozenset, face: str = TYPE) -> str:
    p = f"margin:0 0 16px;font-family:{SANS};font-size:16px;line-height:1.55;color:{TEXT};"
    small = f"margin:0 0 6px;font-family:{SANS};font-size:13px;line-height:1.5;color:{MUTED};"
    h2 = (
        f"margin:26px 0 8px;padding-top:18px;border-top:1px dashed {LINE};"
        f"font-family:{face};font-size:19px;line-height:1.3;font-weight:700;color:{INK};"
    )
    out = []
    text: list[str] = []
    items: list[list[str]] = []

    def flush():
        if text:
            out.append(f'<p style="{p}">{"<br>".join(text)}</p>')
            text.clear()
        if items:
            rows = "".join(
                f'<li style="margin:0 0 10px;">{"<br>".join(item)}</li>' for item in items
            )
            out.append(f'<ul style="{p}padding:0 0 0 20px;">{rows}</ul>')
            items.clear()

    for block in re.split(r"\n\s*\n", body.strip()):
        for line in block.split("\n"):
            bare = line.strip()
            if not bare:
                continue
            if bare in headings:
                flush()
                out.append(f'<h2 style="{h2}">{escape(bare)}</h2>')
            elif bare in buttons:
                flush()
                out.append(_button(bare, buttons[bare]))
            elif _small(bare):
                flush()
                out.append(f'<p style="{small}">{_inline(bare)}</p>')
            elif bare.startswith("- "):
                if text:
                    flush()
                items.append([_inline(bare[2:])])
            elif items and line.startswith("  "):
                items[-1].append(_inline(bare))
            else:
                if items:
                    flush()
                text.append(_inline(bare))
        flush()
    return "\n".join(out)


def html(subject: str, body: str, buttons: dict | None = None, headings=()) -> str:
    """The email as HTML. `subject` is its title; `buttons` maps a link that
    stands on a line of its own to the words on its button; `headings` are
    lines to set as headings."""
    lines = body.strip().split("\n")
    if lines and lines[0].strip() and subject.startswith(lines[0].strip()):
        lines = lines[1:]  # the text opens with its own title: say it once
    rtl = translation.get_language_bidi()
    side = "right" if rtl else "left"
    # Arabic letters join, which a typewriter face pulls apart: titles in the text face.
    face = SANS if rtl else TYPE
    content = _blocks("\n".join(lines), buttons or {}, frozenset(headings), face)
    home = settings.HOME_URL or settings.SITE_URL
    name = escape(settings.SITE_NAME)
    table = 'table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"'
    brand = (
        f"padding:0 4px 14px;text-align:{side};font-family:{TYPE};font-size:22px;font-weight:700;"
    )
    card = f"background:{CARD};border:2px solid {INK};border-radius:10px;padding:28px 26px 14px;"
    h1 = f"margin:0 0 20px;font-family:{face};font-size:25px;line-height:1.25;font-weight:700;"
    foot = f"padding:14px 4px 0;text-align:{side};font-family:{TYPE};font-size:13px;color:{MUTED};"
    plain = "text-decoration:none;"
    dot = f'<span style="color:{RED};">.</span>'
    return f"""<!DOCTYPE html>
<html lang="{translation.get_language() or "en"}" dir="{"rtl" if rtl else "ltr"}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light only">
<meta name="supported-color-schemes" content="light only">
<title>{escape(subject)}</title>
</head>
<body style="margin:0;padding:0;background:{PAPER};">
<{table} style="background:{PAPER};">
<tr><td align="center" style="padding:28px 12px 36px;">
<{table} style="max-width:580px;">
<tr><td style="{brand}color:{INK};">
<a href="{escape(home)}" dir="ltr" style="color:{INK};{plain}">{name}{dot}</a>
</td></tr>
<tr><td style="{card}text-align:{side};">
<h1 style="{h1}color:{INK};">{escape(subject)}</h1>
{content}
</td></tr>
<tr><td style="{foot}">
<a href="{escape(home)}" style="color:{MUTED};{plain}">{escape(re.sub(r"^https?://", "", home))}</a>
</td></tr>
</table>
</td></tr>
</table>
</body>
</html>
"""


def _small(line: str) -> bool:
    return bool(LABELLED.match(line)) and any(s in line for s in SMALL)


def signed(body: str, sign: str = "") -> str:
    """The text with the assistant's sign-off: after what the email says,
    before the housekeeping links that end it. `sign` for another name under it."""
    sign = sign or "— " + _("%(name)s, the %(site)s assistant") % {
        "name": settings.ASSISTANT_NAME,
        "site": settings.SITE_NAME,
    }
    lines = body.rstrip().split("\n")
    if sign in lines:
        return body
    cut = len(lines)
    while cut and (not lines[cut - 1].strip() or _small(lines[cut - 1].strip())):
        cut -= 1
    head, tail = "\n".join(lines[:cut]).rstrip(), "\n".join(lines[cut:]).strip()
    return head + "\n\n" + sign + ("\n\n" + tail if tail else "") + "\n"


def _title(subject: str) -> str:
    prefix = settings.EMAIL_SUBJECT_PREFIX
    return subject[len(prefix) :] if prefix and subject.startswith(prefix) else subject


def _replies(message) -> None:
    """Send replies to the contact address, unless the message names another."""
    named = any(h.lower() == "reply-to" for h in message.extra_headers)
    if settings.EMAIL_REPLY_TO and not message.reply_to and not named:
        message.reply_to = [settings.EMAIL_REPLY_TO]


class EmailMessage(EmailMultiAlternatives):
    """Django's EmailMessage, with the HTML made from its text."""

    def __init__(self, subject="", body="", *args, buttons=None, headings=(), sign="", **kwargs):
        body = signed(body, sign)
        super().__init__(subject, body, *args, **kwargs)
        _replies(self)
        self.attach_alternative(html(_title(subject), body, buttons, headings), "text/html")


def send_mail(subject, message, from_email, recipient_list, **look) -> int:
    return EmailMessage(subject, message, from_email, recipient_list, **look).send()


def with_html(message):
    """A message someone else made (allauth's), given the HTML too."""
    _replies(message)
    if getattr(message, "alternatives", None):
        return message
    body = signed(message.body)
    both = EmailMultiAlternatives(
        message.subject,
        body,
        message.from_email,
        message.to,
        cc=message.cc,
        bcc=message.bcc,
        reply_to=message.reply_to,
        headers=message.extra_headers,
    )
    both.attach_alternative(html(_title(message.subject), body), "text/html")
    return both
