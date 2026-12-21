# Coverage map

The data pipeline and page behind https://coverage.689505.com: a world map of mobile
coverage that can be filtered by international roaming plan or travel eSIM.

## It runs itself

1. **3rd of every month** a GitHub job (`.github/workflows/update.yml`) checks every source,
   rebuilds the countries with new data and publishes a release with the finished files.
2. **Every day** a cron job on the web host runs `server/update.php`. When there is a newer
   release it downloads the changed files, checks them, backs up what they replace and swaps
   them in. If the site does not answer correctly afterwards, it puts the old version back.

`state/status.json` says when the last check ran, what changed and which sources had problems.

### When GitHub sends a "run failed" mail

- **Red at "Report problems by mail":** the map was published. One source could not be updated
  and still uses its last good data. The log names it. Often it is gone by the next run; if it
  stays, the source changed its format or address and its function in `pipeline/fetch.py`
  needs a fix.
- **Red at an earlier step:** nothing was published and the site is unchanged.

### By hand

- **Update now:** Actions, "Update coverage data", Run workflow.
- **After editing the page (`web/`) or a plan (`plans/`):** the same, with "Only republish" ticked.
- **Go back to an earlier version:** the web host keeps every replaced file in
  `coverage-backups/auto-before-<version>/`.

## What is not automatic

- Rogers (both plans), Saily, prices, and the destination lists of Rogers Ultimate and Bell
  Ultra (`only` in the plan files). Edit `plans/*.json`.
- `OPENCELLID_KEY` (Settings, Secrets and variables, Actions) is needed for the tower data.
  Without it those countries keep their last data.

## Safety checks

New data for a country is refused when its area drops by more than 20% or doubles, or when a
large network or a whole technology shrinks by more than 40%. A partner list is refused when
more than 15% of its countries vanish. The finished map must still have every country, or
nothing is published. A refusal counts as a problem and sends a mail.

## Layout

| Path | What |
|---|---|
| `pipeline/fetch.py` | finds and downloads each source's newest release |
| `pipeline/sources/` | turns each country's data into H3 cells (resolution 7) |
| `pipeline/collect.py`, `partners.py` | partner networks from the eSIM providers and Bell |
| `pipeline/update.py` | one full unattended update, with the safety checks |
| `pipeline/build.py` | map tiles and `meta.json` |
| `pipeline/release.py` | release files, `manifest.json` and `state.tar.gz` (data for the next run) |
| `plans/` | the plans and their partner networks |
| `web/` | the page |
| `server/update.php` | the daily updater on the web host |

## Data sources

Official coverage: FCC (US), ISED (Canada), ARCEP (France), Breitbandatlas (Austria, CC BY
3.0 AT), ACCC (Australia, CC BY 2.5 AU), Anatel (Brazil, CC BY), CRC (Colombia), OSIPTEL
(Peru), ANACOM (Portugal, CC BY), UKE (Poland), Bundesnetzagentur (Germany, dl-de/by-2-0),
AGCOM (Italy, CC BY 4.0). Everywhere else is estimated from
[OpenCelliD](https://opencellid.org) cell towers (CC BY-SA 4.0). Cities: GeoNames (CC BY 4.0).
Borders: Natural Earth. Satellite service: starlink.com/map.

Coverage is predicted or estimated, not measured. Do not rely on it for safety.
