#!/usr/bin/env python3
"""
carveno_perpetual_agent.py
CARVENO BD - perpetual two-channel publishing agent.

  page  -> Facebook Page feed  (100% English, authority/education)
  group -> Facebook Group feed (Banglish/Bengali, community engagement)

Modes:
  python carveno_perpetual_agent.py --mode serve
  python carveno_perpetual_agent.py --mode once --slot page
  python carveno_perpetual_agent.py --mode once --slot group --force
"""
from __future__ import annotations

import argparse
import copy
import functools
import hashlib
import json
import logging
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

import feedparser
import requests
from dotenv import load_dotenv

load_dotenv()

# ----------------------------------------------------------------------------
# Paths and constants
# ----------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
STATE_DIR = BASE_DIR / "state"
OUTBOX_DIR = BASE_DIR / "outbox"
LOG_DIR = BASE_DIR / "logs"
STATE_FILE = STATE_DIR / "state.json"
PAUSE_FILE = BASE_DIR / "PAUSED"

DHAKA = ZoneInfo("Asia/Dhaka")
QUIZ_WEEKDAY = 3                 # Thursday (Monday = 0)
MAX_SLOT_ATTEMPTS = 6
SLOT_RETRY_BASE_S = 600          # 10 min, doubled per failed attempt
SLOT_WINDOW_HOURS = 3            # a slot may run up to 3h after its time
USER_AGENT = "CarvenoBD-Agent/1.0"
DEFAULT_FEEDS = (
    "https://www.motortrend.com/feed/,"
    "https://www.carscoops.com/feed/,"
    "https://www.autocar.co.uk/rss"
)
GRAPH_RATE_LIMIT_CODES = {4, 17, 32, 613}
GRAPH_TRANSIENT_CODES = {1, 2}
TAG_RE = re.compile(r"<[^>]+>")
BENGALI_RE = re.compile(r"[\u0980-\u09FF]")
BANGLISH_RE = re.compile(
    r"\b(ami|apni|apnar|bhai|vai|kemon|koto|kivabe|bolen|korben|korun|janan|"
    r"kamente|dhakar|gari|tel|jam)\b", re.IGNORECASE)
FIRST_PERSON_RE = re.compile(r"\b(I|I'm|I've|my|My|me)\b")

PAGE_TAGS = ("#CarvenoBD", "#DhakaCars", "#BangladeshAutomotive", "#JDMCulture",
             "#PreOwnedCars", "#ReconditionedCars", "#CarNews", "#ToyotaBangladesh",
             "#CarEnthusiast", "#AutomotiveBD", "#DhakaTraffic", "#DriveDhaka",
             "#BangladeshCars")
GROUP_TAGS = ("#CarvenoBDOfficial", "#CarCultureBD", "#DhakaCars", "#DhakaTraffic",
              "#CarEnthusiastsBD", "#BanglaCarLover", "#JDM_Bangladesh", "#CarsOfDhaka",
              "#BangladeshCarCulture", "#CarCareBD", "#PreOwnedCarsBD")

WEATHER_CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "depositing rime fog", 51: "light drizzle", 53: "moderate drizzle",
    55: "dense drizzle", 61: "slight rain", 63: "moderate rain", 65: "heavy rain",
    80: "slight rain showers", 81: "moderate rain showers", 82: "violent rain showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with heavy hail",
}

SYSTEM_PROMPT = """You are the content engine for CARVENO BD, a reconditioned and pre-owned car business in Dhaka, Bangladesh (owner: Tanvir Shuvo), specialising in JDM vehicles and automotive community content.

ABSOLUTE RULES
1. Every post is factual, actionable and utility-focused: automotive news, Dhaka traffic and fuel facts, maintenance procedures, market and duty/tax guidance, technical trivia, auction-sheet advice, community polls.
2. NO fiction, NO storytelling, NO narrative scenes, NO personal anecdotes, NO first-person experiences, NO imaginary customers or scenarios.
3. Never invent statistics, prices, exchange rates, duty percentages, sales figures, dates or news. Use a number only if it appears in CONTEXT, and name its source. If a fact cannot be verified from CONTEXT or established mechanical knowledge, do not state it; give a verification step instead (for example: "confirm the current NBR SRO").
4. Never copy article text. Paraphrase and name the outlet.
5. Never guarantee vehicle condition, pricing or resale value. For safety-critical repairs, recommend a qualified mechanic.
6. Never make claims about competitors or named individuals.
7. Do not write hashtags. The system appends mandatory hashtags.
8. Follow the CHANNEL_RULES in the user message exactly.
9. Output ONLY one JSON object with keys: "topic" (string), "text" (string), "answer" (string or null)."""

