# bin-lookup

Multi-source bank card BIN/IIN lookup and reverse-search tool. Seven BIN data sources behind one CLI: keyless sources work out of the box, commercial APIs join automatically once their environment variables are set. Results are normalized, cross-checked for agreement, and conflicts are flagged explicitly. Reverse search finds card ranges by country, bank, or brand.

Usable directly as a command-line tool, or loaded as an AI agent skill (`SKILL.md`).

## Features

- **Single lookup**: enter a 6–8 digit card prefix, get brand, card type, issuer, country and currency, prepaid/commercial flags, card level, and 3DS support (Adyen)
- **Multi-source cross-check**: binlist.net, binlist.io open data, HandyAPI, NeutrinoAPI, API Ninjas, APIVerve, Adyen BinLookup — conflicting fields show what each source said
- **Batch verification**: check a list of card ranges at once, output CSV/JSON
- **Reverse search**: find which ranges a country, bank, brand, or card type has issued (370,000+ open dataset records)
- **Seller-claim verification**: check claims like "US native card / real bank / non-prepaid / virtual card" against the data
- **Local cache**: SQLite cache for results and the open dataset, works offline

## Quick start

Python standard library only, Python 3.8+, zero dependencies.

```bash
# First run: sync the open dataset (~27 MB)
python3 scripts/binlookup.py sync

# Look up a single BIN
python3 scripts/binlookup.py lookup 45717300

# JSON output
python3 scripts/binlookup.py lookup 45717300 --json

# Batch lookup
python3 scripts/binlookup.py batch bins.txt -o result.csv

# Reverse: US Visa prepaid ranges
python3 scripts/binlookup.py reverse --country US --brand visa --prepaid --limit 20

# Reverse: ranges from a specific bank
python3 scripts/binlookup.py reverse --country CN --bank "ICBC" --type debit

# Source and quota status
python3 scripts/binlookup.py sources
```

On Windows, use `python` instead of `python3`.

## Data sources

| Source | Type | Key / config | Notes |
| --- | --- | --- | --- |
| binlist.net | Keyless | none | 6–8 digits, free tier 5 req/hour, results cached 30 days |
| binlist.io open data | Local | one `sync` | 370,000+ six-digit ranges, reverse search, CC-BY-4.0 |
| HandyAPI | Keyless | none | Cross-check source, 6–10 digits |
| FraudLabs Pro | Manual web | none | Not called directly; prints a manual lookup link |
| NeutrinoAPI | Key required | `NEUTRINO_USER_ID` + `NEUTRINO_API_KEY` | ~2.5M BINs |
| API Ninjas | Key required | `API_NINJAS_KEY` | Includes `virtual`/`prepaid` labels |
| APIVerve | Key required | `APIVERVE_KEY` | Free quota |
| Adyen BinLookup | Key required | `ADYEN_API_KEY` + `ADYEN_MERCHANT_ACCOUNT` | 3DS1/3DS2 support and range intervals |

Sources without keys are skipped automatically. Field mappings and limits: [`references/sources.md`](references/sources.md).

## Safety rules

- Accepts **6–11 digit** BIN/IIN prefixes only (6–8 recommended). Anything 12 digits or longer is rejected, never echoed, never written to disk.
- Never asks for or records expiry dates, CVV, cardholder names, or billing addresses.
- For card-range identification, issuer verification, reverse search, and 3DS checks only. Not for card testing, fraud, or bypassing payment risk controls.

## Data directory

Defaults to `~/.binlookup/binlookup.db` (SQLite); override with `BINLOOKUP_HOME`.

## Credits

Open dataset from [binlist.io](https://binlist.io), CC-BY-4.0.
