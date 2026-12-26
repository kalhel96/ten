# Uniform and textile tender tracker

Reads the public tender list on [eGP](https://production.egp.gov.et/egp/bids/all) every 2 hours and publishes the
uniform, clothing and textile tenders as a website. Free on GitHub. No login, and it never registers or bids for you.

## Put it online

1. Create a new **public** repository on GitHub, for example `egp-tenders`. Leave it empty.
2. In the repository, open **Settings > Pages** and set **Source** to **GitHub Actions**.
3. From this folder, run (replace `YOUR-NAME`):

   ```
   git init -b main
   git add .
   git commit -m "Tender tracker"
   git remote add origin https://github.com/YOUR-NAME/egp-tenders.git
   git push -u origin main
   ```

4. Open the **Actions** tab and wait for **Check tenders** to turn green.
   Your site is at `https://YOUR-NAME.github.io/egp-tenders/`.

To check at any time: **Actions > Check tenders > Run workflow**.

## Alerts

- **Email:** each new southern or Hawassa tender opens a GitHub issue assigned to you, and GitHub emails you
  if your notification settings allow it.
- **Telegram (optional):** create a bot with @BotFather, then add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`
  under **Settings > Secrets and variables > Actions**. Never put the token in a file.

## If "Read eGP" fails

The site keeps the last good list and shows a warning when it is more than 5 hours old. If every run fails, eGP is
probably refusing GitHub's servers. Run the check from your own computer instead:

```
git pull
python scraper/scrape.py
git add site/data/tenders.json
git commit -m "Update tenders"
git push
```

Windows Task Scheduler or cron can repeat those commands every 2 hours while the computer is on.

## Change what it looks for

Edit `scraper/config.json`: `south_buyers`, `near_places`, `categories` (search words) and `alert_on` (`south` or `all`).

## See it on your computer

`python -m http.server -d site 8000`, then open http://localhost:8000
