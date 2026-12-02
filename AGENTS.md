# Project Instructions

## Project status
- This repository is the starting point for the stock index valuation project.
- Record project-specific decisions, production facts, and external contracts here or in files explicitly referenced from here.

## Development
- Keep implementation and operating instructions in `README.md` current.
- Before adding a runtime or framework, document its setup and verification commands in `README.md`.

## Data source attribution
- Never write data source names or attributions anywhere in repository content: no vendor names (e.g. Wind, 万得) in README, AGENTS.md, scripts, comments, docstrings, help text, error messages, CSV headers, snapshot fields, or Widget copy. The sole exception is functional strings required for fetching to work (local plugin paths, `--data-source` and `--api-name` argument values).
- Before every commit, scan staged files for source names and remove them; treat this as a standing pre-push check because the repository is public.

## Manual dashboard updates
- When the user says **“更新看板”** or **“更新数据”**, run `python3 scripts/manual_update.py` and refresh the existing Widget. Do not restart the full-history bootstrap.
- Fetch incrementally from the saved breakpoint through the update date: if the last session is October 1, fetch only October 2 on that day, or October 2–30 when updating on October 30. Do not routinely refetch a fixed 7-day window. Refetch a saved session only when its file was written before that session's finalized close, so provisional values can be replaced. Apply each index's metric and completed-market-session cutoff consistently to cards, charts, percentiles, and statistics.
- Reference update times are **15:47 Asia/Shanghai for A-share indices** and **06:47 Asia/Shanghai for US indices**. The US run uses the latest completed US trading session, normally the prior US trading day's close. On weekends and holidays, keep the latest actual completed session: Saturday 06:47 uses Friday's close when Friday was a trading day; Sunday and Monday retain that same session without inventing a weekend date.
- On failure, preserve the last successful data and mark it stale; never invent values. Do not create a scheduled task unless the user explicitly requests one.

## Index configuration and valuation metric routing
- Keep the canonical index registry and card order in `scripts/bootstrap_history.py` under `INDICES`. Each entry defines `code`, `name`, `start`, `metric`, and `market`; verify the code and available history with the data source before fetching.
- **History-length gate:** only indices with **more than 7 years of valid observations for the selected metric** may be added directly. At exactly 7 years or less, pause and obtain the user's explicit second confirmation before registry changes or bulk fetching. Determine this from the first non-null metric observation, not merely the index base or publication date.
- Explicit per-index overrides take precedence over generic routing. **中证白酒（399997.SZ）uses PB（市净率）**. Its index base date is 2008-12-31, but verified PB history starts on 2015-01-21; earlier blank PB cells are not valid valuation data.
- **红利低波（H30269.CSI）uses DY（股息率）**, with verified valid DY history starting on 2013-12-19 and therefore passing the >7-year gate. Use the full Chinese field name 股息率 in data queries. DY semantics are inverse to PE/PB/PS: the 20% quantile is 危险值 and the 80% quantile is 机会值. **Visual semantics stay uniform across all metrics: 高估值区间始终在上方，低估值区间始终在下方.** For DY, invert the metric-to-y-axis mapping so low yield appears at the top and high yield at the bottom, while keeping zone labels and colors unchanged. Card percentile colors remain inverse to PE/PB. Display DY values with a `%` suffix.
- Generic routing:
  - 盈利稳定的核心宽基、红利质量、成熟消费和成熟医药：使用 **PE**。
  - 强周期且账面资产有解释力、ROE 和会计口径相对可比的板块（如金融、资源、资本品）：使用 **PB**。不能把成长、消费、医药统一映射为 PB；其盈利稳定时优先 PE，盈利尚未稳定时优先 PS，只有账面净资产确有解释力时才用 PB。
  - 红利策略：使用 **DY（现金股息率）**，并检查分红率、自由现金流、一次性分红和除息影响，不能仅按静态高股息判断便宜。
  - 盈利尚未稳定的互联网、信息技术和早期成长板块：使用 **PS（市销率）**；成熟且盈利稳定后回到 PE，不把全部成长板块固定为 PS 或 PB。
- The Widget data contract is metric-neutral: use `kind`, `metric`, `value`, and `unit` for cards, charts, statistics, and hover readouts. Never store PB/PS/DY in a field labeled PE or display the wrong unit. For `kind=greed`, `value` is the month-end balance in 亿元 while `percentile10y` and `percentile` are greed scores, not balance percentiles.
- When adding an index, add its registry entry in the desired card-order position, run the resumable history bootstrap, rebuild the dashboard, and validate the Widget. Do not repeat historical ranges already saved.

## 大A贪婪指数
- The sixth registry entry is `a_greed`, displayed as **大A贪婪指数／沪深合计**. It sums Shanghai and Shenzhen financing balances on the last common trading day of each completed calendar month and converts 万元 to 亿元. Exclude the incomplete current month and do not silently add other markets or security-scope definitions. Verified history starts on 2010-03-31 and passes the >7-year gate.
- Use point-in-time calculations only. For each month, fit `B = α + βx` with data available through that month: at most 120 months for 近10年 and an expanding window for 全历史. Require 36 training months. Calculate `D = B / fittedTrend - 1`; the greed score is the average-rank percentile of the current deviation among point-in-time deviations in the same window, requiring 36 valid deviations. Never backfill history with a trend fitted on future observations.
- The score is a descriptive leverage-sentiment proxy, not a return, decline, or mean-reversion probability. Do not use R² as predictive evidence or arbitrary two-point support lines. Show score, balance, trend deviation, and observation date; chart balance and dynamic trend on one 亿元 axis and label the selected window's month-end peak with its month. Do not apply valuation zones to this card.
- GREED progress colors follow high-to-low sentiment risk: red ≥80, yellow 50–80, blue 20–50, green <20. Window switching must synchronously update score, color, trend, deviation, chart, and empty state. Monthly gaps use a 62-day visual break rule rather than the daily 14-day rule.

## Index card layout
- Use a fixed **three-column** grid with row-major insertion order. Never switch to four or five columns to fit more indices.
- The first row is 沪深300、标普500、纳斯达克100. The fourth index goes under 沪深300, the fifth under 标普500, and the sixth card 大A贪婪指数 goes under 纳斯达克100; subsequent cards continue row by row in registry order.
- Do not shrink the existing cards or change the established chart dimensions merely to fit a new card row. Preserve the current page/frame unless the user explicitly approves a size change.
- The left statistics rail is **hidden by default** so the chart uses the full available width. Keep its data and rendering code for possible future restoration, but do not show it again unless the user asks.
- The dashboard provides **近10年／上市以来** switching, with **近10年 as the default** for current decisions. 上市以来 means all valid downloaded observations, whose start may be later than the index base date when the selected metric was not yet available. The greed card labels the same all-observation window **全历史** because it has no listing date. The selected window is saved per Canvas placement and is only changed manually by the user.
- Card progress-bar length is `clamp(percentileForWindow, 0, 100)%`, never index size or risk. Switching windows must synchronously update card percentiles/scores, progress bars and colors, chart series, reference lines where applicable, titles, and empty-state readouts; never mix 10-year cards with full-history charts or vice versa. For PE/PB/PS, colors are **≥80% red 高估值, 50–80% yellow 合理偏高, 20–50% blue 合理偏低, <20% green 低估值**. For DY the numeric mapping is inverse while visual semantics remain intuitive: **≥80% green 低估值, 50–80% blue 合理偏低, 20–50% yellow 合理偏高, <20% red 高估值**.
