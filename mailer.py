"""Behind the Price: new-part email alerts.

Once a day this checks every series page on behindtheprice.media. A part
counts as "live" once its section on the series page has a video. When a
part goes live that we haven't seen before, it sends one email to the
Buttondown list about it.

Safety rails:
  - The first run only records what is already live and sends nothing.
  - At most one email per run. If two parts go live at once, the second
    goes out on the next day's run.
  - If the page looks broken (no live parts found) or suddenly shows 3+ new
    parts at once, it sends nothing and fails, so GitHub emails you.

Modes (env MODE):
  check   normal run: send an email if a new part is live (default)
  dry     print what would be sent, send nothing, change nothing
  draft   save a preview of the latest part as a Buttondown draft (not sent)
"""

import json
import os
import socket
import sys
import time
from datetime import date
from pathlib import Path
from urllib.parse import urljoin

import requests
import urllib3.util.connection
from bs4 import BeautifulSoup

# GitHub's runners have no IPv6 route; force IPv4 so a site's IPv6 address
# can't cause "Network is unreachable".
urllib3.util.connection.allowed_gai_family = lambda: socket.AF_INET

RETRY_WAITS = [30, 90, 180]  # seconds between attempts when the site can't be reached
FAIL_AFTER_DAYS = 3          # only fail the run (and email you) after this many days unreachable

SITE = os.environ.get("SITE_URL", "https://behindtheprice.media").rstrip("/") + "/"
API = "https://api.buttondown.com/v1/emails"
STATE_FILE = Path(__file__).with_name("state.json")
MAX_NEW_AT_ONCE = 2  # more than this looks like a site restructure, not a release

UA = {"User-Agent": "behindtheprice-mailer (+https://behindtheprice.media)"}


class SiteUnreachable(Exception):
    pass


def fetch(url: str) -> BeautifulSoup:
    for attempt, wait in enumerate([0] + RETRY_WAITS):
        if wait:
            print(f"Couldn't reach the site; retrying in {wait}s (attempt {attempt + 1})")
            time.sleep(wait)
        try:
            r = requests.get(url, headers=UA, timeout=30)
            if r.status_code >= 500:
                last = f"HTTP {r.status_code}"
                continue
            r.raise_for_status()
            return BeautifulSoup(r.text, "html.parser")
        except (requests.ConnectionError, requests.Timeout) as e:
            last = str(e)
    raise SiteUnreachable(f"{url}: {last}")


def series_urls() -> list[str]:
    soup = fetch(urljoin(SITE, "series/"))
    urls = []
    for a in soup.select('a[href*="/series/"]'):
        url = urljoin(SITE, a["href"]).split("#")[0]
        path = url.replace(SITE, "").strip("/").split("/")
        # only /series/<slug>/, not /series/ itself or deeper pages
        if len(path) == 2 and path[0] == "series" and url not in urls:
            urls.append(url)
    return urls


def live_parts(series_url: str) -> list[dict]:
    soup = fetch(series_url)
    series_title = (soup.select_one("h1").get_text(" ", strip=True)
                    if soup.select_one("h1") else "")
    slug = series_url.rstrip("/").split("/")[-1]
    parts = []
    for sec in soup.select("section.part"):
        part_id = sec.get("aria-labelledby", "")
        heading = sec.select_one("h3") or sec.select_one("h2")
        if not part_id or not heading:
            continue
        has_video = sec.select_one("[data-embed], iframe, a.yt-poster") is not None
        if not has_video:
            continue  # "coming soon" parts don't count
        num = sec.select_one(".part__num")
        claim = sec.select_one(".key-claim")
        if claim:
            for label in claim.select(".label"):
                label.decompose()
        video = sec.select_one("a.yt-poster")
        parts.append({
            "key": f"{slug}#{part_id}",
            "series_title": series_title,
            "series_url": series_url,
            "anchor": part_id,
            "num": num.get_text(strip=True) if num else "",
            "title": heading.get_text(" ", strip=True),
            "claim": claim.get_text(" ", strip=True) if claim else "",
            "video": video["href"] if video else "",
        })
    return parts


