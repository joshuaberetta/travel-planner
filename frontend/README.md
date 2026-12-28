# The front end

React 19, TypeScript and Vite. Two things are built from here:

- **The app** (`src/app`), served by Django at app.vagemo.com.
- **The homepage** (`src/site`), built into the repository's `site/` folder as
  plain files and served as they are at vagemo.com.

```sh
npm ci
npm run dev          # the app, with instant reloads (see below)
npm run build        # the app, into dist/app (Django serves it from /static/app/)
npm run build:site   # the homepage, into ../site (commit the result)
npm run typecheck && npm run lint && npm test
```

## How a page gets to the screen

Django keeps the URLs, the forms and every permission check. A view ends with

```python
return render_page(request, "plans/Stay", {"stay": ...}, title="Lisbon flat")
```

(`travel/pages.py`). On a first visit that returns a small HTML page with the
page's name and data inside it; `src/app/main.tsx` finds
`src/app/pages/plans/Stay.tsx` and renders it with the data as its props.
When a link is clicked, `lib/router.tsx` asks for the next page with an
`X-Page` header and gets the same thing as JSON, so the page changes without
a reload. Every page also gets `shared`: who is signed in, the menu, and
messages to show once (`useShared()`).

- **Links** are ordinary `<a href>`. Add `data-native` to leave the app (sign
  out, downloads, the account pages).
- **Forms** are ordinary posts: `<Form>` and `<PostButton>` from
  `lib/router.tsx` add the CSRF token and follow the redirect. Django forms do
  the checking. `forms_json.describe(form)` turns one into data, and
  `components/Form.tsx` draws its fields. A form with mistakes comes back as
  the same page with status 422 and the errors in place.
- **A new page**: write the view, add `src/app/pages/<Section>/<Name>.tsx`
  with a default export, and call `render_page` with that name. Export
  `wide = true` for a page that should use the full width.
- **Data** for pages is put together in `travel/pagedata*.py`. Send only what
  the page shows: everything in the props can be read by the person looking.

Sign-in and account pages (django-allauth), the connector's consent page,
the legal pages and the error pages are Django templates on
`templates/base.html`. They use the same stylesheet.

## Where things are

| | |
|---|---|
| `src/app/layout` | the frame: sidebar, phone tab bar, section tabs, messages |
| `src/app/pages` | one file per page, in folders by section |
| `src/app/components` | the timeline, the map, travel lines, filters, forms and smaller pieces |
| `src/app/lib` | the router, time and map maths, theme, error reporting |
| `src/styles` | the stylesheets (colours and type are variables in `app.css`) |
| `src/site` | the homepage |

The map is drawn from the country outlines in `src/assets/world-50m.json`
(Equal Earth projection, d3-geo). Nothing is fetched from other sites.

## Look

- A card or box never gets a coloured stripe down one edge. Set something apart with its
  place on the page, its heading or its text, not with an edge. A test fails if a stripe
  comes back (`NoEdgeStripeTests` in `travel/tests/test_frontend.py`).

## Development

Run `npm run dev` here and start Django with
`VITE_DEV_SERVER=http://localhost:5173`. Without that variable Django serves
the last `npm run build`. Python tests don't need a build.

## Languages

The app, its emails and the homepage are in English, French, Spanish and
Arabic. The English in the code is the source: write new text in English,
inside one of these, then fill in the three translations.

| Where | How | Translations |
| --- | --- | --- |
| React | `t("Save")`, `tn("{n} night", "{n} nights", n)`, `<T text="See <a>the map</a>" a={<a href="/map/" />} />` | `src/i18n/locales/*.json`, homepage `src/i18n/site/*.json` |
| Python | `_("Save")`, `ngettext(...)` | `locale/*/LC_MESSAGES/django.po` |
| Templates, emails | `{% translate %}`, `{% blocktranslate trimmed %}` | the same `.po` files |

```sh
npm run i18n                    # adds new text to the JSON files, empty, and drops what's unused
python manage.py messages       # the same for the .po files, and compiles them (.mo, committed)
npm run i18n -- --check         # both fail if anything is missing; CI runs them
python manage.py messages --check
```

- Whole sentences, never pieces joined together: word order differs. Text
  worded the same with two meanings gets a note: `t("Open##status")`, or
  `pgettext("status", "Open")` in Python.
- Dates, numbers and lists go through `number()`, `list()`, `monthName()`
  here, and `travel/dates.py` and `travel/language.py` in Python.
- Emails are written in the recipient's language (`language.speaking(user)`),
  not that of whoever caused them.
- Feed and history notes are stored in English and translated when read
  (`travel/said.py`).
- Arabic runs right to left. In CSS use `margin-inline-start`, not
  `margin-left`, and it turns by itself. Timelines and maps stay left to right.
- The reader's language: their profile, then `?lang=`, then a cookie, then the
  browser. The connector (`/mcp`) is always in English.
- A new language: `LANGUAGES` in `config/settings/base.py`,
  `src/i18n/index.tsx` and `scripts/i18n.mjs`, `PLURALS` in
  `travel/management/commands/messages.py`, and `MONTHS` in `travel/dates.py`.

## The homepage

`npm run build:site` builds `src/site` and writes `site/index.html` (and `site/fr/`, `site/es/`, `site/ar/`) with the
page's text already in it, so it reads without JavaScript and search engines
see it. Pictures stay in `site/img` (retake them with
`scripts/homepage-screenshots.js`). CI fails if `site/` is not what the
source builds, so run it and commit after changing the homepage.
