# Stock Index Valuation

Project repository for stock index valuation.

## Status

The Canvas Widget **全球指数估值分位看板** uses a fixed three-column card grid. Current cards are 沪深300（PE）、标普500（PE）、纳斯达克100（PE）、中证白酒（PB）、**SHS红利成长（PE）**、**大A贪婪指数**（沪深月末融资余额）and 中证银行（PB）. A scheduled task updates the dashboard at 07:30 Asia/Shanghai from Tuesday through Saturday and sends a deterministic Telegram summary with current valuation zones and cross-zone changes; the non-valuation greed card is excluded from valuation wording but included in stale-status checks.

Full available history is complete for all six valuation indices. 中证白酒 has 2,892 valid PB observations from 2015-01-21 through 2026-12-15. SHS红利成长（931157.CSI）has 1,854 valid PE observations from 2019-04-25 through 2026-12-15 and passes the >7-year gate; it is the index tracked by 007751.OF and is displayed as 沪港深. 中证银行（399986.SZ）has 3,264 valid PB observations from 2013-07-15 through 2026-12-15 and passes the >7-year gate. PE/PB use the 80% quantile as 危险值 and the 20% quantile as 机会值. The metric-neutral Widget retains inverse DY support for any future DY card: low yield appears above and high yield below, while zone labels and colors keep high valuation at the top. Cards are inserted row by row: the fourth card appears under 沪深300, the fifth under 标普500, the sixth under 纳斯达克100, and the seventh under 沪深300 without changing to four or five columns.

The dashboard defaults to **近10年** for current decisions and offers a manual **近10年／上市以来** switch; the greed card labels the latter **全历史** because it is not an index listing history. Full history uses all valid downloaded observations, whose start may be later than the index base date when the metric was unavailable. For an approved index with more than 7 but fewer than 10 years of valid history, the near-10-year window uses all available valid observations until a full rolling 10-year window accumulates; no earlier values are fabricated. Switching windows synchronously updates card percentiles/scores, progress bars and colors, chart series, reference lines where applicable, titles, and empty-state readouts.

Card progress-bar length equals `clamp(percentileForWindow, 0, 100)%`, not index size or risk. For PE/PB/PS, colors are red ≥80% 高估值, yellow 50–80% 合理偏高, blue 20–50% 合理偏低, and green <20% 低估值. DY maps the same valuation meanings in reverse numeric order: green ≥80%, blue 50–80%, yellow 20–50%, and red <20%. GREED uses the same numeric color order as PE, but its meaning is high/low leverage sentiment rather than valuation.

The dashboard is built from `data/valuation_snapshot.json`. Raw files are stored by card in `data/raw/`; normalized daily `value` and `close` series are written to `data/history/` for valuation cards, while the greed card writes monthly `date,value` observations in 亿元. Multi-day downloads and provisional-session replacements normalize only the raw CSV header before validation, preserving data rows and parser anchors for date, metric, and close. Single-day responses may omit 每日 from headers and may omit the date column entirely; the parser accepts these layouts and appends one inferred ISO date only when the response contains exactly one row. Each card declares its `metric` and `kind`, so PB/PS/DY are never mislabeled as PE and GREED never enters valuation-statistic calculations. Existing valid date ranges are skipped on subsequent runs. If a fetch fails, previously saved data remains available and the Widget is marked **数据过期**.

## 大A贪婪指数 methodology

The sixth card is a descriptive leverage-sentiment proxy, not a comprehensive sentiment model or a return forecast. Its raw observation is the sum of Shanghai and Shenzhen financing balances on the last common trading day of each completed calendar month, converted from 万元 to 亿元. The current incomplete month is always excluded. Verified history begins on 2010-03-31 and exceeds the >7-year gate.

For each historical month `t`, the model uses only observations available through that month. **近10年** fits an ordinary least-squares linear trend to at most the latest 120 monthly balances; **全历史** uses an expanding window from the first valid month. Both require at least 36 training months. If `B` is the balance and `T` is its point-in-time fitted trend, relative deviation is `D = B / T - 1`. The 0–100 score is the average-rank historical percentile of the current deviation within the selected window, using only deviations that were themselves calculated without future observations; at least 36 valid deviations are required. Consequently, historical scores do not change when later observations arrive, while the rolling-window model can change its current reading as the window moves.

The card shows the score, month-end balance, current trend deviation, and observation date. Plain-language bands use a fear-greed scale: ≥80 极度贪婪, 60–80 偏贪婪, 40–60 中性, 20–40 偏恐惧, and <20 极度恐惧. Its chart shows month-end balance and the dynamic one-sided trend on one 亿元 axis, marks the selected window's month-end peak with its month, and exposes balance, trend, deviation, net entry, and score on hover. It does not use valuation zones, two-point support lines, or R² as evidence of predictive power. High scores indicate elevated leverage positioning relative to the selected historical norm; they are not probabilities of a decline or mean reversion.

