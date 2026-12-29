"""Looks for new market news and sends the important headlines to the phone (ntfy app). Only the Python standard library is used."""
import html, json, math, os, re, sys, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = json.load(open(os.path.join(HERE, "settings.json"), encoding="utf-8"))
SEEN = os.environ.get("SEEN_FILE", os.path.join(HERE, "seen.json"))
TOPIC = os.environ.get("NTFY_TOPIC", "").strip()     # secret: saved in GitHub (Settings, Secrets), never in this public code
NTFY = os.environ.get("NTFY_URL", "https://ntfy.sh")
NOW = time.time()
MAX_AGE = 3 * 3600        # older news is not sent
IST = 5.5 * 3600

def google(q):
    return "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": q + " when:3h", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})

FEEDS = [
    google("Nifty OR Sensex OR \"Bank Nifty\""),
    google("RBI OR SEBI bank OR market India"),
    google("rupee dollar OR FII India"),
    google("crude oil OR Brent OR OPEC OR Hormuz"),
    google("gold OR silver price Fed OR dollar"),
    google("\"natural gas\" futures OR \"Henry Hub\""),
    google("Federal Reserve OR \"Wall Street\" OR tariff"),
    "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "https://www.livemint.com/rss/markets",
    # read directly, so that news still comes when Google asks to slow down
    "https://economictimes.indiatimes.com/markets/commodities/rssfeeds/1808152121.cms",
    "https://economictimes.indiatimes.com/industry/banking/finance/rssfeeds/13358259.cms",
    "https://www.business-standard.com/rss/markets-106.rss",
    "https://www.business-standard.com/rss/finance-103.rss",
    "https://www.thehindubusinessline.com/markets/feeder/default.rss",
    "https://oilprice.com/rss/main",
    "https://www.cnbc.com/id/10000664/device/rss/rss.html",
    "https://www.cnbc.com/id/20910258/device/rss/rss.html",
    "https://www.cnbc.com/id/19836768/device/rss/rss.html",
    "https://feeds.content.dowjones.io/public/rss/mw_topstories",
    "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "https://investinglive.com/feed",
]
NAMES = {"economictimes.indiatimes.com": "The Economic Times", "livemint.com": "Mint", "business-standard.com": "Business Standard", "thehindubusinessline.com": "BusinessLine", "oilprice.com": "OilPrice", "cnbc.com": "CNBC", "feeds.content.dowjones.io": "MarketWatch", "coindesk.com": "CoinDesk", "investinglive.com": "investingLive"}
BUSY = set()              # sites that asked to slow down: not asked again in this run
if os.environ.get("FEEDS"):
    FEEDS = os.environ["FEEDS"].split()

