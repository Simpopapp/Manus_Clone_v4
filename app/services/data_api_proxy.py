"""
Manus Clone v3 — Data API Proxy
Replica a interface exata do data_api.py da Manus (api.manus.im/apiproxy)
usando APIs públicas gratuitas no lugar do proxy interno deles.

O agente chama:
    client.call_api('WeatherBank/get_weather', query={'location': 'São Paulo'})

Este proxy resolve 'WeatherBank/get_weather' → OpenMeteo API (gratuito, sem key).
Mesma interface, zero custo, zero dependência de infraestrutura.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# REGISTRY — mapeia api_id → handler
# ─────────────────────────────────────────────

class DataApiProxy:
    """
    Proxy local que implementa a interface call_api() do data_api.py da Manus.
    Cada 'apiId' é mapeado para uma API pública gratuita.
    """

    def call_api(
        self,
        api_id_or_name: str,
        body: Optional[Dict] = None,
        query: Optional[Dict] = None,
        path_params: Optional[Dict] = None,
        multipart_form_data: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        q = query or {}
        b = body or {}

        try:
            # ── WEATHER ───────────────────────────────────────────────────────
            if "weather" in api_id_or_name.lower() or api_id_or_name.startswith("WeatherBank"):
                return self._weather(q)

            # ── FINANCE / STOCKS ─────────────────────────────────────────────
            elif any(x in api_id_or_name.lower() for x in ["stock", "finance", "market", "quote", "crypto"]):
                return self._finance(q, api_id_or_name)

            # ── NEWS ─────────────────────────────────────────────────────────
            elif "news" in api_id_or_name.lower():
                return self._news(q)

            # ── EXCHANGE RATES / CURRENCY ─────────────────────────────────────
            elif any(x in api_id_or_name.lower() for x in ["exchange", "currency", "forex", "rate"]):
                return self._exchange_rate(q)

            # ── IP / GEO ─────────────────────────────────────────────────────
            elif any(x in api_id_or_name.lower() for x in ["ip", "geo", "location"]):
                return self._ip_geo(q)

            # ── TIME / TIMEZONE ──────────────────────────────────────────────
            elif any(x in api_id_or_name.lower() for x in ["time", "timezone", "clock"]):
                return self._time(q)

            # ── SEARCH ───────────────────────────────────────────────────────
            elif any(x in api_id_or_name.lower() for x in ["search", "google", "bing", "ddg"]):
                return self._search(q)

            # ── WIKIPEDIA ────────────────────────────────────────────────────
            elif "wiki" in api_id_or_name.lower():
                return self._wikipedia(q)

            # ── GITHUB ───────────────────────────────────────────────────────
            elif "github" in api_id_or_name.lower():
                return self._github(q, path_params or {})

            # ── PUBLIC IP ────────────────────────────────────────────────────
            elif "publicip" in api_id_or_name.lower() or "myip" in api_id_or_name.lower():
                return self._public_ip()

            # ── UNKNOWN — log and return informative error ────────────────────
            else:
                logger.warning(f"DataApiProxy: unknown api_id '{api_id_or_name}'")
                return {
                    "error": f"API '{api_id_or_name}' not implemented in local proxy",
                    "available": [
                        "WeatherBank/get_weather",
                        "FinanceBank/get_stock_quote",
                        "FinanceBank/get_crypto_price",
                        "NewsBank/get_headlines",
                        "CurrencyBank/get_exchange_rate",
                        "GeoBank/get_ip_location",
                        "TimeBank/get_time",
                        "SearchBank/search",
                        "WikipediaBank/get_article",
                        "GithubBank/get_repo",
                    ]
                }

        except requests.Timeout:
            return {"error": f"Timeout calling API '{api_id_or_name}'"}
        except Exception as e:
            logger.error(f"DataApiProxy error for '{api_id_or_name}': {e}")
            return {"error": str(e)}

    # ── HANDLERS ─────────────────────────────────────────────────────────────

    def _weather(self, q: Dict) -> Dict:
        """OpenMeteo - free, no API key, no rate limit."""
        location = q.get("location", q.get("city", "New York"))

        # Geocode first
        geo = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": location, "count": 1, "language": "en", "format": "json"},
            timeout=10
        ).json()

        if not geo.get("results"):
            return {"error": f"Location not found: {location}"}

        r = geo["results"][0]
        lat, lon = r["latitude"], r["longitude"]

        weather = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code,apparent_temperature",
                "hourly": "temperature_2m",
                "forecast_days": 1,
                "timezone": "auto"
            },
            timeout=10
        ).json()

        curr = weather.get("current", {})
        code = curr.get("weather_code", 0)
        condition = _wmo_code_to_text(code)

        return {
            "location": r.get("name"),
            "country": r.get("country"),
            "latitude": lat,
            "longitude": lon,
            "temperature_c": curr.get("temperature_2m"),
            "feels_like_c": curr.get("apparent_temperature"),
            "humidity_pct": curr.get("relative_humidity_2m"),
            "wind_speed_kmh": curr.get("wind_speed_10m"),
            "condition": condition,
            "weather_code": code,
            "timezone": weather.get("timezone"),
        }

    def _finance(self, q: Dict, api_id: str) -> Dict:
        """Yahoo Finance via unofficial endpoint — no API key needed."""
        symbol = q.get("symbol", q.get("ticker", "AAPL")).upper()

        if any(x in api_id.lower() for x in ["crypto", "bitcoin", "eth"]):
            # Map common names to Yahoo symbols
            crypto_map = {
                "bitcoin": "BTC-USD", "btc": "BTC-USD",
                "ethereum": "ETH-USD", "eth": "ETH-USD",
                "solana": "SOL-USD", "sol": "SOL-USD",
            }
            symbol = crypto_map.get(q.get("symbol", "btc").lower(), symbol)

        resp = requests.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
            params={"interval": "1d", "range": "5d"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10
        ).json()

        try:
            meta = resp["chart"]["result"][0]["meta"]
            return {
                "symbol": symbol,
                "price": meta.get("regularMarketPrice"),
                "previous_close": meta.get("previousClose"),
                "currency": meta.get("currency"),
                "exchange": meta.get("exchangeName"),
                "market_state": meta.get("marketState"),
                "fifty_two_week_high": meta.get("fiftyTwoWeekHigh"),
                "fifty_two_week_low": meta.get("fiftyTwoWeekLow"),
            }
        except (KeyError, IndexError, TypeError):
            return {"error": f"Could not fetch data for symbol: {symbol}", "raw": str(resp)[:200]}

    def _news(self, q: Dict) -> Dict:
        """RSS-based news from multiple sources — no API key."""
        topic = q.get("topic", q.get("query", "technology"))
        count = int(q.get("count", 5))

        # Use Google News RSS (no key needed)
        rss_url = f"https://news.google.com/rss/search?q={requests.utils.quote(topic)}&hl=en-US&gl=US&ceid=US:en"

        import xml.etree.ElementTree as ET
        resp = requests.get(rss_url, timeout=10)
        root = ET.fromstring(resp.content)

        articles = []
        for item in root.findall(".//item")[:count]:
            articles.append({
                "title": item.findtext("title", ""),
                "link": item.findtext("link", ""),
                "published": item.findtext("pubDate", ""),
                "source": item.findtext("source", ""),
            })

        return {"topic": topic, "count": len(articles), "articles": articles}

    def _exchange_rate(self, q: Dict) -> Dict:
        """exchangerate-api.com free endpoint — no key."""
        base = q.get("base", q.get("from", "USD")).upper()
        target = q.get("target", q.get("to", "BRL")).upper()

        resp = requests.get(
            f"https://open.er-api.com/v6/latest/{base}",
            timeout=10
        ).json()

        if resp.get("result") != "success":
            return {"error": "Exchange rate service unavailable"}

        rates = resp.get("rates", {})
        return {
            "base": base,
            "target": target,
            "rate": rates.get(target),
            "last_updated": resp.get("time_last_update_utc"),
            "available_currencies": list(rates.keys()),
        }

    def _ip_geo(self, q: Dict) -> Dict:
        """ip-api.com — free, 1000 req/min."""
        ip = q.get("ip", "")
        url = f"http://ip-api.com/json/{ip}" if ip else "http://ip-api.com/json/"
        resp = requests.get(url, timeout=10).json()
        return resp

    def _time(self, q: Dict) -> Dict:
        """World Time API — free."""
        timezone = q.get("timezone", q.get("tz", "UTC"))
        try:
            resp = requests.get(
                f"https://worldtimeapi.org/api/timezone/{timezone}",
                timeout=10
            ).json()
            return resp
        except Exception:
            now = datetime.now(tz=timezone_obj(timezone))
            return {"datetime": now.isoformat(), "timezone": str(timezone)}

    def _search(self, q: Dict) -> Dict:
        """DuckDuckGo instant answers API — free, no key."""
        query_str = q.get("query", q.get("q", ""))
        resp = requests.get(
            "https://api.duckduckgo.com/",
            params={"q": query_str, "format": "json", "no_html": 1, "skip_disambig": 1},
            timeout=10
        ).json()

        results = {
            "query": query_str,
            "abstract": resp.get("AbstractText", ""),
            "abstract_source": resp.get("AbstractSource", ""),
            "abstract_url": resp.get("AbstractURL", ""),
            "answer": resp.get("Answer", ""),
            "related_topics": [
                t.get("Text", "") for t in resp.get("RelatedTopics", [])[:5]
                if isinstance(t, dict) and t.get("Text")
            ],
        }
        return results

    def _wikipedia(self, q: Dict) -> Dict:
        """Wikipedia API — free, no key."""
        title = q.get("title", q.get("article", q.get("query", "")))
        lang = q.get("lang", "en")

        resp = requests.get(
            f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{requests.utils.quote(title)}",
            timeout=10
        ).json()

        return {
            "title": resp.get("title"),
            "extract": resp.get("extract"),
            "url": resp.get("content_urls", {}).get("desktop", {}).get("page", ""),
            "thumbnail": resp.get("thumbnail", {}).get("source", ""),
            "last_modified": resp.get("timestamp", ""),
        }

    def _github(self, q: Dict, path_params: Dict) -> Dict:
        """GitHub API — free, 60 req/hour unauthenticated."""
        owner = path_params.get("owner", q.get("owner", "anthropics"))
        repo = path_params.get("repo", q.get("repo", "anthropic-sdk-python"))

        resp = requests.get(
            f"https://api.github.com/repos/{owner}/{repo}",
            headers={"Accept": "application/vnd.github.v3+json"},
            timeout=10
        ).json()

        return {
            "name": resp.get("name"),
            "full_name": resp.get("full_name"),
            "description": resp.get("description"),
            "stars": resp.get("stargazers_count"),
            "forks": resp.get("forks_count"),
            "language": resp.get("language"),
            "url": resp.get("html_url"),
            "topics": resp.get("topics", []),
            "last_updated": resp.get("updated_at"),
            "open_issues": resp.get("open_issues_count"),
        }

    def _public_ip(self) -> Dict:
        resp = requests.get("https://api.ipify.org?format=json", timeout=5).json()
        return resp


# ── WMO Weather Code → Human text ────────────────────────────────────────────

def _wmo_code_to_text(code: int) -> str:
    codes = {
        0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
        45: "Fog", 48: "Depositing rime fog",
        51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
        61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
        71: "Slight snow", 73: "Moderate snow", 75: "Heavy snow",
        77: "Snow grains",
        80: "Slight rain showers", 81: "Moderate rain showers", 82: "Violent rain showers",
        85: "Slight snow showers", 86: "Heavy snow showers",
        95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with heavy hail",
    }
    return codes.get(code, f"Unknown condition (code {code})")


def timezone_obj(tz_name: str):
    from datetime import timezone as tz_module
    import zoneinfo
    try:
        return zoneinfo.ZoneInfo(tz_name)
    except Exception:
        return tz_module.utc


# ── Singleton ─────────────────────────────────────────────────────────────────
data_api_proxy = DataApiProxy()