log = logging.getLogger("carveno")


# ----------------------------------------------------------------------------
# Environment helpers and configuration
# ----------------------------------------------------------------------------
def _env(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


def _env_bool(name: str, default: bool = False) -> bool:
    value = _env(name, "").lower()
    if not value:
        return default
    return value in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Config:
    llm_provider: str
    openai_api_key: str
    openai_model: str
    anthropic_api_key: str
    anthropic_model: str
    graph_version: str
    fb_page_id: str
    fb_page_token: str
    fb_group_id: str
    fb_group_token: str
    group_publish_enabled: bool
    page_time: str
    group_time: str
    feed_urls: tuple[str, ...]
    max_news_items: int
    dry_run: bool

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            llm_provider=_env("LLM_PROVIDER", "openai").lower(),
            openai_api_key=_env("OPENAI_API_KEY"),
            openai_model=_env("OPENAI_MODEL", "gpt-4o-mini"),
            anthropic_api_key=_env("ANTHROPIC_API_KEY"),
            anthropic_model=_env("ANTHROPIC_MODEL", "claude-3-5-haiku-latest"),
            graph_version=_env("GRAPH_API_VERSION", "v20.0"),
            fb_page_id=_env("FB_PAGE_ID"),
            fb_page_token=_env("FB_PAGE_ACCESS_TOKEN"),
            fb_group_id=_env("FB_GROUP_ID"),
            fb_group_token=_env("FB_GROUP_ACCESS_TOKEN"),
            group_publish_enabled=_env_bool("GROUP_PUBLISH_ENABLED", False),
            page_time=_env("PAGE_TIME", "09:00"),
            group_time=_env("GROUP_TIME", "19:00"),
            feed_urls=tuple(u.strip() for u in _env("NEWS_FEEDS", DEFAULT_FEEDS).split(",")
                            if u.strip()),
            max_news_items=int(_env("MAX_NEWS_ITEMS", "10")),
            dry_run=_env_bool("DRY_RUN", False),
        )

    def validate(self) -> None:
        errors: list[str] = []
        if self.llm_provider not in ("openai", "anthropic"):
            errors.append("LLM_PROVIDER must be 'openai' or 'anthropic'")
        if self.llm_provider == "openai" and not self.openai_api_key:
            errors.append("OPENAI_API_KEY missing")
        if self.llm_provider == "anthropic" and not self.anthropic_api_key:
            errors.append("ANTHROPIC_API_KEY missing")
        if not self.dry_run:
            if not (self.fb_page_id and self.fb_page_token):
                errors.append("FB_PAGE_ID / FB_PAGE_ACCESS_TOKEN missing")
            if self.group_publish_enabled and not (self.fb_group_id and self.fb_group_token):
                errors.append("FB_GROUP_ID / FB_GROUP_ACCESS_TOKEN missing")
        for label, value in (("PAGE_TIME", self.page_time), ("GROUP_TIME", self.group_time)):
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
                errors.append(f"{label} must be HH:MM (Asia/Dhaka)")
        if errors:
            raise SystemExit("Configuration error: " + "; ".join(errors))
            # ----------------------------------------------------------------------------
# Logging
# ----------------------------------------------------------------------------
def setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s",
                            "%Y-%m-%d %H:%M:%S")
    file_handler = RotatingFileHandler(LOG_DIR / "carveno.log", maxBytes=5_000_000,
                                       backupCount=5, encoding="utf-8")
    console = logging.StreamHandler(sys.stdout)
    for handler in (file_handler, console):
        handler.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=[file_handler, console], force=True)


# ----------------------------------------------------------------------------
# Error model, backoff and HTTP helpers
# ----------------------------------------------------------------------------
class TransientError(Exception):
    """Retryable: network failure, HTTP 429/5xx, Graph rate limit."""


