import os
import json
import time
import math
import threading
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from flask import Flask, jsonify, request, render_template_string
import requests

try:
    import winsound
except ImportError:
    winsound = None

# ==============================================================================
# SOZLAMALAR, TAYMFREMLAR (LTF -> HTF) VA OCHIQ MANBALAR
# ==============================================================================
TZ_TASHKENT = timezone(timedelta(hours=5))
CONFIG_FILE = "xauusd_ai_config.json"

FXSTREET_URL = "https://www.fxstreet.com/rates-charts/xauusd"
FXSTREET_RSS = "https://www.fxstreet.com/rss/news"
CALENDAR_JSON_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
BANK_NEWS_RSS = (
    "https://news.google.com/rss/search?"
    "q=gold+OR+XAUUSD+(JPMorgan+OR+Goldman+Sachs+OR+UBS+OR+Citi+OR+%22Bank+of+America%22+OR+HSBC+OR+%22Morgan+Stanley%22+OR+Commerzbank+OR+ANZ)"
    "&hl=en-US&gl=US&ceid=US:en"
)
TRADER_INTEL_RSS = (
    "https://news.google.com/rss/search?"
    "q=XAUUSD+gold+technical+analysis+FVG+liquidity+DXY+forecast&hl=en-US&gl=US&ceid=US:en"
)

SUPPORTED_TIMEFRAMES = {
    "1m":  {"label": "M1",  "htf": "15m", "yf": "1m",  "yf_range": "1d",  "seconds": 60},
    "3m":  {"label": "M3",  "htf": "15m", "yf": "5m",  "yf_range": "1d",  "seconds": 180},
    "5m":  {"label": "M5",  "htf": "1h",  "yf": "5m",  "yf_range": "2d",  "seconds": 300},
    "15m": {"label": "M15", "htf": "1h",  "yf": "15m", "yf_range": "5d",  "seconds": 900},
    "30m": {"label": "M30", "htf": "4h",  "yf": "30m", "yf_range": "5d",  "seconds": 1800},
    "1h":  {"label": "H1",  "htf": "4h",  "yf": "60m", "yf_range": "1mo", "seconds": 3600},
    "4h":  {"label": "H4",  "htf": "1d",  "yf": "60m", "yf_range": "1mo", "seconds": 14400},
    "1d":  {"label": "D1",  "htf": "1d",  "yf": "1d",  "yf_range": "6mo", "seconds": 86400}
}

MAJOR_BANKS = [
    ("JPMorgan", ["jpmorgan", "jp morgan", "j.p. morgan"]),
    ("Goldman Sachs", ["goldman sachs", "goldman"]),
    ("UBS", ["ubs"]),
    ("Citigroup", ["citigroup", "citi ", "citi's", "citibank"]),
    ("Bank of America", ["bank of america", "bofa"]),
    ("HSBC", ["hsbc"]),
    ("Morgan Stanley", ["morgan stanley"]),
    ("Deutsche Bank", ["deutsche bank"]),
    ("Commerzbank", ["commerzbank"]),
    ("ANZ", ["anz"])
]

DEFAULT_CONFIG = {
    "timeframe": "5m",
    "obsidian_vault_path": os.path.join(os.path.expanduser("~"), "Documents", "ObsidianVault"),
    "obsidian_vault_name": "ObsidianVault",
    "gemini_api_key": "",
    "gemini_model": "gemini-2.5-flash",
    "scan_interval_sec": 5,
    "min_confluence_score": 60.0,
    "extreme_lookback": 25,
    "min_bars_between_signals": 5,
    "min_wave_atr": 1.5,
    "max_chase_atr": 0.65,
    "tight_sl_atr_cap": 1.15,
    "risk_reward_ratio": 3.5,
    "news_alert_minutes": 15,
    "strict_trend_filter": True,
    "sound_alerts": True,
    "telegram_bot_token": "",
    "telegram_chat_id": ""
}

DEFAULT_WEIGHTS = {
    "Multi_TF_Trend_Structure": 2.0,
    "Verified_FVG_Zone": 1.9,
    "Impulse_Origin_Point": 1.9,
    "SMC_Extreme_Liquidity_Sweep": 1.8,
    "Fundamental_Macro_Engine": 1.8,
    "DXY_US10Y_Correlation": 1.7,
    "Volume_Accumulation_CVD": 1.6,
    "Orderbook_Limit_Absorption": 1.5,
    "Bull_Bear_Power_Delta": 1.4,
    "Quant_Math_ZScore_Reg": 1.4,
    "Fakeout_Trap_Filter": 1.5,
    "Price_Action_RSI_MACD": 1.2
}

STRATEGY_DESCRIPTIONS = {
    "Multi_TF_Trend_Structure": "Katta (HTF) + Joriy (LTF) trend (EMA 20/50/200) hamda BOS/CHoCH tuzilmasi.",
    "Verified_FVG_Zone": "4 bosqichli nazoratdan oʻtgan, buzilmagan (unmitigated) FVG zonasiga reaksiya.",
    "Impulse_Origin_Point": "Tuzilmani buzgan kuchli impuls boshlanish nuqtasi (Order Block / Demand-Supply).",
    "SMC_Extreme_Liquidity_Sweep": "Oxirgi 25 sham tub/tepasini urib, likvidlik yigʻib qaytish (soch uchi).",
    "Fundamental_Macro_Engine": "Yirik banklar, FXStreet makro kayfiyati, geopolitika va iqtisodiy taqvim tahlili.",
    "DXY_US10Y_Correlation": "AQSh Dollari (DXY) va 10 yillik obligatsiya (US10Y) bilan teskari korrelyatsiya.",
    "Volume_Accumulation_CVD": "Wyckoff abyom toʻplanishi (Accumulation/Distribution), CVD va POC bosimi.",
    "Orderbook_Limit_Absorption": "Buyurtmalar kitobida (Orderbook) yirik Bid/Ask limit devorlari yutilishi.",
    "Bull_Bear_Power_Delta": "Elder-Ray + real Taker Buy/Sell hajm deltasi boʻyicha buqa va ayiq kuchi.",
    "Quant_Math_ZScore_Reg": "Matematik Z-Score, Chiziqli Regressiya qiyaligi, R², EV va Kelly hisobi.",
    "Fakeout_Trap_Filter": "Soxta buzilishlar (Bull/Bear Trap) va past hajmli tuzoqlarni filtrlash.",
    "Price_Action_RSI_MACD": "Soch uchi rad etish soyasi, RSI burilishi, MACD va Bollinger chegarasi."
}

ELITE_TRADERS_MD = """# Eng Kuchli Treyderlar, FVG, Impuls va Makro Qoidalar

#traders #fvg #impulse #fundamental #technical #xauusd

1. **ICT / Smart Money (Ishonchli FVG & Impuls Nuqtalari):**
   - Har qanday FVG ga kirilmaydi: faqat kuchli impuls (yuqori hajmli displacement) bilan ochilgan, katta trendga mos va hali yopilmagan (unmitigated) FVG ishonchli hisoblanadi.
   - Impuls boshlangan oxirgi qarshi sham (Order Block / Impuls nuqtasi) + FVG ustma-ust tushsa, eng kuchli reaksiya nuqtasi hosil boʻladi.
2. **Richard Wyckoff (Abyom Toʻplanishi):**
   - Yirik kapital narxni siqib abyom yigʻadi, soʻng stop-losslarni urib (Spring/Upthrust) haqiqiy impulsni boshlaydi.
3. **Stanley Druckenmiller & Paul Tudor Jones (Fundamental + Texnik Uygʻunlik):**
   - Texnik tahlil qayerdan kirishni (FVG/Impuls/Tub-Tepa), Fundamental tahlil (DXY, US10Y, Fed, Banklar) esa qayerga katta harakat boʻlishini koʻrsatadi.
   - Kichik (tor) SL va yagona katta TP (1:3.5+) orqali ijobiy matematik kutilma yaratiladi.
"""


def now_dt():
    return datetime.now(TZ_TASHKENT)


def now_str():
    return now_dt().strftime("%Y-%m-%d %H:%M:%S")


def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                merged = {**DEFAULT_CONFIG, **json.load(f)}
                if merged["timeframe"] not in SUPPORTED_TIMEFRAMES:
                    merged["timeframe"] = "5m"
                return merged
        except Exception:
            pass
    return DEFAULT_CONFIG.copy()


def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


def play_system_beep(kind):
    if winsound is None:
        return
    try:
        if kind == "BUY":
            winsound.Beep(880, 170)
            winsound.Beep(1175, 260)
        elif kind == "SELL":
            winsound.Beep(1175, 170)
            winsound.Beep(740, 260)
        elif kind == "NEWS":
            winsound.Beep(1000, 140)
            winsound.Beep(1000, 140)
        else:
            winsound.Beep(950, 160)
    except Exception:
        pass


