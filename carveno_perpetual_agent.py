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
        "weather_dhaka": 