class PermanentError(Exception):
    """Non-retryable: invalid token, missing permission, bad request."""


def with_backoff(max_attempts: int = 5, base: float = 2.0, cap: float = 300.0
                 ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Exponential backoff with jitter for TransientError only."""
    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            for attempt in range(1, max_attempts + 1):
                try:
                    return fn(*args, **kwargs)
                except TransientError as exc:
                    if attempt == max_attempts:
                        raise
                    delay = min(cap, base ** attempt) + random.uniform(0, 1.5)
                    log.warning("%s transient failure (attempt %d/%d): %s; retrying in %.1fs",
                                fn.__name__, attempt, max_attempts, exc, delay)
                    time.sleep(delay)
        return wrapper
    return decorator


def _http(method: str, url: str, timeout: float = 60, **kwargs: Any) -> requests.Response:
    try:
        resp = requests.request(method, url, timeout=timeout, **kwargs)
    except requests.RequestException as exc:
        raise TransientError(f"network error: {exc.__class__.__name__}") from exc
    if resp.status_code == 429 or resp.status_code >= 500:
        raise TransientError(f"HTTP {resp.status_code} from {url.split('/')[2]}")
    return resp


# ----------------------------------------------------------------------------
# Meta Graph API (v20.0+): Page and Group feed publishing
# ----------------------------------------------------------------------------
@with_backoff(max_attempts=5, base=3.0, cap=900.0)
def graph_post(cfg: Config, path: str, token: str, data: dict[str, str]) -> dict[str, Any]:
    """POST https://graph.facebook.com/{version}/{path}; maps Graph errors to retry classes."""
    url = f"https://graph.facebook.com/{cfg.graph_version}/{path}"
    try:
        resp = requests.post(url, data={**data, "access_token": token}, timeout=30)
    except requests.RequestException as exc:
        raise TransientError(f"network error posting to Graph: {exc.__class__.__name__}") from exc
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.ok and isinstance(body, dict) and "id" in body:
        return body
    error = body.get("error", {}) if isinstance(body, dict) else {}
    code = error.get("code")
    detail = f"HTTP {resp.status_code} code={code} message={error.get('message', resp.text[:200])}"
    if (resp.status_code == 429 or resp.status_code >= 500
            or code in GRAPH_RATE_LIMIT_CODES | GRAPH_TRANSIENT_CODES):
        raise TransientError(detail)
    raise PermanentError(detail)


def publish(cfg: Config, channel: str, text: str) -> str:
    """Publish to Page or Group feed. Returns the Graph object id or an outbox reference."""
    if cfg.dry_run:
        return _write_outbox(channel, text, "dry-run")
    if channel == "page":
        return graph_post(cfg, f"{cfg.fb_page_id}/feed", cfg.fb_page_token,
                          {"message": text})["id"]
    if not cfg.group_publish_enabled:
        return _write_outbox(channel, text, "queued-manual")
    try:
        return graph_post(cfg, f"{cfg.fb_group_id}/feed", cfg.fb_group_token,
                          {"message": text})["id"]
    except PermanentError as exc:
        log.error("Group publish rejected by Meta (%s); saved to outbox for manual posting", exc)
        return _write_outbox(channel, text, "queued-manual")


def _write_outbox(channel: str, text: str, status: str) -> str:
    OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(DHAKA).strftime("%Y%m%d_%H%M%S")
    path = OUTBOX_DIR / f"{stamp}_{channel}_{status}.txt"
    path.write_text(text + "\n", encoding="utf-8")
    log.info("saved to outbox: %s", path.name)
    return f"outbox:{path.name}"


# ----------------------------------------------------------------------------
# LLM integration (OpenAI or Anthropic; JSON output enforced)
# ----------------------------------------------------------------------------
def _openai(cfg: Config, system: str, user: str) -> str:
    resp = _http("POST", "https://api.openai.com/v1/chat/completions",
                 headers={"Authorization": f"Bearer {cfg.openai_api_key}"},
                 json={"model": cfg.openai_model, "temperature": 0.5,
                       "response_format": {"type": "json_object"},
                       "messages": [{"role": "system", "content": system},
                                    {"role": "user", "content": user}]},
                 timeout=90)
    if not resp.ok:
        raise PermanentError(f"OpenAI HTTP {resp.status_code}: {resp.text[:200]}")
    return str(resp.json()["choices"][0]["message"]["content"])


def _anthropic(cfg: Config, system: str, user: str) -> str:
    resp = _http("POST", "https://api.anthropic.com/v1/messages",
                 headers={"x-api-key": cfg.anthropic_api_key,
                          "anthropic-version": "2023-06-01",
                          "content-type": "application/json"},
                 json={"model": cfg.anthropic_model, "max_tokens": 1200, "temperature": 0.5,
                       "system": system,
                       "messages": [{"role": "user", "content": user}]},
                 timeout=90)
    if not resp.ok:
        raise PermanentError(f"Anthropic HTTP {resp.status_code}: {resp.text[:200]}")
    return "".join(block.get("text", "") for block in resp.json()["content"]
                   if block.get("type") == "text")


@with_backoff(max_attempts=4, base=3.0, cap=120.0)
def llm_complete(cfg: Config, system: str, user: str) -> str:
    if cfg.llm_provider == "anthropic":
        return _anthropic(cfg, system, user)
    return _openai(cfg, system, user)


def parse_json_object(raw: str) -> dict[str, Any]:
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        raise ValueError("no JSON object in LLM output")
    data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("LLM output is not a JSON object")
    return data


# ----------------------------------------------------------------------------
# Live context: RSS automotive news and Dhaka weather
# ----------------------------------------------------------------------------
def _parse_published(entry: Any) -> Optional[datetime]:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    return datetime(*parsed[:6], tzinfo=ZoneInfo("UTC")).astimezone(DHAKA)


def fetch_news(cfg: Config) -> list[dict[str, str]]:
    cutoff = datetime.now(DHAKA) - timedelta(hours=72)
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for url in cfg.feed_urls:
        try:
            resp = _http("GET", url, timeout=20, headers={"User-Agent": USER_AGENT})
            resp.raise_for_status()
        except (TransientError, requests.RequestException) as exc:
            log.warning("feed skipped %s: %s", url, exc)
            continue
        feed = feedparser.parse(resp.content)
        source = str(feed.feed.get("title", url))
        for entry in feed.entries:
            title = str(entry.get("title", "")).strip()
            key = title.lower()
            if not title or key in seen:
                continue
            published = _parse_published(entry)
            if published and published < cutoff:
                continue
            summary = re.sub(r"\s+", " ", TAG_RE.sub(" ", str(entry.get("summary", "")))).strip()
            seen.add(key)
            items.append({
                "title": title,
                "source": source,
                "link": str(entry.get("link", "")),
                "published_dhaka": published.isoformat() if published else "",
                "summary": summary[:400],
            })
    items.sort(key=lambda item: item["published_dhaka"], reverse=True)
    log.info("news items collected: %d", len(items))
    return items[: cfg.max_news_items]


def fetch_dhaka_weather() -> Optional[dict[str, Any]]:
    params = {
        "latitude": 23.8103,
        "longitude": 90.4125,
        "timezone": "Asia/Dhaka",
        "current": "temperature_2m,relative_humidity_2m,precipitation,weather_code",
    }
    try:
        resp = _http("GET", "https://api.open-meteo.com/v1/forecast", timeout=20, params=params)
        resp.raise_for_status()
        current = resp.json()["current"]
        return {
            "temperature_c": current["temperature_2m"],
            "relative_humidity_pct": current["relative_humidity_2m"],
            "precipitation_mm": current["precipitation"],
            "condition": WEATHER_CODES.get(current["weather_code"], "unknown"),
            "observed_at_dhaka": current["time"],
        }
    except (TransientError, requests.RequestException, KeyError, ValueError) as exc:
        log.warning("weather unavailable: %s", exc)
        return None


def build_context(cfg: Config) -> dict[str, Any]:
    return {
        "date_dhaka": datetime.now(DHAKA).strftime("%A, %d %B %Y, %H:%M"),
        "weather_dhaka": fetch_dhaka_weather(),
        "news": fetch_news(cfg),
    }
    # ----------------------------------------------------------------------------
# Content matrix, channel rules and fallback posts
# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Topic:
    name: str
    page_brief: str
    group_brief: str


WEEK_MATRIX: dict[int, Topic] = {
    0: Topic(
        "Dhaka Traffic Patterns & Commute/Fuel Optimization Hacks",
        "Fuel-saving driving and vehicle-setup facts for stop-start Dhaka traffic: tyre pressure, smooth throttle, following distance, roof-rack drag, air filter.",
        "Jam-e tel bachanor 3 practical tips; ask members which Dhaka route burns most fuel; add a poll with 3 routes."),
    1: Topic(
        "Practical Car Maintenance, Hybrid Battery Health & DIY Technical Checks",
        "Hybrid high-voltage battery care (cooling intake cleanliness, 12V auxiliary battery, meaning of DTC P0A80), plus safe DIY checks with the engine off.",
        "Quick DIY check hack (12V terminals, coolant when cold, tyre pressure); poll on which check members do monthly."),
    2: Topic(
        "Local (Bangladesh) & Global Automotive Industry News & Tax/Policy Updates",
        "Summarise supplied CONTEXT news factually with outlet names. For Bangladesh duty/tax: direct readers to verify the current NBR SRO and engine-capacity band; state no rates unless they appear in CONTEXT.",
        "Discuss one supplied news item or a duty-verification tip; poll on how a duty change would affect buying decisions."),
    3: Topic(
        "Technical Trivia & Vehicle Model Identification Quiz",
        "One model-identification quiz with 3 factual clues. Do not reveal the answer in the text; place the correct answer in the 'answer' field.",
        "Interactive identification quiz with 3 clues in Banglish; answer goes in the 'answer' field and is revealed the next day."),
    4: Topic(
        "Weekend Drives, Road Safety & 'Show Your Ride' Car Photography Prompts",
        "Pre-trip road safety checklist plus a 'Show Your Ride' prompt asking for make, model, year and one modification. Reveal the previous quiz answer if provided.",
        "Show Your Ride photo prompt in Banglish (make, model, year, one modification) plus a weekend-route question. Reveal the previous quiz answer if provided."),
    5: Topic(
        "Car Buying Guides, Budget Comparisons (Axio vs Premio vs Grace vs Cross) & Market Price Polls",
        "Buyer checklist comparing Toyota Axio, Premio, Grace and Cross on verifiable criteria: body type, engine/fuel type, spare parts availability, auction grade, inspection points. No prices unless in CONTEXT.",
        "Budget poll: Axio, Premio, Grace or Cross for Dhaka daily use; ask members to vote and explain in comments. No prices unless verified and sourced."),
    6: Topic(
        "Ask-Me-Anything Technical Q&A & Common Mechanical Issue Troubleshooting",
        "Ordered troubleshooting for one common issue (engine overheating or weak AC cooling) with safety warnings; invite technical questions.",
        "AMA thread in Banglish: invite questions and give ordered troubleshooting for overheating or weak AC."),
}

PAGE_RULES = """- Language: 100% English only. No Bengali script.
- Tone: professional, international, authoritative, informative.
- Length: 110-240 words in the body. Do NOT write hashtags (the system appends them).
- Structure: one headline line, then 3-6 numbered facts or steps, then one engagement question.
- Maximum 2 emojis. No first-person wording (no "I", "my", "me"). Refer to the business only as CARVENO BD.
- Use a different angle, opening line and question from the Group post of the same day.
- Use only CONTEXT for news and numbers; paraphrase and name the outlet.
- If previous_quiz_answer is not null, begin the body with: "Answer to yesterday's quiz: <answer>."
- If the topic is the quiz topic, pose the question without revealing the answer; set "answer" to the correct answer. Otherwise set "answer" to null."""

GROUP_RULES = """- Language: conversational Banglish (Roman Bangla) mixed with Bengali script; natural Dhaka car-enthusiast slang; friendly peer-to-peer tone.
- Include at least one of: "ঢাকার কার লাভাররা", "আপনার মতামত কী?", "কমেন্টে জানান".
- Include exactly ONE interactive element: a poll with options labelled A/B/C(/D), an open discussion question, a photo prompt, or a quiz question.
- Length: 40-150 words in the body. Do NOT write hashtags.
- Use a different angle, opening line and question from the Page post of the same day.
- No hard selling, no price promises, no personal anecdotes.
- If previous_quiz_answer is not null, begin the body with: "গতকালের কুইজের উত্তর: <answer>"
- If the topic is the quiz topic, pose the question without revealing the answer; set "answer" to the correct answer. Otherwise set "answer" to null."""

FALLBACK_POSTS: dict[int, dict[str, str]] = {
    0: {
        "page": "Fuel economy in Dhaka traffic depends on driving input and vehicle setup. Keep tyre pressure at the driver-door placard value, accelerate gradually, keep a larger following distance, and remove roof racks when unused. Which congested corridor in Dhaka has the highest fuel cost for you? Share it in the comments.",
        "group": "Jam-e tel bachanor shohoj upay: tyre pressure thik rakhun, accelerator dhire chapun, samner gari theke ektu gap rakhun. Apnar sobcheye beshi tel khoroch hoy kon rasta-te? Kamente janan! Dhakar car lovers, apnar mot ki?",
    },
    1: {
        "page": "Hybrid battery care basics: keep the high-voltage battery cooling intake free of dust, check the 12V auxiliary battery terminals for corrosion, and follow the maintenance schedule in your owner's manual. A stored DTC P0A80 indicates hybrid battery pack deterioration; have it confirmed by a qualified technician. Which check do you perform regularly? Comment your method.",
        "group": "DIY check: engine off thaakle 12V battery terminal-e corrosion dekhun. Coolant level thanda engine-e check korun. Tyre pressure-o ekbar mapun. Apni koyta check regular koren? Kamente A) 12V terminal B) Coolant C) Tyre pressure D) Garage-e dei, janan!",
    },
    2: {
        "page": "Duty and tax verification before any imported used-car purchase: vehicle import duties, regulatory duties and VAT are set through the Finance Act and NBR Statutory Regulatory Orders (SROs), and they change. Confirm the current SRO and the engine-capacity band before finalising any price. Which policy change matters most to your buying decision? Comment below.",
        "group": "Duty/tax niye update: kenar age current SRO check korun, engine cc band confirm korun. Ei poriborton-er por apnar kenar decision bodlabe? A) Hyan, price dekhe kinbo B) Na, ekhon kinbo na C) Model-er upor nirbhor korbe. Vote koren!",
    },
    3: {
        "page": "Model identification quiz. Clue 1: compact crossover body style. Clue 2: a hybrid option is offered in several markets. Clue 3: the name carries the Corolla badge. Post your answer in the comments; the answer will be revealed in the next update.",
        "group": "QUIZ TIME! Ei gari chinte parben? Clue 1: 4-door sedan. Clue 2: Corolla family-r model. Clue 3: name shuru hoy 'A' diye. Kamente answer din! Sothik answer porer dine janano hobe.",
    },
    4: {
        "page": "Pre-trip road safety checklist for weekend drives: check tyre tread, pressure and the spare tyre; confirm coolant and wiper fluid levels; test headlamps and tail lamps; and carry a basic first-aid kit and a warning triangle where applicable. Share your 'Show Your Ride' photo in the comments with make, model and year.",
        "group": "Weekend drive-er age check-list: tyre, coolant, wiper fluid, headlamp check korun. SHOW YOUR RIDE! Gari-r chhobi din, caption-e make, model, year ar ekta modification likhun. Apnar favourite weekend drive route kon? Kamente janan!",
    },
    5: {
        "page": "Buyer checklist for Toyota Axio, Premio, Grace and Cross: body type, engine and fuel type (petrol or hybrid) confirmed on the registration documents, spare parts availability, auction sheet grade, and independent inspection results. Which model fits your daily Dhaka use? Vote in the comments.",
        "group": "Budget poll! Dhakay daily use-er jonno kon ta best? A) Axio B) Premio C) Grace D) Cross. Vote dien ar karon-o comment-e likhen. Market price-er verified info thakle source shoho share korun.",
    },
    6: {
        "page": "Overheating troubleshooting, in order: 1) Switch off the engine and wait until it is cold before checking the coolant reservoir. 2) Never open a hot radiator cap. 3) Confirm the cooling fan runs when the engine is hot or the AC is on. 4) Look for coolant leaks at hoses, radiator and water pump. If the temperature gauge rises again, stop and have a qualified mechanic inspect the cooling system. Post your questions below.",
        "group": "AMA time! Gari-r jekono proshno korun. Common issue: AC thanda hocche na? Check korun: condenser-e dhulo-maati jamse ki na, cooling fan cholche ki na, low gas hole mechanic diye check korun. Ekhon proshno korun!",
    },
}


# ----------------------------------------------------------------------------
# Guardrails: validation, hashtags, deduplication
# ----------------------------------------------------------------------------
def validate_post(channel: str, text: str) -> None:
    words = len(text.split())
    low, high = (110, 260) if channel == "page" else (40, 170)
    if not low <= words <= high:
        raise ValueError(f"word count {words} outside {low}-{high}")
    bengali = len(BENGALI_RE.findall(text))
    if channel == "page":
        if bengali:
            raise ValueError("Page post contains Bengali script")
        if FIRST_PERSON_RE.search(text):
            raise ValueError("first-person wording is not allowed on the Page")
    elif bengali < 5 and len(BANGLISH_RE.findall(text)) < 2:
        raise ValueError("Group post must be Banglish or Bengali")


def enforce_hashtags(text: str, required: tuple[str, ...]) -> str:
    present = {tag.lower() for tag in re.findall(r"#\w+", text)}
    missing = [tag for tag in required if tag.lower() not in present]
    if not missing:
        return text
    return f"{text.rstrip()}\n\n{' '.join(missing)}"


def fingerprint(text: str) -> str:
    normalised = re.sub(r"\W+", " ", text.lower()).strip()
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()[:16]


# ----------------------------------------------------------------------------
# Generation with retries, rejection feedback and factual fallback
# ----------------------------------------------------------------------------
def generate_post(cfg: Config, channel: str, weekday: int, ctx: dict[str, Any],
                  state: "State") -> tuple[dict[str, Any], str]:
    topic = WEEK_MATRIX[weekday]
    brief = topic.page_brief if channel == "page" else topic.group_brief
    rules = PAGE_RULES if channel == "page" else GROUP_RULES
    context_json = json.dumps(
        {**ctx,
         "previous_quiz_answer": state.data["pending_quiz"].get(channel),
         "recent_topics_to_avoid": state.data["recent_topics"][-6:]},
        ensure_ascii=False, indent=2)
    user = (f"CHANNEL: {channel}\nTODAY_TOPIC: {topic.name}\nTOPIC_BRIEF: {brief}\n\n"
            f"CHANNEL_RULES:\n{rules}\n\n"
            f"CONTEXT (the only permitted source of facts):\n{context_json}\n\n"
            "Return the JSON object only.")
    for attempt in (1, 2):
        try:
            data = parse_json_object(llm_complete(cfg, SYSTEM_PROMPT, user))
            text = str(data["text"]).strip()
            validate_post(channel, text)
            if fingerprint(text) in state.data["hashes"]:
                raise ValueError("duplicate of a previously published post")
            return {"topic": topic.name, "text": text, "answer": data.get("answer")}, "llm"
        except (ValueError, KeyError, TypeError) as exc:
            log.warning("LLM output rejected (attempt %d): %s", attempt, exc)
            user += f"\n\nREJECTED OUTPUT REASON: {exc}. Correct it and return the JSON object only."
        except (TransientError, PermanentError) as exc:
            log.error("LLM unavailable, switching to factual fallback: %s", exc)
            break
    log.warning("factual fallback used | channel=%s", channel)
    return {"topic": topic.name, "text": FALLBACK_POSTS[weekday][channel], "answer": None}, "fallback"


# ----------------------------------------------------------------------------
# Persistent state (atomic writes)
# ----------------------------------------------------------------------------
class State:
    _DEFAULT: dict[str, Any] = {
        "done": {}, "attempts": {}, "hashes": [], "recent_topics": [],
        "pending_quiz": {"page": None, "group": None},
    }

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    @classmethod
    def load(cls) -> "State":
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        raw: dict[str, Any] = {}
        if STATE_FILE.exists():
            try:
                raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                log.error("state.json is corrupt; preserved as state.corrupt.json")
                STATE_FILE.rename(STATE_FILE.with_suffix(".corrupt.json"))
        merged = copy.deepcopy(cls._DEFAULT)
        merged.update(raw)
        return cls(merged)

    def save(self) -> None:
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_FILE)

    def trim(self) -> None:
        self.data["hashes"] = self.data["hashes"][-500:]
        self.data["recent_topics"] = self.data["recent_topics"][-14:]
        done = self.data["done"]
        if len(done) > 400:
            for key in sorted(done)[: len(done) - 400]:
                del done[key]


