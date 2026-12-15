"""Build (or rebuild) the "Happy" dashboard in PostHog from the anonymous usage events in happy/usage.py.

Needs a PostHog *personal* API key (the key in happy/usage.py can only add events). Make one at
https://us.posthog.com/settings/user-api-keys with the scopes project:read, query:read, dashboard:write
and insight:write, then:

    uv run python scripts/posthog_dashboard.py          # check every query, then build
    uv run python scripts/posthog_dashboard.py --check  # only check the queries

with the key in POSTHOG_PERSONAL_KEY, or in a git-ignored .env at the repo's root.

Running it again replaces everything on the dashboard, so edit the list below and rerun. The list is the
dashboard from top to bottom: a heading starts a section, and each chart says how wide (of 12) and tall it is.
"""
import os
import sys
from pathlib import Path

import httpx

from happy import usage

HOST = "https://us.posthog.com"
NAME = "Happy"
ACTIVE = "('app_started', 'app_active', 'turn')"


def trend(series, breakdown=None, display="ActionsLineGraph", days=30, interval="day", formula=None):
    source = {
        "kind": "TrendsQuery",
        "series": series,
        "dateRange": {"date_from": f"-{days}d"},
        "interval": interval,
        "trendsFilter": {"display": display, **({"formula": formula} if formula else {})},
    }
    if breakdown:
        source["breakdownFilter"] = {"breakdown": breakdown, "breakdown_type": "event"}
    return {"kind": "InsightVizNode", "source": source}


def number(series, days=7, formula=None):
    return trend(series, display="BoldNumber", days=days, formula=formula)


def events(event, math="total", **more):
    return {"kind": "EventsNode", "event": event, "name": event or "All events", "math": math, **more}


def where(key, value, operator="exact"):
    return {"key": key, "value": value, "operator": operator, "type": "event"}


def table(sql):
    return {"kind": "DataTableNode", "source": {"kind": "HogQLQuery", "query": " ".join(sql.split())}}


def heading(text):
    return ("heading", text)


def chart(name, description, query, width=6, height=5):
    return ("chart", name, description, query, width, height)