# group: (name on the phone, words that show that the news is about it); the first group that fits is used
GROUPS = [
    ("🛢 Crude", r"crude|brent|wti|opec|hormuz|\boil (?:price|market|suppl|stock|tanker|futures)|\boil (?:jump|surge|fall|drop|slip|rise|plunge|soar|slump|tumble|rall)|tankers?\b"),
    ("🔥 Natural gas", r"natural gas|henry hub|\bnatgas\b"),
    ("🥇 Gold / Silver", r"\bgold\b|\bsilver\b|bullion"),
    ("🏦 Banks", r"\brbi\b|repo rate|reserve bank of india|bank nifty|hdfc bank|icici bank|axis bank|kotak|\bsbi\b|indian banks?"),
    ("💵 Rupee", r"\brupee\b"),
    ("📈 Nifty / Sensex", r"\bnifty\b|sensex|dalal street|\bsebi\b|\bfiis?\b|\bfpis?\b|foreign (?:investors?|funds?|portfolio)|indian (?:stocks|shares|markets?|equit)|india vix|\bgst\b|union budget|india.{0,20}(?:gdp|inflation|tariff|trade deal)|(?:gdp|inflation|tariff|trade deal).{0,30}india"),
    ("🇺🇸 America", r"\bfed\b|federal reserve|fomc|wall street|\bdow\b|nasdaq|s&p 500|us (?:inflation|jobs|tariffs?)|trump"),
]
# how strong the news is
STRONG = r"crash|plunge|plummet|tumble|surge|soar|slump|sell-?off|record (?:high|low)|circuit|\bwar\b|attack|strikes?\b|missile|sanction|blockade|cease-?fire|ban(?:s|ned)?\b|default|fraud|\bhack|cyber|emergency|\bmines?\b|collid|explo|seiz|halt|collapse|raid|resign|rate (?:cut|hike)|(?:cuts?|hikes?|raises?|holds?) (?:repo |interest |key )?rates?|trade deal|breaking"
MEDIUM = r"jump|slide|sink|rall(?:y|ies)|falls?\b|drops?\b|rises?\b|gains?\b|slips?\b|talks|tariff|inflation|\bcpi\b|\bgdp\b|\biip\b|results?\b|outflow|inflow|sell|decision|policy|minutes|inventor|output|production|penalty|downgrade|upgrade|expiry|\d ?(?:%|per ?cent)|\d points|high|low"
# headlines that are advice, lists or daily price tables, not news
NOISE = r"stocks? to (?:buy|watch)|to buy or sell|buy or sell|should you|prediction|forecast for|price today|rates? today|today'?s? (?:gold|silver) (?:rate|price)|city-?wise|check (?:rates|prices|latest)|how to trade|multibagger|\bgmp\b|horoscope|technical analysis|intraday (?:tips|picks)|top picks|share price (?:live|target)|live updates|explained|\bquiz\b|holiday|muhurat|webinar|target price|\btips\b|penny stock|here'?s how|\bopinion\b|forecast|outlook|weekly|\b202\d\b|year.?ender|^why |what lies|need to (?:know|watch)|\burges?\b|calls for|\| ?live|top gainers|reasons|could be|collateral"
COINS = r"bitcoin|\bbtc\b|crypto|ethereum"          # only sent when she chose a coin
TRUSTED = r"coindesk|cointelegraph|decrypt|forexlive|investinglive|fxstreet|dailyfx|economic times|et now|business ?standard|mint|moneycontrol|cnbc|reuters|bloomberg|ndtv|business ?today|business ?line|the hindu|financial express|investing\.com|oilprice|free press journal|zee ?(?:business|biz)|indian express|hindustan times|times of india|\bani\b|\bpti\b|fortune|wall street journal|\bwsj\b|financial times|associated press|\bap news|marketwatch|kitco|fxempire|upstox|bw ?business|bbc|yahoo|barron|investor.s business daily|anadolu|al jazeera|\bcnn\b|india ?tv|india today|news18|ibtimes|indiatimes|livemint"
COMMON = set("the a an of to in on as at for and or by with from after amid is are be it its this that over near new says said today india indian market markets stock stocks share shares price prices".split())

def words(t):
    return {w for w in re.findall(r"[a-z0-9]+", t.lower()) if w not in COMMON and len(w) > 1}

def same(a, b):
    return bool(a and b) and len(a & b) / min(len(a), len(b)) >= 0.5

def read(url):
    """One feed -> list of (title, link, time, source); None when the site can't be read."""
    site = urllib.parse.urlsplit(url).netloc
    if site in BUSY:
        return None
    try:
        rq = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; news-reader)"})
        try:
            data = urllib.request.urlopen(rq, timeout=20).read(3_000_000)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503):
                raise
            time.sleep(8)                       # the site asks to slow down: one more try
            try:
                data = urllib.request.urlopen(rq, timeout=20).read(3_000_000)
            except urllib.error.HTTPError:
                BUSY.add(site)
                raise
        if b"<!ENTITY" in data:
            return None
        out = []
        for it in ET.fromstring(data).iter("item"):
            t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html.unescape(it.findtext("title") or ""))).strip()
            src = (it.findtext("source") or "").strip() or NAMES.get(site.replace("www.", ""), site.replace("www.", ""))
            if src and t.endswith(" - " + src):
                t = t[:-len(src) - 3]
            try:
                when = parsedate_to_datetime(it.findtext("pubDate") or "").timestamp()
            except (TypeError, ValueError):
                continue                        # no date: it can't be told apart from old news
            link = (it.findtext("link") or "").strip()
            if t and link.startswith("http"):
                out.append((t, link, when, src))
        print("read", site, len(out), "headlines,", sum(1 for x in out if NOW - x[2] < MAX_AGE), "fresh")
        return out
    except Exception as e:
        print("can't read", site, type(e).__name__, e)
        return None

