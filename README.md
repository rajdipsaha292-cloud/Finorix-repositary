# RJ SH Quantum AI Signal Board

Single-page HTML dashboard served by FastAPI from the same origin. The user does not enter a backend URL or upload CSVs.

## Free data source
OTCFeed independent Quotex OTC market-data API. Quotex does not publish an official developer API. Free API data is about 15 minutes delayed, has no live stream, and the documented Free limits include 5 Quotex OTC pairs/day and 50 requests/day. This build conservatively scans at most five available Quotex OTC symbols and caches results for up to 24 hours to stay within the Free request budget. It cannot produce live minute-by-minute signals on the Free plan.

## Setup / deploy
Deploy this repository as a Render Blueprint using render.yaml. In the Render service's Environment settings, add `OTCFEED_API_KEY` as a private secret. Do not put the key in HTML or commit it to GitHub. Once deployed, open the service root; the UI calls same-origin /api routes, so no backend URL needs to be pasted into HTML.

## Signal logic
EMA 9/21, MACD, RSI, Bollinger midline, directional movement, 20-bar breakout, and engulfing-candle confirmation. A minimum of 5 directional votes is required. Confluence is not win probability and does not establish a verified win rate. No accuracy or profitability is guaranteed.

## Limits
- Free data is delayed by approximately 15 minutes; no live stream.
- Free tier pair and request limits apply; this build caps at five Quotex OTC pairs.
- One-tap scan reuses cached candles inside the provider cooldown; it does not invent new candles.
- No auto-trading and no Quotex login/session credentials are collected.