LAYOUT = [
    heading("## At a glance: the last 7 days"),
    chart("Installs active", "Computers that ran Happy in the last 7 days.",
          number([events(None, "dau", name="Installs active")]), 3, 3),
    chart("New installs", "Computers whose Happy is less than a week old.",
          number([events("app_started", "dau", properties=[where("installed_days", 7, "lt")])]), 3, 3),
    chart("Questions asked", "Everything asked by voice, typing or WhatsApp in the last 7 days.",
          number([events("turn")]), 3, 3),
    chart("Questions that failed", "Share of questions in the last 7 days that ended in an error.",
          number([events("turn", properties=[where("failed", ["true"])]), events("turn")], formula="A / B * 100"), 3, 3),

    heading("## Who keeps using it"),
    chart("People using Happy each day", "Computers that started Happy, were running it or asked it something that day.",
          trend([events(None, "dau", name="Active installs")], days=60)),
    chart("Do people keep using it?", "Of the computers first started in a week, how many asked Happy something in each later week.",
          {"kind": "InsightVizNode", "source": {
              "kind": "RetentionQuery",
              "dateRange": {"date_from": "-90d"},
              "retentionFilter": {
                  "targetEntity": {"id": "app_started", "name": "app_started", "type": "events"},
                  "returningEntity": {"id": "turn", "name": "turn", "type": "events"},
                  "period": "Week", "totalIntervals": 12, "retentionType": "retention_first_time"}}}),
    chart("People using Happy each week", "Computers active at least once in the 7 days up to each day.",
          trend([events(None, "weekly_active", name="Weekly active installs")], days=90)),
    chart("New installs per week", "Computers seen for the first time that week.",
          table("""
            SELECT toStartOfWeek(first) AS week, count() AS new_installs
            FROM (SELECT distinct_id, min(timestamp) AS first FROM events GROUP BY distinct_id)
            WHERE first > now() - INTERVAL 180 DAY
            GROUP BY week ORDER BY week DESC""")),

    heading("## Where it's used"),
    chart("Installs by country", "Computers active in the last 30 days, by the country their region setting names. Happy never looks it up from the internet address.",
          trend([events(None, "dau", name="Installs")], breakdown="country", display="WorldMap")),
    chart("Countries and time zones", "Computers active in the last 30 days. A blank country means only a language was set.",
          table(f"""
            SELECT properties.country AS country, properties.time_zone AS time_zone, count(DISTINCT distinct_id) AS installs,
                   countIf(event = 'turn') AS questions
            FROM events WHERE event IN {ACTIVE} AND timestamp > now() - INTERVAL 30 DAY
                              AND properties.country IS NOT NULL
            GROUP BY country, time_zone ORDER BY installs DESC, questions DESC LIMIT 100""")),

    heading("## What people use it for"),
    chart("What people ask about", "Each question's main kind of help, from the tools Happy used. 'chat' used none.",
          trend([events("turn")], breakdown="topic", display="ActionsBarValue")),
    chart("Tools used", "How often each tool ran in the last 30 days, and on how many computers. Services people added show only as 'mcp'.",
          table("""
            SELECT replaceAll(raw, '"', '') AS tool, count() AS uses, count(DISTINCT distinct_id) AS installs
            FROM events ARRAY JOIN JSONExtractArrayRaw(ifNull(properties.tools, '[]')) AS raw
            WHERE event = 'turn' AND timestamp > now() - INTERVAL 30 DAY
            GROUP BY tool ORDER BY installs DESC, uses DESC LIMIT 60""")),
    chart("Questions per day, by how they were asked", "voice, typing, whatsapp, or correction (a reply that fixed Happy's last answer).",
          trend([events("turn")], breakdown="how")),
    chart("Which model answers", "Computers by the family of model they ran questions on, in the last 30 days.",
          trend([events("turn", "dau")], breakdown="model", display="ActionsBarValue")),
    chart("What people have set up", "Of computers started in the last 30 days, how many have each feature, from their latest start.",
          table("""
            SELECT count() AS installs,
                   countIf(whatsapp = 'true') AS whatsapp_linked,
                   countIf(phones > 0) AS phone_notifications,
                   countIf(wake = 'true') AS wake_word,
                   countIf(face = 'true') AS face_shown,
                   countIf(services > 0) AS added_services,
                   round(avg(days)) AS avg_days_installed
            FROM (SELECT distinct_id,
                         argMax(toString(properties.whatsapp), timestamp) AS whatsapp,
                         argMax(toFloat(properties.phone_notifications), timestamp) AS phones,
                         argMax(toString(properties.wake_word), timestamp) AS wake,
                         argMax(toString(properties.face), timestamp) AS face,
                         argMax(toFloat(properties.services), timestamp) AS services,
                         argMax(toFloat(properties.installed_days), timestamp) AS days
                  FROM events WHERE event = 'app_started' AND timestamp > now() - INTERVAL 30 DAY
                  GROUP BY distinct_id)"""), 12, 3),

    heading("## How it's received"),
    chart("How's Happy? 👍 / 👎", "Ratings from the settings or under an answer, in the last 90 days, sent even when sharing is off.",
          trend([events("feedback")], breakdown="rating", display="ActionsBarValue", days=90), 4),
    chart("Settings people change", "Which settings are changed most, in the last 90 days.",
          trend([events("setting_changed")], breakdown="setting", display="ActionsBarValue", days=90), 4),
    chart("How long Happy stays open", "Median minutes from start to quit, for runs that quit cleanly.",
          trend([events("app_stopped", "median", math_property="minutes")], interval="week", days=90), 4),

    heading("## Is it working well?"),
    chart("Problems", "Happy's warnings, errors and crashes in the last 14 days, by how many computers saw them.",
          table("""
            SELECT properties.level AS level, properties.message AS message, properties.at AS at,
                   properties.exception AS exception, count(DISTINCT distinct_id) AS installs, count() AS times,
                   max(timestamp) AS last_seen
            FROM events WHERE event = 'problem' AND timestamp > now() - INTERVAL 14 DAY
            GROUP BY level, message, at, exception ORDER BY installs DESC, times DESC LIMIT 100"""), 12, 6),
    chart("Seconds to answer", "Median. quick = answered without the model, learned = a remembered plan, model = the model worked it out.",
          trend([events("turn", "median", math_property="seconds")], breakdown="path")),
    chart("Questions that failed (%)", "Share of questions each day that ended in an error.",
          trend([events("turn", properties=[where("failed", ["true"])]), events("turn")], formula="A / B * 100")),
    chart("WhatsApp down for 10+ minutes", "By the kind of trouble the bridge reported.",
          trend([events("whatsapp_offline")], breakdown="problem"), 4),
    chart("Phone notifications that failed", "By push service. 'gone' means the phone unsubscribed.",
          trend([events("push_failed")], breakdown="service"), 4),
    chart("WhatsApp messages sent again", "Answers and marks the phone hadn't confirmed, and how many Happy gave up on.",
          trend([events("whatsapp_redelivered")], breakdown="gave_up"), 4),

    heading("## Versions"),
    chart("Versions in use", "Computers active in the last 7 days, by Happy version and system.",
          table(f"""
            SELECT properties.version AS version, properties.os AS os, count(DISTINCT distinct_id) AS installs
            FROM events WHERE event IN {ACTIVE} AND timestamp > now() - INTERVAL 7 DAY
            GROUP BY version, os ORDER BY version DESC, installs DESC"""), 12, 4),
]