OWN = []                  # her own symbols from symbols.txt: (name on the phone, words, Yahoo symbol, digits)
COMMOD = {"COPPER": ("Copper", "HG=F", 2), "ALUMINIUM": ("Aluminium", "ALI=F", 0), "ZINC": ("Zinc", None, 0), "LEAD": ("Lead metal", None, 0), "NICKEL": ("Nickel", None, 0), "COTTON": ("Cotton", "CT=F", 2)}
ALWAYS = r"^(?:NIFTY|BANKNIFTY|SENSEX|CRUDEOILM?|GOLD(?:M|PETAL|GUINEA)?|SILVER(?:M|MIC)?|NATURALGAS|NATGASMINI|USOIL|UKOIL|USDINR)$"

def chart(sym, span="range=1d&interval=5m", full=False):
    u = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym) + "?" + span
    d = json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=20))["chart"]["result"][0]
    return d if full else d["meta"]

MONEY = {"EUR": "euro", "GBP": "pound|sterling", "JPY": "yen", "INR": "rupee", "AUD": "australian dollar|aussie", "CAD": "canadian dollar|loonie", "CHF": "swiss franc", "CNY": "yuan", "NZD": "kiwi|new zealand dollar"}

def own(line):
    """Any symbol or company name, as on TradingView -> entry for OWN: (name, words, Yahoo symbol, digits)"""
    ex, _, k = line.upper().strip().rpartition(":")
    k = re.sub(r"\d!$", "", k.strip())
    if not k or re.search(ALWAYS, k):
        return None
    if k in COMMOD:
        n, y, d = COMMOD[k]
        return "🔔 " + n, r"\b" + n.split()[0].lower() + (r"\b.{0,40}(?:price|lme|mcx|futures|metal|demand|supply|tonne)" if n != "Cotton" else r" (?:price|futures|crop)"), y, d
    base = k.replace("_", "-")
    tries = []
    if re.fullmatch(r"[A-Z]{2,6}(?:USDT?|USDC)(?:\.P)?", k) and k[:3] not in MONEY:
        tries.append(re.sub(r"(?:USDT?|USDC)(?:\.P)?$", "", k) + "-USD")
    if re.fullmatch(r"[A-Z]{6}", k) and (k[:3] in MONEY or k[:3] == "USD") and (k[3:] in MONEY or k[3:] == "USD"):
        tries.append(k + "=X")
    if ex in ("", "NSE", "BSE") and " " not in base:
        tries += [base + ".NS", base + ".BO"] if ex != "BSE" else [base + ".BO"]
    if ex not in ("NSE", "BSE") and " " not in base:
        tries += [base, "^" + base]
    m = None
    for y in tries:
        try:
            m = chart(y)
            if m.get("regularMarketPrice") and m.get("regularMarketTime", 0) > NOW - 10 * 86400:
                break
            m = None
        except Exception:
            m = None
    if m is None:
        try:                                    # a name, or a symbol that is written in another way
            u = "https://query1.finance.yahoo.com/v1/finance/search?" + urllib.parse.urlencode({"q": k, "quotesCount": 5, "newsCount": 0})
            q = json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=20))["quotes"]
            m = chart(q[0]["symbol"])
        except Exception as e:
            print("symbol not found", line, type(e).__name__)
            return "🔔 " + k.title(), r"\b" + re.escape(k.lower()) + r"\b", None, 1
    y, kind = m["symbol"], m.get("instrumentType")
    n = m.get("longName") or m.get("shortName") or k
    if kind == "CURRENCY":
        p = y.replace("=X", "")
        p = p if len(p) == 6 else "USD" + p
        w = {p.lower(), p[:3].lower() + "/" + p[3:].lower()}
        extra = [MONEY[c] for c in (p[:3], p[3:]) if c in MONEY]
        return "🔔 " + p[:3] + "/" + p[3:], r"\b(?:" + "|".join([re.escape(x) for x in sorted(w)] + extra) + r")\b", y, 4 if m["regularMarketPrice"] < 20 else 2
    n = re.sub(r"\s+", " ", re.sub(r"(?i)\b(?:limited|ltd|the|inc|corp|plc|usd)\b\.?|,", "", n)).strip(" .,")
    short = re.sub(r"(?i) (?:industries|corporation|company|enterprises|international|services|platforms|holdings)$", "", n)
    root = re.sub(r"(?:\.\w+|-USD|=F)$", "", y).lstrip("^")
    w = {n.lower(), short.lower()} | ({root.lower()} if len(root) > 2 else set()) | ({ALIAS[root]} if root in ALIAS else set())
    return "🔔 " + n, r"\b(?:" + "|".join(re.escape(x) for x in sorted(w, key=len, reverse=True)) + r")\b", y, 0 if m["regularMarketPrice"] > 5000 else 2

