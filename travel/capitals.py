"""Capital cities, for counting how many someone has been to. Each country's
capital by the names a map gives it; a country with more than one seat of
government lists them all and still counts once."""

from functools import cache

from . import countries

_CAPITALS = """
AD Andorra la Vella; AE Abu Dhabi; AF Kabul; AG Saint John's, St. John's, St John's;
AL Tirana, Tiranë; AM Yerevan; AO Luanda; AR Buenos Aires; AT Vienna, Wien; AU Canberra;
AZ Baku, Bakı; BA Sarajevo; BB Bridgetown; BD Dhaka; BE Brussels, Bruxelles, Brussel;
BF Ouagadougou; BG Sofia; BH Manama; BI Gitega, Bujumbura; BJ Porto-Novo, Cotonou;
BN Bandar Seri Begawan; BO La Paz, Sucre; BR Brasília; BS Nassau; BT Thimphu; BW Gaborone;
BY Minsk; BZ Belmopan; CA Ottawa; CD Kinshasa; CF Bangui; CG Brazzaville; CH Bern, Berne;
CI Yamoussoukro, Abidjan; CL Santiago, Santiago de Chile; CM Yaoundé; CN Beijing, Peking;
CO Bogotá, Bogota D.C.; CR San José; CU Havana, La Habana; CV Praia; CY Nicosia, Lefkosia;
CZ Prague, Praha; DE Berlin; DJ Djibouti, Djibouti City; DK Copenhagen, København;
DM Roseau; DO Santo Domingo; DZ Algiers, Alger; EC Quito; EE Tallinn; EG Cairo;
ER Asmara; ES Madrid; ET Addis Ababa; FI Helsinki, Helsingfors; FJ Suva; FM Palikir;
FR Paris; GA Libreville; GD Saint George's, St. George's, St George's; GE Tbilisi;
GH Accra; GM Banjul; GN Conakry; GQ Malabo, Ciudad de la Paz; GR Athens, Athina;
GT Guatemala City, Ciudad de Guatemala, Guatemala; GW Bissau; GY Georgetown;
HN Tegucigalpa; HR Zagreb; HT Port-au-Prince; HU Budapest; ID Jakarta, Nusantara;
IE Dublin; IL Jerusalem; IN New Delhi, Delhi; IQ Baghdad; IR Tehran; IS Reykjavík;
IT Rome, Roma; JM Kingston; JO Amman; JP Tokyo; KE Nairobi; KG Bishkek; KH Phnom Penh;
KI Tarawa, South Tarawa; KM Moroni; KN Basseterre; KP Pyongyang; KR Seoul;
KW Kuwait City, Kuwait; KZ Astana, Nur-Sultan; LA Vientiane; LB Beirut; LC Castries;
LI Vaduz; LK Colombo, Sri Jayawardenepura Kotte, Kotte; LR Monrovia; LS Maseru;
LT Vilnius; LU Luxembourg, Luxembourg City; LV Riga; LY Tripoli; MA Rabat; MC Monaco;
MD Chișinău, Chisinau, Kishinev; ME Podgorica; MG Antananarivo; MH Majuro; MK Skopje;
ML Bamako; MM Naypyidaw, Nay Pyi Taw, Naypyitaw; MN Ulaanbaatar, Ulan Bator;
MR Nouakchott; MT Valletta; MU Port Louis; MV Malé, Male; MW Lilongwe;
MX Mexico City, Ciudad de México; MY Kuala Lumpur, Putrajaya; MZ Maputo; NA Windhoek;
NE Niamey; NG Abuja; NI Managua; NL Amsterdam, The Hague, Den Haag; NO Oslo;
NP Kathmandu; NR Yaren; NZ Wellington; OM Muscat; PA Panama City, Panamá, Ciudad de Panamá;
PE Lima; PG Port Moresby; PH Manila; PK Islamabad; PL Warsaw, Warszawa; PS Ramallah;
PT Lisbon, Lisboa; PW Ngerulmud, Melekeok; PY Asunción; QA Doha; RO Bucharest, București;
RS Belgrade, Beograd; RU Moscow, Moskva; RW Kigali; SA Riyadh; SB Honiara; SC Victoria;
SD Khartoum; SE Stockholm; SG Singapore; SI Ljubljana; SK Bratislava; SL Freetown;
SM San Marino, City of San Marino; SN Dakar; SO Mogadishu; SR Paramaribo; SS Juba;
ST São Tomé; SV San Salvador; SY Damascus; SZ Mbabane, Lobamba; TD N'Djamena, Ndjamena;
TG Lomé; TH Bangkok, Krung Thep; TJ Dushanbe; TL Dili; TM Ashgabat; TN Tunis;
TO Nuku'alofa, Nukualofa; TR Ankara; TT Port of Spain; TV Funafuti; TZ Dodoma, Dar es Salaam;
UA Kyiv, Kiev; UG Kampala; US Washington, Washington D.C., Washington DC; UY Montevideo;
UZ Tashkent; VA Vatican City, Vatican; VC Kingstown; VE Caracas; VN Hanoi, Ha Noi;
VU Port Vila; WS Apia; YE Sana'a, Sanaa; ZA Pretoria, Cape Town, Bloemfontein;
ZM Lusaka; ZW Harare;
XE London, City of London, City of Westminster, Westminster; XS Edinburgh; XW Cardiff, Caerdydd;
XI Belfast
"""


def _plain(text: str) -> str:
    from .geocoding import plain  # at call time: geocoding imports this package's models

    return plain(text)


@cache
def _table() -> dict[str, frozenset[str]]:
    out = {}
    for entry in _CAPITALS.replace("\n", " ").split(";"):
        code, names = entry.strip().split(" ", 1)
        out[code] = frozenset(_plain(n) for n in names.split(","))
    return out


TOTAL = countries.WORLD


def capital_of(code: str, name: str) -> bool:
    """Whether a city of this name, in this country, is its capital."""
    return _plain(name) in _table().get(code, ())


def known() -> set[str]:
    return set(_table())
