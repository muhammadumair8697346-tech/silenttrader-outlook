# SilentTrader Outlook

Personal market outlook: currency strength (D1 + W1), Gold COT index, Gold seasonality, and a backtest of the strength ranking.
Runs free on GitHub: laptop band ho tab bhi update hota hai. Phone ke browser mein kholein.

## Setup (10 minute, ek baar)
1. github.com par free account banayein, phir **New repository** (naam: `silenttrader-outlook`, **Private** theek hai, Pages ke liye neeche dekhein).
2. Is folder ki saari files repo mein upload karein (Add file > Upload files). `.github` folder bhi shamil ho.
3. **Settings > Actions > General > Workflow permissions**: "Read and write permissions" chunein, Save.
4. **Actions** tab > "Update outlook" > **Run workflow**. 1-2 minute mein green hona chahiye. Ye `docs/data.json` ko asli data se badal deta hai.
5. **Settings > Pages**: Source = "Deploy from a branch", Branch = `main`, folder = `/docs`, Save. Kuch der baad link milega (`https://<username>.github.io/silenttrader-outlook/`). Phone ke browser mein kholein, "Add to Home Screen" kar lein.
   - Note: free account par Pages ke liye repo **Public** hona parhta hai. Public repo mein sirf ye analysis data hoga, aap ki koi private cheez nahi. Agar private rakhna ho to Pages ki jagah paid plan chahiye.

## Telegram alerts (optional)
1. Telegram mein @BotFather se bot banayein, token milega.
2. Bot ko message bhejein, phir `https://api.telegram.org/bot<TOKEN>/getUpdates` kholein aur `chat.id` note karein.
3. Repo **Settings > Secrets and variables > Actions** mein `TELEGRAM_TOKEN` aur `TELEGRAM_CHAT_ID` add karein.
Alert tab aata hai jab: widest-gap pair badle (gap 20+), Gold COT 90+ / 10- cross kare, ya Gold D1 aur W1 trend ek ho jayein.

## Schedule
Hafta ke din 22:20 UTC (daily close ke baad) aur Friday 21:15 UTC (COT release ke baad). `.github/workflows/update.yml` mein badal sakte hain.

## Pehli baar ke liye zaroori baatein
- **Real data ka code is session mein test nahi hua** (network band tha). Pehle run par error aaye to Actions ka log mujhe bhej dein, theek kar dunga. Sab se mumkin masle: Yahoo Finance ka jawab na dena, ya CFTC file ke column naam.
- Test sirf synthetic data par hua (`python build.py --demo`), us mein hit rate asli nahi, banawat ki wajah se ooncha hai.
- Pehle backtest table dekhein. Agar "Earlier" aur "Later" dono hisson mein hit rate 50% ke qareeb hai to ranking mein edge nahi, chahe chart kitna achha lage.
- Prices Yahoo ke hain (spot FX, Gold futures GC=F), aap ke broker ke XAUUSD se thora farq ho sakta hai.
- Ye analysis tool hai, trade signal nahi.

## Files
- `build.py` data download, strength, backtest, COT, seasonality, `docs/data.json` likhta hai
- `alerts.py` Telegram
- `docs/index.html` phone page
- `.github/workflows/update.yml` schedule