CHARTS = [item for item in LAYOUT if item[0] == "chart"]
HEADING_HEIGHT = 1


def placed():
    """Each item of LAYOUT with where it sits on PostHog's 12-wide grid: rows fill left to right, and a heading
    or a chart that does not fit starts a new row, so every tile in a row lines up."""
    x = y = row = 0
    for item in LAYOUT:
        width, height = (12, HEADING_HEIGHT) if item[0] == "heading" else item[4:6]
        if item[0] == "heading" or x + width > 12:
            y, x, row = y + row, 0, 0
        yield item, {"x": x, "y": y, "w": width, "h": height, "minW": 3, "minH": 1}
        x, row = x + width, max(row, height)
        if item[0] == "heading":
            y, x, row = y + row, 0, 0


def from_env_file():
    """The key from a git-ignored .env at the repo's root, if there is one."""
    try:
        lines = (Path(__file__).resolve().parent.parent / ".env").read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        name, _, value = line.partition("=")
        if name.strip() == "POSTHOG_PERSONAL_KEY":
            return value.strip().strip("'\"")
    return None


def main():
    key = os.environ.get("POSTHOG_PERSONAL_KEY") or from_env_file()
    if not key:
        sys.exit("Set POSTHOG_PERSONAL_KEY to a PostHog personal API key (see the top of this file).")
    api = httpx.Client(base_url=HOST, headers={"Authorization": f"Bearer {key}"}, timeout=60)

    projects = api.get("/api/projects/").raise_for_status().json()["results"]
    project = next((p for p in projects if p.get("api_token") == usage.KEY), None)
    if not project:
        sys.exit("This key can't see the project Happy sends to.")
    base = f"/api/projects/{project['id']}"

    broken = []
    for _, name, _, query, _, _ in CHARTS:
        reply = api.post(f"{base}/query/", json={"query": query["source"]})
        print(("ok    " if reply.is_success else "FAIL  ") + name)
        if not reply.is_success:
            broken.append((name, reply.text[:400]))
    for name, why in broken:
        print(f"\n{name}:\n  {why}")
    if broken:
        sys.exit("\nNothing was changed.")
    if "--check" in sys.argv:
        return

    boards = api.get(f"{base}/dashboards/", params={"limit": 200}).raise_for_status().json()["results"]
    board = next((b for b in boards if b["name"] == NAME and not b.get("deleted")), None)
    if board:
        old = api.get(f"{base}/dashboards/{board['id']}/").raise_for_status().json().get("tiles", [])
        for tile in old:
            if tile.get("insight"):
                api.patch(f"{base}/insights/{tile['insight']['id']}/", json={"deleted": True}).raise_for_status()
        texts = [{"id": tile["id"], "deleted": True} for tile in old if tile.get("text")]
        if texts:
            api.patch(f"{base}/dashboards/{board['id']}/", json={"tiles": texts}).raise_for_status()
    else:
        board = api.post(f"{base}/dashboards/", json={"name": NAME}).raise_for_status().json()
    api.patch(f"{base}/dashboards/{board['id']}/", json={
        "description": "Anonymous usage from happy/usage.py, most important first. Built by scripts/posthog_dashboard.py.",
    }).raise_for_status()

    # THE CHARTS FIRST, THEN EVERY TILE'S PLACE IN ONE GO, WITH THE HEADINGS AS TEXT TILES.
    made = {}
    for _, name, description, query, _, _ in CHARTS:
        insight = api.post(f"{base}/insights/", json={
            "name": name, "description": description, "query": query, "dashboards": [board["id"]],
        }).raise_for_status().json()
        made[name] = insight["id"]
    tiles = {tile["insight"]["id"]: tile["id"]
             for tile in api.get(f"{base}/dashboards/{board['id']}/").raise_for_status().json()["tiles"]
             if tile.get("insight") and not tile.get("deleted")}
    order = []
    for item, place in placed():
        layouts = {"sm": place, "xs": {**place, "x": 0, "w": 1}}
        if item[0] == "heading":
            order.append({"text": {"body": item[1]}, "layouts": layouts})
        else:
            order.append({"id": tiles[made[item[1]]], "layouts": layouts})
    api.patch(f"{base}/dashboards/{board['id']}/", json={"tiles": order}).raise_for_status()
    print(f"\n{HOST}/project/{project['id']}/dashboard/{board['id']}")


if __name__ == "__main__":
    main()