# ==============================================================================
# OBSIDIAN "MIYA" (XOTIRA, TEXNIK+FUNDAMENTAL HISOBOT, FVG & IMPULS JURNALI)
# ==============================================================================
class ObsidianBrain:
    def __init__(self, config_getter):
        self.get_config = config_getter
        self.weights = DEFAULT_WEIGHTS.copy()
        self.stats = {k: {"wins": 0, "losses": 0} for k in DEFAULT_WEIGHTS}
        self.locked_signals = []
        self.last_by_tf = {}
        self.ensure_vault_structure()
        self.load_brain_state()

    def brain_dir(self):
        vault = self.get_config().get("obsidian_vault_path", "").strip()
        return os.path.join(vault or DEFAULT_CONFIG["obsidian_vault_path"], "XAUUSD_AI_Brain")

    def state_file(self):
        return os.path.join(self.brain_dir(), "_brain_state.json")

    def locked_file(self):
        return os.path.join(self.brain_dir(), "_locked_signals.json")

    def ensure_vault_structure(self):
        bdir = self.brain_dir()
        os.makedirs(bdir, exist_ok=True)
        files = {
            "00_Bosh_Sahifa.md": (
                "# XAU/USD AI & Obsidian Savdo Miyasi (v5.0 Texnik + Fundamental + FVG)\n\n"
                "#xauusd #fvg #impulse #technical #fundamental #no-repaint\n\n"
                f"- **Jonli FXStreet:** [FXStreet XAU/USD]({FXSTREET_URL})\n"
                "- [[01_Strategiyalar_Bazasi]] — 12 ta modul va dinamik vaznlar\n"
                "- [[02_Signal_Jurnali]] — Muhrlangan No-Repaint Kirish/Chiqish signallari\n"
                "- [[03_AI_Xotira_va_Darslar]] — Xatolardan olingan saboqlar\n"
                "- [[04_Kuchli_Treyderlar_Bilimi]] — ICT FVG, Impuls, Wyckoff, Makro qoidalar\n"
                "- [[05_Ochiq_Manbalar_va_Banklar]] — Yirik banklar va ochiq manba tahlillari\n"
                "- [[06_Texnik_va_Fundamental_Analiz]] — Jonli Texnik + Fundamental + FVG/Impuls xulosasi\n"
            ),
            "03_AI_Xotira_va_Darslar.md": (
                "# AI Xotira va Oʻzini Kuchaytirish Darslari\n\n"
                "#self-learning #xauusd\n\n"
                "- Katta taymfrem (HTF) trendiga qarshi tasdiqsiz kirmaslik.\n"
                "- Faqat nazoratdan oʻtgan (unmitigated, yuqori hajmli) FVG va Impuls nuqtalariga tayanish.\n"
                "- Texnik va Fundamental analiz (DXY + US10Y + Banklar) bir yoʻnalishda boʻlganda eng kuchli yurish boʻladi.\n"
            ),
            "02_Signal_Jurnali.md": "# XAU/USD Muhrlangan No-Repaint Signal Jurnali\n\n#signals #no-repaint\n\n",
            "04_Kuchli_Treyderlar_Bilimi.md": ELITE_TRADERS_MD,
            "05_Ochiq_Manbalar_va_Banklar.md": "# Ochiq Manbalar va Yirik Banklar Yoʻnalishi\n\nYuklanmoqda...\n",
            "06_Texnik_va_Fundamental_Analiz.md": "# Jonli Texnik va Fundamental Analiz\n\nYuklanmoqda...\n"
        }
        for fname, content in files.items():
            fpath = os.path.join(bdir, fname)
            if not os.path.exists(fpath):
                with open(fpath, "w", encoding="utf-8") as f:
                    f.write(content)
        self.sync_strategies_markdown()

    def load_brain_state(self):
        if os.path.exists(self.state_file()):
            try:
                with open(self.state_file(), "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for k, v in data.get("weights", {}).items():
                        if k in self.weights:
                            self.weights[k] = float(v)
                    for k, v in data.get("stats", {}).items():
                        if k in self.stats:
                            self.stats[k] = v
            except Exception:
                pass
        if os.path.exists(self.locked_file()):
            try:
                with open(self.locked_file(), "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.locked_signals = data.get("locked_signals", [])[:120]
                    self.last_by_tf = data.get("last_by_tf", {})
            except Exception:
                pass

    def save_brain_state(self):
        self.ensure_vault_structure()
        with open(self.state_file(), "w", encoding="utf-8") as f:
            json.dump({"weights": self.weights, "stats": self.stats}, f, indent=2)
        with open(self.locked_file(), "w", encoding="utf-8") as f:
            json.dump({
                "locked_signals": self.locked_signals[:120],
                "last_by_tf": self.last_by_tf
            }, f, indent=2, ensure_ascii=False)
        self.sync_strategies_markdown()

    def sync_strategies_markdown(self):
        path = os.path.join(self.brain_dir(), "01_Strategiyalar_Bazasi.md")
        lines = [
            "# XAU/USD 12 ta Tizim Moduli (v5.0)",
            "",
            f"Yangilandi: `{now_str()} (UTC+5)`",
            "#strategies #fvg #fundamental",
            "",
            "| Modul | Vazn | Win | Loss | Winrate | Vazifasi |",
            "| :--- | :---: | :---: | :---: | :---: | :--- |"
        ]
        for k, w in sorted(self.weights.items(), key=lambda x: x[1], reverse=True):
            st = self.stats.get(k, {"wins": 0, "losses": 0})
            tot = st["wins"] + st["losses"]
            wr = f"{(st['wins'] / tot * 100):.1f}%" if tot else "—"
            lines.append(f"| **{k}** | `{w:.2f}` | {st['wins']} | {st['losses']} | {wr} | {STRATEGY_DESCRIPTIONS.get(k, '')} |")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:
            pass

    def sync_banks_and_osint_markdown(self, bank_intel, trader_intel):
        path = os.path.join(self.brain_dir(), "05_Ochiq_Manbalar_va_Banklar.md")
        lines = [
            "# Ochiq Manbalar va Yirik Banklar Yoʻnalishi",
            "",
            f"Yangilandi: `{now_str()} (UTC+5)`",
            f"**Umumiy Banklar Bosimi:** `{bank_intel.get('overall_bias', 'NEUTRAL')}` "
            f"(BUY: {bank_intel.get('buy_count', 0)} | SELL: {bank_intel.get('sell_count', 0)})",
            "",
            "| Bank | Yoʻnalish | Sarlavha |",
            "| :--- | :---: | :--- |"
        ]
        for b in bank_intel.get("banks", []):
            lines.append(f"| **{b['bank']}** | `{b['bias']}` | [{b['headline'][:80]}]({b['link']}) |")
        lines.append("\n## Ochiq Manbalar Tahlillari")
        for t in trader_intel[:8]:
            lines.append(f"- [{t['title']}]({t['link']})")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:
            pass

    def sync_tech_fund_report(self, tf, price, tech, fund, fvgs, impulses):
        path = os.path.join(self.brain_dir(), "06_Texnik_va_Fundamental_Analiz.md")
        lines = [
            f"# XAU/USD Jonli Texnik va Fundamental Analiz [{tf.upper()}]",
            "",
            f"Yangilandi: `{now_str()} (UTC+5)` | Narx: `${price:.2f}`",
            "",
            f"## 1. Texnik Analiz: `{tech['bias']}` ({tech['score']}%)",
            f"- **Trend (HTF / LTF):** {tech['trend_summary']}",
            f"- **Bozor Tuzilmasi:** {tech['structure_summary']}",
            f"- **FVG Holati:** {tech['fvg_summary']}",
            f"- **Impuls Nuqtalari:** {tech['impulse_summary']}",
            "",
            f"## 2. Fundamental Analiz: `{fund['bias']}` ({fund['score']}%)",
            f"- **DXY (AQSh Dollari):** {fund['dxy_status']}",
            f"- **US10Y (10y Obligatsiya):** {fund['us10y_status']}",
            f"- **Yirik Banklar:** {fund['bank_status']}",
            f"- **Makro Yangiliklar Kayfiyati:** {fund['macro_sentiment']}",
            f"- **Taqvim Xavfi:** {fund['calendar_risk']}",
            "",
            "## 3. Nazoratdan Oʻtgan Faol FVG Zonalari"
        ]
        for z in fvgs[:6]:
            lines.append(f"- **{z['type']} FVG** `${z['bottom']:.2f} - ${z['top']:.2f}` (Sifat: {z['quality']}%, Holat: {z['status']})")
        lines.append("\n## 4. Faol Impuls Beruvchi Nuqtalar (Order Blocks)")
        for imp in impulses[:6]:
            lines.append(f"- **{imp['type']} IMPULS** `${imp['bottom']:.2f} - ${imp['top']:.2f}` (Kuch: {imp['strength']}x ATR, Sifat: {imp['quality']}%)")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:
            pass

    def is_bar_already_signaled(self, tf, bar_time):
        return any(s.get("timeframe") == tf and s.get("bar_time") == bar_time for s in self.locked_signals[:40])

    def lock_and_log_signal(self, sig):
        self.ensure_vault_structure()
        self.locked_signals.insert(0, sig)
        self.locked_signals = self.locked_signals[:120]
        self.last_by_tf[sig["timeframe"]] = {
            "side": sig["action"],
            "bar_time": sig["bar_time"],
            "entry": sig["entry"],
            "extreme_price": sig["extreme_price"],
            "signal_id": sig["id"]
        }
        self.save_brain_state()

        path = os.path.join(self.brain_dir(), "02_Signal_Jurnali.md")
        md = (
            f"\n## [{sig['time']}] [{sig['timeframe'].upper()}] {sig['action']} @ {sig['entry']:.2f} (NO-REPAINT 🔒)\n"
            f"- **KIRISH (Entry):** `{sig['entry']:.2f}` | **Tub/Tepa:** `{sig['extreme_price']:.2f}`\n"
            f"- **CHIQISH — SL (Kichik):** `{sig['sl']:.2f}` (-${sig['sl_dist']:.2f})\n"
            f"- **CHIQISH — YAGONA TP (Katta):** `{sig['tp']:.2f}` (+${sig['tp_dist']:.2f} | R:R 1:{sig['rr']:.1f})\n"
            f"- **Texnik / Fundamental:** {sig.get('tf_summary', '—')}\n"
            f"- **FVG & Impuls:** {sig.get('fvg_imp_note', '—')}\n"
            f"- **AI Tahlili:** {sig['reason']}\n"
        )
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(md)
        except Exception:
            pass

    def record_outcome_and_learn(self, sig, outcome, lesson_text):
        for strat in sig.get("supporting_strategies", []):
            if strat in self.weights:
                if outcome == "WIN":
                    self.weights[strat] = min(3.0, round(self.weights[strat] + 0.08, 3))
                    self.stats[strat]["wins"] += 1
                else:
                    self.weights[strat] = max(0.3, round(self.weights[strat] - 0.10, 3))
                    self.stats[strat]["losses"] += 1
        for item in self.locked_signals:
            if item.get("id") == sig.get("id"):
                item["status"] = outcome
                item["closed_at"] = now_str()
                break
        self.save_brain_state()
        path = os.path.join(self.brain_dir(), "03_AI_Xotira_va_Darslar.md")
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"- **[{now_str()}] [{sig['timeframe'].upper()}] {sig['action']} ({outcome}):** {lesson_text}\n")
        except Exception:
            pass

    def read_recent_lessons(self, max_lines=15):
        path = os.path.join(self.brain_dir(), "03_AI_Xotira_va_Darslar.md")
        if not os.path.exists(path):
            return ""
        try:
            with open(path, "r", encoding="utf-8") as f:
                lines = [ln.strip() for ln in f.readlines() if ln.strip().startswith("-")]
            return "\n".join(lines[-max_lines:])
        except Exception:
            return ""

    def obsidian_uri(self):
        vault_name = self.get_config().get("obsidian_vault_name", "ObsidianVault")
        return (
            f"obsidian://open?vault={urllib.parse.quote(vault_name)}"
            f"&file={urllib.parse.quote('XAUUSD_AI_Brain/00_Bosh_Sahifa')}"
        )


# ==============================================================================
# JONLI MAʼLUMOTLAR (XAU/USD LTF+HTF, DXY, US10Y, ORDERBOOK, TAQVIM, BANKLAR)
# ==============================================================================
def fetch_live_gold_candles(interval="5m", limit=150):
    url = "https://api.binance.com/api/v3/klines"
    r = requests.get(url, params={"symbol": "PAXGUSDT", "interval": interval, "limit": limit}, timeout=8)
    r.raise_for_status()
    candles = []
    for c in r.json():
        tot_vol = float(c[5])
        taker_buy = float(c[9])
        taker_sell = max(0.0, tot_vol - taker_buy)
        candles.append({
            "time": int(c[0] // 1000),
            "open": float(c[1]),
            "high": float(c[2]),
            "low": float(c[3]),
            "close": float(c[4]),
            "volume": tot_vol,
            "buy_vol": taker_buy,
            "sell_vol": taker_sell,
            "delta": taker_buy - taker_sell
        })
    return candles


def fetch_yahoo_macro_symbol(symbol, tf="5m"):
    tf_meta = SUPPORTED_TIMEFRAMES.get(tf, SUPPORTED_TIMEFRAMES["5m"])
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}"
    r = requests.get(url, params={"interval": tf_meta["yf"], "range": tf_meta["yf_range"]}, headers=headers, timeout=8)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    closes = [float(x) for x in res["indicators"]["quote"][0].get("close", []) if x is not None]
    if len(closes) < 12:
        raise ValueError("Maʼlumot kam")
    return closes


def fetch_dxy_live(tf="5m"):
    try:
        closes = fetch_yahoo_macro_symbol("DX-Y.NYB", tf)
        price = closes[-1]
        chg_10 = ((price - closes[-11]) / closes[-11] * 100.0) if len(closes) >= 11 else 0.0
        ema9, ema21 = calc_ema(closes, 9)[-1], calc_ema(closes, 21)[-1]
        rsi_dxy, _ = calc_rsi(closes, 14)
        if price > ema9 > ema21 and chg_10 > 0.04:
            trend, impact, note = "UP", "SELL", f"DXY kuchaymoqda (+{chg_10:.2f}%) -> Oltinga pastga bosim"
        elif price < ema9 < ema21 and chg_10 < -0.04:
            trend, impact, note = "DOWN", "BUY", f"DXY kuchsizlanmoqda ({chg_10:.2f}%) -> Oltinni qoʻllab-quvvatlaydi"
        else:
            trend, impact, note = "SIDEWAYS", "NEUTRAL", f"DXY barqaror ({chg_10:+.2f}%)"
        return {
            "ok": True, "source": "DX-Y.NYB", "price": round(price, 3),
            "change_10bar_pct": round(chg_10, 3), "rsi": round(rsi_dxy, 1),
            "trend": trend, "gold_impact": impact, "note": note, "closes": closes[-40:]
        }
    except Exception:
        try:
            r = requests.get("https://api.binance.com/api/v3/klines", params={"symbol": "EURUSDT", "interval": tf, "limit": 50}, timeout=6)
            r.raise_for_status()
            inv = [115.0 / float(c[4]) for c in r.json()]
            chg_10 = (inv[-1] - inv[-11]) / inv[-11] * 100.0
            trend = "UP" if chg_10 > 0.05 else ("DOWN" if chg_10 < -0.05 else "SIDEWAYS")
            impact = "SELL" if trend == "UP" else ("BUY" if trend == "DOWN" else "NEUTRAL")
            return {
                "ok": True, "source": "USD Proxy", "price": round(inv[-1], 3),
                "change_10bar_pct": round(chg_10, 3), "rsi": round(calc_rsi(inv, 14)[0], 1),
                "trend": trend, "gold_impact": impact, "note": f"USD indeksi ({chg_10:+.2f}%)", "closes": inv[-40:]
            }
        except Exception:
            return {"ok": False, "source": "—", "price": 0.0, "change_10bar_pct": 0.0, "rsi": 50.0, "trend": "SIDEWAYS", "gold_impact": "NEUTRAL", "note": "DXY band", "closes": []}


def fetch_us10y_live(tf="5m"):
    try:
        closes = fetch_yahoo_macro_symbol("^TNX", tf)
        val = closes[-1]
        chg = ((val - closes[-11]) / max(closes[-11], 0.001) * 100.0) if len(closes) >= 11 else 0.0
        if chg > 0.25:
            impact, note = "SELL", f"US10Y oshmoqda ({val:.3f}%, +{chg:.2f}%) -> Oltinga bosim"
        elif chg < -0.25:
            impact, note = "BUY", f"US10Y tushmoqda ({val:.3f}%, {chg:.2f}%) -> Oltin oʻsishiga turtki"
        else:
            impact, note = "NEUTRAL", f"US10Y barqaror ({val:.3f}%, {chg:+.2f}%)"
        return {"ok": True, "value": round(val, 3), "change_pct": round(chg, 2), "gold_impact": impact, "note": note}
    except Exception:
        return {"ok": False, "value": 0.0, "change_pct": 0.0, "gold_impact": "NEUTRAL", "note": "US10Y vaqtincha band"}


def fetch_orderbook_liquidity():
    try:
        r = requests.get("https://api.binance.com/api/v3/depth", params={"symbol": "PAXGUSDT", "limit": 50}, timeout=6)
        r.raise_for_status()
        data = r.json()
        bids = [(float(p), float(q)) for p, q in data.get("bids", [])]
        asks = [(float(p), float(q)) for p, q in data.get("asks", [])]
        bv, av = sum(q for _, q in bids), sum(q for _, q in asks)
        tot = max(bv + av, 0.0001)
        return {
            "bid_pct": round(bv / tot * 100.0, 1), "ask_pct": round(av / tot * 100.0, 1),
            "bid_wall": round(max(bids, key=lambda x: x[1])[0], 2) if bids else 0.0,
            "ask_wall": round(max(asks, key=lambda x: x[1])[0], 2) if asks else 0.0, "ok": True
        }
    except Exception:
        return {"bid_pct": 50.0, "ask_pct": 50.0, "bid_wall": 0.0, "ask_wall": 0.0, "ok": False}


def fetch_institutional_bank_intel():
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    bull_w = ["buy", "bull", "bullish", "rally", "surge", "higher", "upside", "record", "raises", "lifts", "safe-haven", "climb", "long"]
    bear_w = ["sell", "bear", "bearish", "drop", "fall", "plunge", "lower", "downside", "pullback", "cuts", "pressure", "headwind", "short"]
    found, raw_items = {}, []
    for url in (BANK_NEWS_RSS, FXSTREET_RSS):
        try:
            r = requests.get(url, headers=headers, timeout=8)
            r.raise_for_status()
            root = ET.fromstring(r.content)
            for it in root.findall(".//item")[:35]:
                t = (it.findtext("title") or "").strip()
                l = (it.findtext("link") or FXSTREET_URL).strip()
                if t:
                    raw_items.append((t, l))
        except Exception:
            continue

    for title, link in raw_items:
        low = title.lower()
        for b_name, aliases in MAJOR_BANKS:
            if any(al in low for al in aliases):
                bh = sum(1 for w in bull_w if w in low)
                sh = sum(1 for w in bear_w if w in low)
                bias = "BUY" if bh > sh else ("SELL" if sh > bh else "NEUTRAL")
                if b_name not in found or (found[b_name]["bias"] == "NEUTRAL" and bias != "NEUTRAL"):
                    found[b_name] = {"bank": b_name, "bias": bias, "headline": title, "link": link}

    blist = list(found.values())
    bc = sum(1 for b in blist if b["bias"] == "BUY")
    sc = sum(1 for b in blist if b["bias"] == "SELL")
    overall = "BUY" if bc > sc else ("SELL" if sc > bc else "NEUTRAL")
    return {"overall_bias": overall, "buy_count": bc, "sell_count": sc, "banks": blist[:8], "updated": now_str()}


def fetch_open_source_trader_intel():
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    items = []
    try:
        r = requests.get(TRADER_INTEL_RSS, headers=headers, timeout=8)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        for it in root.findall(".//item")[:8]:
            items.append({"title": (it.findtext("title") or "").strip(), "link": (it.findtext("link") or FXSTREET_URL).strip()})
    except Exception:
        pass
    return items


def parse_iso_to_tashkent(date_str):
    s = date_str.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ_TASHKENT)


def format_countdown(sec):
    if sec <= -300:
        return "Yakunlandi"
    if sec <= 0:
        return "HOZIR CHIQMOQDA!"
    m = int(sec // 60)
    d, h, rm = m // 1440, (m % 1440) // 60, m % 60
    if d > 0:
        return f"{d} kun {h} soat {rm} daq qoldi"
    if h > 0:
        return f"{h} soat {rm} daq qoldi"
    return f"{max(1, rm)} daqiqa qoldi"


def fetch_economic_calendar():
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    events = []
    try:
        r = requests.get(CALENDAR_JSON_URL, headers=headers, timeout=10)
        r.raise_for_status()
        now = now_dt()
        for ev in r.json():
            if str(ev.get("country", "")).upper() != "USD":
                continue
            impact = str(ev.get("impact", "")).title()
            if impact not in ("High", "Medium"):
                continue
            try:
                ev_dt = parse_iso_to_tashkent(ev.get("date", ""))
            except Exception:
                continue
            sl = int((ev_dt - now).total_seconds())
            if sl < -7200:
                continue
            events.append({
                "id": f"USD_{ev.get('title', '')}_{int(ev_dt.timestamp())}",
                "title": ev.get("title", "USD Yangilik"),
                "impact": impact,
                "timestamp": int(ev_dt.timestamp()),
                "time_uz": ev_dt.strftime("%d.%m %H:%M"),
                "forecast": ev.get("forecast") or "—",
                "previous": ev.get("previous") or "—",
                "seconds_left": sl,
                "countdown": format_countdown(sl)
            })
        events.sort(key=lambda x: x["timestamp"])
        return events[:14]
    except Exception:
        return []


def refresh_calendar_countdowns(events):
    now_ts = int(now_dt().timestamp())
    out = []
    for ev in events:
        sl = ev["timestamp"] - now_ts
        if sl < -7200:
            continue
        it = ev.copy()
        it["seconds_left"] = sl
        it["countdown"] = format_countdown(sl)
        out.append(it)
    return out


def fetch_fxstreet_news(limit=8):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    news_items = []
    keys = ["gold", "xau", "fed", "fomc", "cpi", "inflation", "nfp", "powell", "rate", "dollar", "usd", "dxy", "war", "yield"]
    try:
        r = requests.get(FXSTREET_RSS, headers=headers, timeout=8)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        for item in root.findall(".//item")[:30]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or FXSTREET_URL).strip()
            hi = any(w in title.lower() for w in keys)
            if hi or len(news_items) < 4:
                news_items.append({"title": title, "link": link, "high_impact": hi})
            if len(news_items) >= limit:
                break
    except Exception:
        pass
    return news_items


# ==============================================================================
# MATEMATIKA, TREND (HTF+LTF), ISHONCHLI FVG, IMPULS NUQTALARI VA FUNDAMENTAL
# ==============================================================================
def calc_ema(vals, period):
    k = 2.0 / (period + 1)
    ema = [vals[0]]
    for v in vals[1:]:
        ema.append(v * k + ema[-1] * (1 - k))
    return ema


def calc_rsi(closes, period=14):
    if len(closes) < period + 3:
        return 50.0, 50.0
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(0.0, d) for d in deltas]
    losses = [max(0.0, -d) for d in deltas]
    ag, al = sum(gains[:period]) / period, sum(losses[:period]) / period
    out = []
    for i in range(period, len(deltas)):
        ag = (ag * (period - 1) + gains[i]) / period
        al = (al * (period - 1) + losses[i]) / period
        out.append(100.0 if al == 0 else 100.0 - (100.0 / (1.0 + ag / al)))
    return (out[-1], out[-2]) if len(out) >= 2 else (50.0, 50.0)


def calc_atr(candles, period=14):
    trs = [max(candles[i]["high"] - candles[i]["low"], abs(candles[i]["high"] - candles[i - 1]["close"]), abs(candles[i]["low"] - candles[i - 1]["close"])) for i in range(1, len(candles))]
    return sum(trs[-period:]) / period if len(trs) >= period else 1.5


def calc_bb(closes, period=20, mult=2.0):
    w = closes[-period:]
    mid = sum(w) / len(w)
    std = math.sqrt(sum((x - mid) ** 2 for x in w) / len(w))
    return mid + mult * std, mid, mid - mult * std, std


