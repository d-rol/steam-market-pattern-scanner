# Steam Market Pattern Scanner

Generic Steam Community Market scanner for skin pattern hunting.

It fetches live data from the market `render` endpoint, filters listings by:

- `float_value`
- `int_value`
- max price

It also writes pattern metadata to CSV when you provide known pattern groups for a weapon.

## Public repo notes

This repository is set up for public GitHub use:

- no cookies are stored in code
- market presets live in JSON files
- local response dumps and CSV outputs are ignored by `.gitignore`

Do not commit your Steam cookies.

## Files

- `steam_market_scanner.py`: generic scanner
- `presets/example_weapon.json`: template for any weapon
- `presets/solitude_golden.json`: working example preset
- `examples/results/solitude_sample_output.csv`: example CSV output for GitHub

## Repository structure

```text
.
|-- .gitignore
|-- README.md
|-- steam_market_scanner.py
|-- presets/
|   |-- example_weapon.json
|   `-- solitude_golden.json
|-- examples/
|   `-- results/
|       `-- solitude_sample_output.csv
```

## What to commit

Commit:

- `steam_market_scanner.py`
- `presets/example_weapon.json`
- any public weapon presets you want to share
- `examples/results/solitude_sample_output.csv`
- `README.md`
- `.gitignore`

Do not commit:

- `legacy/`
- `curl.txt`
- `curl response.txt`
- local result CSV files in the repo root
- cookies or any Steam session data

## Quick start

Run with a preset:

```powershell
python steam_market_scanner.py --config presets/solitude_golden.json
```

Override preset values from CLI:

```powershell
python steam_market_scanner.py --config presets/solitude_golden.json --max-price 350 --start-page 20
```

Run with a custom listing URL without a preset:

```powershell
python steam_market_scanner.py ^
  --listing-url "https://steamcommunity.com/market/listings/730/AK-47%20%7C%20Example%20Weapon%20%28Field-Tested%29/render/" ^
  --asset-app-id 730 ^
  --context-id 2 ^
  --country US ^
  --language english ^
  --currency 1 ^
  --min-float 0.15 ^
  --max-float 0.21 ^
  --allowed-ints "101,202,303"
```

## JSON preset format

Example:

```json
{
  "listing_url": "https://steamcommunity.com/market/listings/730/AK-47%20%7C%20Example%20Weapon%20%28Field-Tested%29/render/",
  "asset_app_id": "730",
  "context_id": "2",
  "country": "US",
  "language": "english",
  "currency": 1,
  "page_size": 10,
  "min_float": 0.15,
  "max_float": 0.21,
  "max_price": 50.0,
  "allowed_ints": [101, 202, 303],
  "pattern_groups": [
    {
      "pattern_name": "Example Pattern",
      "pattern_tier": "Tier 1",
      "ints": [101, 202]
    }
  ]
}
```

## CSV columns

- `page_number`
- `start_offset`
- `listing_id`
- `asset_id`
- `price_with_fee`
- `price_without_fee`
- `currency_code`
- `float_value`
- `int_value`
- `pattern_name`
- `pattern_tier`
- `inspect_id`
- `inspect_link`

## Example result

A committed example result is included at:

- `examples/results/solitude_sample_output.csv`

## Notes

- `listing_url` can be either the market page URL or the `/render/` URL. The script normalizes it.
- `allowed_ints` can be empty if you want float-only scanning.
- `pattern_name` and `pattern_tier` stay empty if `int_value` is not mapped in `pattern_groups`.
- Results are appended to CSV in real time.
- The script retries on `HTTP 429` and common transient SSL EOF errors.
