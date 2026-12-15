"""Where this computer is, and how far anything is from it or from anywhere else."""

import math
import re
import time
import urllib.parse
from dataclasses import dataclass
from typing import Annotated, Literal

import httpx

from happy.tools import Watch, places, report, tool

HELD = 600
# HOW MANY PLACES OF ONE NAME ARE MEASURED: ENOUGH TO SAY WHICH IS NEAREST, SINCE EACH ROUTE TAKES A FEW SECONDS.
MEASURED = 3


@dataclass
class Spot:
    """Where the computer itself is; the town is only the name of where that point lies, never a stand-in for it."""
    town: str
    lat: float
    lon: float
    how: str
    # WHY IT IS ONLY APPROXIMATE, OR "" WHEN IT IS PRECISE.
    rough: str = ""

    @property
    def point(self):
        return self.lat, self.lon


held = {"at": 0.0, "spot": None}


def whereabouts():
    """This computer's own position, from Location Services when allowed, else the internet address."""
    if held["spot"] and time.time() - held["at"] < HELD:
        return held["spot"]
    from happy.system import native

    spot, why = None, "this computer has no Location Services Happy can ask"
    try:
        lat, lon, metres = native.locate()
        spot = Spot(places.nearest(lat, lon)[0], lat, lon, f"from Location Services, within {metres:.0f} m")
    except AttributeError:
        pass
    except (RuntimeError, OSError, httpx.HTTPError) as error:
        why = str(error)
    for url, read in (("https://ipinfo.io/json", lambda d: (d["city"], *map(float, d["loc"].split(",")))),
                      ("http://ip-api.com/json", lambda d: (d["city"], d["lat"], d["lon"]))) if not spot else ():
        try:
            spot = Spot(*read(httpx.get(url, timeout=5).json()), "from the internet address", why)
            break
        except (httpx.HTTPError, KeyError, ValueError):
            continue
    if not spot:
        raise ConnectionError("could not work out where this computer is; name the place")
    held.update(at=time.time(), spot=spot)
    return spot


def here():
    spot = whereabouts()
    return spot.town, spot.lat, spot.lon


def described(spot):
    if not spot.rough:
        return f"{spot.town}, at {spot.lat:.5f}, {spot.lon:.5f}, {spot.how}."
    return (f"{spot.town} ({spot.lat:.2f}, {spot.lon:.2f}), {spot.how} only. An internet address usually points at the provider's city, which can be far "
            f"from where they are, so say it is approximate. Precise location was not available: {spot.rough}.")


@tool(label="Finding where this computer is")
def location():
    """Where this computer is right now: town, state and country. Call it for any question about where they are."""
    try:
        return described(whereabouts())
    except ConnectionError as error:
        return f"Could not tell where this computer is: {error}."


# GOOGLE MAPS, READ IN THE CHROME NOBODY SEES: WHICH PLACES A NAME FINDS NEAR A POINT, AND HOW FAR EACH IS BY ROAD.
SITE = "https://www.google.com/maps"
# THE NUMBERS GOOGLE PUTS IN A DIRECTIONS LINK FOR EACH WAY OF GOING.
WAYS = {"car": 0, "foot": 2, "public transport": 3}
# THE MAP DRAWS ITSELF WITH JAVASCRIPT; THIS MUCH OF ITS OWN TIME IS ENOUGH FOR THE LIST OR THE ROUTES TO BE THERE.
DRAWING = 12000
FAR = re.compile(r"^[\d.,]+ (?:km|m|mi|ft|miles?)$")
LONG = re.compile(r"^(?:[\d,]+ (?:days?|hr|h|min)\s*)+$")


class Unfound(Exception):
    """Google Maps had no answer, with why in plain words."""


@dataclass
class Place:
    name: str
    lat: float
    lon: float


@dataclass
class Route:
    far: str
    long: str
    via: str
    to: str = ""


def page(url):
    import lxml.html

    from happy.tools import web

    drawn = web.drawn(url, DRAWING)
    if not drawn:
        raise Unfound("Google Maps could not be opened; it needs Google Chrome and the internet")
    doc = lxml.html.fromstring(drawn)
    for hidden in doc.xpath("//script|//style"):
        hidden.drop_tree()
    return doc


def apart(a, b):
    """Kilometres between two (lat, lon) points as the crow flies, near enough to tell which is nearer."""
    return 111.2 * math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(a[0])))