def calc_linear_regression(vals):
    n = len(vals)
    if n < 5:
        return 0.0, 0.0
    xs = list(range(n))
    mx, my = sum(xs) / n, sum(vals) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, vals))
    syy = sum((y - my) ** 2 for y in vals)
    return (sxy / sxx if sxx else 0.0), ((sxy ** 2) / (sxx * syy) if (sxx and syy) else 0.0)


def calc_pearson_corr(sa, sb):
    n = min(len(sa), len(sb))
    if n < 10:
        return 0.0
    a, b = sa[-n:], sb[-n:]
    ra = [(a[i] - a[i - 1]) / max(a[i - 1], 1e-6) for i in range(1, n)]
    rb = [(b[i] - b[i - 1]) / max(b[i - 1], 1e-6) for i in range(1, n)]
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = math.sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))
    return round(num / den, 2) if den else 0.0


def analyze_multi_tf_trend(closed_ltf, htf_candles, htf_label):
    ltf_c = [c["close"] for c in closed_ltf]
    e20, e50 = calc_ema(ltf_c, 20)[-1], calc_ema(ltf_c, 50)[-1]
    e100 = calc_ema(ltf_c, min(100, len(ltf_c) - 1))[-1]
    p = ltf_c[-1]

    if p > e20 > e50 and e50 >= e100 * 0.999:
        ltf_trend = "UPTREND"
    elif p < e20 < e50 and e50 <= e100 * 1.001:
        ltf_trend = "DOWNTREND"
    else:
        ltf_trend = "SIDEWAYS"

    htf_trend = ltf_trend
    if htf_candles and len(htf_candles) >= 30:
        hc = [c["close"] for c in htf_candles[:-1]]
        he20, he50 = calc_ema(hc, 20)[-1], calc_ema(hc, 50)[-1]
        hp = hc[-1]
        if hp > he20 and he20 > he50:
            htf_trend = "UPTREND"
        elif hp < he20 and he20 < he50:
            htf_trend = "DOWNTREND"
        else:
            htf_trend = "SIDEWAYS"

    prev_swing_h = max(c["high"] for c in closed_ltf[-26:-6])
    prev_swing_l = min(c["low"] for c in closed_ltf[-26:-6])
    recent_h = max(c["high"] for c in closed_ltf[-6:])
    recent_l = min(c["low"] for c in closed_ltf[-6:])

    if recent_h > prev_swing_h and recent_l >= prev_swing_l:
        structure, struct_bias = "BOS_UP (Yuqoriga tuzilma buzildi)", "BUY"
    elif recent_l < prev_swing_l and recent_h <= prev_swing_h:
        structure, struct_bias = "BOS_DOWN (Pastga tuzilma buzildi)", "SELL"
    elif recent_h > prev_swing_h and recent_l < prev_swing_l:
        structure, struct_bias = "CHoCH (Tuzilma oʻzgarishi / Kengayish)", "NEUTRAL"
    else:
        structure, struct_bias = "Ichki diapazon (Consolidation)", "NEUTRAL"

    if htf_trend == "UPTREND" and ltf_trend != "DOWNTREND":
        overall, bias = "UPTREND", "BUY"
        summary = f"KUCHLI YUQORIGA (HTF {htf_label.upper()}: UP | LTF: {ltf_trend})"
    elif htf_trend == "DOWNTREND" and ltf_trend != "UPTREND":
        overall, bias = "DOWNTREND", "SELL"
        summary = f"KUCHLI PASTGA (HTF {htf_label.upper()}: DOWN | LTF: {ltf_trend})"
    elif htf_trend == "UPTREND" and ltf_trend == "DOWNTREND":
        overall, bias = "PULLBACK_UP", "BUY"
        summary = f"HTF {htf_label.upper()} UP — LTF da koreksiya (BUY nuqta qidirilmoqda)"
    elif htf_trend == "DOWNTREND" and ltf_trend == "UPTREND":
        overall, bias = "PULLBACK_DOWN", "SELL"
        summary = f"HTF {htf_label.upper()} DOWN — LTF da koreksiya (SELL nuqta qidirilmoqda)"
    else:
        overall, bias = "SIDEWAYS", struct_bias
        summary = f"YONALISHLI FLET (HTF {htf_label.upper()}: {htf_trend} | LTF: {ltf_trend})"

    return {
        "htf_label": htf_label.upper(), "htf_trend": htf_trend, "ltf_trend": ltf_trend,
        "overall": overall, "bias": bias, "structure": structure,
        "struct_bias": struct_bias, "summary": summary
    }


def detect_verified_fvgs(closed_series, atr, trend_info):
    n = len(closed_series)
    if n < 30:
        return {"zones": [], "active_reaction": "NEUTRAL", "note": "FVG hisoblash uchun shamlar yetarli emas"}

    avg_vol = sum(c["volume"] for c in closed_series[-35:]) / min(35, n)
    verified = []
    start_idx = max(2, n - 55)

    for i in range(start_idx, n - 1):
        c0, c1, c2 = closed_series[i - 1], closed_series[i], closed_series[i + 1]
        c1_rng = max(c1["high"] - c1["low"], 0.0001)
        c1_body_pct = abs(c1["close"] - c1["open"]) / c1_rng
        c1_vol_ratio = c1["volume"] / max(avg_vol, 0.0001)

        if c2["low"] > c0["high"]:
            gap = c2["low"] - c0["high"]
            if gap >= atr * 0.25 and c1_body_pct >= 0.50 and c1_vol_ratio >= 1.10:
                bottom, top = round(c0["high"], 2), round(c2["low"], 2)
                invalidated, touched = False, False
                for fut in closed_series[i + 2:]:
                    if fut["close"] < bottom:
                        invalidated = True
                        break
                    if fut["low"] <= top:
                        touched = True
                if not invalidated:
                    q = 55 + (15 if gap >= atr * 0.55 else 0) + (12 if c1_vol_ratio >= 1.45 else 0)
                    q += 15 if trend_info["htf_trend"] == "UPTREND" else (-8 if trend_info["htf_trend"] == "DOWNTREND" else 0)
                    q = min(98, max(40, q))
                    if q >= 60:
                        verified.append({
                            "type": "BUY", "top": top, "bottom": bottom,
                            "mid": round((top + bottom) / 2.0, 2), "time": c1["time"],
                            "quality": q, "vol_x": round(c1_vol_ratio, 2),
                            "status": "RETEST (Tegindi)" if touched else "YANGI (Toza)"
                        })

        elif c2["high"] < c0["low"]:
            gap = c0["low"] - c2["high"]
            if gap >= atr * 0.25 and c1_body_pct >= 0.50 and c1_vol_ratio >= 1.10:
                bottom, top = round(c2["high"], 2), round(c0["low"], 2)
                invalidated, touched = False, False
                for fut in closed_series[i + 2:]:
                    if fut["close"] > top:
                        invalidated = True
                        break
                    if fut["high"] >= bottom:
                        touched = True
                if not invalidated:
                    q = 55 + (15 if gap >= atr * 0.55 else 0) + (12 if c1_vol_ratio >= 1.45 else 0)
                    q += 15 if trend_info["htf_trend"] == "DOWNTREND" else (-8 if trend_info["htf_trend"] == "UPTREND" else 0)
                    q = min(98, max(40, q))
                    if q >= 60:
                        verified.append({
                            "type": "SELL", "top": top, "bottom": bottom,
                            "mid": round((top + bottom) / 2.0, 2), "time": c1["time"],
                            "quality": q, "vol_x": round(c1_vol_ratio, 2),
                            "status": "RETEST (Tegindi)" if touched else "YANGI (Toza)"
                        })

    verified.sort(key=lambda x: (x["time"], x["quality"]), reverse=True)
    top_fvgs = verified[:6]

    last = closed_series[-1]
    reaction = "NEUTRAL"
    note = f"{len(top_fvgs)} ta nazoratdan oʻtgan FVG faol — narx zonaga kelishi kutilmoqda."
    for z in top_fvgs:
        buf = atr * 0.25
        if z["type"] == "BUY" and last["low"] <= z["top"] + buf and last["close"] >= z["bottom"]:
            reaction = "BUY"
            note = f"TASDIQLANGAN BUY FVG (${z['bottom']} - ${z['top']}, sifat {z['quality']}%) ichida rad etish!"
            break
        if z["type"] == "SELL" and last["high"] >= z["bottom"] - buf and last["close"] <= z["top"]:
            reaction = "SELL"
            note = f"TASDIQLANGAN SELL FVG (${z['bottom']} - ${z['top']}, sifat {z['quality']}%) ichida rad etish!"
            break

    return {"zones": top_fvgs, "active_reaction": reaction, "note": note}


def detect_impulse_points(closed_series, atr, trend_info):
    n = len(closed_series)
    if n < 30:
        return {"points": [], "active_reaction": "NEUTRAL", "note": "Impuls nuqtasi kutilmoqda"}

    avg_vol = sum(c["volume"] for c in closed_series[-35:]) / min(35, n)
    points = []
    start_idx = max(6, n - 55)

    for i in range(start_idx, n - 1):
        bar = closed_series[i]
        body = abs(bar["close"] - bar["open"])
        vol_ratio = bar["volume"] / max(avg_vol, 0.0001)
        if body < atr * 1.15 or vol_ratio < 1.25:
            continue

        loc_high = max(c["high"] for c in closed_series[i - 5:i])
        loc_low = min(c["low"] for c in closed_series[i - 5:i])

        if bar["close"] > bar["open"] and bar["close"] > loc_high:
            origin = bar
            for k in range(i - 1, max(0, i - 4), -1):
                if closed_series[k]["close"] < closed_series[k]["open"]:
                    origin = closed_series[k]
                    break
            bottom, top = round(origin["low"], 2), round(max(origin["open"], origin["close"]), 2)
            if not any(fut["close"] < bottom for fut in closed_series[i + 1:]):
                strength = round(body / atr, 2)
                q = min(98, int(60 + strength * 10 + (12 if trend_info["htf_trend"] == "UPTREND" else 0)))
                points.append({
                    "type": "BUY", "top": top, "bottom": bottom, "mid": round((top + bottom) / 2.0, 2),
                    "time": origin["time"], "strength": strength, "vol_x": round(vol_ratio, 2), "quality": q
                })

        elif bar["close"] < bar["open"] and bar["close"] < loc_low:
            origin = bar
            for k in range(i - 1, max(0, i - 4), -1):
                if closed_series[k]["close"] > closed_series[k]["open"]:
                    origin = closed_series[k]
                    break
            bottom, top = round(min(origin["open"], origin["close"]), 2), round(origin["high"], 2)
            if not any(fut["close"] > top for fut in closed_series[i + 1:]):
                strength = round(body / atr, 2)
                q = min(98, int(60 + strength * 10 + (12 if trend_info["htf_trend"] == "DOWNTREND" else 0)))
                points.append({
                    "type": "SELL", "top": top, "bottom": bottom, "mid": round((top + bottom) / 2.0, 2),
                    "time": origin["time"], "strength": strength, "vol_x": round(vol_ratio, 2), "quality": q
                })

    points.sort(key=lambda x: x["time"], reverse=True)
    top_pts = points[:6]

    last = closed_series[-1]
    reaction = "NEUTRAL"
    note = f"{len(top_pts)} ta kuchli impuls nuqtasi (Demand/Supply) aniqlangan."
    for pt in top_pts:
        buf = atr * 0.25
        if pt["type"] == "BUY" and last["low"] <= pt["top"] + buf and last["close"] >= pt["bottom"]:
            reaction = "BUY"
            note = f"KUCHLI BUY IMPULS NUQTASI (${pt['bottom']} - ${pt['top']}, {pt['strength']}x ATR) faollashdi!"
            break
        if pt["type"] == "SELL" and last["high"] >= pt["bottom"] - buf and last["close"] <= pt["top"]:
            reaction = "SELL"
            note = f"KUCHLI SELL IMPULS NUQTASI (${pt['bottom']} - ${pt['top']}, {pt['strength']}x ATR) faollashdi!"
            break

    return {"points": top_pts, "active_reaction": reaction, "note": note}


def calc_poc_and_accumulation(candles, atr):
    w60 = candles[-60:]
    lo, hi = min(c["low"] for c in w60), max(c["high"] for c in w60)
    bins = 16
    step = max((hi - lo) / bins, 0.05)
    vp = [0.0] * bins
    for c in w60:
        idx = min(bins - 1, max(0, int((((c["high"] + c["low"] + c["close"]) / 3.0) - lo) / step)))
        vp[idx] += c["volume"]
    poc = round(lo + (max(range(bins), key=lambda i: vp[i]) + 0.5) * step, 2)

    r10, p20 = candles[-10:], candles[-30:-10]
    vol_exp = (sum(c["volume"] for c in r10) / 10.0) / max(sum(c["volume"] for c in p20) / max(len(p20), 1), 0.0001)
    comp = (max(c["high"] for c in r10) - min(c["low"] for c in r10)) / max(atr * 3.5, 0.1)
    cvd = sum(c["delta"] for c in r10) / max(sum(c["volume"] for c in r10), 0.0001) * 100.0
    last_p = candles[-1]["close"]

    if vol_exp >= 1.15 and comp <= 1.15:
        if cvd >= 5:
            phase, txt = "ACCUMULATION_BUY", "YUQORIGA BOSIM (Buqalar abyom yigʻyapti)"
        elif cvd <= -5:
            phase, txt = "DISTRIBUTION_SELL", "PASTGA BOSIM (Ayiqlar abyom tarqatyapti)"
        else:
            phase, txt = "CONSOLIDATION", "Kuchli abyom toʻplanmoqda — impuls yaqin"
    elif cvd >= 10 and last_p >= poc:
        phase, txt = "BULL_EXPANSION", f"Buqalar POC (${poc}) ustida yuqoriga bosmoqda"
    elif cvd <= -10 and last_p <= poc:
        phase, txt = "BEAR_EXPANSION", f"Ayiqlar POC (${poc}) ostida pastga bosmoqda"
    else:
        phase, txt = "BALANCED", f"Abyom muvozanatda (POC: ${poc})"
    return {"poc_price": poc, "vol_expansion": round(vol_exp, 2), "cvd_ratio": round(cvd, 1), "phase": phase, "pressure_text": txt}


def calc_bull_bear_power(candles, orderbook):
    ema13 = calc_ema([c["close"] for c in candles], 13)[-1]
    r5 = candles[-5:]
    bv, sv = sum(c["buy_vol"] for c in r5), sum(c["sell_vol"] for c in r5)
    vol_b = bv / max(bv + sv, 0.0001) * 100.0
    last = candles[-1]
    br, sr = max(0.0, last["high"] - ema13), max(0.0, ema13 - last["low"])
    ray_b = br / max(br + sr, 0.0001) * 100.0
    pos_b = (last["close"] - last["low"]) / max(last["high"] - last["low"], 0.0001) * 100.0
    bull = round(0.40 * vol_b + 0.25 * ray_b + 0.15 * pos_b + 0.20 * float(orderbook.get("bid_pct", 50.0)), 1)
    bear = round(100.0 - bull, 1)
    dom = "BUQALAR KUCHLI" if bull >= 58 else ("AYIQLAR KUCHLI" if bear >= 58 else "TENGLIK")
    return {"bull_pct": bull, "bear_pct": bear, "taker_buy_pct": round(vol_b, 1), "dominance": dom}


def detect_fakeout_and_traps(closed_series, dxy_info):
    bar = closed_series[-1]
    ph = max(c["high"] for c in closed_series[-21:-1])
    pl = min(c["low"] for c in closed_series[-21:-1])
    vr = bar["volume"] / max(sum(c["volume"] for c in closed_series[-21:-1]) / 20.0, 0.0001)
    warnings, trap = [], "NONE"
    if bar["high"] > ph and bar["close"] < ph:
        trap = "BULL_TRAP"
        warnings.append(f"BULL TRAP: ${ph:.2f} ustidagi likvidlik yigʻilib qaytdi.")
    elif bar["close"] > ph and (vr < 0.80 or bar["delta"] < 0):
        trap = "BULL_TRAP"
        warnings.append("YOLGʻON BUZILISH (Yuqoriga): Abyom va delta zaif!")
    if bar["low"] < pl and bar["close"] > pl:
        trap = "BEAR_TRAP"
        warnings.append(f"BEAR TRAP: ${pl:.2f} ostidagi likvidlik yigʻilib qaytdi.")
    elif bar["close"] < pl and (vr < 0.80 or bar["delta"] > 0):
        trap = "BEAR_TRAP"
        warnings.append("YOLGʻON BUZILISH (Pastga): Sotuv abyomi yoʻq!")
    if bar["close"] > bar["open"] and dxy_info.get("change_10bar_pct", 0) > 0.12:
        warnings.append("DXY ZIDDIYATI: DXY kuchaymoqda — soxta oʻsish xavfi!")
    elif bar["close"] < bar["open"] and dxy_info.get("change_10bar_pct", 0) < -0.12:
        warnings.append("DXY ZIDDIYATI: DXY qulamoqda — soxta tushish xavfi!")
    return {"trap_type": trap, "warnings": warnings, "status_text": warnings[0] if warnings else "Yolgʻon harakat/tuzoq yoʻq (Bozor toza)."}