ALIAS = {"SBIN": "sbi", "LT": "l&t", "M&M": "mahindra", "HINDUNILVR": "hul", "BHARTIARTL": "airtel", "MARUTI": "maruti", "BAJFINANCE": "bajaj finance", "TMPV": "tata motors", "TMCV": "tata motors"}
COMPANY = r"order|deal|stake|profit|loss|revenue|dividend|bonus|split|buyback|block deal|merger|acqui|launch|approval|usfda|contract|wins?\b|ceo|\bcfo\b|appoint|fine|probe|notice|block|guidance|dispatch|sales|share"

def rate(t, src):
    """(group, points); 0 points = do not send"""
    if not re.search(TRUSTED, src.lower()):
        return None, 0                          # only well-known news sites
    low = t.lower()
    if re.search(NOISE, low):
        return None, 0
    mine = next((o[0] for o in OWN if re.search(o[1], low)), None)
    g = mine or next((n for n, p in GROUPS if re.search(p, low)), None)
    if not g or not mine and re.search(COINS, low):
        return None, 0
    pts = 3 * len(set(re.findall(STRONG, low))) + min(2, len(set(re.findall(MEDIUM, low))))
    if mine and (pts or re.search(COMPANY, low)):
        pts += 3                                # her own symbols come first
    return g, pts

def send(title, text, link=None, high=False):
    while len(text.encode()) > 3500:             # one message can hold 4096 bytes: send a long one in parts
        cut = text.rfind("\n", 0, 1300)
        cut = cut if cut > 0 else 1300
        send(title, text[:cut], link, high)
        text = text[cut:].strip("\n")
    d = {"topic": TOPIC, "title": title, "message": text, "priority": 4 if high else 3}
    if link:
        d["click"] = link
    rq = urllib.request.Request(NTFY, data=json.dumps(d).encode(), headers={"Content-Type": "application/json"})
    urllib.request.urlopen(rq, timeout=20).read()

# (name, Yahoo symbol, digits)
PRICES = [("Nifty", "^NSEI", 0), ("Bank Nifty", "^NSEBANK", 0), ("Sensex", "^BSESN", 0), ("Crude (Brent) $", "BZ=F", 2),
          ("Gold $", "GC=F", 0), ("Silver $", "SI=F", 2), ("Gas $", "NG=F", 2), ("America (S&P)", "ES=F", 0), ("Dollar in ₹", "INR=X", 2)]
# Chance that the day closes above the last close = how far the price already moved, against how much it can still move.
# "Still to move" by hours since the open, measured on hourly prices of 2024-26 (Nifty, Bank Nifty, 6 stocks / crude, gold, silver, gas, copper).
# Second half of the data, not used for measuring: 70% came true in 74-76 of 100 cases, 30% in 23-27, 95% in 95-96.
LEFT_IN = [(0, .80), (1, .73), (2, .62), (3, .55), (4, .45), (5, .33), (6, .14), (6.25, .05)]
LEFT_F = [(0, 1), (3, .97), (6, .94), (9, .90), (12, .81), (14, .75), (15, .68), (16, .59), (17, .49), (18, .43), (19, .38), (20, .28), (21, .20), (22, .17), (23, .05)]

def between(tab, x):
    for (a, u), (b, v) in zip(tab, tab[1:]):
        if x <= b:
            return u + (v - u) * max(0, x - a) / (b - a)
    return tab[-1][1]

def daily(sym):
    """[(date, close)] of the last 6 months"""
    d = chart(sym, "range=6mo&interval=1d", True)
    tz = ZoneInfo(d["meta"]["exchangeTimezoneName"])
    out = {}
    for t, c in zip(d["timestamp"], d["indicators"]["quote"][0]["close"]):
        if c:
            out[datetime.fromtimestamp(t, tz).strftime("%Y-%m-%d")] = c
    return sorted(out.items())

def spread(v):
    m = sum(v) / len(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))