Net financing entry is the monthly balance difference, and net-entry rate divides it by the prior balance. The flow score is a point-in-time average-rank percentile within the same rolling-10-year or expanding window, requiring 36 valid observations. Fixed 亢奋 requires score≥80, flowScore≥80, and positive trailing six-month 中证全指 return. Fixed 退潮 requires a euphoria month in the prior 12 months plus negative current net entry and a negative current-month index return; only the first month of a continuous cooling segment is an entry event. These are deterministic state descriptions, not investor-identity or return-probability claims. Cooling confirms contemporaneous weakness and recent event counts are too small for reliability estimates. The Widget prioritizes the main score, current net entry, and a plain state rather than a static reversal hit rate.

The time-only trend absorbs the average historical expansion path of financing balance, including relatively smooth market-capacity growth, but it is not contemporaneous market-cap neutralization. A financing-balance/A-share-float-cap ratio answers the separate question of financing per unit of market value. Because the numerator can include funds, bonds, and removed eligible securities while the denominator covers A shares, this ratio is only an approximate capacity check. It never changes the main score, must disclose its own observation date, and is omitted unless complete Shanghai/Shenzhen history is available.

A fixed-rule event check tests the reversal hypothesis without assuming it is true. High entries cross ≥80 from a prior valid month below 80; low entries cross below 20 from a prior valid month at or above 20. The study uses 中证全指（000985.CSI）price-index returns over the next 3/6/12 completed months, excludes left-censored first observations, skips same-direction entries with overlapping forward windows, and leaves incomplete windows pending. It is an ex-ante descriptive event study rather than a trading backtest: publication timing is not modeled, dividends are excluded, and any negative return is not automatically called a “大反转”. The snapshot retains all horizons and outcomes while the main Widget message remains the current flow state. The broad-market monthly price file is incrementally updated alongside the greed history, and auxiliary failure preserves the previous check without staling the primary score.

## Adding indices

Only indices with **more than 7 years of valid observations for the selected metric** may be added directly. At exactly 7 years or less, obtain the user's explicit second confirmation before registry changes or bulk fetching. Use the first non-null metric observation to determine coverage, not the index base or publication date. The metric-routing and three-column card rules are recorded in `AGENTS.md`.

## Validated backup and partial updates

The backup route is deliberately limited to csi300, baijiu, and a_greed. All cards use the primary route normally. Samples cover 2020-01-02 through 2020-01-10 and 2026-11-27 through 2026-12-04 where applicable. Maximum sampled relative differences were 0.35% for csi300 PE, 0.11% for baijiu PB, and about 0.009% for the full-market Shanghai/Shenzhen financing-balance sum. The sampled indices retained their valuation zones. In contrast, sp500 and ndx100 PE differed by up to 4.52% and 8.59%, and ndx100 changed from 低估值 to 合理偏低. shs_growth has not undergone a backup consistency review. The complete csi_bank PB comparison subsequently found only 51.35% of 3,258 rows matching after two-decimal rounding and an 8.57% maximum relative difference. Those four indices must not enter the backup route without a new consistency review.

A backup call occurs only after the configured primary call fails. Its response must pass the existing date, metric, unit, positive-value, and parsing checks before entering history. The greed backup handles only one missing calendar month: it uses the last saved csi300 trading session, requires the full-market Shanghai/Shenzhen wide rows, excludes Beijing and A-share-only definitions, and converts 亿元 into the canonical 万元 raw fields. Multi-month recovery remains on the primary route. After primary recovery, replace only backup-format files without repeating primary-format history by running `python3 scripts/bootstrap_history.py --indices csi300 baijiu csi_bank --force-primary`; this switch disables backup switching and supports resuming by raw-file format.

The manual and scheduled workflows use partial completion. An unavailable or unapproved index retains its complete previous series and observation date, is marked stale, and is shown in the normal Telegram summary with 已过期. Other indices still update normally. `data/update_report.json` is local-only runtime state; a later successful run clears the stale flag. Weekend-only gaps are skipped rather than treated as failed updates. Partial snapshots are not published publicly.

## Manual and scheduled updates

Say **“更新看板”** or **“更新数据”** to trigger the manual workflow. Manual updates do not send Telegram messages.

Run from the repository root:

```bash
python3 scripts/manual_update.py
```

This fetches only missing dates within the trailing five-year scope through the configured data routes and refreshes the persistent Widget. It starts immediately after the saved breakpoint rather than routinely refetching a fixed 7-day window: October 2 is fetched alone when the previous session was October 1, while October 2–30 is fetched when updating on October 30. A saved session is requested again only if its file was written before that session's finalized close, allowing provisional values to be replaced.