def compute_fundamental_analysis(dxy_info, us10y_info, bank_intel, calendar_events, news_items):
    bull_pts, bear_pts, max_pts = 0.0, 0.0, 100.0
    if dxy_info.get("gold_impact") == "BUY":
        bull_pts += 30
    elif dxy_info.get("gold_impact") == "SELL":
        bear_pts += 30
    if us10y_info.get("gold_impact") == "BUY":
        bull_pts += 20
    elif us10y_info.get("gold_impact") == "SELL":
        bear_pts += 20
    if bank_intel.get("overall_bias") == "BUY":
        bull_pts += 25
    elif bank_intel.get("overall_bias") == "SELL":
        bear_pts += 25

    gold_bull_kw = ["rate cut", "dovish", "safe-haven", "safe haven", "geopolitic", "war", "gold rises", "gold rallies", "gold surges", "dollar weakens", "cpi cools", "weak jobs"]
    gold_bear_kw = ["rate hike", "hawkish", "strong dollar", "dollar surges", "hot inflation", "gold falls", "gold drops", "gold retreats", "yields rise", "strong payroll"]
    nb, ns = 0, 0
    for it in news_items[:8]:
        t = it.get("title", "").lower()
        nb += sum(1 for k in gold_bull_kw if k in t)
        ns += sum(1 for k in gold_bear_kw if k in t)
    if nb > ns:
        bull_pts += 25
        macro_sent = f"Ijobiy / Dovish & Safe-Haven (BUY foydasiga: +{nb} / -{ns})"
    elif ns > nb:
        bear_pts += 25
        macro_sent = f"Salbiy / Hawkish & Kuchli USD (SELL foydasiga: +{ns} / -{nb})"
    else:
        macro_sent = "Aralash / Neytral makro fon"

    next_hi = next((ev for ev in calendar_events if ev["impact"] == "High" and ev["seconds_left"] > -180), None)
    if next_hi and next_hi["seconds_left"] <= 1800:
        cal_risk = f"YUQORI XAVF: {next_hi['title']} ({next_hi['countdown']})"
    elif next_hi:
        cal_risk = f"Keyingi muhim: {next_hi['title']} — {next_hi['time_uz']} ({next_hi['countdown']})"
    else:
        cal_risk = "Yaqin soatlarda yuqori xavfli USD yangilik yoʻq"

    bull_pct = round(bull_pts / max_pts * 100.0, 1)
    bear_pct = round(bear_pts / max_pts * 100.0, 1)
    if bull_pct >= 55 and bull_pct > bear_pct:
        bias, score = "BUY", bull_pct
    elif bear_pct >= 55 and bear_pct > bull_pct:
        bias, score = "SELL", bear_pct
    else:
        bias, score = "NEUTRAL", max(bull_pct, bear_pct)

    return {
        "bias": bias, "score": score, "bull_pct": bull_pct, "bear_pct": bear_pct,
        "dxy_status": f"{dxy_info.get('price', 0)} ({dxy_info.get('note', '—')})",
        "us10y_status": us10y_info.get("note", "—"),
        "bank_status": f"{bank_intel.get('overall_bias', 'NEUTRAL')} (BUY: {bank_intel.get('buy_count', 0)} | SELL: {bank_intel.get('sell_count', 0)})",
        "macro_sentiment": macro_sent, "calendar_risk": cal_risk
    }


def compute_tight_sl_large_tp(action, entry, extreme_price, atr, cfg):
    rr = max(2.0, float(cfg.get("risk_reward_ratio", 3.5)))
    sl_cap = max(0.8, float(cfg.get("tight_sl_atr_cap", 1.15)) * atr)
    min_sl = max(0.55, atr * 0.40)
    buf = max(0.35, atr * 0.18)
    if action == "BUY":
        sl_dist = max(min_sl, min((entry - extreme_price) + buf, sl_cap))
        sl, tp_dist = round(entry - sl_dist, 2), round(sl_dist * rr, 2)
        tp = round(entry + tp_dist, 2)
    else:
        sl_dist = max(min_sl, min((extreme_price - entry) + buf, sl_cap))
        sl, tp_dist = round(entry + sl_dist, 2), round(sl_dist * rr, 2)
        tp = round(entry - tp_dist, 2)
    return sl, tp, round(sl_dist, 2), round(tp_dist, 2), round(rr, 2)


def evaluate_master_system(candles, htf_candles, orderbook, dxy_info, us10y_info, bank_intel, weights, cfg, last_tf_sig, calendar_events, news_items):
    live = candles[-1]
    closed_series = candles[:-1]
    bar = closed_series[-1]
    tf = cfg["timeframe"]
    htf_label = SUPPORTED_TIMEFRAMES[tf]["htf"]

    lookback = max(12, int(cfg.get("extreme_lookback", 25)))
    closes = [c["close"] for c in closed_series]
    highs = [c["high"] for c in closed_series]
    lows = [c["low"] for c in closed_series]
    vols = [c["volume"] for c in closed_series]

    atr = max(calc_atr(closed_series, 14), 0.35)
    rsi_now, rsi_prev = calc_rsi(closes, 14)
    ema12, ema26 = calc_ema(closes, 12), calc_ema(closes, 26)
    macd = [a - b for a, b in zip(ema12, ema26)]
    macd_sig = calc_ema(macd, 9)
    hist_now, hist_prev = macd[-1] - macd_sig[-1], macd[-2] - macd_sig[-2]
    bb_up, bb_mid, bb_low, std20 = calc_bb(closes, 20, 2.0)

    trend_info = analyze_multi_tf_trend(closed_series, htf_candles, htf_label)
    fvg_info = detect_verified_fvgs(closed_series, atr, trend_info)
    imp_info = detect_impulse_points(closed_series, atr, trend_info)
    fund_info = compute_fundamental_analysis(dxy_info, us10y_info, bank_intel, calendar_events, news_items)

    zscore = round((bar["close"] - bb_mid) / max(std20, 0.0001), 2)
    slope, r2 = calc_linear_regression(closes[-20:])
    dxy_corr = calc_pearson_corr(closes[-40:], dxy_info.get("closes", [])) if dxy_info.get("ok") else 0.0
    acc_info = calc_poc_and_accumulation(closed_series, atr)
    power_info = calc_bull_bear_power(closed_series, orderbook)
    trap_info = detect_fakeout_and_traps(closed_series, dxy_info)

    prior_low = min(lows[-(lookback + 1):-1])
    prior_high = max(highs[-(lookback + 1):-1])
    bar_rng = max(bar["high"] - bar["low"], 0.0001)
    lw_pct = (min(bar["open"], bar["close"]) - bar["low"]) / bar_rng
    uw_pct = (bar["high"] - max(bar["open"], bar["close"])) / bar_rng
    vol_ratio = bar["volume"] / max(sum(vols[-21:-1]) / 20.0, 0.0001)

    is_bottom_sweep = (bar["low"] < prior_low) and (bar["close"] > prior_low)
    is_top_sweep = (bar["high"] > prior_high) and (bar["close"] < prior_high)

    votes = {}
    votes["Multi_TF_Trend_Structure"] = (trend_info["bias"], f"{trend_info['summary']} | {trend_info['structure']}")
    votes["Verified_FVG_Zone"] = (fvg_info["active_reaction"], fvg_info["note"])
    votes["Impulse_Origin_Point"] = (imp_info["active_reaction"], imp_info["note"])

    if is_bottom_sweep:
        votes["SMC_Extreme_Liquidity_Sweep"] = ("BUY", f"Eng oxirgi tub ({prior_low:.2f}) likvidligi yigʻildi ({bar['low']:.2f})")
    elif is_top_sweep:
        votes["SMC_Extreme_Liquidity_Sweep"] = ("SELL", f"Eng oxirgi tepa ({prior_high:.2f}) likvidligi yigʻildi ({bar['high']:.2f})")
    else:
        votes["SMC_Extreme_Liquidity_Sweep"] = ("NEUTRAL", f"Ekstremum: Tepa {prior_high:.2f} | Tub {prior_low:.2f}")

    votes["Fundamental_Macro_Engine"] = (fund_info["bias"], f"Fundamental {fund_info['score']}% | {fund_info['macro_sentiment']}")

    if dxy_info["gold_impact"] == "BUY" or us10y_info["gold_impact"] == "BUY":
        d_vote = "SELL" if (dxy_info["gold_impact"] == "SELL" and us10y_info["gold_impact"] == "SELL") else "BUY"
    elif dxy_info["gold_impact"] == "SELL" or us10y_info["gold_impact"] == "SELL":
        d_vote = "SELL"
    else:
        d_vote = "NEUTRAL"
    votes["DXY_US10Y_Correlation"] = (d_vote, f"DXY={dxy_info['price']} (r={dxy_corr:+.2f}) | US10Y={us10y_info['value']}%")

    if acc_info["phase"] in ("ACCUMULATION_BUY", "BULL_EXPANSION") or acc_info["cvd_ratio"] > 6:
        votes["Volume_Accumulation_CVD"] = ("BUY", f"CVD {acc_info['cvd_ratio']:+.1f}% | {acc_info['pressure_text']}")
    elif acc_info["phase"] in ("DISTRIBUTION_SELL", "BEAR_EXPANSION") or acc_info["cvd_ratio"] < -6:
        votes["Volume_Accumulation_CVD"] = ("SELL", f"CVD {acc_info['cvd_ratio']:+.1f}% | {acc_info['pressure_text']}")
    else:
        votes["Volume_Accumulation_CVD"] = ("NEUTRAL", acc_info["pressure_text"])

    if orderbook["bid_pct"] >= 54:
        votes["Orderbook_Limit_Absorption"] = ("BUY", f"Bid limit ustun ({orderbook['bid_pct']}% | ${orderbook['bid_wall']})")
    elif orderbook["ask_pct"] >= 54:
        votes["Orderbook_Limit_Absorption"] = ("SELL", f"Ask limit ustun ({orderbook['ask_pct']}% | ${orderbook['ask_wall']})")
    else:
        votes["Orderbook_Limit_Absorption"] = ("NEUTRAL", f"Muvozanat ({orderbook['bid_pct']}% / {orderbook['ask_pct']}%)")

    if power_info["bull_pct"] >= 56:
        votes["Bull_Bear_Power_Delta"] = ("BUY", f"Buqa {power_info['bull_pct']}% vs Ayiq {power_info['bear_pct']}%")
    elif power_info["bear_pct"] >= 56:
        votes["Bull_Bear_Power_Delta"] = ("SELL", f"Ayiq {power_info['bear_pct']}% vs Buqa {power_info['bull_pct']}%")
    else:
        votes["Bull_Bear_Power_Delta"] = ("NEUTRAL", f"Buqa {power_info['bull_pct']}% / Ayiq {power_info['bear_pct']}%")

    if zscore <= -1.55 or (zscore < -1.0 and lw_pct >= 0.35):
        votes["Quant_Math_ZScore_Reg"] = ("BUY", f"Statistik tub: Z={zscore:+.2f}, Slope={slope:+.3f}, R²={r2:.2f}")
    elif zscore >= 1.55 or (zscore > 1.0 and uw_pct >= 0.35):
        votes["Quant_Math_ZScore_Reg"] = ("SELL", f"Statistik tepa: Z={zscore:+.2f}, Slope={slope:+.3f}, R²={r2:.2f}")
    else:
        votes["Quant_Math_ZScore_Reg"] = ("NEUTRAL", f"Z={zscore:+.2f} | Slope={slope:+.3f} | R²={r2:.2f}")

    if trap_info["trap_type"] == "BEAR_TRAP":
        votes["Fakeout_Trap_Filter"] = ("BUY", trap_info["status_text"])
    elif trap_info["trap_type"] == "BULL_TRAP":
        votes["Fakeout_Trap_Filter"] = ("SELL", trap_info["status_text"])
    else:
        votes["Fakeout_Trap_Filter"] = ("NEUTRAL", trap_info["status_text"])

    if (lw_pct >= 0.38 and bar["close"] >= bar["open"]) or (rsi_now <= 36 and rsi_now >= rsi_prev) or (bar["low"] <= bb_low and hist_now > hist_prev):
        votes["Price_Action_RSI_MACD"] = ("BUY", f"Pastki soya {lw_pct*100:.0f}% | RSI={rsi_now:.1f}")
    elif (uw_pct >= 0.38 and bar["close"] <= bar["open"]) or (rsi_now >= 64 and rsi_now <= rsi_prev) or (bar["high"] >= bb_up and hist_now < hist_prev):
        votes["Price_Action_RSI_MACD"] = ("SELL", f"Yuqori soya {uw_pct*100:.0f}% | RSI={rsi_now:.1f}")
    else:
        votes["Price_Action_RSI_MACD"] = ("NEUTRAL", f"RSI={rsi_now:.1f} | Soya neytral")

    tech_keys = [k for k in votes if k not in ("Fundamental_Macro_Engine", "DXY_US10Y_Correlation")]
    tb, ts, tm = 0.0, 0.0, 0.0
    for k in tech_keys:
        w = weights.get(k, 1.0)
        tm += w
        if votes[k][0] == "BUY":
            tb += w
        elif votes[k][0] == "SELL":
            ts += w
    tech_buy_pct = round(tb / max(tm, 0.01) * 100.0, 1)
    tech_sell_pct = round(ts / max(tm, 0.01) * 100.0, 1)
    tech_bias = "BUY" if tech_buy_pct > tech_sell_pct and tech_buy_pct >= 45 else ("SELL" if tech_sell_pct > tech_buy_pct and tech_sell_pct >= 45 else "NEUTRAL")
    tech_info = {
        "bias": tech_bias, "score": max(tech_buy_pct, tech_sell_pct),
        "buy_pct": tech_buy_pct, "sell_pct": tech_sell_pct,
        "trend_summary": trend_info["summary"], "structure_summary": trend_info["structure"],
        "fvg_summary": fvg_info["note"], "impulse_summary": imp_info["note"]
    }

    buy_s, sell_s, max_s = 0.0, 0.0, 0.0
    buy_list, sell_list = [], []
    for k, (side, _) in votes.items():
        w = weights.get(k, 1.0)
        max_s += w
        if side == "BUY":
            buy_s += w
            buy_list.append(k)
        elif side == "SELL":
            sell_s += w
            sell_list.append(k)

    buy_pct = round(buy_s / max_s * 100.0, 1) if max_s else 0.0
    sell_pct = round(sell_s / max_s * 100.0, 1) if max_s else 0.0
    rr = max(2.0, float(cfg.get("risk_reward_ratio", 3.5)))
    p_win = min(0.84, max(0.25, max(buy_pct, sell_pct) / 100.0))
    ev_r = round(p_win * rr - (1.0 - p_win), 2)
    kelly_pct = round(max(0.0, min(2.5, ((p_win - (1.0 - p_win) / rr) * 0.25) * 100.0)), 2)

    buy_zone_hit = (
        is_bottom_sweep
        or ((fvg_info["active_reaction"] == "BUY" or imp_info["active_reaction"] == "BUY") and trend_info["htf_trend"] == "UPTREND" and lw_pct >= 0.35)
    )
    sell_zone_hit = (
        is_top_sweep
        or ((fvg_info["active_reaction"] == "SELL" or imp_info["active_reaction"] == "SELL") and trend_info["htf_trend"] == "DOWNTREND" and uw_pct >= 0.35)
    )

    candidate, confidence, supporting, extreme_price, block_reason = "WAIT", 0.0, [], live["close"], None

    if buy_zone_hit and buy_pct >= sell_pct:
        candidate, confidence, supporting, extreme_price = "BUY", buy_pct, buy_list, bar["low"]
    elif sell_zone_hit and sell_pct > buy_pct:
        candidate, confidence, supporting, extreme_price = "SELL", sell_pct, sell_list, bar["high"]
    else:
        block_reason = "Aniq tub/tepa likvidlik yigʻilishi yoki trendga mos ishonchli FVG / Impuls nuqtasi kutilmoqda."

    if candidate == "BUY":
        if cfg.get("strict_trend_filter", True) and trend_info["htf_trend"] == "DOWNTREND" and trend_info["ltf_trend"] == "DOWNTREND" and buy_pct < 76:
            block_reason = f"TREND HIMOYASI: HTF ({htf_label.upper()}) va LTF ikkalasi ham pastga trendda. Qarshi BUY bloklandi."
            candidate = "WAIT"
        elif fund_info["bias"] == "SELL" and fund_info["score"] >= 70:
            block_reason = f"FUNDAMENTAL HIMOYA: Fundamental tahlil kuchli SELL ({fund_info['score']}%) koʻrsatmoqda. BUY bloklandi."
            candidate = "WAIT"
    elif candidate == "SELL":
        if cfg.get("strict_trend_filter", True) and trend_info["htf_trend"] == "UPTREND" and trend_info["ltf_trend"] == "UPTREND" and sell_pct < 76:
            block_reason = f"TREND HIMOYASI: HTF ({htf_label.upper()}) va LTF ikkalasi ham yuqoriga trendda. Qarshi SELL bloklandi."
            candidate = "WAIT"
        elif fund_info["bias"] == "BUY" and fund_info["score"] >= 70:
            block_reason = f"FUNDAMENTAL HIMOYA: Fundamental tahlil kuchli BUY ({fund_info['score']}%) koʻrsatmoqda. SELL bloklandi."
            candidate = "WAIT"

    if candidate == "BUY" and dxy_info.get("change_10bar_pct", 0) >= 0.15:
        block_reason = f"DXY HIMOYASI: Dollar indeksi kuchaymoqda (+{dxy_info['change_10bar_pct']}%). BUY bloklandi."
        candidate = "WAIT"
    elif candidate == "SELL" and dxy_info.get("change_10bar_pct", 0) <= -0.15:
        block_reason = f"DXY HIMOYASI: Dollar indeksi tushmoqda ({dxy_info['change_10bar_pct']}%). SELL bloklandi."
        candidate = "WAIT"

    imminent_news = next((ev for ev in calendar_events if ev["impact"] == "High" and -180 <= ev["seconds_left"] <= 600), None)
    if candidate != "WAIT" and imminent_news:
        block_reason = f"YANGILIK HIMOYASI: '{imminent_news['title']}' ({imminent_news['countdown']})."
        candidate = "WAIT"

    chase_dist = abs(live["close"] - bar["close"])
    max_chase = float(cfg.get("max_chase_atr", 0.65)) * atr
    if candidate != "WAIT" and chase_dist > max_chase:
        block_reason = f"KECHIKDI: Narx ${chase_dist:.2f} yurib ketdi (limit ${max_chase:.2f}). Quvib kirilmaydi."
        candidate = "WAIT"

    tf_sec = SUPPORTED_TIMEFRAMES[tf]["seconds"]
    if candidate != "WAIT" and last_tf_sig:
        bars_passed = (bar["time"] - int(last_tf_sig.get("bar_time", 0))) / max(tf_sec, 1)
        wave_dist = abs(live["close"] - float(last_tf_sig.get("entry", 0.0)))
        if last_tf_sig.get("side") == candidate:
            block_reason = f"CHALKASHMASLIK: Oxirgi signal {candidate} edi — keyingi signal teskari zonada chiqadi."
            candidate = "WAIT"
        elif bars_passed < int(cfg.get("min_bars_between_signals", 5)):
            block_reason = f"ORALIQ FILTRI: Oldingi signaldan beri {bars_passed:.0f} ta sham oʻtdi."
            candidate = "WAIT"
        elif wave_dist < float(cfg.get("min_wave_atr", 1.5)) * atr:
            block_reason = f"TOʻLQIN FILTRI: Narx hali yetarli masofa (${wave_dist:.2f}) yurmadi."
            candidate = "WAIT"

    if candidate != "WAIT" and confidence < float(cfg.get("min_confluence_score", 60.0)):
        block_reason = f"KONSENSUS YETARLI EMAS ({confidence}% / kerak: {cfg['min_confluence_score']}%)."
        candidate = "WAIT"

    return {
        "timeframe": tf, "bar_time": bar["time"],
        "entry_price": round(live["close"], 2), "extreme_price": round(extreme_price, 2),
        "atr": round(atr, 2), "prior_high": round(prior_high, 2), "prior_low": round(prior_low, 2),
        "buy_pct": buy_pct, "sell_pct": sell_pct, "candidate": candidate,
        "confidence": confidence, "supporting_strategies": supporting,
        "block_reason": block_reason or "Texnik, Fundamental, Trend, FVG va Impuls toʻliq tasdiqlandi!",
        "trend": trend_info, "fvg": fvg_info, "impulse": imp_info,
        "technical": tech_info, "fundamental": fund_info,
        "quant": {
            "zscore": zscore, "slope": round(slope, 4), "r2": round(r2, 2),
            "dxy_corr": dxy_corr, "ev_r": ev_r, "kelly_risk_pct": kelly_pct, "vol_ratio": round(vol_ratio, 2)
        },
        "accumulation": acc_info, "power": power_info, "trap": trap_info, "votes": votes
    }