# ----------------------------------------------------------------------------
# Orchestration
# ----------------------------------------------------------------------------
def is_paused() -> bool:
    return PAUSE_FILE.exists() or _env_bool("CARVENO_PAUSED", False)


def run_slot(cfg: Config, slot: str, state: State, force: bool = False) -> bool:
    if is_paused():
        log.warning("PAUSED: skipping slot=%s", slot)
        return True
    now = datetime.now(DHAKA)
    key = f"{now.date().isoformat()}:{slot}"
    if not force and key in state.data["done"]:
        log.info("already published: %s", key)
        return True
    attempts = state.data["attempts"].get(key, {"n": 0, "last": 0.0})
    if not force:
        if attempts["n"] >= MAX_SLOT_ATTEMPTS:
            log.error("max attempts reached for %s; not retrying today", key)
            return False
        if time.time() < attempts["last"] + SLOT_RETRY_BASE_S * (2 ** attempts["n"]):
            return True  # still inside exponential backoff window

    weekday = now.weekday()
    try:
        ctx = build_context(cfg)
        data, source = generate_post(cfg, slot, weekday, ctx, state)
        tags = PAGE_TAGS if slot == "page" else GROUP_TAGS
        text = enforce_hashtags(str(data["text"]).strip(), tags)
        ref = publish(cfg, slot, text)
    except PermanentError as exc:
        log.error("permanent failure for %s (no retry today): %s", key, exc)
        if not cfg.dry_run:
            state.data["attempts"][key] = {"n": MAX_SLOT_ATTEMPTS, "last": time.time()}
        return False
    except Exception as exc:  # the scheduler must survive any single failure
        log.exception("slot %s failed: %s", key, exc)
        if not cfg.dry_run:
            state.data["attempts"][key] = {"n": attempts["n"] + 1, "last": time.time()}
        return False

    if cfg.dry_run:
        log.info("DRY RUN complete | %s | source=%s | ref=%s | state not updated",
                 key, source, ref)
        return True

    state.data["done"][key] = {"source": source, "ref": ref, "topic": data["topic"],
                               "at": now.isoformat()}
    state.data["attempts"].pop(key, None)
    state.data["hashes"].append(fingerprint(text))
    state.data["recent_topics"].append(data["topic"])
    answer = data.get("answer")
    state.data["pending_quiz"][slot] = (str(answer).strip()
                                        if answer and weekday == QUIZ_WEEKDAY else None)
    state.trim()
    log.info("published | %s | source=%s | ref=%s", key, source, ref)
    return True


