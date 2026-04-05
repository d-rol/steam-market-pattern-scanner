import argparse
import csv
import json
import random
import ssl
import sys
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Set, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen


DEFAULT_HEADERS = {
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://steamcommunity.com/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/146.0.0.0 Safari/537.36"
    ),
    "X-Requested-With": "XMLHttpRequest",
}


@dataclass
class AppConfig:
    listing_url: str
    asset_app_id: str
    context_id: str
    query: str
    country: str
    language: str
    currency: int
    page_size: int
    min_float: Decimal
    max_float: Decimal
    max_price: Optional[Decimal]
    allowed_ints: Set[int]
    pattern_map: Dict[int, Dict[str, str]]
    output: str
    delimiter: str
    delay_min: float
    delay_max: float
    retry_backoff: float
    max_retries: int
    start_page: int
    start_offset: Optional[int]
    stop_after_page: Optional[int]
    cookie: str
    quiet: bool
    sample_file: str


@dataclass
class MatchRow:
    page_number: int
    start_offset: int
    listing_id: str
    asset_id: str
    price_with_fee: str
    price_without_fee: str
    currency_code: str
    float_value: str
    int_value: str
    pattern_name: str
    pattern_tier: str
    inspect_id: str
    inspect_link: str


def log(message: str, quiet: bool = False) -> None:
    if not quiet:
        print(message, flush=True)


def build_pattern_map(pattern_groups: Iterable[dict]) -> Dict[int, Dict[str, str]]:
    pattern_map: Dict[int, Dict[str, str]] = {}
    for group in pattern_groups:
        name = str(group.get("pattern_name", "")).strip()
        tier = str(group.get("pattern_tier", "")).strip()
        for value in group.get("ints", []):
            pattern_map[int(value)] = {
                "pattern_name": name,
                "pattern_tier": tier,
            }
    return pattern_map


def normalize_listing_url(raw_url: str) -> str:
    parsed = urlparse(raw_url.strip())
    if not parsed.scheme or not parsed.netloc:
        raise ValueError("listing_url must include a valid scheme and host")

    if "/render/" not in parsed.path:
        path = parsed.path.rstrip("/") + "/render/"
    else:
        prefix, _sep, _tail = parsed.path.partition("/render/")
        path = prefix.rstrip("/") + "/render/"

    clean_query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    for key in ("start", "count", "country", "language", "currency"):
        clean_query.pop(key, None)

    return urlunparse(parsed._replace(path=path, query=urlencode(clean_query)))


def parse_allowed_ints(raw_value: str) -> Set[int]:
    result: Set[int] = set()
    for piece in raw_value.split(","):
        cleaned = piece.strip()
        if cleaned:
            result.add(int(cleaned))
    return result