def ist_day(t):
    return time.strftime("%Y-%m-%d", time.gmtime(t + IST))

LEAN = {}                 # name -> [news that push up, news that push down] of the last 3 hours
LINK = {"Nifty": "Nifty", "Bank Nifty": "Banks", "Sensex": "Nifty", "Crude (Brent) $": "Crude", "Gold $": "Gold", "Silver $": "Gold", "Gas $": "Gas"}

def lean(name):
    a, b = LEAN.get(LINK.get(name, name), (0, 0))
    return f" • news {a}▲ {b}▼" if a or b else ""

def price(p):
    """One line: price, change since the last close, chance of closing the day higher, news. None when there is no fresh price."""
    name, sym, dec = p
    try:
        m = chart(sym)
        v, c = m["regularMarketPrice"], m["chartPreviousClose"]
        tz = ZoneInfo(m["exchangeTimezoneName"])
        indian = tz.key == "Asia/Kolkata"
        if datetime.fromtimestamp(m["regularMarketTime"], tz).date() != datetime.fromtimestamp(NOW, tz).date():
            return f"⚪ {name}: market closed" + lean(name) if lean(name) else None
        line = f"{'🟢' if v >= c else '🔴'} {name} {v:,.{dec}f} ({100 * (v / c - 1):+.1f}%)"
    except Exception as e:
        print("no price", sym, type(e).__name__, e)
        return None
    try:
        kind, t = m.get("instrumentType"), datetime.fromtimestamp(NOW, tz)
        if sym in ("ES=F", "INR=X"):
            return line
        if kind == "FUTURE":
            t = datetime.fromtimestamp(NOW, ZoneInfo("America/New_York"))
            h = (t.hour + t.minute / 60 - 18) % 24
            left = between(LEFT_F, h) if h <= 23 else None
        elif kind in ("CRYPTOCURRENCY", "CURRENCY"):
            left = math.sqrt(max(.04, 1 - (t.hour + t.minute / 60) / 24))
        else:
            g = m["currentTradingPeriod"]["regular"]
            a, b = (9.25, 15.5) if indian else ((g["start"] + g["gmtoffset"]) / 3600 % 24, (g["end"] + g["gmtoffset"]) / 3600 % 24)
            h = (t.hour + t.minute / 60 - a) / (b - a) * 6.25
            left = between(LEFT_IN, h) if 0 <= h <= 6.25 else None
        if left is None:
            nd = ""
            if indian and not sym.startswith("^") and MARKET:
                x, y = dict(daily(sym)), MARKET["nifty"]
                k = [q for q in sorted(x) if q in y][-61:]
                nd = f" • next day UP {100 / (1 + math.exp(-(MARKET['l'] - .1) * max(0, link([x[q] for q in k], [y[q] for q in k])))):.0f}%"
            return line + " closed" + nd + lean(name)
        d = [x for _, x in daily(sym)][-22:-1]
        sd = spread([b / a - 1 for a, b in zip(d, d[1:])])
        ch = 50 * (1 + math.erf((v / c - 1) / sd / left / math.sqrt(2)))
        return line + f" • chance day ends UP {min(97, max(3, round(ch)))}%" + lean(name)
    except Exception as e:
        print("no chance", sym, type(e).__name__, e)
        return line + lean(name)

def link(a, b):
    """How closely two prices move together, 0 to 1"""
    a, b = [y / x - 1 for x, y in zip(a, a[1:])], [y / x - 1 for x, y in zip(b, b[1:])]
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (len(a) - 1) / spread(a) / spread(b)

