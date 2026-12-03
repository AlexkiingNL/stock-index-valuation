# Stock Index Valuation

Project repository for stock index valuation.

## Status

The Canvas Widget **全球指数估值分位看板** uses a fixed three-column card grid. Current cards are 沪深300（PE）、标普500（PE）、纳斯达克100（PE）、中证白酒（PB）、红利低波（DY）and **大A贪婪指数**（沪深月末融资余额）. A scheduled task updates the dashboard at 08:30 Asia/Shanghai from Tuesday through Saturday and sends a deterministic Telegram summary with current valuation zones and cross-zone changes; the non-valuation greed card is excluded from valuation wording but included in stale-status checks.

Full available history is complete for all five valuation indices. 中证白酒 has 2,882 valid PB observations from 2015-01-21 through 2026-12-01. 红利低波（H30269.CSI）has 3,148 valid DY observations from 2013-12-19 through 2026-12-01 and passes the >7-year gate. DY uses inverse valuation semantics: 20% is 危险值 and 80% is 机会值. Visual semantics remain uniform: 高估值区间 is always at the top and 低估值区间 at the bottom. For DY, only the metric-to-y-axis mapping is inverted, so low yield appears above and high yield below; zone labels and colors are not reversed. Values carry a `%` suffix. Cards are inserted row by row: the fourth card appears under 沪深300, the fifth under 标普500, and the sixth under 纳斯达克100 without changing to four or five columns.

The dashboard defaults to **近10年** for current decisions and offers a manual **近10年／上市以来** switch; the greed card labels the latter **全历史** because it is not an index listing history. Full history uses all valid downloaded observations, whose start may be later than the index base date when the metric was unavailable. Switching windows synchronously updates card percentiles/scores, progress bars and colors, chart series, reference lines where applicable, titles, and empty-state readouts.

Card progress-bar length equals `clamp(percentileForWindow, 0, 100)%`, not index size or risk. For PE/PB/PS, colors are red ≥80% 高估值, yellow 50–80% 合理偏高, blue 20–50% 合理偏低, and green <20% 低估值. DY maps the same valuation meanings in reverse numeric order: green ≥80%, blue 50–80%, yellow 20–50%, and red <20%. GREED uses the same numeric color order as PE, but its meaning is high/low leverage sentiment rather than valuation.

The dashboard is built from `data/valuation_snapshot.json`. Raw files are stored by card in `data/raw/`; normalized daily `value` and `close` series are written to `data/history/` for valuation cards, while the greed card writes monthly `date,value` observations in 亿元. Every fresh valuation download or provisional-session replacement normalizes only the raw CSV header before validation, preserving the data rows and the parser anchors for date, metric, and close. Each card declares its `metric` and `kind`, so PB/PS/DY are never mislabeled as PE and GREED never enters valuation-statistic calculations. Existing valid date ranges are skipped on subsequent runs. If a fetch fails, previously saved data remains available and the Widget is marked **数据过期**.

## 大A贪婪指数 methodology

The sixth card is a descriptive leverage-sentiment proxy, not a comprehensive sentiment model or a return forecast. Its raw observation is the sum of Shanghai and Shenzhen financing balances on the last common trading day of each completed calendar month, converted from 万元 to 亿元. The current incomplete month is always excluded. Verified history begins on 2010-03-31 and exceeds the >7-year gate.

For each historical month `t`, the model uses only observations available through that month. **近10年** fits an ordinary least-squares linear trend to at most the latest 120 monthly balances; **全历史** uses an expanding window from the first valid month. Both require at least 36 training months. If `B` is the balance and `T` is its point-in-time fitted trend, relative deviation is `D = B / T - 1`. The 0–100 score is the average-rank historical percentile of the current deviation within the selected window, using only deviations that were themselves calculated without future observations; at least 36 valid deviations are required. Consequently, historical scores do not change when later observations arrive, while the rolling-window model can change its current reading as the window moves.

The card shows the score, month-end balance, current trend deviation, and observation date. Plain-language bands are deliberately simple: ≥80 偏高, 60–80 略偏高, 40–60 不高不低, 20–40 略偏低, and <20 偏低. Its chart shows month-end balance and the dynamic one-sided trend on one 亿元 axis, marks the selected window's month-end peak with its month, and exposes balance, trend, deviation, net entry, and score on hover. It does not use valuation zones, two-point support lines, or R² as evidence of predictive power. High scores indicate elevated leverage positioning relative to the selected historical norm; they are not probabilities of a decline or mean reversion.