def load_json(path: str) -> dict:
    if not path:
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_runtime_config(args: argparse.Namespace) -> AppConfig:
    config_data = load_json(args.config)

    listing_url = args.listing_url or config_data.get("listing_url", "")
    if not listing_url and not args.sample_file:
        raise SystemExit("Provide --listing-url or --config with listing_url")

    if listing_url:
        listing_url = normalize_listing_url(listing_url)

    pattern_groups = config_data.get("pattern_groups", [])
    pattern_map = build_pattern_map(pattern_groups)

    allowed_ints_arg = args.allowed_ints
    if allowed_ints_arg:
        allowed_ints = parse_allowed_ints(allowed_ints_arg)
    else:
        allowed_ints = {int(value) for value in config_data.get("allowed_ints", [])}

    max_price = Decimal(str(args.max_price)) if args.max_price is not None else None
    if max_price is None and config_data.get("max_price") is not None:
        max_price = Decimal(str(config_data["max_price"]))

    return AppConfig(
        listing_url=listing_url,
        asset_app_id=str(args.asset_app_id or config_data.get("asset_app_id", "730")),
        context_id=str(args.context_id or config_data.get("context_id", "2")),
        query=args.query if args.query is not None else str(config_data.get("query", "")),
        country=args.country or str(config_data.get("country", "US")),
        language=args.language or str(config_data.get("language", "english")),
        currency=args.currency if args.currency is not None else int(config_data.get("currency", 1)),
        page_size=args.page_size if args.page_size is not None else int(config_data.get("page_size", 10)),
        min_float=Decimal(str(args.min_float if args.min_float is not None else config_data.get("min_float", "0"))),
        max_float=Decimal(str(args.max_float if args.max_float is not None else config_data.get("max_float", "1"))),
        max_price=max_price,
        allowed_ints=allowed_ints,
        pattern_map=pattern_map,
        output=args.output or str(config_data.get("output", "steam_market_matches.csv")),
        delimiter=args.delimiter or str(config_data.get("delimiter", ";")),
        delay_min=args.delay_min if args.delay_min is not None else float(config_data.get("delay_min", 5.0)),
        delay_max=args.delay_max if args.delay_max is not None else float(config_data.get("delay_max", 15.0)),
        retry_backoff=args.retry_backoff if args.retry_backoff is not None else float(config_data.get("retry_backoff", 60.0)),
        max_retries=args.max_retries if args.max_retries is not None else int(config_data.get("max_retries", 5)),
        start_page=args.start_page if args.start_page is not None else int(config_data.get("start_page", 1)),
        start_offset=args.start_offset,
        stop_after_page=args.stop_after_page,
        cookie=args.cookie or str(config_data.get("cookie", "")),
        quiet=args.quiet,
        sample_file=args.sample_file or str(config_data.get("sample_file", "")),
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Steam Market pattern scanner with external JSON presets for public GitHub use."
    )
    parser.add_argument("--config", default="", help="Path to a JSON preset file.")
    parser.add_argument("--listing-url", default="", help="Steam Market listing page or render URL.")
    parser.add_argument("--asset-app-id", default="", help="Asset app id in Steam response, e.g. 730.")
    parser.add_argument("--context-id", default="", help="Asset context id in Steam response, e.g. 2.")
    parser.add_argument("--query", default=None, help="Render API query parameter.")
    parser.add_argument("--country", default="", help="Render API country parameter.")
    parser.add_argument("--language", default="", help="Render API language parameter.")
    parser.add_argument("--currency", type=int, default=None, help="Render API currency parameter.")
    parser.add_argument("--page-size", type=int, default=None, help="Listings per request.")
    parser.add_argument("--min-float", type=Decimal, default=None, help="Minimum float value.")
    parser.add_argument("--max-float", type=Decimal, default=None, help="Maximum float value.")
    parser.add_argument("--allowed-ints", default="", help="Comma-separated int values override.")
    parser.add_argument("--max-price", type=Decimal, default=None, help="Max total price with fee.")
    parser.add_argument("--output", default="", help="Output CSV path.")
    parser.add_argument("--delimiter", default="", help="CSV delimiter, default comes from config.")
    parser.add_argument("--delay-min", type=float, default=None, help="Minimum delay between requests.")
    parser.add_argument("--delay-max", type=float, default=None, help="Maximum delay between requests.")
    parser.add_argument("--retry-backoff", type=float, default=None, help="Sleep seconds after 429/SSL retry.")
    parser.add_argument("--max-retries", type=int, default=None, help="Retry attempts on temporary failures.")
    parser.add_argument("--start-page", type=int, default=None, help="Start from page number.")
    parser.add_argument("--start-offset", type=int, default=None, help="Start from raw render offset.")
    parser.add_argument("--stop-after-page", type=int, default=None, help="Debug limit for number of pages.")
    parser.add_argument("--cookie", default="", help="Optional Steam cookie string.")
    parser.add_argument("--sample-file", default="", help="Offline sample JSON instead of live requests.")
    parser.add_argument("--quiet", action="store_true", help="Reduce console logging.")
    return parser.parse_args()


def build_render_url(config: AppConfig, start: int) -> str:
    parsed = urlparse(config.listing_url)
    current_query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    current_query.update(
        {
            "query": config.query,
            "start": str(start),
            "count": str(config.page_size),
            "country": config.country,
            "language": config.language,
            "currency": str(config.currency),
        }
    )
    return urlunparse(parsed._replace(query=urlencode(current_query)))


def fetch_json(url: str, config: AppConfig) -> dict:
    headers = dict(DEFAULT_HEADERS)
    headers["Referer"] = url.split("/render/", 1)[0]
    if config.cookie:
        headers["Cookie"] = config.cookie

    attempts = config.max_retries + 1
    for attempt in range(1, attempts + 1):
        request = Request(url, headers=headers, method="GET")
        try:
            log(f"[request] {url}", config.quiet)
            with urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            if exc.code == 429 and attempt < attempts:
                log(
                    f"[retry] HTTP 429, sleeping {config.retry_backoff:.1f}s "
                    f"(attempt {attempt}/{attempts - 1})",
                    config.quiet,
                )
                time.sleep(config.retry_backoff)
                continue
            raise
        except (URLError, ssl.SSLError) as exc:
            transient_ssl = "UNEXPECTED_EOF_WHILE_READING" in str(exc) or "EOF occurred in violation of protocol" in str(exc)
            if transient_ssl and attempt < attempts:
                log(
                    f"[retry] transient SSL error, sleeping {config.retry_backoff:.1f}s "
                    f"(attempt {attempt}/{attempts - 1})",
                    config.quiet,
                )
                time.sleep(config.retry_backoff)
                continue
            raise

    raise RuntimeError(f"Could not fetch Steam response for {url}")