MARKET = {}
def next_day():
    """Nifty / Sensex before the open or for the next day: US market, dollar, rupee, oil (tested on 2015-26; weaker than the % during the day)."""
    t = time.gmtime(NOW + IST)
    hm, today = t.tm_hour * 60 + t.tm_min, ist_day(NOW)
    if 555 <= hm <= 930 and t.tm_wday < 5:
        return None
    early = hm < 555 and t.tm_wday < 5
    try:
        z = {}
        for k, sym in (("us", "^GSPC"), ("dx", "DX-Y.NYB"), ("inr", "INR=X"), ("oil", "BZ=F")):
            d = [x for x in daily(sym) if x[0] < today or not early and x[0] == today]
            v = [math.log(b[1] / a[1]) for a, b in zip(d, d[1:])]
            x, sd = v[-1], spread(v[-61:-1])
            if k == "us" and not early and t.tm_wday < 5 and d[-1][0] != today:      # New York is not open yet: its futures
                m = chart("ES=F")
                x = math.log(m["regularMarketPrice"] / m["chartPreviousClose"])
            z[k] = max(-3, min(3, x / sd))
        MARKET["l"] = 0.17 + 0.44 * z["us"] - 0.18 * z["dx"] - 0.11 * z["inr"] + 0.09 * z["oil"]
        MARKET["nifty"] = dict(daily("^NSEI"))
        up = 100 / (1 + math.exp(-MARKET["l"]))
        return f"🔮 Nifty {'today' if early else 'next day'}: chance UP {up:.0f}%, DOWN {100 - round(up)}%" + ("" if early else " (can change by morning)")
    except Exception as e:
        print("no next day", type(e).__name__, e)
        return None

# The usual effect of a kind of news. Not tested on past news: only the usual direction.
UP, DN = "🟢", "🔴"
BAD = r"(?:falls?|drops?|slips?|slides?|slumps?|sinks?|plunges?|tumbles?|crash(?:es)?|weakens?|declines?|lower|lose|loses|cuts?|down)"
GOOD = r"(?:rises?|jumps?|gains?|surges?|soars?|rall(?:y|ies)|climbs?|strengthens?|higher|up)"
EFFECTS = [
    (r"cease-?fire|peace (?:deal|talks)|talks? hopes?|hopes? (?:of|for) .{0,20}talks|truce|hormuz.{0,30}(?:reopen|open)", [("Crude", DN), ("Nifty", UP)]),
    (r"(?:hormuz|tanker|iran|refinery|pipeline).{0,60}(?:attack|mines?\b|strike|collid|explo|fire|seiz|block|clos)|(?:attack|strikes?|explo|mines?\b).{0,40}(?:hormuz|tanker|iran|refinery|pipeline)", [("Crude", UP), ("Gold", UP), ("Nifty", DN)]),
    (r"opec.{0,40}(?:cuts?|curb|extend)", [("Crude", UP)]),
    (r"opec.{0,40}(?:raise|hike|increase|boost)|(?:oil|crude).{0,30}(?:surplus|glut|oversupply)|(?:crude|oil) (?:inventor|stock).{0,30}(?:build|rise|jump|climb)", [("Crude", DN)]),
    (r"(?:crude|oil) (?:inventor|stock).{0,30}(?:draw|fall|drop|decline)", [("Crude", UP)]),
    (r"(?:crude|oil|brent)(?: prices?)? " + GOOD, [("Nifty", DN), ("Rupee", DN)]),
    (r"(?:crude|oil|brent)(?: prices?)? " + BAD, [("Nifty", UP), ("Rupee", UP)]),
    (r"(?:fed|us|federal reserve).{0,30}rate[- ]?(?:hikes?|increase)|fed.{0,20}(?:hikes?|raises?)", [("Gold", DN), ("Nifty", DN), ("Rupee", DN)]),
    (r"(?:fed|us|federal reserve).{0,30}rate[- ]?cuts?|fed.{0,20}cuts?", [("Gold", UP), ("Nifty", UP)]),
    (r"rbi.{0,40}(?:hikes?|raises?) .{0,20}rate|repo rate hike", [("Nifty", DN), ("Banks", DN)]),
    (r"rbi.{0,40}cuts? .{0,20}(?:rate|repo|crr)|repo rate cut", [("Nifty", UP), ("Banks", UP)]),
    (r"rupee.{0,25}" + BAD + r"|rupee.{0,30}(?:record|month|week|year).{0,8} low", [("Nifty", DN)]),
    (r"rupee.{0,25}" + GOOD, [("Nifty", UP)]),
    (r"(?:dollar|greenback) (?:index )?(?:" + GOOD[3:-1] + r"|strength|rally)|(?:firm|strong|stronger|upbeat) (?:us )?dollar", [("Gold", DN), ("Rupee", DN)]),
    (r"(?:wall street|dow|nasdaq|s&p 500|us (?:stocks?|futures|markets?))\b.{0,30}" + BAD, [("Nifty", DN)]),
    (r"(?:wall street|dow|nasdaq|s&p 500|us (?:stocks?|futures|markets?))\b.{0,30}" + GOOD, [("Nifty", UP)]),
    (r"(?:fiis?|fpis?|foreign (?:investors?|funds?)).{0,40}(?:sell|sold|offload|pull|outflow|exit)", [("Nifty", DN)]),
    (r"(?:fiis?|fpis?|foreign (?:investors?|funds?)).{0,40}(?:buy|bought|inflow|return)", [("Nifty", UP)]),
    (r"(?:india.{0,30}trade deal|trade deal.{0,30}india)", [("Nifty", UP)]),
    (r"tariffs?.{0,40}india|india.{0,40}tariffs?", [("Nifty", DN)]),
    (r"banks?\b.{0,60}(?:cyber|hack|fraud)|(?:cyber|hack|fraud).{0,60}banks?\b", [("Banks", DN)]),
    (r"(?:warm|mild).{0,60}(?:gas|demand)|gas.{0,60}(?:warm|mild)", [("Gas", DN)]),
    (r"(?:cold|freeze|arctic|winter storm).{0,60}gas|gas.{0,60}(?:cold|freeze|arctic|winter storm)", [("Gas", UP)]),
]
OWN_GOOD = r"(?:profit|revenue|sales|net).{0,25}(?:rises?|jumps?|up|surges?|soars?|grows?|climbs?|doubles?)|(?:wins?|bags?|secures?|gets) .{0,40}(?:order|contract|approval|nod)|buyback|bonus|upgrade"
OWN_BAD = r"(?:profit|revenue|sales|net).{0,25}(?:falls?|drops?|down|slumps?|declines?|slips?)|\bloss\b|fraud|probe|penalty|fined?\b|raid|resign|downgrade|cyber|ban(?:s|ned)?\b"