def build_email(p: dict) -> tuple[str, str]:
    num = p["num"].lstrip("0") or p["num"]
    part_label = f"Part {num}" if num else "New part"
    if num == "1" and p["series_title"]:
        subject = f"New series: {p['series_title']}"
        intro = f"**A new series just started: {p['series_title']}. Part 1 is out.**"
    else:
        subject = f"{part_label} is out: {p['title']}"
        intro = (f"**{part_label} of {p['series_title']} is out.**" if p["series_title"]
                 else f"**{part_label} is out.**")
    lines = [
        intro,
        "",
        f"## {p['title']}",
        "",
    ]
    if p["claim"]:
        lines += [p["claim"], ""]
    lines += [f"[Watch it, with every source listed →]({p['series_url']}#{p['anchor']})", ""]
    if p["video"]:
        lines += [f"Prefer YouTube? [Watch the full part there]({p['video']}).", ""]
    lines += ["Behind the Price"]
    return subject, "\n".join(lines)


def send(subject: str, body: str, status: str) -> None:
    key = os.environ.get("BUTTONDOWN_API_KEY")
    if not key:
        sys.exit("BUTTONDOWN_API_KEY secret is not set. See README.")
    headers = {"Authorization": f"Token {key}", "Content-Type": "application/json"}
    if status == "about_to_send":
        headers["X-Buttondown-Live-Dangerously"] = "true"
    r = requests.post(API, headers=headers, timeout=30,
                      json={"subject": subject, "body": body, "status": status})
    if r.status_code >= 300:
        sys.exit(f"Buttondown API error {r.status_code}: {r.text[:500]}")
    print(f"Buttondown accepted the email ({status}): {subject}")


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"initialized": False, "seen": []}


def stats() -> None:
    """Print subscriber counts only (the repo's logs are public: no addresses)."""
    key = os.environ.get("BUTTONDOWN_API_KEY")
    if not key:
        sys.exit("BUTTONDOWN_API_KEY secret is not set. See README.")
    headers = {"Authorization": f"Token {key}"}
    url = "https://api.buttondown.com/v1/subscribers"
    for label, params in [("All subscribers", {}),
                          ("Confirmed (receive emails)", {"type": "regular"}),
                          ("Signed up, not confirmed yet", {"type": "unactivated"}),
                          ("Unsubscribed", {"type": "unsubscribed"})]:
        r = requests.get(url, headers=headers, timeout=30, params={**params, "page_size": 1})
        print(f"{label}: {r.json().get('count', '?') if r.ok else f'error {r.status_code}'}")


def main() -> None:
    mode = os.environ.get("MODE", "check")
    if mode == "stats":
        stats()
        return
    state = load_state()
    try:
        parts = [p for url in series_urls() for p in live_parts(url)]
    except SiteUnreachable as e:
        since = state.get("unreachable_since") or date.today().isoformat()
        days = (date.today() - date.fromisoformat(since)).days
        print(f"Site unreachable after retries ({e}). Down since {since}. Sent nothing.")
        if mode == "check" and "unreachable_since" not in state:
            state["unreachable_since"] = since
            STATE_FILE.write_text(json.dumps(state, indent=2) + "\n")
        if days >= FAIL_AFTER_DAYS:
            sys.exit(f"behindtheprice.media has been unreachable for {days} days. Check the site.")
        print("Probably a temporary network blip; will try again tomorrow.")
        return
    if state.pop("unreachable_since", None) and mode == "check":
        STATE_FILE.write_text(json.dumps(state, indent=2) + "\n")
    print(f"Found {len(parts)} live part(s): " + ", ".join(p["key"] for p in parts))
    if not parts:
        sys.exit("Found no live parts. The site may be down or its layout changed. Sent nothing.")

    if mode == "draft":
        subject, body = build_email(parts[-1])
        send("[PREVIEW] " + subject, body, "draft")
        return

    new = [p for p in parts if p["key"] not in state["seen"]]

    if not state["initialized"]:
        print("First run: recording what's already live. No email sent.")
        if mode != "dry":
            STATE_FILE.write_text(json.dumps(
                {"initialized": True, "seen": [p["key"] for p in parts]}, indent=2) + "\n")
        return

    if not new:
        print("Nothing new. No email sent.")
        return
    if len(new) > MAX_NEW_AT_ONCE:
        sys.exit(f"{len(new)} new parts at once looks like a site change, not a release. "
                 "Sent nothing. Check the site, then run the 'reset' step in the README.")

    part = new[0]
    subject, body = build_email(part)
    print(f"\nSubject: {subject}\n\n{body}\n")
    if mode == "dry":
        print("Dry run: nothing sent.")
        return
    send(subject, body, "about_to_send")
    state["seen"].append(part["key"])
    STATE_FILE.write_text(json.dumps(state, indent=2) + "\n")
    if len(new) > 1:
        print(f"{len(new) - 1} more new part(s) will go out on the next run.")


if __name__ == "__main__":
    main()