def iter_payloads(config: AppConfig) -> Iterator[Tuple[int, dict]]:
    if config.sample_file:
        payload = json.loads(Path(config.sample_file).read_text(encoding="utf-8"))
        yield 0, payload
        return

    start = config.start_offset if config.start_offset is not None else (config.start_page - 1) * config.page_size
    page_count = 0

    while True:
        url = build_render_url(config, start)
        try:
            payload = fetch_json(url, config)
        except HTTPError as exc:
            raise RuntimeError(f"Steam returned HTTP {exc.code} for {url}") from exc
        except URLError as exc:
            raise RuntimeError(f"Request to Steam failed: {exc}") from exc

        if not payload.get("success"):
            raise RuntimeError(f"Steam returned success=false for {url}")

        yield start, payload
        page_count += 1

        if config.stop_after_page and page_count >= config.stop_after_page:
            break

        total_count = int(payload.get("total_count", 0))
        start += config.page_size
        if start >= total_count:
            break

        delay_seconds = random.uniform(config.delay_min, config.delay_max)
        log(f"[sleep] waiting {delay_seconds:.1f}s before next request", config.quiet)
        time.sleep(delay_seconds)


def build_asset_index(payload: dict, config: AppConfig) -> Dict[str, dict]:
    assets_root = payload.get("assets", {})
    app_assets = assets_root.get(config.asset_app_id, {}) or assets_root.get(int(config.asset_app_id), {})
    context_assets = app_assets.get(config.context_id, {}) or app_assets.get(int(config.context_id), {})
    return context_assets


def extract_property_map(asset: dict) -> Dict[str, str]:
    property_map: Dict[str, str] = {}
    for entry in asset.get("asset_properties", []):
        for key in ("int_value", "float_value", "string_value"):
            if key in entry:
                property_map[f"{entry.get('propertyid')}:{key}"] = str(entry[key])
    return property_map


def extract_inspect_link(asset: dict, property_map: Dict[str, str]) -> Tuple[str, str]:
    inspect_id = property_map.get("6:string_value", "")
    actions = asset.get("market_actions") or asset.get("actions") or []
    if not actions:
        return inspect_id, ""

    link = str(actions[0].get("link", ""))
    if inspect_id:
        link = link.replace("%propid:6%", inspect_id)
    return inspect_id, link


def format_minor_units(value: Optional[int], currency_code: str) -> str:
    if value is None:
        return ""
    major = Decimal(value) / Decimal("100")
    return f"{major:.2f} {currency_code}"


def extract_row(listing_id: str, listing: dict, asset: dict, page_number: int, start_offset: int, config: AppConfig) -> MatchRow:
    property_map = extract_property_map(asset)
    inspect_id, inspect_link = extract_inspect_link(asset, property_map)

    price_without_fee = listing.get("converted_price_per_unit")
    fee = listing.get("converted_fee_per_unit")
    total_price = None
    if price_without_fee is not None and fee is not None:
        total_price = int(price_without_fee) + int(fee)

    currency_code = "RUB" if int(listing.get("converted_currencyid", 0)) == 2005 else str(listing.get("converted_currencyid", ""))
    asset_id = str(listing.get("asset", {}).get("id", asset.get("id", "")))
    int_value = property_map.get("1:int_value", "")
    pattern_info = config.pattern_map.get(int(int_value), {}) if int_value.isdigit() else {}

    return MatchRow(
        page_number=page_number,
        start_offset=start_offset,
        listing_id=listing_id,
        asset_id=asset_id,
        price_with_fee=format_minor_units(total_price, currency_code),
        price_without_fee=format_minor_units(int(price_without_fee) if price_without_fee is not None else None, currency_code),
        currency_code=currency_code,
        float_value=property_map.get("2:float_value", ""),
        int_value=int_value,
        pattern_name=pattern_info.get("pattern_name", ""),
        pattern_tier=pattern_info.get("pattern_tier", ""),
        inspect_id=inspect_id,
        inspect_link=inspect_link,
    )


def row_matches(row: MatchRow, config: AppConfig) -> bool:
    try:
        float_value = Decimal(row.float_value)
        int_value = int(row.int_value)
    except (InvalidOperation, ValueError):
        return False

    if float_value < config.min_float or float_value > config.max_float:
        return False
    if config.allowed_ints and int_value not in config.allowed_ints:
        return False
    if config.max_price is not None:
        price_text = row.price_with_fee.split(" ", 1)[0]
        if Decimal(price_text) > config.max_price:
            return False
    return True