Net financing entry is the monthly balance difference, and net-entry rate divides it by the prior balance. The flow score is a point-in-time average-rank percentile within the same rolling-10-year or expanding window, requiring 36 valid observations. Fixed 亢奋 requires score≥80, flowScore≥80, and positive trailing six-month 中证全指 return. Fixed 退潮 requires a euphoria month in the prior 12 months plus negative current net entry and a negative current-month index return; only the first month of a continuous cooling segment is an entry event. These are deterministic state descriptions, not investor-identity or return-probability claims. Cooling confirms contemporaneous weakness and recent event counts are too small for reliability estimates. The Widget prioritizes the main score, current net entry, and a plain state rather than a static reversal hit rate.

The time-only trend absorbs the average historical expansion path of financing balance, including relatively smooth market-capacity growth, but it is not contemporaneous market-cap neutralization. A financing-balance/A-share-float-cap ratio answers the separate question of financing per unit of market value. Because the numerator can include funds, bonds, and removed eligible securities while the denominator covers A shares, this ratio is only an approximate capacity check. It never changes the main score, must disclose its own observation date, and is omitted unless complete Shanghai/Shenzhen history is available.

A fixed-rule event check tests the reversal hypothesis without assuming it is true. High entries cross ≥80 from a prior valid month below 80; low entries cross below 20 from a prior valid month at or above 20. The study uses 中证全指（000985.CSI）price-index returns over the next 3/6/12 completed months, excludes left-censored first observations, skips same-direction entries with overlapping forward windows, and leaves incomplete windows pending. It is an ex-ante descriptive event study rather than a trading backtest: publication timing is not modeled, dividends are excluded, and any negative return is not automatically called a “大反转”. The snapshot retains all horizons and outcomes while the main Widget message remains the current flow state. The broad-market monthly price file is incrementally updated alongside the greed history, and auxiliary failure preserves the previous check without staling the primary score.

## Adding indices

Only indices with **more than 7 years of valid observations for the selected metric** may be added directly. At exactly 7 years or less, obtain the user's explicit second confirmation before registry changes or bulk fetching. Use the first non-null metric observation to determine coverage, not the index base or publication date. The metric-routing and three-column card rules are recorded in `AGENTS.md`.

## Manual and scheduled updates

Say **“更新看板”** or **“更新数据”** to trigger the manual workflow. Manual updates do not send Telegram messages.

Run from the repository root:

```bash
python3 scripts/manual_update.py
```

This fetches only missing dates within the trailing five-year scope through the data plugin and refreshes the persistent Widget. It starts immediately after the saved breakpoint rather than routinely refetching a fixed 7-day window: October 2 is fetched alone when the previous session was October 1, while October 2–30 is fetched when updating on October 30. A saved session is requested again only if its file was written before that session's finalized close, allowing provisional values to be replaced.

The existing scheduled task runs `python3 scripts/scheduled_update.py` at 08:30 Asia/Shanghai from Tuesday through Saturday. This wrapper calls the manual update, public snapshot publication, and Telegram notification exactly once each, in that order. Publication commits and pushes only `data/valuation_snapshot.json` after requiring a ready, non-stale snapshot, no pre-staged changes, and matching local and remote `main` heads. It never auto-merges, rebases, force-pushes, or includes raw history, Widget files, code, or credentials in the daily snapshot commit. If publication fails, the Telegram summary carries a warning and the public repository retains its previous published snapshot.

Telegram includes the greed card after the valuation lines in the same status-first layout, for example `🟡 大A贪婪指数：不高不低｜53.33｜2026-11-30`. The score always uses two decimals and the final field is its actual monthly observation date, not the push date. Greed remains outside valuation cross-zone detection but participates in stale-status warnings. Source observations support daily balance updates, but the current main score intentionally remains month-end; any future daily auxiliary must use a separate observation date and must not insert an incomplete month into monthly trend, percentile, or event-study training data.

Exit code 0 means update, publication, and Telegram delivery succeeded; code 2 means Telegram delivery failed after a successful update and publication; code 3 means publication failed but Telegram delivered the warning; code 4 means publication and Telegram both failed; other nonzero codes come from the update. Update failures skip publication. None of these delivery failures marks valid data as stale.

Telegram credentials live only in the Git-ignored `.env.telegram` file with owner-only permissions:

```bash
export TELEGRAM_BOT_TOKEN="replace-locally"
export TELEGRAM_CHAT_ID="replace-locally"
```

Never commit or print the real token. Preview the deterministic summary without credentials or network access with `python3 scripts/telegram_notify.py --dry-run`; test live delivery with `python3 scripts/telegram_notify.py --test`.

To rebuild from existing CSV files without any network request:

```bash
python3 scripts/build_dashboard.py
```

To complete every card history in backward batches through the fixed end date:

```bash
python3 scripts/bootstrap_full_history.py
```

For a single unbounded resumable bootstrap, use `python3 scripts/bootstrap_history.py --end-date 2026-12-01`. Valuation downloads retain quarterly windows; two-market daily financing-balance downloads use windows of at most four years to avoid row truncation. Only missing ranges are requested, and the greed build cutoff is the end of the previous calendar month.

Only completed market sessions appear in the dashboard. Reference update times are **15:47 Asia/Shanghai for A-share indices** and **06:47 Asia/Shanghai for US indices**. A-share indices admit the current date after 15:47. US indices use the latest completed session after 17:00 America/New_York; the 06:47 Shanghai run therefore normally uses the prior US trading day's close. On weekends and holidays, all indices retain the latest actual completed session: Saturday 06:47 uses Friday's close when Friday was a trading day, while Sunday and Monday continue to show that same session rather than a weekend date. The same cutoff applies to summary values, chart series, percentiles, and statistics. The greed card never admits a partial current month as a month-end observation.

The visible chart uses downloaded history and expands automatically as new dates arrive. For valuation cards, the 20th/50th/80th percentile reference lines are recalculated from all visible observations after every build, and missing intervals longer than 14 days remain visual gaps. The four labeled zones are 高估值区间、合理偏高、合理偏低、低估值区间. Summary statistics retain the trailing 10-year definition and are calculated only when that window is covered. Danger and opportunity values are the 80th and 20th metric percentiles; standard deviation is population standard deviation. The greed chart instead uses one 亿元 axis, point-in-time trends, a 62-day gap rule for monthly discontinuities, and no valuation zones.

## Project files

- `data/valuation_snapshot.json`: snapshot aligned with the Widget `slots.main` schema.
- `widget/index.html`: source of the responsive valuation chart and monthly balance/trend chart.
- `widget/widget_root.txt`: persistent Widget workspace used by the refresh scripts.
- `scripts/bootstrap_history.py`: resumable valuation, financing-balance, and auxiliary broad-market price downloader.
- `scripts/greed_history.py`: raw-field normalization, completed-month aggregation, and point-in-time trend/score calculations.
- `scripts/greed_analysis.py`: score bands, net-entry metrics, euphoria/cooling states, market-price merging, and fixed-rule reversal checks.
- `scripts/bootstrap_full_history.py`: backward-batch driver with full-coverage verification.
- `scripts/bootstrap_with_cooldown.py`: rate-limit cooldown runner.
- `scripts/build_dashboard.py`: CSV merger, statistics calculator, and Widget refresher.
- `scripts/manual_update.py`: manual update entry point with stale-state handling.
- `scripts/scheduled_update.py`: scheduled update, snapshot publication, and Telegram wrapper with distinct exit states.
- `scripts/publish_snapshot.py`: ready-only, snapshot-only, non-destructive public Git publisher.
- `scripts/telegram_notify.py`: deterministic near-10-year valuation summary, cross-zone comparison, and Telegram sender.
- `tests/test_bootstrap_history.py`: provisional-session refetch, neutral-header, unchanged-data, and dashboard-parser tests.
- `tests/test_greed_history.py`: registry-order, completed-month, field-normalization, rolling-window, and no-lookahead tests.
- `tests/test_greed_analysis.py`: plain-language bands, first-entry, non-overlap, and incomplete-window tests.
- `tests/test_greed_flow.py`: net-entry, no-lookahead flow scores, state transitions, cooling deduplication, and snapshot integration tests.
- `tests/test_publish_snapshot.py`: isolated Git publication-scope and stale-snapshot rejection tests.
- `tests/test_scheduled_update.py`: update, publication, and notification sequencing and exit-state tests.
- `tests/test_telegram_notify.py`: zone, change, metric-unit, non-valuation exclusion, and stale-state notification tests.
- `logs/bootstrap_calls.jsonl`: per-call audit log.

The Widget uses native HTML, CSS, JavaScript, and SVG; it has no package installation or local development-server requirement. Python dependencies are pandas and numpy from the managed runtime. Verify Python syntax with `python3 -m py_compile scripts/*.py`, run all tests with `python3 -m unittest discover -s tests -p 'test_*.py'`, and validate the persistent Widget with `Widget.validate` after HTML changes.

## Repository sync

Run `./sync.sh` to inspect the current branch and working tree before syncing. The script does not commit changes or resolve conflicts automatically.

## Contributing

Keep project decisions and operating instructions in this README and the root `AGENTS.md`.
