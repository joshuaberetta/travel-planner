"""The world's countries and territories, for travel history: what counts
as a country (the 193 UN members and its two observer states, 195 in all),
which continent each is on, and the names people type for them.

Territories (Greenland, Hong Kong, Puerto Rico and so on) can be ticked
too. They are listed and drawn, but "share of the world" counts the 195."""

import unicodedata
from dataclasses import dataclass
from functools import cache

from django.utils import translation
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from .language import CODES

CONTINENTS = {
    "AF": _l("Africa"),
    "AS": _l("Asia"),
    "EU": _l("Europe"),
    "NA": _l("North America"),
    "SA": _l("South America"),
    "OC": _l("Oceania"),
    "AN": _l("Antarctica"),
}

_COUNTRIES = {
    "AF": """DZ Algeria; AO Angola; BJ Benin; BW Botswana; BF Burkina Faso; BI Burundi;
        CV Cabo Verde; CM Cameroon; CF Central African Republic; TD Chad; KM Comoros;
        CG Congo; CD DR Congo; CI Côte d'Ivoire; DJ Djibouti; EG Egypt; GQ Equatorial Guinea;
        ER Eritrea; SZ Eswatini; ET Ethiopia; GA Gabon; GM Gambia; GH Ghana; GN Guinea;
        GW Guinea-Bissau; KE Kenya; LS Lesotho; LR Liberia; LY Libya; MG Madagascar; MW Malawi;
        ML Mali; MR Mauritania; MU Mauritius; MA Morocco; MZ Mozambique; NA Namibia; NE Niger;
        NG Nigeria; RW Rwanda; ST São Tomé and Príncipe; SN Senegal; SC Seychelles;
        SL Sierra Leone; SO Somalia; ZA South Africa; SS South Sudan; SD Sudan; TZ Tanzania;
        TG Togo; TN Tunisia; UG Uganda; ZM Zambia; ZW Zimbabwe""",
    "AS": """AF Afghanistan; AM Armenia; AZ Azerbaijan; BH Bahrain; BD Bangladesh; BT Bhutan;
        BN Brunei; KH Cambodia; CN China; GE Georgia; IN India; ID Indonesia; IR Iran; IQ Iraq;
        IL Israel; JP Japan; JO Jordan; KZ Kazakhstan; KW Kuwait; KG Kyrgyzstan; LA Laos;
        LB Lebanon; MY Malaysia; MV Maldives; MN Mongolia; MM Myanmar; NP Nepal; KP North Korea;
        OM Oman; PK Pakistan; PS Palestine; PH Philippines; QA Qatar; SA Saudi Arabia;
        SG Singapore; KR South Korea; LK Sri Lanka; SY Syria; TJ Tajikistan; TH Thailand;
        TL Timor-Leste; TR Türkiye; TM Turkmenistan; AE United Arab Emirates; UZ Uzbekistan;
        VN Vietnam; YE Yemen""",
    "EU": """AL Albania; AD Andorra; AT Austria; BY Belarus; BE Belgium;
        BA Bosnia and Herzegovina; BG Bulgaria; HR Croatia; CY Cyprus; CZ Czechia; DK Denmark;
        EE Estonia; FI Finland; FR France; DE Germany; GR Greece; HU Hungary; IS Iceland;
        IE Ireland; IT Italy; LV Latvia; LI Liechtenstein; LT Lithuania; LU Luxembourg;
        MT Malta; MD Moldova; MC Monaco; ME Montenegro; NL Netherlands; MK North Macedonia;
        NO Norway; PL Poland; PT Portugal; RO Romania; RU Russia; SM San Marino; RS Serbia;
        SK Slovakia; SI Slovenia; ES Spain; SE Sweden; CH Switzerland; UA Ukraine;
        GB United Kingdom; VA Vatican City""",
    "NA": """AG Antigua and Barbuda; BS Bahamas; BB Barbados; BZ Belize; CA Canada;
        CR Costa Rica; CU Cuba; DM Dominica; DO Dominican Republic; SV El Salvador; GD Grenada;
        GT Guatemala; HT Haiti; HN Honduras; JM Jamaica; MX Mexico; NI Nicaragua; PA Panama;
        KN Saint Kitts and Nevis; LC Saint Lucia; VC Saint Vincent and the Grenadines;
        TT Trinidad and Tobago; US United States""",
    "SA": """AR Argentina; BO Bolivia; BR Brazil; CL Chile; CO Colombia; EC Ecuador; GY Guyana;
        PY Paraguay; PE Peru; SR Suriname; UY Uruguay; VE Venezuela""",
    "OC": """AU Australia; FJ Fiji; KI Kiribati; MH Marshall Islands; FM Micronesia; NR Nauru;
        NZ New Zealand; PW Palau; PG Papua New Guinea; WS Samoa; SB Solomon Islands; TO Tonga;
        TV Tuvalu; VU Vanuatu""",
}

