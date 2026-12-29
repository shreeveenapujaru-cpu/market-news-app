# Market News for Trading
Looks for new market news every 15 minutes and sends the important headlines to a phone with the ntfy app, and once an hour a short market summary.

**Set up:** Settings → Secrets and variables → Actions → New repository secret → name `NTFY_TOPIC`, value = your own ntfy topic. Never write the topic in a file here: everybody can read this repository.

**Change the symbols:** Actions → Market News for Trading → Run workflow → symbols (with commas).

The % is an estimate measured on old data, not a BUY or SELL signal.
