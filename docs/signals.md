# Signals

How the stored data becomes one state for each stock. Only value sets the state. On past
prices, following the trend earned less than holding the same stocks, so the trend is shown
for reference.

Every threshold, rate and scenario is in `src/invest/config.toml`.

- **Stocks** are the members of VN30, read from the source on every run.
- **Value:** a stock must pass every quality filter before its price matters. Fast-growing
  accrued interest at a bank is shown as a warning only. Banks are then
  valued by residual income and companies by discounted cash flow, in three scenarios.
  Brokers and insurers are not valued yet. Results are estimates, not advice.
- **Trend:** the price against its 200-day average. It changes on a close more than 2% beyond
  the average, or after five closes in a row on the other side. It is
  shown in messages but does not change the state. A cheap stock in a downtrend gets a warning.
- **State:** a stock that fails a filter is out. For the others, see the table below. A stock
  stays cheap, or expensive, until its price is 3% past the limit, so a price
  moving around a limit does not change the state every day.
- **Messages** report the stocks whose state changed, and link each one to its page.

| Price of a good stock | State |
| --- | --- |
| At least 30% below its value | `act`: look closely now |
| In between | `watch` for a better price |
| Above its value in the high scenario | `expensive` |