_TERRITORIES = {
    "AF": "RE Réunion; YT Mayotte; SH Saint Helena; EH Western Sahara",
    "AS": "HK Hong Kong; MO Macao; TW Taiwan",
    "EU": """AX Åland; FO Faroe Islands; GI Gibraltar; GG Guernsey; IM Isle of Man; JE Jersey;
        XK Kosovo; SJ Svalbard""",
    "NA": """AI Anguilla; AW Aruba; BM Bermuda; BQ Bonaire; VG British Virgin Islands;
        KY Cayman Islands; CW Curaçao; GL Greenland; GP Guadeloupe; MQ Martinique;
        MS Montserrat; PR Puerto Rico; BL Saint-Barthélemy; MF Saint-Martin;
        PM Saint-Pierre and Miquelon; SX Sint Maarten; TC Turks and Caicos Islands;
        VI US Virgin Islands""",
    "SA": "FK Falkland Islands; GF French Guiana",
    "OC": """AS American Samoa; CK Cook Islands; PF French Polynesia; GU Guam; NC New Caledonia;
        NU Niue; NF Norfolk Island; MP Northern Mariana Islands; PN Pitcairn Islands;
        TK Tokelau; WF Wallis and Futuna""",
    "AN": "AQ Antarctica",
}

# Other names people type, each for one code.
_ALIASES = {
    "US": "usa, united states of america, america, the states, u.s., u.s.a.",
    "GB": "uk, u.k., great britain, britain, england, scotland, wales, northern ireland",
    "CZ": "czech republic",
    "TR": "turkey, turkiye",
    "MM": "burma",
    "CI": "ivory coast, cote d'ivoire, cote divoire",
    "SZ": "swaziland",
    "CV": "cape verde",
    "TL": "east timor, timor leste",
    "NL": "holland, the netherlands",
    "AE": "uae, emirates",
    "CD": "drc, democratic republic of the congo, democratic republic of congo, "
    "congo-kinshasa, congo kinshasa, dem. rep. congo",
    "CG": "republic of the congo, congo-brazzaville, congo brazzaville",
    "KR": "korea, republic of korea",
    "KP": "dprk",
    "RU": "russian federation",
    "MK": "macedonia",
    "VA": "vatican, holy see",
    "PS": "palestinian territories, state of palestine, west bank",
    "BA": "bosnia, bosnia & herzegovina",
    "ST": "sao tome, sao tome and principe",
    "TT": "trinidad, trinidad & tobago",
    "AG": "antigua, antigua & barbuda",
    "KN": "st kitts, st kitts and nevis, st. kitts and nevis",
    "LC": "st lucia, st. lucia",
    "VC": "st vincent, st. vincent and the grenadines, st vincent and the grenadines",
    "FM": "federated states of micronesia",
    "GM": "the gambia",
    "BS": "the bahamas",
    "PH": "the philippines",
    "MV": "the maldives",
    "LA": "lao pdr",
    "SY": "syrian arab republic",
    "IR": "islamic republic of iran",
    "VN": "viet nam",
    "BN": "brunei darussalam",
    "MD": "republic of moldova",
    "TZ": "united republic of tanzania, zanzibar",
    "HK": "hong kong sar",
    "MO": "macau",
    "CW": "curacao",
    "RE": "reunion, la reunion",
    "FO": "faeroe islands, faroes",
    "VI": "u.s. virgin islands, united states virgin islands",
    "BL": "st barts, st barths, saint barthelemy",
    "MF": "st martin, saint martin",
    "PF": "tahiti",
    "FK": "falklands",
}


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    continent: str
    sovereign: bool


def _parse(table, sovereign):
    for continent, text in table.items():
        for entry in text.split(";"):
            code, name = entry.strip().split(" ", 1)
            yield Country(code, name.strip(), continent, sovereign)


ALL: dict[str, Country] = {
    c.code: c for c in [*_parse(_COUNTRIES, True), *_parse(_TERRITORIES, False)]
}
WORLD = sum(c.sovereign for c in ALL.values())  # 195
PER_CONTINENT = {k: sum(c.sovereign and c.continent == k for c in ALL.values()) for k in CONTINENTS}


def _key(text: str) -> str:
    flat = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(flat.lower().replace("&", " and ").replace("-", " ").split())


_BY_NAME = {_key(c.name): c.code for c in ALL.values()}
for _code, _names in _ALIASES.items():
    for _name in _names.split(","):
        _BY_NAME.setdefault(_key(_name), _code)


def name(code: str) -> str:
    """The country's name in the current language."""
    country = ALL.get(code)
    return _(country.name) if country else code


def sort_key(code: str) -> str:
    """For alphabetical order: Éthiopie sorts with E."""
    text = unicodedata.normalize("NFD", name(code)).lower()
    return "".join(c for c in text if not unicodedata.combining(c))


@cache
def _translated() -> dict[str, str]:
    """Every country's name in our other languages, to the code."""
    out = {}
    for language in CODES:
        with translation.override(language):
            for code in ALL:
                out.setdefault(name(code).casefold(), code)
    return out


def find(text: str) -> str | None:
    """The code for what someone typed: a name, another name for it, or the
    two-letter code itself. None when it isn't one we know."""
    text = (text or "").strip()
    if len(text) == 2 and text.upper() in ALL and _key(text) not in _BY_NAME:
        return text.upper()
    key = _key(text)
    if key.startswith("the ") and key not in _BY_NAME:
        key = key[4:]
    return _BY_NAME.get(key) or _translated().get(text.casefold())