def is_due(now: datetime, hhmm: str) -> bool:
    hour, minute = map(int, hhmm.split(":"))
    slot_dt = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return slot_dt <= now < slot_dt + timedelta(hours=SLOT_WINDOW_HOURS)


def serve_forever(cfg: Config, state: State) -> None:
    log.info("Perpetual mode | timezone=Asia/Dhaka | page=%s | group=%s | dry_run=%s",
             cfg.page_time, cfg.group_time, cfg.dry_run)
    while True:
        try:
            now = datetime.now(DHAKA)
            for slot, slot_time in (("page", cfg.page_time), ("group", cfg.group_time)):
                if is_due(now, slot_time):
                    run_slot(cfg, slot, state)
                    state.save()
        except Exception:
            log.exception("scheduler tick failed; continuing")
        time.sleep(60)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="CARVENO BD perpetual publishing agent")
    parser.add_argument("--mode", choices=("serve", "once"), default="serve")
    parser.add_argument("--slot", choices=("page", "group"))
    parser.add_argument("--force", action="store_true", help="ignore done/attempt guards")
    args = parser.parse_args(argv)

    setup_logging()
    cfg = Config.from_env()
    cfg.validate()
    state = State.load()

    if args.mode == "once":
        if not args.slot:
            parser.error("--slot is required with --mode once")
        ok = run_slot(cfg, args.slot, state, force=args.force)
        state.save()
        return 0 if ok else 1

    serve_forever(cfg, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