def pushes(t, g):
    low, out = t.lower(), {}
    if g.startswith("🔔"):
        a, b = re.search(OWN_GOOD, low), re.search(OWN_BAD, low)
        if bool(a) != bool(b):
            out[g[2:]] = UP if a else DN
        words_ = next((o[1] for o in OWN if o[0] == g), None)
        if g[2:] not in out and words_:
            a, b = re.search(words_ + r".{0,30}?\b" + GOOD + r"\b", low), re.search(words_ + r".{0,30}?\b" + BAD + r"\b", low)
            if bool(a) != bool(b):
                out[g[2:]] = UP if a else DN
    for p, e in EFFECTS:
        if re.search(p, low):
            for k, v in e:
                out[k] = v if out.get(k, v) == v else "⚪"      # two opposite effects: open
    return {k: v for k, v in out.items() if v != "⚪"}

def effect(t, g):
    out = pushes(t, g)
    return "Effect: " + ", ".join(f"{k} {'UP' if v == UP else 'DOWN'} {v}" for k, v in out.items()) if out else ""

MAIN = {"🛢": PRICES[3], "🔥": PRICES[6], "🥇": PRICES[4], "🏦": PRICES[1], "💵": PRICES[0], "📈": PRICES[0], "🇺🇸": PRICES[0]}

def rated0(items):
    return [x for x in sorted(((*rate(i[0], i[3]), i) for i in items), key=lambda r: (-r[1], -r[2][2])) if x[0]]