def branches(what, point):
    """The places Google Maps lists for the words around a point, nearest first; none when it goes straight to one place."""
    found = {}
    for link in page(f"{SITE}/search/{urllib.parse.quote_plus(what)}/@{point[0]},{point[1]},13z?hl=en").xpath('//a[contains(@href, "/maps/place/")]'):
        at = re.search(r"!3d(-?[\d.]+)!4d(-?[\d.]+)", link.get("href"))
        name = " ".join((link.get("aria-label") or "").split())
        if at and name:
            # ONE PLACE CAN BE LISTED TWICE, AS AN ADVERT AND AS ITSELF; GOOGLE'S OWN ID FOR IT IS THE SAME IN BOTH.
            known = re.search(r"!1s(0x\w+:0x\w+)", link.get("href"))
            found.setdefault(known[1] if known else (name, at[1], at[2]), Place(name, float(at[1]), float(at[2])))
    return sorted(found.values(), key=lambda p: apart(point, (p.lat, p.lon)))


def route(start, to, by="car"):
    """The route Google Maps puts first between two places, each a name or a (lat, lon) point."""
    ends = [f"{p[0]},{p[1]}" if isinstance(p, tuple) else urllib.parse.quote_plus(p) for p in (start, to)]
    link = f"{SITE}/dir/{ends[0]}/{ends[1]}/data=!4m2!4m1!3e{WAYS[by]}?hl=en"
    try:
        return routed(page(link))
    except Unfound:
        # A PAGE STILL DRAWING LOOKS THE SAME AS ONE WITH NO ROUTE, SO IT IS READ ONCE MORE BEFORE THAT IS SAID.
        return routed(page(link))


def routed(doc):
    title = " ".join(doc.xpath("string(//title)").split()).removesuffix(" - Google Maps")
    # EACH ROUTE IS HEADED BY THE ROADS IT TAKES; ITS TIME AND LENGTH SIT IN THE SMALLEST BLOCK AROUND THAT HEADING.
    for heading in doc.xpath("//h1"):
        block = heading
        while block.getparent() is not None:
            block = block.getparent()
            words = [w.strip() for w in block.itertext() if w.strip()]
            far = next((w for w in words if FAR.match(w)), "")
            if far:
                return Route(far, next((w for w in words if LONG.match(w)), ""), " ".join(heading.text_content().split()), title)
    raise Unfound("Google Maps found no route there; the place may need its town, or a fuller name")


@tool(say="Checking Google Maps.", label="Measuring how far {to} is", wait=150, watch=Watch(900))
def distance(
    to: Annotated[str, "the place, shop or kind of place, as said: 'IKEA', 'petrol pump', 'Cambridge station'"],
    start: Annotated[str, "where to measure from, when they name somewhere; empty for where they are now"] = "",
    by: Literal["car", "foot", "public transport"] = "car",
):
    """How far somewhere is by road and how long it takes, from Google Maps, and which is nearest when there are several: one call by the shared name measures every branch near them. For "how far is", "which is closer", "nearest petrol pump"."""
    try:
        if start.strip():
            found = route(start.strip(), to.strip(), by)
            return f"Google Maps, by {by}, {found.to}: {found.far}, {found.long}, {found.via}."
        spot = whereabouts()
        near = branches(to.strip(), spot.point)
        if not near:
            found = route(spot.point, to.strip(), by)
            return f"Google Maps, by {by}, {found.to}: {found.far}, {found.long}, {found.via}.\nMeasured from: {described(spot)}"
        lines = []
        for place in near[:MEASURED]:
            report(f"Measuring {place.name}")
            try:
                found = route(spot.point, (place.lat, place.lon), by)
                # THE PAGE NAMES BOTH ENDS IN FULL, WHICH TELLS TWO BRANCHES OF ONE SHOP APART BY THEIR STREET.
                address = found.to.partition(place.name)[2].strip(" ,")
                lines.append(f"{place.name}{f' ({address})' if address else ''}: {found.far}, {found.long}, {found.via}")
            except Unfound:
                lines.append(f"{place.name}: no route, {apart(spot.point, (place.lat, place.lon)):.1f} km in a straight line")
        return (f"Google Maps, by {by}, the {'nearest' if len(near) > 1 else 'only'} {len(lines)} it lists near them:\n" + "\n".join(lines)
                + f"\nMeasured from: {described(spot)}")
    except (Unfound, ConnectionError) as error:
        return f"Could not measure it: {error}."
