"""Distances come from Google Maps, measured from where the computer is and not from the middle of its town."""

import lxml.html
import pytest

from happy.tools import location, web

HERE = location.Spot("Springfield, Illinois, United States", 39.8100, -89.6000, "from Location Services, within 35 m")


def listing(*places):
    links = "".join(f'<a aria-label="{n}" href="https://www.google.com/maps/place/x/data=!8m2!3d{a}!4d{b}!16s"></a>' for n, a, b in places)
    return f"<html><body>{links}</body></html>"


def directions(to, *routes):
    blocks = "".join(f"<div><div>{long}</div><div>{far}</div><div><h1>{via}</h1></div></div>" for far, long, via in routes)
    return f"<html><head><title>Elm Street to {to} - Google Maps</title></head><body>{blocks}</body></html>"


def test_the_nearer_branch_comes_first_measured_from_the_exact_point(monkeypatch):
    asked = []

    def drawn(url, budget):
        asked.append(url)
        if "/search/" in url:
            return listing(("ACME - DOWNTOWN", 39.8000, -89.6500), ("ACME - NORTH", 39.8110, -89.6050))
        if "39.811" in url.split("/dir/")[1].split("/")[1]:
            return directions("ACME - NORTH, 12 North Rd", ("2.0 km", "5 min", "via North Rd"), ("1.6 km", "4 min", "via Oak St"))
        return directions("ACME - DOWNTOWN, 1 Main St", ("5.2 km", "11 min", "via Main St"))

    monkeypatch.setattr(web, "drawn", drawn)
    monkeypatch.setattr(location, "whereabouts", lambda: HERE)
    said = location.distance("acme")
    assert said.index("ACME - NORTH (12 North Rd): 2.0 km, 5 min, via North Rd") < said.index("ACME - DOWNTOWN (1 Main St): 5.2 km, 11 min")
    assert all("39.81,-89.6" in url for url in asked)


def test_a_named_start_goes_straight_to_the_route(monkeypatch):
    monkeypatch.setattr(web, "drawn", lambda url, budget: directions("Chicago", ("326 km", "3 hr 10 min", "via I-55")))
    assert "326 km, 3 hr 10 min, via I-55" in location.distance("Chicago", start="Springfield")


def test_no_route_is_said_and_never_estimated(monkeypatch):
    monkeypatch.setattr(web, "drawn", lambda url, budget: "<html><head><title>x - Google Maps</title></head><body></body></html>")
    monkeypatch.setattr(location, "whereabouts", lambda: HERE)
    assert location.distance("nowhere at all").startswith("Could not measure it")
    monkeypatch.setattr(web, "drawn", lambda url, budget: "")
    assert "needs Google Chrome" in location.distance("acme")


@pytest.mark.parametrize("words, far, long", [(["17 min", "1.3 km"], "1.3 km", "17 min"), (["5 hr 7 min", "1,278 km"], "1,278 km", "5 hr 7 min")])
def test_times_and_lengths_are_read_as_google_writes_them(words, far, long):
    page = lxml.html.fromstring(directions("B", (words[1], words[0], "via A")))
    found = location.routed(page)
    assert (found.far, found.long) == (far, long)