# ==============================================================================
# GEMINI AI TASDIQLASH VA TELEGRAM
# ==============================================================================
def call_gemini_json(api_key, model, prompt_text):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt_text}]}],
        "generationConfig": {"temperature": 0.15, "responseMimeType": "application/json"}
    }
    r = requests.post(url, params={"key": api_key}, json=payload, timeout=16)
    r.raise_for_status()
    return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])


def ask_gemini_confirm(cfg, setup, dxy_info, us10y_info, calendar_events, obsidian_lessons):
    action = setup["candidate"]
    entry, extreme, atr = setup["entry_price"], setup["extreme_price"], setup["atr"]
    if action not in ("BUY", "SELL"):
        return {"action": "WAIT", "confidence": 0, "entry": entry, "sl": entry, "tp": entry, "sl_dist": 0, "tp_dist": 0, "rr": 0, "reason": setup["block_reason"]}

    sl, tp, sl_dist, tp_dist, rr = compute_tight_sl_large_tp(action, entry, extreme, atr, cfg)
    api_key = cfg.get("gemini_api_key", "").strip()
    if not api_key:
        return {
            "action": action, "confidence": int(setup["confidence"]),
            "entry": entry, "sl": sl, "tp": tp, "sl_dist": sl_dist, "tp_dist": tp_dist, "rr": rr,
            "reason": (
                f"[{setup['timeframe'].upper()}] Texnik ({setup['technical']['bias']} {setup['technical']['score']}%) + "
                f"Fundamental ({setup['fundamental']['bias']} {setup['fundamental']['score']}%) tasdiqlandi. "
                f"Kirish: ${entry} | Tor SL: ${sl} | Yagona TP: ${tp} (1:{rr})."
            )
        }

    prompt = f"""
Sen XAU/USD boʻyicha professional Texnik (SMC/FVG/Impuls/Wyckoff) va Fundamental (DXY/US10Y/Fed) analitiksan.
Taymfrem: {setup['timeframe'].upper()} | Nomzod: {action}
KIRISH: {entry} | KICHIK SL: {sl} (-${sl_dist}) | YAGONA KATTA TP: {tp} (+${tp_dist}, 1:{rr})

TEXNIK ANALIZ ({setup['technical']['bias']} {setup['technical']['score']}%):
- Trend: {setup['trend']['summary']} | Tuzilma: {setup['trend']['structure']}
- FVG: {setup['fvg']['note']}
- Impuls nuqtasi: {setup['impulse']['note']}
- Abyom & Buqa/Ayiq: {setup['accumulation']['pressure_text']} | Buqa {setup['power']['bull_pct']}%
- Tuzoq: {setup['trap']['status_text']}

FUNDAMENTAL ANALIZ ({setup['fundamental']['bias']} {setup['fundamental']['score']}%):
- DXY: {dxy_info['price']} ({dxy_info['note']})
- US10Y: {us10y_info['note']}
- Banklar: {setup['fundamental']['bank_status']}
- Makro kayfiyat: {setup['fundamental']['macro_sentiment']}
- Taqvim: {setup['fundamental']['calendar_risk']}

OBSIDIAN XOTIRASI:
{obsidian_lessons}

Faqat bitta yagona TP qoidasini saqla. Agar fundamental yoki trendga kuchli zid tuzoq boʻlsa WAIT qaytar, aks holda {action} ni tasdiqla.
JSON (oʻzbek tilida): {{"action": "{action}" | "WAIT", "confidence": 0-100, "reason": "2-3 gap aniq texnik va fundamental izoh"}}
"""
    try:
        res = call_gemini_json(api_key, cfg.get("gemini_model", "gemini-2.5-flash"), prompt)
        act = str(res.get("action", "WAIT")).upper()
        if act not in (action, "WAIT"):
            act = "WAIT"
        return {
            "action": act, "confidence": int(res.get("confidence", setup["confidence"])),
            "entry": entry, "sl": sl, "tp": tp, "sl_dist": sl_dist, "tp_dist": tp_dist, "rr": rr,
            "reason": str(res.get("reason", "Gemini AI tasdiqladi."))
        }
    except Exception as e:
        return {
            "action": action, "confidence": int(setup["confidence"]),
            "entry": entry, "sl": sl, "tp": tp, "sl_dist": sl_dist, "tp_dist": tp_dist, "rr": rr,
            "reason": f"Texnik + Fundamental tizim tasdiqladi (Gemini band: {str(e)[:40]})."
        }


def ask_gemini_lesson(cfg, sig, outcome, close_price):
    api_key = cfg.get("gemini_api_key", "").strip()
    if not api_key:
        return f"[{sig['timeframe'].upper()}] {sig['action']} {sig['entry']} -> {close_price:.2f} ({outcome}). Vaznlar yangilandi."
    prompt = (
        f"XAU/USD [{sig['timeframe']}] savdo yopildi: {sig['action']} entry={sig['entry']}, "
        f"SL={sig['sl']}, TP={sig['tp']}, yopilish={close_price}, natija={outcome}. "
        'Obsidian xotirasiga 1 ta qisqa oʻzbekcha dars yoz. JSON: {"lesson": "..."}'
    )
    try:
        res = call_gemini_json(api_key, cfg.get("gemini_model", "gemini-2.5-flash"), prompt)
        return str(res.get("lesson", f"{outcome} qayd etildi."))
    except Exception:
        return f"{sig['action']} ({outcome}) @ {close_price:.2f} — vaznlar avtomatik moslashtirildi."


def send_telegram_alert(cfg, text):
    token, chat_id = cfg.get("telegram_bot_token", "").strip(), cfg.get("telegram_chat_id", "").strip()
    if not token or not chat_id:
        return
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"}, timeout=6)
    except Exception:
        pass


# ==============================================================================
# 24/7 FON DVIGATELI VA HOLAT
# ==============================================================================
app = Flask(__name__)
config_lock = threading.Lock()
CURRENT_CONFIG = load_config()
BRAIN = ObsidianBrain(lambda: CURRENT_CONFIG)

STATE = {
    "status": "Ishga tushirilmoqda...",
    "last_update": "—",
    "timeframe": CURRENT_CONFIG["timeframe"],
    "price": 0.0,
    "candles": [],
    "htf_candles": [],
    "dxy": {"ok": False, "price": 0.0, "trend": "SIDEWAYS", "gold_impact": "NEUTRAL", "note": "Yuklanmoqda...", "change_10bar_pct": 0.0, "rsi": 50.0, "source": "—", "closes": []},
    "us10y": {"ok": False, "value": 0.0, "change_pct": 0.0, "gold_impact": "NEUTRAL", "note": "Yuklanmoqda..."},
    "orderbook": {"bid_pct": 50.0, "ask_pct": 50.0, "bid_wall": 0.0, "ask_wall": 0.0},
    "bank_intel": {"overall_bias": "NEUTRAL", "buy_count": 0, "sell_count": 0, "banks": [], "updated": "—"},
    "trader_intel": [],
    "setup": None,
    "active_trade": None,
    "news": [],
    "calendar": [],
    "notifications": [],
    "notified_news_ids": set(),
    "last_news_fetch": 0,
    "last_cal_fetch": 0,
    "last_macro_fetch": 0,
    "last_bank_fetch": 0,
    "last_htf_fetch": 0,
    "last_report_sync": 0
}


def push_in_app_notification(notif_type, title, message, sound_kind=None, cfg=None):
    nid = f"n_{int(time.time() * 1000)}_{len(STATE['notifications'])}"
    item = {"id": nid, "type": notif_type, "title": title, "message": message, "time": now_str()}
    STATE["notifications"].insert(0, item)
    STATE["notifications"] = STATE["notifications"][:40]
    if cfg and cfg.get("sound_alerts", True) and sound_kind:
        threading.Thread(target=play_system_beep, args=(sound_kind,), daemon=True).start()
    return item