def page_min_price(payload: dict) -> Optional[Decimal]:
    prices: List[Decimal] = []
    for listing in payload.get("listinginfo", {}).values():
        price = listing.get("converted_price_per_unit")
        fee = listing.get("converted_fee_per_unit")
        if price is None or fee is None:
            continue
        prices.append((Decimal(int(price)) + Decimal(int(fee))) / Decimal("100"))
    return min(prices) if prices else None


def init_output_file(output_path: Path, delimiter: str) -> None:
    with output_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=delimiter)
        writer.writerow(
            [
                "page_number",
                "start_offset",
                "listing_id",
                "asset_id",
                "price_with_fee",
                "price_without_fee",
                "currency_code",
                "float_value",
                "int_value",
                "pattern_name",
                "pattern_tier",
                "inspect_id",
                "inspect_link",
            ]
        )


def append_row(output_path: Path, delimiter: str, row: MatchRow) -> None:
    with output_path.open("a", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=delimiter)
        writer.writerow(
            [
                row.page_number,
                row.start_offset,
                row.listing_id,
                row.asset_id,
                row.price_with_fee,
                row.price_without_fee,
                row.currency_code,
                row.float_value,
                row.int_value,
                row.pattern_name,
                row.pattern_tier,
                row.inspect_id,
                row.inspect_link,
            ]
        )


def main() -> int:
    args = parse_args()
    config = build_runtime_config(args)
    if config.delay_min > config.delay_max:
        raise SystemExit("--delay-min must be less than or equal to --delay-max")
    if config.start_page < 1:
        raise SystemExit("--start-page must be >= 1")
    if config.start_offset is not None and config.start_offset < 0:
        raise SystemExit("--start-offset must be >= 0")

    output_path = Path(config.output)
    init_output_file(output_path, config.delimiter)
    log(f"[output] initialized {output_path.resolve()}", config.quiet)
    if args.config:
        log(f"[config] preset: {Path(args.config).resolve()}", config.quiet)
    if config.start_offset is not None:
        log(f"[resume] start_offset={config.start_offset}", config.quiet)
    else:
        log(f"[resume] start_page={config.start_page}", config.quiet)
    if config.listing_url:
        log(f"[config] listing_url={config.listing_url}", config.quiet)

    matches_found = 0
    pages_scanned = 0
    listings_scanned = 0
    exit_code = 0

    try:
        for start_offset, payload in iter_payloads(config):
            pages_scanned += 1
            page_number = (start_offset // config.page_size) + 1
            page_matches = 0
            min_price = page_min_price(payload)

            if min_price is not None:
                log(
                    f"[page {page_number}] start={start_offset} listings={len(payload.get('listinginfo', {}))} min_price={min_price:.2f}",
                    config.quiet,
                )
            else:
                log(f"[page {page_number}] start={start_offset} listings={len(payload.get('listinginfo', {}))}", config.quiet)

            if config.max_price is not None and min_price is not None and min_price > config.max_price:
                log(
                    f"[stop] page={page_number} min_price={min_price:.2f} exceeds max_price={config.max_price:.2f}",
                    config.quiet,
                )
                break

            asset_index = build_asset_index(payload, config)
            for listing_id, listing in payload.get("listinginfo", {}).items():
                asset_id = str(listing.get("asset", {}).get("id", ""))
                asset = asset_index.get(asset_id)
                if not asset:
                    continue

                listings_scanned += 1
                row = extract_row(str(listing_id), listing, asset, page_number, start_offset, config)
                if row_matches(row, config):
                    append_row(output_path, config.delimiter, row)
                    matches_found += 1
                    page_matches += 1
                    category_label = row.pattern_name if row.pattern_name else "EMPTY"
                    tier_label = row.pattern_tier if row.pattern_tier else "EMPTY"
                    log(
                        f"[match] page={row.page_number} listing={row.listing_id} price={row.price_with_fee} "
                        f"float={row.float_value} int={row.int_value} category={category_label} tier={tier_label}",
                        config.quiet,
                    )

            log(
                f"[page {page_number}] matches_on_page={page_matches}; matches_total={matches_found}",
                config.quiet,
            )
    except RuntimeError as exc:
        log(f"[error] {exc}", False)
        exit_code = 1

    log(f"[summary] pages_scanned={pages_scanned}", False)
    log(f"[summary] listings_scanned={listings_scanned}", False)
    log(f"[summary] matches_found={matches_found}", False)
    log(f"[summary] csv_path={output_path.resolve()}", False)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
