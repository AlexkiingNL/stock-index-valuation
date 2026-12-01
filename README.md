# Stock Index Valuation

Project repository for stock index valuation.

## Status

The Canvas Widget **全球指数估值分位看板** is available with three selectable indices: 沪深300、标普500、纳斯达克100. No scheduled tasks have been created; updates are manual.

Full available history is complete for all three indices through 2026-12-01: 沪深300 from 2005-04-08 (5,260 rows), 标普500 from 1996-06-20 (7,661 rows), and 纳斯达克100 from 2011-04-01 (3,940 rows). The chart uses all of this history and expands as new dates are added.

The dashboard is built from `data/valuation_snapshot.json`. Raw files are stored by index in `data/raw/`; normalized daily PE and close series are written to `data/history/`. Existing valid date ranges are skipped on subsequent runs. If a fetch fails, previously saved data remains available and the Widget is marked **数据过期**.

## Manual update

Run from the repository root:

```bash
python3 scripts/manual_update.py
```

This fetches only missing dates within the trailing five-year scope through the data plugin and refreshes the persistent Widget. The latest seven calendar days are always requested again so provisional or intraday values can be replaced by later finalized records. To rebuild from existing CSV files without any network request:

```bash
python3 scripts/build_dashboard.py
```

To complete every index history in backward five-year batches through the fixed end date:

```bash
python3 scripts/bootstrap_full_history.py
```

For a single unbounded resumable bootstrap, use `python3 scripts/bootstrap_history.py --end-date 2026-12-01`.

Only completed market sessions appear in the dashboard. 沪深300 admits the current date after 15:47 Asia/Shanghai. 标普500 and 纳斯达克100 admit a session after 17:00 America/New_York; otherwise the latest prior completed session is used. The same cutoff applies to summary values, chart series, percentiles, and statistics.

The visible chart uses all downloaded history and expands automatically as new dates arrive. Its 20th/50th/80th percentile reference lines are recalculated from all visible PE observations after every build. Missing intervals longer than 14 days remain visual gaps rather than interpolated lines. The four labeled zones are 高估值区间、合理偏高、合理偏低、低估值区间. Summary statistics retain the trailing 10-year definition and are calculated only when that window is covered. Danger and opportunity values are the 80th and 20th PE percentiles; standard deviation is population standard deviation.

## Project files

- `data/valuation_snapshot.json`: snapshot aligned with the Widget `slots.main` schema.
- `widget/index.html`: source of the responsive dual-axis PE-area/index-close chart.
- `widget/widget_root.txt`: persistent Widget workspace used by the refresh scripts.
- `scripts/bootstrap_history.py`: resumable quarterly downloader.
- `scripts/bootstrap_full_history.py`: five-year-batch driver with full-coverage verification.
- `scripts/bootstrap_with_cooldown.py`: rate-limit cooldown runner.
- `scripts/build_dashboard.py`: CSV merger, statistics calculator, and Widget refresher.
- `scripts/manual_update.py`: manual update entry point with stale-state handling.
- `logs/bootstrap_calls.jsonl`: per-call audit log.

The Widget uses native HTML, CSS, JavaScript, and SVG; it has no package installation or local development-server requirement. Python dependencies are pandas and numpy from the managed runtime. Verify Python syntax with `python3 -m py_compile scripts/*.py`; validate the persistent Widget with `Widget.validate` after HTML changes.

## Repository sync

Run `./sync.sh` to inspect the current branch and working tree before syncing. The script does not commit changes or resolve conflicts automatically.

## Contributing

Keep project decisions and operating instructions in this README and the root `AGENTS.md`.
