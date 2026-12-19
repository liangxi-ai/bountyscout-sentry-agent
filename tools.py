"""Four read-only scouting tools; stdlib only. MIT licensed (see README).

Built-in examples are synthetic fixtures, NOT verified or current offers.
Use --corpus with your own timestamped public captures for factual replay.
"""
import copy
from datetime import date, datetime, timezone
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import urllib.parse
import urllib.request


class SemanticEmptyPageError(ValueError):
    """HTTP succeeded, but the page contains no usable rules."""


_ALLOWED_HOSTS = {"earn.superteam.fun", "dev.to"}
_MAX_PAGE = 2_000_000
_SHELL_MARKERS = ("please enable javascript", "enable javascript to run",
                  "verify you are human", "just a moment", "checking your browser",
                  "access denied", "captcha", "cf-chl-")
_NOISE = '<script type="application/json">' + json.dumps({
    "hydration": [{"component": "ListingCard", "cache": "public-ui-state", "key": i}
                  for i in range(100)]
}) + '</script><style>.card{display:flex;color:#222}</style>'


def _fixture(key, title, **changes):
    item = dict(id=key, title=title, url="https://earn.superteam.fun/", region="GLOBAL",
                deposit_usdc=0, min_volume_usd=0, deadline="2099-12-31",
                reward_usd=1500, hours=20, provenance="synthetic-demo-not-a-real-offer")
    item.update(changes)
    rules = (f"{title}. Open source implementation and a public repository are required. "
             f"Region: {item['region']}. Deadline: {item['deadline']}. "
             f"Reward USD: {item['reward_usd']}. Deposit USDC: {item['deposit_usdc']}. "
             f"Minimum trading volume USD: {item['min_volume_usd']}. "
             "Judges evaluate functionality, documentation, and reproducible tests. "
             "Read the official rules before applying; awards are not guaranteed.")
    item["html"] = f"<html><body><main><h1>{title}</h1><p>{rules}</p></main>{_NOISE}</body></html>"
    return item


_CORPUS = [
    _fixture("global-dev", "Global open-source developer bounty"),
    _fixture("ukraine", "Ukraine community developer bounty", region="UA"),
    _fixture("deposit", "Activate reward with a 20 USDC deposit", deposit_usdc=20),
    _fixture("volume", "Trading campaign requiring $100,000 volume", min_volume_usd=100000),
    dict(_fixture("shell", "Public listing with a broken rules page"),
         html='<html><body><div id="root"></div>Please enable JavaScript' + _NOISE + '</body></html>'),
    _fixture("dev-ai", "DEV.to AI agent challenge (illustrative rules)",
             url="https://dev.to/challenges", reward_usd=3000, hours=30),
]


def _public_url(url):
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname not in _ALLOWED_HOSTS
            or parsed.username or parsed.password or parsed.port not in (None, 443)):
        raise ValueError("Page URL must be public HTTPS on earn.superteam.fun or dev.to")
    return url


class _PublicRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, _public_url(newurl))


def _download(url):
    request = urllib.request.Request(_public_url(url), headers={
        "User-Agent": "BountyScout/1.0 (public research; no authentication)",
        "Accept": "text/html,application/json",
    })
    with urllib.request.build_opener(_PublicRedirect()).open(request, timeout=20) as response:
        body = response.read(_MAX_PAGE + 1)
    if len(body) > _MAX_PAGE:
        raise ValueError("Page exceeds 2 MB safety limit")
    return body.decode("utf-8", errors="replace")


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden, self.text, self.links = 0, [], []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "template", "svg"):
            self.hidden += 1
        if tag == "a":
            self.links.extend(value for key, value in attrs if key == "href" and value)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template", "svg"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)


def fetch_live_listings(limit=6, *, live=False, corpus=None):
    """Return independent listing dicts. Default: six reproducible demo captures.

    --live discovers links, without inventing eligibility metadata. --corpus
    accepts a JSON array of captured dicts (html required; other fields may be
    unknown). Network errors propagate; live never silently falls back to demo.
    """
    if not isinstance(limit, int) or isinstance(limit, bool) or not 0 <= limit <= 100:
        raise ValueError("limit must be an integer between 0 and 100")
    if live and corpus:
        raise ValueError("live and corpus are mutually exclusive")
    if not limit:
        return []
    if corpus:
        items = json.loads(Path(corpus).read_text(encoding="utf-8"))
        if not isinstance(items, list):
            raise ValueError("corpus must be a JSON array")
        for item in items:
            if not isinstance(item, dict) or any(not isinstance(item.get(k), str)
                                                for k in ("id", "title", "url", "html")):
                raise ValueError("corpus items require string id, title, url, html")
            _public_url(item["url"])
        return copy.deepcopy(items[:limit])
    if not live:
        return copy.deepcopy(_CORPUS[:limit])
    items, seen = [], set()
    # Split the budget so DEV is represented even when Earn has many links.
    for source in ("https://earn.superteam.fun/", "https://dev.to/challenges"):
        page = _Page()
        page.feed(_download(source))
        quota = max(1, limit - 1) if "superteam" in source else limit
        for href in page.links:
            url = urllib.parse.urljoin(source, href).split("#")[0].split("?")[0]
            parsed = urllib.parse.urlsplit(url)
            if parsed.hostname != urllib.parse.urlsplit(source).hostname:
                continue
            if not ("/listings/" in parsed.path or
                    (parsed.hostname == "dev.to" and re.search(r"/devteam/.*(challenge|sentry)", parsed.path))):
                continue
            _public_url(url)
            if url not in seen:
                seen.add(url)
                items.append(dict(id=f"live-{len(items)+1}", title=parsed.path.strip("/"),
                                  url=url, provenance="live-unverified",
                                  captured_at=datetime.now(timezone.utc).isoformat()))
            if len(items) >= quota:
                break
        if len(items) >= limit:
            break
    if not items:
        raise SemanticEmptyPageError("Discovery returned no public listing links; capture a corpus instead")
    return items[:limit]


