# RJ SH Quantum OTC Signal Board

FastAPI + static HTML dashboard. Uses OTCharts' Quotex OTC book, discovers symbols from the provider, loads 1-minute candles, and evaluates seven indicator/price-action confirmations. Browser refreshes data and scans every 60 seconds while open.

## Deploy
Connect this repository to Render as a Blueprint. Add the private environment variable `OTCHARTS_API_KEY` in Render. The app uses same-origin `/api` routes, so the dashboard user does not paste a backend URL or upload CSVs.

## Provider requirements
OTCharts is independent and not affiliated with Quotex. It is read-only market data, not an official Quotex API. A key is required. Current published free tier is limited to five instruments and 200 requests in the first month, with no streaming; check current plan availability. Full coverage/live streaming may require a paid plan. Do not commit the key to GitHub.

## Signal logic
EMA 9/21, MACD, RSI, Bollinger midline, directional movement, 20-bar breakout, and engulfing-candle confirmation. At least 4 directional votes are required. Score is agreement, not win probability. No profitability or accuracy is guaranteed.

## Notes
- One-minute refresh runs in the browser while the page remains active; mobile battery saver/background suspension can pause it.
- A signal is omitted if candles are missing or confirmation is weak.
- No auto-trading and no Quotex login/SSID is collected.