def background_monitor_loop():
    last_tf_used = None
    while True:
        try:
            with config_lock:
                cfg = CURRENT_CONFIG.copy()
            tf = cfg["timeframe"]
            htf = SUPPORTED_TIMEFRAMES[tf]["htf"]
            STATE["timeframe"] = tf

            candles = fetch_live_gold_candles(tf, 150)
            orderbook = fetch_orderbook_liquidity()
            price = candles[-1]["close"]
            STATE["price"] = price
            STATE["candles"] = candles[-115:]
            STATE["orderbook"] = orderbook

            if time.time() - STATE["last_htf_fetch"] > 45 or last_tf_used != tf or not STATE["htf_candles"]:
                STATE["htf_candles"] = candles if htf == tf else fetch_live_gold_candles(htf, 80)
                STATE["last_htf_fetch"] = time.time()

            if time.time() - STATE["last_macro_fetch"] > 35 or last_tf_used != tf:
                STATE["dxy"] = fetch_dxy_live(tf)
                STATE["us10y"] = fetch_us10y_live(tf)
                STATE["last_macro_fetch"] = time.time()
                last_tf_used = tf

            if time.time() - STATE["last_news_fetch"] > 180:
                STATE["news"] = fetch_fxstreet_news(8)
                STATE["last_news_fetch"] = time.time()

            if time.time() - STATE["last_bank_fetch"] > 600 or not STATE["bank_intel"]["banks"]:
                b_intel = fetch_institutional_bank_intel()
                t_intel = fetch_open_source_trader_intel()
                STATE["bank_intel"] = b_intel
                STATE["trader_intel"] = t_intel
                BRAIN.sync_banks_and_osint_markdown(b_intel, t_intel)
                STATE["last_bank_fetch"] = time.time()

            if time.time() - STATE["last_cal_fetch"] > 1800 or not STATE["calendar"]:
                cal = fetch_economic_calendar()
                if cal:
                    STATE["calendar"] = cal
                STATE["last_cal_fetch"] = time.time()
            STATE["calendar"] = refresh_calendar_countdowns(STATE["calendar"])

            alert_win = int(cfg.get("news_alert_minutes", 15)) * 60
            for ev in STATE["calendar"]:
                if ev["impact"] == "High" and 0 < ev["seconds_left"] <= alert_win and ev["id"] not in STATE["notified_news_ids"]:
                    STATE["notified_news_ids"].add(ev["id"])
                    msg = f"{ev['title']} — {ev['time_uz']} ({ev['countdown']}). XAU/USD keskin yurishi mumkin!"
                    push_in_app_notification("NEWS", "⏰ MUHIM USD YANGILIGI YAQIN!", msg, "NEWS", cfg)
                    send_telegram_alert(cfg, f"⏰ <b>MUHIM YANGILIK YAQIN!</b>\n{msg}")

            active = STATE.get("active_trade")
            if active and active.get("timeframe") == tf:
                outcome = None
                if active["action"] == "BUY":
                    outcome = "WIN" if price >= active["tp"] else ("LOSS" if price <= active["sl"] else None)
                elif active["action"] == "SELL":
                    outcome = "WIN" if price <= active["tp"] else ("LOSS" if price >= active["sl"] else None)
                if outcome:
                    lesson = ask_gemini_lesson(cfg, active, outcome, price)
                    BRAIN.record_outcome_and_learn(active, outcome, lesson)
                    STATE["active_trade"] = None
                    res_title = "🎯 YAGONA TP URILDI (FOYDA)!" if outcome == "WIN" else "🛡️ KICHIK SL YOPILDI"
                    res_msg = f"[{tf.upper()}] {active['action']} Kirish: ${active['entry']} -> Chiqish: ${price:.2f}. {lesson}"
                    push_in_app_notification(outcome, res_title, res_msg, "INFO", cfg)
                    send_telegram_alert(cfg, f"<b>{res_title}</b>\n{res_msg}")

            last_tf_sig = BRAIN.last_by_tf.get(tf)
            setup = evaluate_master_system(
                candles, STATE["htf_candles"], orderbook, STATE["dxy"], STATE["us10y"],
                STATE["bank_intel"], BRAIN.weights, cfg, last_tf_sig, STATE["calendar"], STATE["news"]
            )
            STATE["setup"] = setup
            STATE["last_update"] = now_str()
            STATE["status"] = f"24/7 Faol [{tf.upper()} / HTF {htf.upper()}] • Texnik + Fundamental + FVG"

            if time.time() - STATE["last_report_sync"] > 60:
                BRAIN.sync_tech_fund_report(tf, price, setup["technical"], setup["fundamental"], setup["fvg"]["zones"], setup["impulse"]["points"])
                STATE["last_report_sync"] = time.time()

            if setup["candidate"] in ("BUY", "SELL") and not BRAIN.is_bar_already_signaled(tf, setup["bar_time"]):
                lessons = BRAIN.read_recent_lessons()
                dec = ask_gemini_confirm(cfg, setup, STATE["dxy"], STATE["us10y"], STATE["calendar"], lessons)
                if dec["action"] in ("BUY", "SELL"):
                    sig_obj = {
                        "id": f"{tf}_{setup['bar_time']}_{dec['action']}",
                        "timeframe": tf,
                        "bar_time": setup["bar_time"],
                        "time": now_str(),
                        "action": dec["action"],
                        "confidence": dec["confidence"],
                        "entry": dec["entry"],
                        "extreme_price": setup["extreme_price"],
                        "sl": dec["sl"], "tp": dec["tp"],
                        "sl_dist": dec["sl_dist"], "tp_dist": dec["tp_dist"], "rr": dec["rr"],
                        "tf_summary": f"Texnik: {setup['technical']['bias']} ({setup['technical']['score']}%) | Fundamental: {setup['fundamental']['bias']} ({setup['fundamental']['score']}%)",
                        "fvg_imp_note": f"FVG: {setup['fvg']['active_reaction']} | Impuls: {setup['impulse']['active_reaction']} | Trend: {setup['trend']['htf_trend']}",
                        "reason": dec["reason"],
                        "supporting_strategies": setup["supporting_strategies"],
                        "status": "FAOL"
                    }
                    BRAIN.lock_and_log_signal(sig_obj)
                    STATE["active_trade"] = sig_obj
                    n_msg = (
                        f"KIRISH: ${sig_obj['entry']} | SL (Kichik): ${sig_obj['sl']} (-${sig_obj['sl_dist']}) | "
                        f"YAGONA TP: ${sig_obj['tp']} (+${sig_obj['tp_dist']}, 1:{sig_obj['rr']}) | {sig_obj['tf_summary']}"
                    )
                    push_in_app_notification(sig_obj["action"], f"🚨 XAU/USD [{tf.upper()}] {sig_obj['action']} SIGNAL!", n_msg, sig_obj["action"], cfg)
                    send_telegram_alert(
                        cfg,
                        f"🚨 <b>XAU/USD [{tf.upper()}] {sig_obj['action']} (NO-REPAINT 🔒)</b>\n"
                        f"▶ <b>KIRISH:</b> <code>${sig_obj['entry']}</code>\n"
                        f"🛑 <b>CHIQISH SL (Kichik):</b> <code>${sig_obj['sl']}</code> (-${sig_obj['sl_dist']})\n"
                        f"🎯 <b>CHIQISH YAGONA TP:</b> <code>${sig_obj['tp']}</code> (+${sig_obj['tp_dist']} | 1:{sig_obj['rr']})\n"
                        f"📊 {sig_obj['tf_summary']}\n"
                        f"⚡ {sig_obj['fvg_imp_note']}\n"
                        f"🧠 {sig_obj['reason']}"
                    )

        except Exception as e:
            STATE["status"] = f"Qayta ulanmoqda: {str(e)[:55]}"

        time.sleep(max(3, int(CURRENT_CONFIG.get("scan_interval_sec", 5))))