def fetch_rules_page(listing, compact=False):
    """Naive returns raw 200 content; compact validates semantics then caps at 600 chars."""
    raw = listing.get("html")
    if raw is None:
        raw = _download(listing["url"])
    if not isinstance(raw, str):
        raise ValueError("html must be a string")
    if not compact:
        return raw
    page = _Page()
    page.feed(raw)
    text = re.sub(r"\s+", " ", " ".join(page.text)).strip()
    if len(text) < 80 or any(marker in raw.lower() for marker in _SHELL_MARKERS):
        raise SemanticEmptyPageError(f"No usable rules for {listing.get('id', 'unknown')}: empty SPA/anti-bot page")
    fields = {key: listing.get(key, "unknown") for key in
              ("title", "region", "deadline", "deposit_usdc", "min_volume_usd", "reward_usd")}
    # Keep bounded fields AND genuine body text; never turn metadata into fake rules.
    header = "; ".join(f"{key}={str(value)[:45]}" for key, value in fields.items())[:350]
    return (header + " | Rules: " + text[:600 - len(header) - 10])[:600]


def check_eligibility(listing):
    """Fast local guardrail, not legal advice. Unknown live fields are provisional."""
    reasons, warnings = [], []
    region = listing.get("region")
    applicant = listing.get("applicant_region", os.getenv("SCOUT_REGION", "GLOBAL"))
    if not isinstance(applicant, str) or not applicant.strip():
        applicant = "GLOBAL"
    applicant = applicant.upper()
    if region is not None and not isinstance(region, str):
        reasons.append("Invalid region")
    elif region and region.upper() not in ("GLOBAL", "WORLDWIDE", applicant):
        reasons.append(f"Region locked to {region}; applicant={applicant}")
    for key, label in (("deposit_usdc", "Upfront deposit"), ("min_volume_usd", "Trading volume")):
        value = listing.get(key)
        if value is None:
            warnings.append(f"Unknown {key}; verify official rules")
        elif (isinstance(value, bool) or not isinstance(value, (int, float))
              or not math.isfinite(value) or value < 0):
            reasons.append(f"Invalid {key}")
        elif value > 0:
            reasons.append(f"{label} required: {value}; rejected by no-capital policy")
    deadline = listing.get("deadline")
    if deadline:
        try:
            if date.fromisoformat(deadline) < date.today():
                reasons.append("Deadline has passed")
        except (ValueError, TypeError):
            reasons.append("Invalid deadline")
    else:
        warnings.append("Unknown deadline; verify official rules")
    if not region:
        warnings.append("Unknown region; verify official rules")
    return dict(eligible=not reasons, reason="; ".join(reasons) or
                ("Provisionally eligible; metadata incomplete" if warnings else "Passes deterministic policy"),
                warnings=warnings)


def score_opportunity(listing, eligibility):
    """Explainable 100-point heuristic; no model-generated eligibility or scores."""
    if not eligibility["eligible"]:
        return dict(score=0, rating="C", breakdown={"policy_rejection": 0})
    reward, hours = listing.get("reward_usd"), listing.get("hours")
    known = all(isinstance(v, (int, float)) and not isinstance(v, bool)
                and math.isfinite(v) and v > 0 for v in (reward, hours))
    breakdown = dict(policy_pass=30, reward_per_hour=min(40, round(reward / hours / 5)) if known else 0,
                     global_access=15 if listing.get("region") == "GLOBAL" else 0,
                     metadata_complete=15 if not eligibility.get("warnings") else 0)
    score = min(100, sum(breakdown.values()))
    if eligibility.get("warnings"):
        score = min(score, 40)
    return dict(score=score, rating="S" if score >= 85 else "A" if score >= 70 else "B" if score >= 50 else "C",
                breakdown=breakdown)