def main():
    if not TOPIC:
        print("The timer works. Nothing sent: the secret NTFY_TOPIC is not saved yet.")
        return
    path = os.environ.get("SYMBOLS", os.path.join(HERE, "symbols.txt"))
    pick = [x.strip() for x in re.split(r"[,\n]", os.environ.get("PICK", "")) if x.strip()]
    if pick:                                    # typed in the "Run workflow" form: this becomes the new list
        old_ = [x for x in open(path, encoding="utf-8").read().splitlines() if x.startswith("#")] if os.path.exists(path) else []
        open(path, "w", encoding="utf-8").write("\n".join(old_ + [re.sub(r"[^\w .&:!^=\-]", "", x)[:40] for x in pick[:30]]) + "\n")
    try:
        st = json.load(open(SEEN, encoding="utf-8"))
    except (OSError, ValueError):
        st = None
    first = st is None
    st = st or {"titles": [], "day": "", "sent": 0, "warned": ""}
    st["titles"] = [x for x in st["titles"] if NOW - x[1] < 2 * 86400]
    day = time.strftime("%Y-%m-%d", time.gmtime(NOW + IST))
    if st["day"] != day:
        st["day"], st["sent"] = day, 0

    try:
        names = [x.split("#")[0].strip() for x in open(path, encoding="utf-8")]
    except OSError:
        names = []
    names = list(dict.fromkeys(x for x in names if x))[:30]
    with ThreadPoolExecutor(3) as ex:
        OWN.extend(o for o in ex.map(own, names) if o)
        feeds = FEEDS + ([] if os.environ.get("FEEDS") else [google(" OR ".join('"' + o[0][2:] + '"' for o in OWN[i:i + 5])) for i in range(0, len(OWN), 5)])
        slow = [f for f in feeds if "news.google.com" in f]          # one after the other, not all at once
        fast = ex.map(read, [f for f in feeds if f not in slow])
        got = [read(f) for f in slow] + list(fast)
    ok = sum(1 for g in got if g is not None)
    items = [i for g in got if g for i in g if -600 < NOW - i[2] < MAX_AGE]
    print(ok, "of", len(feeds), "sites read,", len(items), "fresh headlines")

    if first or "--test" in sys.argv:
        send("✅ News app is ON", f"{len(feeds)} news sources checked, {ok} working. Big news will come here." + ("\nYour symbols: " + ", ".join(o[0][2:] + ("" if o[2] or o[0][2:] in ("Zinc", "Lead metal", "Nickel") else " (not found?)") for o in OWN) if OWN else ""))
    if ok == 0 and st["warned"] != day:
        send("⚠️ News app", "No news site can be read now. It will try again soon.")
        st["warned"] = day

    used = []
    for g, pts, i in rated0(items):
        w = words(i[0])
        if not any(same(w, o) for o in used):
            used.append(w)
            for k, v in pushes(i[0], g).items():
                LEAN.setdefault(k, [0, 0])[v == DN] += 1
    old = [set(x[0]) for x in st["titles"]]
    n = 0
    last = st.setdefault("last", {})            # when each group last sent something: not the same subject again and again
    rated = rated0(items)
    for g, pts, (t, link, when, src) in rated:
        if pts < 3:
            break
        w = words(t)
        if any(same(w, o) for o in old):
            continue
        if not first:
            if NOW - last.get(g, 0) < (1500 if pts >= 6 else 3000):
                continue
            if n >= CONF["max_per_run"] or st["sent"] >= CONF["max_per_day"]:
                break                           # the rest may come in the next run, if it is still fresh
            now = MAIN.get(g.split()[0]) or next(((o[0][2:], o[2], o[3]) for o in OWN if o[0] == g and o[2]), None)
            body = [t, effect(t, g), (price(now) if now else "") or "", f"{src} • {time.strftime('%H:%M', time.gmtime(when + IST))}"]
            send(g, "\n".join(x for x in body if x), link, pts >= 6)
            n += 1
            last[g] = NOW
            st["sent"] += 1
            print("sent", pts, g, t)
        old.append(w)
        st["titles"].append([sorted(w), NOW])
    # once an hour, Monday to Friday 8:00 to 23:30 India time: prices and the strongest headlines of the last 3 hours
    t = time.gmtime(NOW + IST)
    hour = time.strftime("%Y-%m-%d %H", t)
    if "--test" in sys.argv or t.tm_wday < 5 and 8 <= t.tm_hour <= 23 and st.get("hour") != hour:
        nd = next_day()
        with ThreadPoolExecutor(5) as ex:
            lines = [x for x in ex.map(price, [(o[0][2:], o[2], o[3]) for o in OWN if o[2]] + PRICES) if x]
        top, used = [], []
        for g, pts, i in rated:
            w = words(i[0])
            if pts >= 2 and len(top) < 5 and not any(same(w, o) for o in used):
                used.append(w)
                ef = effect(i[0], g)
                top.append(f"{g.split()[0]} {i[0]}" + (f"\n   ↳ {ef}" if ef else ""))
        if nd:
            lines.insert(0, nd)
        if lines or top:
            send("🕐 " + time.strftime("%H:%M", t) + " Market", "\n".join(lines) + ("\n\nNEWS:\n" + "\n".join(top) if top else "\n\nNo big new news"))
            st["hour"] = hour
    json.dump(st, open(SEEN, "w", encoding="utf-8"), ensure_ascii=False)
    if ok == 0:
        sys.exit("no site could be read")

if __name__ == "__main__":
    main()