# ==============================================================================
# ZAMONAVIY WEB ILOVA (FVG + IMPULS + TEXNIK & FUNDAMENTAL + JONLI GRAFIK)
# ==============================================================================
HTML_TEMPLATE = r"""
<!DOCTYPE html>
<html lang="uz">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>XAU/USD AI + Obsidian Brain v5.0 (FVG • Impuls • Texnik & Fundamental)</title>
  <script src="https://unpkg.com/lightweight-charts@4.2.0/dist/lightweight-charts.standalone.production.js"></script>
  <style>
    :root {
      --bg: #070b12; --card: #101723; --border: #1e2d44;
      --text: #eaf0fa; --muted: #8ea1bc; --gold: #f5b942;
      --buy: #16c784; --sell: #ea3943; --purple: #9b6dff; --orange: #ff8c42; --cyan: #38bdf8;
    }
    * { box-sizing: border-box; font-family: 'Segoe UI', system-ui, sans-serif; }
    body { margin: 0; background: var(--bg); color: var(--text); padding: 12px; }

    #toastContainer { position: fixed; top: 14px; right: 14px; z-index: 9999; display: flex; flex-direction: column; gap: 9px; max-width: 400px; }
    .toast { background: #141d2e; border: 1px solid var(--gold); border-left: 6px solid var(--gold); border-radius: 12px; padding: 12px 14px; box-shadow: 0 12px 32px rgba(0,0,0,0.72); }
    .toast-BUY { border-color: var(--buy); border-left-color: var(--buy); }
    .toast-SELL { border-color: var(--sell); border-left-color: var(--sell); }
    .toast-NEWS { border-color: var(--orange); border-left-color: var(--orange); }

    #notifDrawer {
      display: none; position: fixed; top: 68px; right: 14px; width: 380px; max-height: 74vh;
      overflow-y: auto; background: #121a29; border: 1px solid var(--gold);
      border-radius: 14px; padding: 14px; z-index: 9000; box-shadow: 0 16px 40px rgba(0,0,0,0.8);
    }
    .notif-row { padding: 9px 10px; border-radius: 9px; background: #0b111c; border-left: 4px solid var(--muted); margin-bottom: 8px; font-size: 12px; }
    .notif-BUY, .notif-WIN { border-left-color: var(--buy); }
    .notif-SELL, .notif-LOSS { border-left-color: var(--sell); }
    .notif-NEWS { border-left-color: var(--orange); }

    .topbar {
      display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between;
      background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 11px 15px; margin-bottom: 10px;
    }
    .tf-bar {
      display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
      background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 9px 13px; margin-bottom: 12px;
    }
    .tf-btn { padding: 6px 11px; border-radius: 8px; border: 1px solid var(--border); background: #0b111c; color: var(--muted); font-weight: 700; font-size: 12px; cursor: pointer; }
    .tf-btn.active { background: var(--gold); color: #070b12; border-color: var(--gold); }
    .btn { padding: 7px 11px; border-radius: 9px; border: 1px solid var(--border); background: #192336; color: var(--text); text-decoration: none; font-weight: 600; font-size: 12px; cursor: pointer; }
    .btn-gold { background: rgba(245,185,66,0.16); border-color: var(--gold); color: var(--gold); }
    .btn-purple { background: rgba(155,109,255,0.18); border-color: var(--purple); color: #d3bfff; }
    .btn-green { background: rgba(22,199,132,0.18); border-color: var(--buy); color: var(--buy); }

    .ticker-strip { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
    .price-box { font-size: 24px; font-weight: 900; color: var(--gold); }
    .macro-pill { background: #0b111c; border: 1px solid var(--border); border-radius: 10px; padding: 6px 10px; font-size: 12px; }

    .grid { display: grid; grid-template-columns: 1.5fr 1fr; gap: 12px; }
    @media (max-width: 1060px) { .grid { grid-template-columns: 1fr; } }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 13px; margin-bottom: 12px; }
    .card h3 { margin: 0 0 9px; font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.6px; }

    #liveChart { width: 100%; height: 420px; border-radius: 10px; overflow: hidden; }

    .dual-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 12px; }
    @media (max-width: 720px) { .dual-grid { grid-template-columns: 1fr; } }
    .analysis-box { background: #0b111c; border: 1px solid var(--border); border-radius: 12px; padding: 11px; font-size: 12px; line-height: 1.48; }
    .analysis-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 7px; padding-bottom: 6px; border-bottom: 1px solid var(--border); }

    .sig-box { padding: 13px; border-radius: 12px; background: #162030; border-left: 5px solid var(--gold); display: flex; justify-content: space-between; align-items: center; margin-bottom: 9px; }
    .sig-BUY { border-left-color: var(--buy); background: rgba(22,199,132,0.12); }
    .sig-SELL { border-left-color: var(--sell); background: rgba(234,57,67,0.12); }
    .sig-word { font-size: 25px; font-weight: 900; }
    .c-BUY { color: var(--buy); } .c-SELL { color: var(--sell); } .c-WAIT { color: var(--gold); }

    .trade-plan { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 8px; margin-bottom: 9px; }
    .plan-box { background: #0b111c; border: 1px solid var(--border); border-radius: 10px; padding: 9px; text-align: center; }
    .plan-entry { border-color: var(--gold); }
    .plan-sl { border-color: rgba(234,57,67,0.7); }
    .plan-tp { border-color: rgba(22,199,132,0.75); }
    .plan-box small { display: block; font-size: 10px; color: var(--muted); font-weight: 700; }
    .plan-box .val { font-size: 16px; font-weight: 900; margin: 3px 0 2px; }
    .plan-box .sub { font-size: 10.5px; color: var(--muted); }

    .math-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 7px; margin-bottom: 9px; }
    .m-box { background: #0b111c; border: 1px solid var(--border); border-radius: 9px; padding: 7px; text-align: center; }
    .m-box small { display: block; font-size: 9.5px; color: var(--muted); }
    .m-box b { font-size: 13.5px; color: var(--cyan); }

    .bar-wrap { display: flex; height: 12px; border-radius: 6px; overflow: hidden; margin: 5px 0; background: #0b111c; }
    .bar-buy { background: var(--buy); transition: width 0.4s; }
    .bar-sell { background: var(--sell); transition: width 0.4s; }

    .alert-strip { background: #0b111c; border: 1px solid var(--border); border-radius: 9px; padding: 9px 10px; font-size: 12px; color: #d0dcf0; line-height: 1.45; margin-bottom: 8px; }
    .trap-warn { border-color: var(--orange); background: rgba(255,140,66,0.10); color: #ffd4b3; }

    .zone-row { display: flex; justify-content: space-between; align-items: center; padding: 7px 9px; border-radius: 8px; background: #0b111c; border-left: 4px solid var(--cyan); margin-bottom: 6px; font-size: 12px; }
    .zone-BUY { border-left-color: var(--buy); }
    .zone-SELL { border-left-color: var(--sell); }

    .cal-item { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 7px 9px; border-radius: 8px; background: #0b111c; border-left: 4px solid var(--gold); margin-bottom: 6px; font-size: 12px; }
    .cal-High { border-left-color: var(--sell); background: rgba(234,57,67,0.08); }
    .cal-timer { font-weight: 800; font-size: 11px; padding: 3px 7px; border-radius: 6px; background: rgba(245,185,66,0.16); color: var(--gold); white-space: nowrap; }
    .cal-urgent { background: rgba(234,57,67,0.3); color: #ff858c; }

    table { width: 100%; border-collapse: collapse; font-size: 11.8px; }
    th, td { text-align: left; padding: 6px 5px; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    .badge { padding: 2.5px 7px; border-radius: 5px; font-weight: 700; font-size: 10.5px; }
    .b-BUY, .b-WIN, .b-UPTREND { background: rgba(22,199,132,0.2); color: var(--buy); }
    .b-SELL, .b-LOSS, .b-DOWNTREND { background: rgba(234,57,67,0.2); color: var(--sell); }
    .b-NEUTRAL, .b-FAOL, .b-SIDEWAYS { background: rgba(245,185,66,0.18); color: var(--gold); }

    .form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
    input { width: 100%; padding: 7px; border-radius: 7px; border: 1px solid var(--border); background: #070b12; color: var(--text); margin-top: 3px; font-size: 12px; }
    label { font-size: 11px; color: var(--muted); }
    .news-item { padding: 5px 0; border-bottom: 1px solid var(--border); font-size: 12px; }
    .news-item a { color: var(--text); text-decoration: none; }
    .news-item a:hover { color: var(--gold); }
  </style>
</head>
<body>
  <div id="toastContainer"></div>
  <div id="notifDrawer">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:9px;">
      <b>🔔 Ilova Bildirishnomalari</b>
      <button class="btn" style="padding:3px 8px;" onclick="toggleDrawer()">Yopish ✕</button>
    </div>
    <div id="notifDrawerList">Hali bildirishnoma yoʻq.</div>
  </div>

  <div class="topbar">
    <div>
      <div style="font-weight:900;font-size:16px;">XAU/USD AI + Obsidian Brain <span style="color:var(--gold);">v5.0 FVG & MACRO</span></div>
      <div id="statusText" style="font-size:11.5px;color:var(--muted);">Yuklanmoqda...</div>
    </div>
    <div class="ticker-strip">
      <div>
        <div style="font-size:10px;color:var(--muted);font-weight:700;">XAU / USD JONLI</div>
        <div class="price-box" id="livePrice">$0.00</div>
      </div>
      <div class="macro-pill">
        <div style="font-size:9.5px;color:var(--muted);font-weight:700;">DXY (DOLLAR)</div>
        <b id="dxyPrice" style="color:var(--cyan);">—</b> <span id="dxyBadge" class="badge b-NEUTRAL">NEUTRAL</span>
      </div>
      <div class="macro-pill">
        <div style="font-size:9.5px;color:var(--muted);font-weight:700;">US10Y (OBLIGATSIYA)</div>
        <b id="us10yPrice" style="color:var(--purple);">—</b> <span id="us10yBadge" class="badge b-NEUTRAL">NEUTRAL</span>
      </div>
    </div>
    <div style="display:flex;flex-wrap:wrap;gap:6px;">
      <button class="btn btn-gold" onclick="toggleDrawer()">🔔 Xabarlar (<span id="notifCount">0</span>)</button>
      <button class="btn btn-green" id="notifyBtn" onclick="enableNotifications()">Push/Ovoz</button>
      <button class="btn" onclick="testAlert()">Test</button>
      <a class="btn btn-gold" href="https://www.fxstreet.com/rates-charts/xauusd" target="_blank">FXStreet ↗</a>
      <a class="btn btn-purple" id="obsidianBtn" href="#">Obsidian ↗</a>
    </div>
  </div>

  <div class="tf-bar">
    <span style="font-size:12px;font-weight:700;color:var(--muted);margin-right:5px;">TAYMFREM:</span>
    <div id="tfButtons" style="display:flex;flex-wrap:wrap;gap:5px;"></div>
    <span id="trendPillTop" style="margin-left:auto;font-size:12px;font-weight:700;color:var(--gold);">TREND: Yuklanmoqda...</span>
  </div>

  <div class="grid">
    <div>
      <div class="card" style="padding:10px;">
        <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;margin-bottom:6px;padding:0 4px;gap:6px;">
          <b style="font-size:12.5px;color:var(--gold);">📈 Jonli XAU/USD Grafik (Tasdiqlangan FVG • Impuls Nuqtalari • Kirish/SL/TP)</b>
          <span id="pocBadge" style="font-size:11px;color:var(--cyan);font-weight:700;">POC: —</span>
        </div>
        <div id="liveChart"></div>
      </div>

      <div class="dual-grid">
        <div class="analysis-box">
          <div class="analysis-head">
            <b style="color:var(--cyan);">📐 TEXNIK ANALIZ</b>
            <span id="techBadge" class="badge b-NEUTRAL">NEUTRAL 0%</span>
          </div>
          <div><b>Trend:</b> <span id="tTrend">—</span></div>
          <div><b>Tuzilma:</b> <span id="tStruct">—</span></div>
          <div><b>FVG:</b> <span id="tFvg">—</span></div>
          <div><b>Impuls:</b> <span id="tImp">—</span></div>
        </div>
        <div class="analysis-box">
          <div class="analysis-head">
            <b style="color:var(--gold);">🌍 FUNDAMENTAL ANALIZ</b>
            <span id="fundBadge" class="badge b-NEUTRAL">NEUTRAL 0%</span>
          </div>
          <div><b>DXY:</b> <span id="fDxy">—</span></div>
          <div><b>US10Y:</b> <span id="fUs10y">—</span></div>
          <div><b>Banklar:</b> <span id="fBank">—</span></div>
          <div><b>Makro:</b> <span id="fMacro">—</span></div>
        </div>
      </div>

      <div class="dual-grid">
        <div class="card" style="margin-bottom:0;">
          <h3>🟩 Nazoratdan Oʻtgan Ishonchli FVG Zonalari</h3>
          <div id="fvgList">Tahlil qilinmoqda...</div>
        </div>
        <div class="card" style="margin-bottom:0;">
          <h3>⚡ Impuls Beradigan Nuqtalar (Order Blocks)</h3>
          <div id="impList">Tahlil qilinmoqda...</div>
        </div>
      </div>

      <div class="card" style="margin-top:12px;">
        <h3>🔥 Buqa/Ayiq Kuchi • Abyom Toʻplanishi (Wyckoff/CVD) • Yolgʻon Harakatlar</h3>
        <div style="display:flex;justify-content:space-between;font-size:12px;font-weight:800;">
          <span style="color:var(--buy);">🐂 BUQA: <span id="bullPct">50%</span></span>
          <span id="powerDom" style="color:var(--gold);">—</span>
          <span style="color:var(--sell);">🐻 AYIQ: <span id="bearPct">50%</span></span>
        </div>
        <div class="bar-wrap"><div id="bullBar" class="bar-buy" style="width:50%;"></div><div id="bearBar" class="bar-sell" style="width:50%;"></div></div>
        <div style="display:flex;justify-content:space-between;font-size:11px;margin-top:7px;">
          <span style="color:var(--buy);">BID LIMIT: <b id="bidPct">50%</b> (<span id="bidWall">—</span>)</span>
          <span style="color:var(--cyan);">CVD: <b id="cvdVal">0%</b> | Abyom: <b id="volExp">1.0x</b></span>
          <span style="color:var(--sell);">ASK LIMIT: <b id="askPct">50%</b> (<span id="askWall">—</span>)</span>
        </div>
        <div class="bar-wrap" style="height:8px;"><div id="obBidBar" class="bar-buy" style="width:50%;"></div><div id="obAskBar" class="bar-sell" style="width:50%;"></div></div>
        <div class="alert-strip" style="margin-top:8px;"><b>📦 Abyom Bosimi:</b> <span id="accText">—</span></div>
        <div id="trapBox" class="alert-strip" style="margin-bottom:0;"><b>🛡️ Yolgʻon Harakatlar (Fakeout):</b> <span id="trapText">—</span></div>
      </div>

      <div class="card">
        <h3>🔒 Muhrlangan No-Repaint Signallar (Kichik SL / Yagona Katta TP)</h3>
        <table>
          <thead><tr><th>Vaqt</th><th>TF</th><th>Signal</th><th>KIRISH</th><th>SL (Kichik)</th><th>YAGONA TP</th><th>Holat</th></tr></thead>
          <tbody id="lockedTable"></tbody>
        </table>
      </div>

      <div class="card">
        <h3>🧠 12 ta Tizim Moduli (Avto-Kuchaytiruvchi Vaznlar)</h3>
        <table>
          <thead><tr><th>Modul</th><th>Ovoz</th><th>Vazn</th><th>W/L</th><th>Jonli Tahlil</th></tr></thead>
          <tbody id="stratTable"></tbody>
        </table>
      </div>
    </div>

    <div>
      <div class="card">
        <h3>🎯 Aniq Kirish va Chiqish (Faqat Yagona Katta TP)</h3>
        <div id="sigBox" class="sig-box">
          <div>
            <div id="sigTfLabel" style="font-size:11px;color:var(--muted);">KUTISH REJIMI</div>
            <div id="sigWord" class="sig-word c-WAIT">WAIT</div>
          </div>
          <div style="text-align:right;">
            <div style="font-size:11px;color:var(--muted);">ISHONCH</div>
            <div id="sigConf" style="font-size:23px;font-weight:900;">0%</div>
          </div>
        </div>
        <div class="trade-plan">
          <div class="plan-box plan-entry"><small>▶ KIRISH</small><div class="val" id="mEntry" style="color:var(--gold);">—</div><div class="sub" id="mExtSub">Tub/Tepa: —</div></div>
          <div class="plan-box plan-sl"><small>🛑 SL (KICHIK)</small><div class="val" id="mSL" style="color:var(--sell);">—</div><div class="sub" id="mSlSub">Xavf: —</div></div>
          <div class="plan-box plan-tp"><small>🎯 YAGONA TP</small><div class="val" id="mTP" style="color:var(--buy);">—</div><div class="sub" id="mTpSub">Foyda: —</div></div>
        </div>
        <div class="math-grid">
          <div class="m-box"><small>Z-SCORE</small><b id="qZscore">0.00</b></div>
          <div class="m-box"><small>SLOPE / R²</small><b id="qReg">0 / 0</b></div>
          <div class="m-box"><small>XAU ↔ DXY</small><b id="qCorr">0.00</b></div>
          <div class="m-box"><small>KUTILMA (EV)</small><b id="qEv">+0.0R</b></div>
          <div class="m-box"><small>KELLY RISK</small><b id="qKelly">0.0%</b></div>
          <div class="m-box"><small>ABYOM</small><b id="qVol">1.0x</b></div>
        </div>
        <div class="alert-strip" id="filterReason" style="margin-bottom:0;">Bozor tahlil qilinmoqda...</div>
      </div>

      <div class="card">
        <h3>🏦 Yirik Banklar Yoʻnalishi (Ochiq Manbalar)</h3>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:7px;font-size:12px;">
          <span>Banklar Bosimi: <span id="bankOverallBadge" class="badge b-NEUTRAL">NEUTRAL</span></span>
          <span id="bankCounts" style="color:var(--muted);">BUY: 0 | SELL: 0</span>
        </div>
        <div id="bankList">Yuklanmoqda...</div>
      </div>

      <div class="card">
        <h3>📅 Qachon Yangilik Boʻladi? (USD Taqvim • Toshkent)</h3>
        <div id="calendarList">Taqvim yuklanmoqda...</div>
      </div>

      <div class="card">
        <h3>📰 FXStreet & Ochiq Manba Tahlillari</h3>
        <div id="newsList">Yuklanmoqda...</div>
      </div>

      <div class="card">
        <h3>⚙️ Sozlamalar (SL/TP, Trend, Obsidian, Gemini AI)</h3>
        <div class="form-grid">
          <div><label>Obsidian Vault yoʻli</label><input id="cfgVaultPath" /></div>
          <div><label>Obsidian Vault nomi</label><input id="cfgVaultName" /></div>
          <div><label>Gemini API Kaliti</label><input id="cfgGeminiKey" type="password" placeholder="AIza..." /></div>
          <div><label>Min. Konsensus (%)</label><input id="cfgMinScore" type="number" /></div>
          <div><label>Risk : Foyda (1 : X)</label><input id="cfgRR" type="number" step="0.1" /></div>
          <div><label>Kichik SL limiti (ATR)</label><input id="cfgSlCap" type="number" step="0.05" /></div>
          <div><label>Yangilik ogohlantirish (daq)</label><input id="cfgNewsMin" type="number" /></div>
          <div><label>Max Chase (ATR)</label><input id="cfgChase" type="number" step="0.05" /></div>
          <div><label>Telegram Bot Token</label><input id="cfgTgToken" /></div>
          <div><label>Telegram Chat ID</label><input id="cfgTgChat" /></div>
        </div>
        <button class="btn btn-gold" style="margin-top:9px;width:100%;" onclick="saveSettings()">Sozlamalarni Saqlash</button>
      </div>
    </div>
  </div>

<script>
const TF_LIST = ["1m","3m","5m","15m","30m","1h","4h","1d"];
const UZ_OFFSET = 5 * 3600;
let seenNotifIds = new Set();
let initializedNotifs = false;
let audioCtx = null;

const chartEl = document.getElementById('liveChart');
const chart = LightweightCharts.createChart(chartEl, {
  layout: { background: { color: '#0a0f18' }, textColor: '#a9bbd4' },
  grid: { vertLines: { color: '#152033' }, horzLines: { color: '#152033' } },
  crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
  rightPriceScale: { borderColor: '#213047' },
  timeScale: { borderColor: '#213047', timeVisible: true, secondsVisible: false }
});
const candleSeries = chart.addCandlestickSeries({
  upColor: '#16c784', downColor: '#ea3943',
  borderUpColor: '#16c784', borderDownColor: '#ea3943',
  wickUpColor: '#16c784', wickDownColor: '#ea3943'
});
const volumeSeries = chart.addHistogramSeries({ priceFormat: { type: 'volume' }, priceScaleId: '' });
volumeSeries.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
window.addEventListener('resize', () => chart.applyOptions({ width: chartEl.clientWidth }));

let activeLines = [];
function clearLines() {
  activeLines.forEach(l => { try { candleSeries.removePriceLine(l); } catch (e) {} });
  activeLines = [];
}

function updateChart(candles, lockedSignals, activeTrade, tf, setup) {
  if (!candles || !candles.length) return;
  const cData = candles.map(c => ({ time: c.time + UZ_OFFSET, open: c.open, high: c.high, low: c.low, close: c.close }));
  const vData = candles.map(c => ({ time: c.time + UZ_OFFSET, value: c.volume, color: c.delta >= 0 ? 'rgba(22,199,132,0.42)' : 'rgba(234,57,67,0.42)' }));
  candleSeries.setData(cData);
  volumeSeries.setData(vData);

  const minT = cData[0].time, maxT = cData[cData.length - 1].time;
  const markers = [];

  if (setup && setup.impulse && setup.impulse.points) {
    setup.impulse.points.slice(0, 4).forEach(pt => {
      const mt = pt.time + UZ_OFFSET;
      if (mt >= minT && mt <= maxT) {
        markers.push({
          time: mt,
          position: pt.type === 'BUY' ? 'belowBar' : 'aboveBar',
          color: pt.type === 'BUY' ? '#38bdf8' : '#ff8c42',
          shape: 'circle',
          text: `IMPULS ${pt.type}`
        });
      }
    });
  }

  (lockedSignals || []).filter(s => s.timeframe === tf && (s.bar_time + UZ_OFFSET) >= minT && (s.bar_time + UZ_OFFSET) <= maxT)
    .forEach(s => {
      markers.push({
        time: s.bar_time + UZ_OFFSET,
        position: s.action === 'BUY' ? 'belowBar' : 'aboveBar',
        color: s.action === 'BUY' ? '#16c784' : '#ea3943',
        shape: s.action === 'BUY' ? 'arrowUp' : 'arrowDown',
        text: `${s.action} @ ${s.entry}`
      });
    });

  markers.sort((a, b) => a.time - b.time);
  candleSeries.setMarkers(markers);

  clearLines();
  if (setup && setup.accumulation && setup.accumulation.poc_price) {
    activeLines.push(candleSeries.createPriceLine({
      price: setup.accumulation.poc_price, color: '#38bdf8', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'POC'
    }));
  }

  if (setup && setup.fvg && setup.fvg.zones) {
    setup.fvg.zones.slice(0, 2).forEach(z => {
      const col = z.type === 'BUY' ? 'rgba(22,199,132,0.75)' : 'rgba(234,57,67,0.75)';
      activeLines.push(candleSeries.createPriceLine({ price: z.top, color: col, lineWidth: 1, lineStyle: 3, axisLabelVisible: true, title: `FVG ${z.type} (${z.quality}%)` }));
      activeLines.push(candleSeries.createPriceLine({ price: z.bottom, color: col, lineWidth: 1, lineStyle: 3, axisLabelVisible: false, title: '' }));
    });
  }

  if (setup && setup.impulse && setup.impulse.points && setup.impulse.points[0]) {
    const p0 = setup.impulse.points[0];
    activeLines.push(candleSeries.createPriceLine({
      price: p0.mid, color: p0.type === 'BUY' ? '#38bdf8' : '#ff8c42', lineWidth: 1, lineStyle: 1, axisLabelVisible: true, title: `IMPULS ${p0.type}`
    }));
  }

  if (activeTrade && activeTrade.timeframe === tf) {
    activeLines.push(candleSeries.createPriceLine({ price: activeTrade.entry, color: '#f5b942', lineWidth: 2, lineStyle: 0, axisLabelVisible: true, title: `KIRISH ${activeTrade.action}` }));
    activeLines.push(candleSeries.createPriceLine({ price: activeTrade.sl, color: '#ea3943', lineWidth: 2, lineStyle: 2, axisLabelVisible: true, title: 'KICHIK SL' }));
    activeLines.push(candleSeries.createPriceLine({ price: activeTrade.tp, color: '#16c784', lineWidth: 2, lineStyle: 0, axisLabelVisible: true, title: 'YAGONA TP' }));
  }
}

function playBeep(kind) {
  try {
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (audioCtx.state === 'suspended') audioCtx.resume();
    let freqs = kind === 'BUY' ? [660, 880, 1175] : (kind === 'SELL' ? [1046, 784, 587] : [980, 1240]);
    freqs.forEach((f, idx) => {
      const osc = audioCtx.createOscillator(), gain = audioCtx.createGain();
      osc.type = 'triangle'; osc.frequency.value = f;
      gain.gain.setValueAtTime(0.24, audioCtx.currentTime + idx * 0.14);
      gain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + idx * 0.14 + 0.25);
      osc.connect(gain); gain.connect(audioCtx.destination);
      osc.start(audioCtx.currentTime + idx * 0.14);
      osc.stop(audioCtx.currentTime + idx * 0.14 + 0.26);
    });
  } catch (e) {}
}

function showToast(n) {
  const box = document.getElementById('toastContainer');
  const el = document.createElement('div');
  el.className = `toast toast-${n.type}`;
  el.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:4px;">
      <b style="font-size:13px;">${n.title}</b>
      <button onclick="this.parentElement.parentElement.remove()" style="background:none;border:0;color:#8ea1bc;cursor:pointer;">✕</button>
    </div>
    <div style="font-size:12px;line-height:1.4;color:#dce6f5;">${n.message}</div>
    <div style="font-size:10px;color:#8ea1bc;margin-top:4px;">${n.time} (UTC+5)</div>`;
  box.prepend(el);
  setTimeout(() => { if (el.parentElement) el.remove(); }, 14000);
}

function fireNotification(n) {
  playBeep(n.type);
  showToast(n);
  if ("Notification" in window && Notification.permission === "granted") new Notification(n.title, { body: n.message });
}

function toggleDrawer() {
  const d = document.getElementById('notifDrawer');
  d.style.display = d.style.display === 'block' ? 'none' : 'block';
}

function enableNotifications() {
  playBeep('BUY');
  if ("Notification" in window) {
    Notification.requestPermission().then(p => {
      if (p === 'granted') {
        document.getElementById('notifyBtn').innerText = "Push/Ovoz ✓";
        showToast({type:'BUY', title:'🔔 Bildirishnomalar Yoqildi!', message:'Signal va yangiliklar darhol keladi.', time:'Hozir'});
      }
    });
  }
}

async function testAlert() { await fetch('/api/test_alert', {method: 'POST'}); refreshData(); }

function renderTfButtons(activeTf) {
  document.getElementById('tfButtons').innerHTML = TF_LIST.map(tf =>
    `<button class="tf-btn ${tf === activeTf ? 'active' : ''}" onclick="setTimeframe('${tf}')">${tf.toUpperCase()}</button>`
  ).join('');
}

async function setTimeframe(tf) {
  await fetch('/api/timeframe', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({timeframe: tf}) });
  renderTfButtons(tf);
  refreshData();
}

async function refreshData() {
  try {
    const d = await (await fetch('/api/state')).json();
    renderTfButtons(d.timeframe);
    document.getElementById('statusText').innerText = `${d.status} | Yangilandi: ${d.last_update} (UTC+5)`;
    document.getElementById('livePrice').innerText = `$${Number(d.price || 0).toFixed(2)}`;
    document.getElementById('obsidianBtn').href = d.obsidian_uri;

    const dxy = d.dxy || {};
    document.getElementById('dxyPrice').innerText = dxy.price ? `${dxy.price} (${dxy.change_10bar_pct >= 0 ? '+' : ''}${dxy.change_10bar_pct}%)` : '—';
    const dxyB = document.getElementById('dxyBadge');
    dxyB.className = `badge b-${dxy.gold_impact || 'NEUTRAL'}`;
    dxyB.innerText = `XAU: ${dxy.gold_impact || 'NEUTRAL'}`;

    const u10 = d.us10y || {};
    document.getElementById('us10yPrice').innerText = u10.value ? `${u10.value}%` : '—';
    const u10B = document.getElementById('us10yBadge');
    u10B.className = `badge b-${u10.gold_impact || 'NEUTRAL'}`;
    u10B.innerText = `XAU: ${u10.gold_impact || 'NEUTRAL'}`;

    updateChart(d.candles, d.locked_signals, d.active_trade, d.timeframe, d.setup);

    const notifs = d.notifications || [];
    document.getElementById('notifCount').innerText = notifs.length;
    document.getElementById('notifDrawerList').innerHTML = notifs.map(n => `
      <div class="notif-row notif-${n.type}">
        <div style="font-weight:700;margin-bottom:2px;">${n.title}</div>
        <div style="color:#d6e1f2;">${n.message}</div>
        <div style="font-size:10px;color:var(--muted);margin-top:3px;">${n.time}</div>
      </div>`).join('') || '<div style="color:var(--muted);">Hali bildirishnoma yoʻq.</div>';
    notifs.forEach(n => {
      if (!seenNotifIds.has(n.id)) {
        seenNotifIds.add(n.id);
        if (initializedNotifs) fireNotification(n);
      }
    });
    initializedNotifs = true;

    const ob = d.orderbook || {bid_pct: 50, ask_pct: 50};
    document.getElementById('bidPct').innerText = `${ob.bid_pct}%`;
    document.getElementById('askPct').innerText = `${ob.ask_pct}%`;
    document.getElementById('bidWall').innerText = ob.bid_wall ? `$${ob.bid_wall}` : '—';
    document.getElementById('askWall').innerText = ob.ask_wall ? `$${ob.ask_wall}` : '—';
    document.getElementById('obBidBar').style.width = `${ob.bid_pct}%`;
    document.getElementById('obAskBar').style.width = `${ob.ask_pct}%`;

    if (d.setup) {
      const s = d.setup;
      document.getElementById('pocBadge').innerText = `POC Abyom: $${s.accumulation.poc_price}`;
      document.getElementById('trendPillTop').innerText = `TREND: ${s.trend.summary}`;

      const tb = document.getElementById('techBadge');
      tb.className = `badge b-${s.technical.bias}`;
      tb.innerText = `${s.technical.bias} ${s.technical.score}%`;
      document.getElementById('tTrend').innerText = s.technical.trend_summary;
      document.getElementById('tStruct').innerText = s.technical.structure_summary;
      document.getElementById('tFvg').innerText = s.technical.fvg_summary;
      document.getElementById('tImp').innerText = s.technical.impulse_summary;

      const fb = document.getElementById('fundBadge');
      fb.className = `badge b-${s.fundamental.bias}`;
      fb.innerText = `${s.fundamental.bias} ${s.fundamental.score}%`;
      document.getElementById('fDxy').innerText = s.fundamental.dxy_status;
      document.getElementById('fUs10y').innerText = s.fundamental.us10y_status;
      document.getElementById('fBank').innerText = s.fundamental.bank_status;
      document.getElementById('fMacro').innerText = s.fundamental.macro_sentiment;

      document.getElementById('fvgList').innerHTML = (s.fvg.zones || []).length
        ? s.fvg.zones.slice(0, 4).map(z => `
          <div class="zone-row zone-${z.type}">
            <div><span class="badge b-${z.type}">FVG ${z.type}</span> <b>$${z.bottom} – $${z.top}</b><div style="font-size:10.5px;color:var(--muted);margin-top:2px;">${z.status} • Hajm ${z.vol_x}x</div></div>
            <b style="color:var(--gold);">${z.quality}%</b>
          </div>`).join('')
        : '<div style="color:var(--muted);font-size:12px;">Hozircha tasdiqlangan toza FVG yoʻq.</div>';

      document.getElementById('impList').innerHTML = (s.impulse.points || []).length
        ? s.impulse.points.slice(0, 4).map(pt => `
          <div class="zone-row zone-${pt.type}">
            <div><span class="badge b-${pt.type}">IMPULS ${pt.type}</span> <b>$${pt.bottom} – $${pt.top}</b><div style="font-size:10.5px;color:var(--muted);margin-top:2px;">Kuch: ${pt.strength}x ATR • Hajm ${pt.vol_x}x</div></div>
            <b style="color:var(--cyan);">${pt.quality}%</b>
          </div>`).join('')
        : '<div style="color:var(--muted);font-size:12px;">Kuchli impuls nuqtasi kutilmoqda.</div>';

      document.getElementById('bullPct').innerText = `${s.power.bull_pct}%`;
      document.getElementById('bearPct').innerText = `${s.power.bear_pct}%`;
      document.getElementById('bullBar').style.width = `${s.power.bull_pct}%`;
      document.getElementById('bearBar').style.width = `${s.power.bear_pct}%`;
      document.getElementById('powerDom').innerText = s.power.dominance;
      document.getElementById('cvdVal').innerText = `${s.accumulation.cvd_ratio >= 0 ? '+' : ''}${s.accumulation.cvd_ratio}%`;
      document.getElementById('volExp').innerText = `${s.accumulation.vol_expansion}x`;
      document.getElementById('accText').innerText = s.accumulation.pressure_text;
      document.getElementById('trapBox').className = s.trap.warnings && s.trap.warnings.length ? 'alert-strip trap-warn' : 'alert-strip';
      document.getElementById('trapText').innerText = s.trap.status_text;

      document.getElementById('qZscore').innerText = `${s.quant.zscore >= 0 ? '+' : ''}${s.quant.zscore}`;
      document.getElementById('qReg').innerText = `${s.quant.slope} / ${s.quant.r2}`;
      document.getElementById('qCorr').innerText = `${s.quant.dxy_corr >= 0 ? '+' : ''}${s.quant.dxy_corr}`;
      document.getElementById('qEv').innerText = `${s.quant.ev_r >= 0 ? '+' : ''}${s.quant.ev_r}R`;
      document.getElementById('qKelly').innerText = `${s.quant.kelly_risk_pct}%`;
      document.getElementById('qVol').innerText = `${s.quant.vol_ratio}x`;

      document.getElementById('stratTable').innerHTML = Object.entries(s.votes).map(([k, v]) => {
        const w = d.weights[k] ? d.weights[k].toFixed(2) : '1.00';
        const st = d.stats[k] || {wins: 0, losses: 0};
        return `<tr><td><b>${k}</b></td><td><span class="badge b-${v[0]}">${v[0]}</span></td><td>${w}</td><td>${st.wins}/${st.losses}</td><td style="color:var(--muted);">${v[1]}</td></tr>`;
      }).join('');
    }

    const act = d.active_trade && d.active_trade.timeframe === d.timeframe ? d.active_trade : null;
    const sigBox = document.getElementById('sigBox'), sigWord = document.getElementById('sigWord');
    if (act) {
      sigBox.className = `sig-box sig-${act.action}`;
      sigWord.className = `sig-word c-${act.action}`;
      sigWord.innerText = `${act.action} (FAOL 🔒)`;
      document.getElementById('sigTfLabel').innerText = `MUHRLANGAN [${act.timeframe.toUpperCase()}] • ${act.time}`;
      document.getElementById('sigConf').innerText = `${act.confidence}%`;
      document.getElementById('mEntry').innerText = `$${act.entry}`;
      document.getElementById('mExtSub').innerText = `Tub/Tepa: $${act.extreme_price}`;
      document.getElementById('mSL').innerText = `$${act.sl}`;
      document.getElementById('mSlSub').innerText = `Xavf: -$${act.sl_dist}`;
      document.getElementById('mTP').innerText = `$${act.tp}`;
      document.getElementById('mTpSub').innerText = `Foyda: +$${act.tp_dist} (1:${act.rr})`;
      document.getElementById('filterReason').innerText = act.reason;
    } else if (d.setup) {
      sigBox.className = 'sig-box';
      sigWord.className = 'sig-word c-WAIT';
      sigWord.innerText = 'WAIT';
      document.getElementById('sigTfLabel').innerText = `KUZATUV [${d.timeframe.toUpperCase()}] • Tepa: $${d.setup.prior_high} | Tub: $${d.setup.prior_low}`;
      document.getElementById('sigConf').innerText = `${Math.max(d.setup.buy_pct, d.setup.sell_pct)}%`;
      document.getElementById('mEntry').innerText = `$${d.setup.entry_price}`;
      document.getElementById('mExtSub').innerText = `Tub: $${d.setup.prior_low} / Tepa: $${d.setup.prior_high}`;
      document.getElementById('mSL').innerText = '—'; document.getElementById('mSlSub').innerText = 'Kichik tor SL';
      document.getElementById('mTP').innerText = '—'; document.getElementById('mTpSub').innerText = 'Yagona katta TP';
      document.getElementById('filterReason').innerText = d.setup.block_reason;
    }

    const bi = d.bank_intel || {overall_bias:'NEUTRAL', buy_count:0, sell_count:0, banks:[]};
    const bb = document.getElementById('bankOverallBadge');
    bb.className = `badge b-${bi.overall_bias}`; bb.innerText = bi.overall_bias;
    document.getElementById('bankCounts').innerText = `BUY: ${bi.buy_count} | SELL: ${bi.sell_count}`;
    document.getElementById('bankList').innerHTML = bi.banks.length
      ? bi.banks.map(b => `<div class="news-item"><span class="badge b-${b.bias}" style="margin-right:6px;">${b.bank}: ${b.bias}</span><a href="${b.link}" target="_blank">${b.headline}</a></div>`).join('')
      : '<div style="color:var(--muted);font-size:12px;">Bank tahlillari yangilanmoqda...</div>';

    document.getElementById('calendarList').innerHTML = (d.calendar || []).slice(0, 6).map(ev => {
      const urg = ev.seconds_left <= 1800 && ev.seconds_left >= -300;
      const imp = ev.impact === 'High' ? `<span style="color:#ff6b72;font-weight:800;">● YUQORI</span>` : `<span style="color:#ffae52;font-weight:700;">● OʻRTA</span>`;
      return `<div class="cal-item cal-${ev.impact}">
        <div><div style="font-weight:700;">${ev.title}</div><div style="font-size:10.5px;color:var(--muted);">${imp} • ${ev.time_uz} (UTC+5) • Prognoz: ${ev.forecast}</div></div>
        <div class="cal-timer ${urg ? 'cal-urgent' : ''}">${ev.countdown}</div>
      </div>`;
    }).join('') || '<div style="color:var(--muted);font-size:12px;">Yaqin vaqtda muhim USD yangilik yoʻq.</div>';

    document.getElementById('lockedTable').innerHTML = (d.locked_signals || []).slice(0, 10).map(s => `
      <tr>
        <td>${s.time}</td><td><b>${s.timeframe.toUpperCase()}</b></td>
        <td><span class="badge b-${s.action}">${s.action}</span></td>
        <td><b>$${s.entry}</b></td>
        <td style="color:var(--sell);">$${s.sl} <small>(-$${s.sl_dist || '?'})</small></td>
        <td style="color:var(--buy);font-weight:700;">$${s.tp} <small>(+$${s.tp_dist || '?'} • 1:${s.rr || '?'})</small></td>
        <td><span class="badge b-${s.status}">${s.status}</span></td>
      </tr>`).join('') || '<tr><td colspan="7" style="color:var(--muted);">Aniq FVG / Impuls / Ekstremum kutilmoqda...</td></tr>';

    const allNews = [...(d.news || []), ...(d.trader_intel || []).slice(0, 4).map(t => ({...t, high_impact: false, tag: '[TREYDER]'}))];
    document.getElementById('newsList').innerHTML = allNews.slice(0, 8).map(n => {
      const tag = n.high_impact ? `<span style="color:#ff8c42;font-weight:700;margin-right:5px;">[MUHIM]</span>` : (n.tag ? `<span style="color:#38bdf8;font-weight:700;margin-right:5px;">${n.tag}</span>` : '');
      return `<div class="news-item">${tag}<a href="${n.link}" target="_blank">${n.title}</a></div>`;
    }).join('') || 'Yangiliklar yuklanmoqda...';
  } catch (e) {}
}

async function loadSettings() {
  const c = await (await fetch('/api/config')).json();
  document.getElementById('cfgVaultPath').value = c.obsidian_vault_path || '';
  document.getElementById('cfgVaultName').value = c.obsidian_vault_name || '';
  document.getElementById('cfgGeminiKey').value = c.gemini_api_key || '';
  document.getElementById('cfgMinScore').value = c.min_confluence_score || 60;
  document.getElementById('cfgRR').value = c.risk_reward_ratio || 3.5;
  document.getElementById('cfgSlCap').value = c.tight_sl_atr_cap || 1.15;
  document.getElementById('cfgNewsMin').value = c.news_alert_minutes || 15;
  document.getElementById('cfgChase').value = c.max_chase_atr || 0.65;
  document.getElementById('cfgTgToken').value = c.telegram_bot_token || '';
  document.getElementById('cfgTgChat').value = c.telegram_chat_id || '';
}

async function saveSettings() {
  const payload = {
    obsidian_vault_path: document.getElementById('cfgVaultPath').value,
    obsidian_vault_name: document.getElementById('cfgVaultName').value,
    gemini_api_key: document.getElementById('cfgGeminiKey').value,
    min_confluence_score: Number(document.getElementById('cfgMinScore').value || 60),
    risk_reward_ratio: Number(document.getElementById('cfgRR').value || 3.5),
    tight_sl_atr_cap: Number(document.getElementById('cfgSlCap').value || 1.15),
    news_alert_minutes: Number(document.getElementById('cfgNewsMin').value || 15),
    max_chase_atr: Number(document.getElementById('cfgChase').value || 0.65),
    telegram_bot_token: document.getElementById('cfgTgToken').value,
    telegram_chat_id: document.getElementById('cfgTgChat').value
  };
  await fetch('/api/config', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload) });
  showToast({type:'BUY', title:'✅ Saqlandi!', message:'Texnik, Fundamental, FVG va Obsidian sozlamalari yangilandi.', time:'Hozir'});
  refreshData();
}

loadSettings();
refreshData();
setInterval(refreshData, 2500);
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)


@app.route("/api/state")
def api_state():
    return jsonify({
        "status": STATE["status"],
        "last_update": STATE["last_update"],
        "timeframe": STATE["timeframe"],
        "price": STATE["price"],
        "candles": STATE["candles"],
        "dxy": STATE["dxy"],
        "us10y": STATE["us10y"],
        "orderbook": STATE["orderbook"],
        "bank_intel": STATE["bank_intel"],
        "trader_intel": STATE["trader_intel"],
        "setup": STATE["setup"],
        "active_trade": STATE["active_trade"],
        "news": STATE["news"],
        "calendar": STATE["calendar"],
        "notifications": STATE["notifications"][:25],
        "weights": BRAIN.weights,
        "stats": BRAIN.stats,
        "locked_signals": BRAIN.locked_signals[:20],
        "obsidian_uri": BRAIN.obsidian_uri()
    })


@app.route("/api/timeframe", methods=["POST"])
def api_timeframe():
    tf = (request.json or {}).get("timeframe", "5m")
    if tf not in SUPPORTED_TIMEFRAMES:
        return jsonify({"ok": False}), 400
    with config_lock:
        CURRENT_CONFIG["timeframe"] = tf
        save_config(CURRENT_CONFIG)
    STATE["timeframe"] = tf
    return jsonify({"ok": True, "timeframe": tf})


@app.route("/api/test_alert", methods=["POST"])
def api_test_alert():
    p = STATE["price"] or 2650.0
    sl, tp, sl_d, tp_d, rr = compute_tight_sl_large_tp("BUY", p, p - 1.2, 1.5, CURRENT_CONFIG)
    push_in_app_notification(
        "BUY",
        f"🚨 TEST SIGNAL [{STATE['timeframe'].upper()}] BUY!",
        f"KIRISH: ${p:.2f} | SL (Kichik): ${sl} (-${sl_d}) | YAGONA TP: ${tp} (+${tp_d}, 1:{rr})",
        "BUY",
        CURRENT_CONFIG
    )
    return jsonify({"ok": True})


@app.route("/api/config", methods=["GET", "POST"])
def api_config():
    if request.method == "POST":
        data = request.json or {}
        with config_lock:
            CURRENT_CONFIG.update(data)
            save_config(CURRENT_CONFIG)
        BRAIN.ensure_vault_structure()
        BRAIN.load_brain_state()
        return jsonify({"ok": True})
    return jsonify(CURRENT_CONFIG)


if __name__ == "__main__":
    BRAIN.ensure_vault_structure()
    t = threading.Thread(target=background_monitor_loop, daemon=True)
    t.start()
    print("====================================================================")
    print(" XAU/USD AI + Obsidian Brain v5.0 (FVG • IMPULS • TEXNIK & FUND)")
    print(" Panel: http://127.0.0.1:5000")
    print("====================================================================")
    app.run(host="127.0.0.1", port=5000, debug=False)