The existing scheduled task runs `python3 scripts/scheduled_update.py` at 07:30 Asia/Shanghai from Tuesday through Saturday. This wrapper calls the manual update, public snapshot publication, and Telegram notification exactly once each, in that order. Publication commits and pushes only `data/valuation_snapshot.json` after requiring a ready, non-stale snapshot, no pre-staged changes, and matching local and remote `main` heads. It never auto-merges, rebases, force-pushes, or includes raw history, Widget files, code, or credentials in the daily snapshot commit. If publication fails, the Telegram summary carries a warning and the public repository retains its previous published snapshot.

Telegram includes the greed card after the valuation lines in the same status-first layout, for example `🟡 大A贪婪指数：中性｜53.33`. The label uses the fear-greed scale, the score always uses two decimals, and a normal line intentionally carries no balance or observation date, matching the uniform no-date layout used when all valuation rows share one date. Stale valuation rows always include their own observation date and 已过期; stale greed rows add 已过期 without inventing a new score date. Greed remains outside valuation cross-zone detection but participates in stale-status warnings. Cross-zone detection compares the current snapshot with the previous task snapshot saved in `previousObservation`; same-day rebuilds preserve that record, and later revisions to historical raw values cannot erase a zone transition that was visible to the previous task. Source observations support daily balance updates, but the current main score intentionally remains month-end; any future daily auxiliary must use a separate observation date and must not insert an incomplete month into monthly trend, percentile, or event-study training data.

Exit code 0 means update, publication, and Telegram delivery succeeded; code 2 means Telegram delivery failed after a successful update and publication; code 3 means publication failed but Telegram delivered the warning; code 4 means publication and Telegram both failed; other nonzero codes come from a catastrophic update failure. Catastrophic update failures skip publication, while partial snapshots are attempted and then rejected by the ready-only publisher. None of these delivery failures marks valid data as stale.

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

Only completed market sessions appear in the dashboard. Reference update times are **15:47 Asia/Shanghai for A-share indices**, **16:47 Asia/Shanghai for SHS红利成长**, and **06:47 Asia/Shanghai for US indices**. A-share indices admit the current date after 15:47, while SHS红利成长 admits it after 16:47 so Hong Kong intraday values are not treated as finalized. US indices use the latest completed session after 17:00 America/New_York; the 06:47 Shanghai run therefore normally uses the prior US trading day's close. On weekends and holidays, all indices retain the latest actual completed session: Saturday 06:47 uses Friday's close when Friday was a trading day, while Sunday and Monday continue to show that same session rather than a weekend date. The same cutoff applies to summary values, chart series, percentiles, and statistics. The greed card never admits a partial current month as a month-end observation.

The visible chart uses downloaded history and expands automatically as new dates arrive. For valuation cards, the 20th/50th/80th percentile reference lines are recalculated from all visible observations after every build, and missing intervals longer than 14 days remain visual gaps. The four labeled zones are 高估值区间、合理偏高、合理偏低、低估值区间. Summary statistics use the trailing 10-year window when covered, or all available valid observations for an approved index with more than 7 but fewer than 10 years of history. Danger and opportunity values are the 80th and 20th metric percentiles; standard deviation is population standard deviation. The greed chart instead uses one 亿元 axis, point-in-time trends, a 62-day gap rule for monthly discontinuities, and no valuation zones.

## Project files

- `data/valuation_snapshot.json`: snapshot aligned with the Widget `slots.main` schema.
- `widget/index.html`: source of the responsive valuation chart and monthly balance/trend chart.
- `widget/widget_root.txt`: persistent Widget workspace used by the refresh scripts.
- `scripts/bootstrap_history.py`: resumable valuation, financing-balance, validated-backup, and auxiliary broad-market price downloader.
- `scripts/greed_history.py`: raw-field normalization, completed-month aggregation, and point-in-time trend/score calculations.
- `scripts/greed_analysis.py`: score bands, net-entry metrics, euphoria/cooling states, market-price merging, and fixed-rule reversal checks.
- `scripts/bootstrap_full_history.py`: backward-batch driver with full-coverage verification.
- `scripts/bootstrap_with_cooldown.py`: rate-limit cooldown runner.
- `scripts/build_dashboard.py`: CSV merger, statistics calculator, and Widget refresher.
- `scripts/manual_update.py`: manual update entry point with stale-state handling.
- `scripts/scheduled_update.py`: scheduled update, snapshot publication, and Telegram wrapper with distinct exit states.
- `scripts/publish_snapshot.py`: ready-only, snapshot-only, non-destructive public Git publisher.
- `scripts/telegram_notify.py`: deterministic near-10-year valuation summary, cross-zone comparison, and Telegram sender.
- `tests/test_bootstrap_history.py`: provisional-session refetch, neutral-header, unchanged-data, dashboard-parser, validated-backup, and full-market financing fallback tests.
- `tests/test_partial_update.py`: partial-update invocation, stale-history preservation, and next-success recovery tests.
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
