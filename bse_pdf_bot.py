import os
import time
import re
import json
import html
import random
import hashlib
import logging
import sqlite3
import tempfile
import warnings
import urllib.parse
from collections import deque
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

warnings.filterwarnings("ignore")

from curl_cffi import requests as c_requests
import requests
import xml.etree.ElementTree as ET
import PyPDF2
from bs4 import BeautifulSoup
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance

try:
    from google import genai as genai_new
    from google.genai import types as genai_types
except ImportError:
    genai_new = None
    genai_types = None

try:
    import google.generativeai as genai_legacy
except ImportError:
    genai_legacy = None

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None

from web_publisher import fetch_existing_posts, publish_to_website

# ==========================================
# 1. CONFIGURATION & CREDENTIALS
# ==========================================
IST_TZ = timezone(timedelta(hours=5, minutes=30))

WEB_REPO = (os.getenv("WEB_REPO") or "sr9429743686/marketmunafa-web").strip('"\' ')
WEB_BRANCH = (os.getenv("WEB_BRANCH") or "main").strip('"\' ')
BLOG_BASE_URL = (
    os.getenv("SITE_BASE_URL")
    or os.getenv("BLOG_BASE_URL")
    or "https://marketmunafa.com"
).strip('"\' ').rstrip("/")

SITE_LOGO_URL = os.getenv(
    "SITE_LOGO_URL",
    f"{BLOG_BASE_URL}/logo.png",
).strip('"\' ')

AUTHOR_NAME = os.getenv("AUTHOR_NAME", "Sachin Patel").strip('"\' ')

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip('"\' ')
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip('"\' ')

RAW_GEMINI = " ".join([
    os.getenv("GEMINI_API_KEY", ""),
    os.getenv("GEMINI_API_KEYS", ""),
    os.getenv("GEMINI_API_KEY_1", ""),
    os.getenv("GEMINI_API_KEY_2", ""),
])
GEMINI_API_KEYS = list(dict.fromkeys([
    k.strip('"\' ') for k in re.split(r"[,\s;]+", RAW_GEMINI) if len(k.strip('"\' ')) > 10
]))
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip('"\' ')

GEMINI_MAX_PER_MINUTE = int(os.getenv("GEMINI_MAX_PER_MINUTE", "14"))
GEMINI_MAX_PER_DAY = int(os.getenv("GEMINI_MAX_PER_DAY", "499"))
GEMINI_STATE_FILE = ".gemini_quota_state.json"
GEMINI_MAX_TPM = 240000

OPENROUTER_KEYS = [
    k.strip('"\' ') for k in re.split(r"[,\s;]+", os.getenv("OPENROUTER_API_KEY", "")) if len(k.strip('"\' ')) > 10
]
OPENROUTER_MAX_RPM = 5
OPENROUTER_MAX_RPD = 20
RATE_WINDOW_SECONDS = 60.0

THUMBNAIL_DIR = "thumbnails"
os.makedirs(THUMBNAIL_DIR, exist_ok=True)
AUTHOR_IMAGE_CANDIDATES = [
    "1001185905_2.png",
    "author.png",
    "1001185905.png",
    "author.jpg",
    "author.jpeg",
]

APPROVED_LABELS = [
    "STOCKS RESULT",
    "MARKET NEWS",
    "IPO",
    "INTRADAY",
    "TOP 10 STOCKS",
    "DEBT FREE 10 STOCKS",
    "GOLD",
    "SILVER",
]

MIN_MARKET_CAP_CR = float(os.getenv("MIN_MARKET_CAP_CR", "500.0"))
MAX_POSTS_PER_RUN = int(os.getenv("MAX_POSTS_PER_RUN", "4"))
REQUIRED_TOTAL_SCORE = 200    # 100 Python Hard Gate + 100 Chief Editor Audit = 200/200
MAX_AUDIT_FIX_ROUNDS = 3
MIN_ENGLISH_WORDS = 460

# માત્ર Quarterly Financial Results ફીડ્સ (ઓર્ડર્સ SACHIN_NEWS.py હેન્ડલ કરે છે)
FEEDS = [
    ("result", "https://www.bseindia.com/Data/XML/FinancialResultsFeed.aspx"),
    ("result", "https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml"),
]

DB_PATH = os.getenv("DB_PATH", "marketmunafa_seen.sqlite3")
MAX_ITEMS_PER_FEED = int(os.getenv("MAX_ITEMS_PER_FEED", "100"))
MAX_SITE_POSTS_TO_SCAN = int(os.getenv("MAX_BLOG_POSTS_TO_SCAN", "500"))
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", "20"))
MAX_TEXT_CHARS = int(os.getenv("MAX_TEXT_CHARS", "20000"))
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "35"))
POST_TO_WEBSITE = os.getenv("POST_TO_WEBSITE", "true").lower() == "true"
SEND_TO_TELEGRAM = os.getenv("SEND_TO_TELEGRAM", "true").lower() == "true"

# SEBI-અસુરક્ષિત પ્રાઈસ ટાર્ગેટ, બાય-સેલ સલાહ અને AI ક્લિશે બ્લોક કરવા માટે
BANNED_AI_AND_POLICY_PHRASES = [
    "delve into", "tapestry", "in conclusion", "game-changer", "testament to",
    "ever-evolving", "rollercoaster", "pivotal moment", "underscores the importance",
    "double-edged sword", "landscape of", "in today's fast-paced", "it is worth noting",
    "all eyes are on", "only time will tell", "guaranteed return", "sure shot multibagger",
    "strong buy recommendation", "buy now", "sell now", "must buy", "should buy",
    "target price", "price target", "multibagger", "will surge", "will rally",
    "ટાર્ગેટ પ્રાઇસ", "શેર વધશે", "મલ્ટીબેગર", "ખરીદી કરો",
    "टारगेट प्राइस", "शेयर भागेगा", "मल्टीबैगर", "खरीदारी करें",
    "विकास ऑर्डर", "यह ध्यान देने योग्य है", "निष्कर्ष के तौर पर",
    "અંતમાં કહીએ તો", "એ નોંધવું મહત્વપૂર્ણ છે", "ગેરંટીડ નફો",
]

INDIC_DIGIT_TRANS = str.maketrans({
    chr(base + d): str(d)
    for base in [0x0966, 0x0AE6]
    for d in range(10)
})

THUMB_THEMES = [
    {"bg1": (10, 22, 46), "bg2": (24, 58, 108), "accent": (250, 204, 21), "accent_txt": (15, 23, 42), "badge": (16, 150, 72), "glow": (56, 189, 248), "chart": (34, 197, 94)},
    {"bg1": (8, 34, 34), "bg2": (16, 86, 80), "accent": (253, 224, 71), "accent_txt": (15, 23, 42), "badge": (234, 88, 12), "glow": (45, 212, 191), "chart": (74, 222, 128)},
    {"bg1": (26, 14, 48), "bg2": (68, 28, 118), "accent": (251, 191, 36), "accent_txt": (15, 23, 42), "badge": (225, 29, 72), "glow": (192, 132, 252), "chart": (56, 189, 248)},
    {"bg1": (20, 24, 34), "bg2": (48, 58, 82), "accent": (56, 189, 248), "accent_txt": (15, 23, 42), "badge": (22, 163, 74), "glow": (250, 204, 21), "chart": (52, 211, 153)},
    {"bg1": (36, 14, 20), "bg2": (98, 26, 40), "accent": (250, 204, 21), "accent_txt": (15, 23, 42), "badge": (14, 116, 144), "glow": (251, 146, 60), "chart": (250, 204, 21)},
    {"bg1": (12, 32, 22), "bg2": (24, 78, 52), "accent": (253, 224, 71), "accent_txt": (15, 23, 42), "badge": (37, 99, 235), "glow": (74, 222, 128), "chart": (134, 239, 172)},
]

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(message)s",
)
log = logging.getLogger("marketmunafa")


# ==========================================
# 2. GLOBAL GEMINI RATE LIMITER (14/MIN, 499/DAY) & MULTI-KEY ROTATOR
# ==========================================
class GeminiRateLimiter:
    def __init__(self, max_per_minute=14, max_per_day=499, state_file=".gemini_quota_state.json"):
        self.max_per_minute = max_per_minute
        self.max_per_day = max_per_day
        self.state_file = state_file
        self.minute_timestamps = deque()
        self.state = self._load_state()

    def _today_str(self):
        return datetime.now(IST_TZ).strftime("%Y-%m-%d")

    def _load_state(self):
        today = self._today_str()
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("date") == today:
                    return {"date": today, "count": int(data.get("count", 0))}
            except Exception:
                pass
        return {"date": today, "count": 0}

    def _save_state(self):
        try:
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(self.state, f)
        except Exception:
            pass

    def remaining_today(self):
        if self.state.get("date") != self._today_str():
            self.state = {"date": self._today_str(), "count": 0}
            self._save_state()
        return max(0, self.max_per_day - int(self.state.get("count", 0)))

    def can_call(self):
        return self.remaining_today() > 0

    def wait_and_record(self):
        if not self.can_call():
            return False

        now = time.monotonic()
        while self.minute_timestamps and (now - self.minute_timestamps[0]) >= 60.0:
            self.minute_timestamps.popleft()

        if len(self.minute_timestamps) >= self.max_per_minute:
            sleep_for = 60.0 - (now - self.minute_timestamps[0]) + 0.3
            if sleep_for > 0:
                log.info("Gemini global rate limit (%d/min) reached. Sleeping %.1fs...", self.max_per_minute, sleep_for)
                time.sleep(sleep_for)

        self.minute_timestamps.append(time.monotonic())
        self.state["count"] = int(self.state.get("count", 0)) + 1
        self._save_state()
        return True


class DailyGeminiQuotaExhausted(RuntimeError):
    pass


class MultiKeyRotator:
    def __init__(self, name, keys, max_per_min, max_per_day, max_tpm=240000, window_sec=60.0):
        self.name = name
        self.keys = [k.strip() for k in keys if k and k.strip()]
        self.max_per_min = max_per_min
        self.max_per_day = max_per_day
        self.max_tpm = max_tpm
        self.window_sec = window_sec
        self.usage_history = {i: [] for i in range(len(self.keys))}
        self.daily_count = {i: 0 for i in range(len(self.keys))}
        self.cooldown_until = {i: 0.0 for i in range(len(self.keys))}
        self.exhausted_today = set()
        self.next_idx = 0

    def acquire_key(self, estimated_tokens=6000):
        num_keys = len(self.keys)
        if num_keys == 0:
            return None, None

        for _ in range(4):
            if len(self.exhausted_today) >= num_keys:
                log.warning("All %s keys have reached daily quota (%d/day).", self.name, self.max_per_day)
                return None, None

            now = time.time()
            earliest_wait = None

            for offset in range(num_keys):
                idx = (self.next_idx + offset) % num_keys
                if idx in self.exhausted_today:
                    continue
                if self.daily_count[idx] >= self.max_per_day:
                    self.exhausted_today.add(idx)
                    continue

                cutoff = now - self.window_sec
                self.usage_history[idx] = [(t, tok) for (t, tok) in self.usage_history[idx] if t > cutoff]

                if now < self.cooldown_until[idx]:
                    w = self.cooldown_until[idx] - now
                    earliest_wait = w if earliest_wait is None else min(earliest_wait, w)
                    continue

                curr_rpm = len(self.usage_history[idx])
                curr_tpm = sum(tok for (_, tok) in self.usage_history[idx])

                if curr_rpm < self.max_per_min and (curr_tpm + estimated_tokens) <= self.max_tpm:
                    self.usage_history[idx].append((now, estimated_tokens))
                    self.daily_count[idx] += 1
                    self.next_idx = (idx + 1) % num_keys
                    log.info(
                        "Using %s Key #%d/%d | RPM: %d/%d | RPD: %d/%d",
                        self.name, idx + 1, num_keys, curr_rpm + 1, self.max_per_min,
                        self.daily_count[idx], self.max_per_day,
                    )
                    return idx, self.keys[idx]
                else:
                    w = (self.usage_history[idx][0][0] + self.window_sec) - now + 1.5
                    earliest_wait = w if earliest_wait is None else min(earliest_wait, w)

            if len(self.exhausted_today) >= num_keys:
                return None, None

            wait_sec = max(3.0, min(earliest_wait or 10.0, 35.0))
            log.info("Waiting %.1fs for %s rate-limit window...", wait_sec, self.name)
            time.sleep(wait_sec)

        return None, None

    def mark_key_rate_limited(self, idx, err_msg="", cooldown_sec=65.0):
        if idx is None:
            return
        e_low = str(err_msg).lower()
        if any(w in e_low for w in ("depleted", "daily", "per_day", "invalid", "api_key_invalid", "unauthorized", "401")):
            self.exhausted_today.add(idx)
        else:
            self.cooldown_until[idx] = time.time() + cooldown_sec


GEMINI_LIMITER = GeminiRateLimiter(
    max_per_minute=GEMINI_MAX_PER_MINUTE,
    max_per_day=GEMINI_MAX_PER_DAY,
    state_file=GEMINI_STATE_FILE,
)
GEMINI_ROTATOR = MultiKeyRotator("Gemini", GEMINI_API_KEYS, GEMINI_MAX_PER_MINUTE, GEMINI_MAX_PER_DAY, GEMINI_MAX_TPM, RATE_WINDOW_SECONDS)
OPENROUTER_ROTATOR = MultiKeyRotator("OpenRouter Backup", OPENROUTER_KEYS, OPENROUTER_MAX_RPM, OPENROUTER_MAX_RPD, 240000, RATE_WINDOW_SECONDS)


# ==========================================
# 3. GENERAL & DEDUPLICATION HELPERS
# ==========================================
STOP_WORDS_REGEX = re.compile(
    r"\b(q1|q2|q3|q4|fy\d+|fy\d{2}-\d{2}|h1|h2|9m|results|result|order|orders|contract|contracts|"
    r"consolidated|standalone|pat|net|profit|revenue|sales|income|ebitda|growth|yoy|qoq|"
    r"jumps|surges|rises|soars|falls|drops|declines|slips|reports|posts|posted|announces|declared|"
    r"bags|wins|secures|receives|received|awarded|award|worth|rs|inr|cr|crore|crores|lakh|lakhs|"
    r"analysis|update|updates|valuation|share|shares|stock|price|target|marketmunafa|"
    r"ltd|limited|india|indian|industries|industry|pvt|private|corp|corporation|company|co|"
    r"enterprises|enterprise|international|global|solutions|technologies|technology|tech|"
    r"finance|financial|services|projects|infra|infrastructure|power|energy|pharma|pharmaceuticals|"
    r"chemicals|chemical|steel|motors|motor|bank|holding|holdings|group|commercial|trading|exports)\b",
    flags=re.I,
)


def get_ist_now():
    return datetime.now(IST_TZ)


def enforce_english_digits(obj):
    if isinstance(obj, str):
        return obj.translate(INDIC_DIGIT_TRANS)
    if isinstance(obj, list):
        return [enforce_english_digits(x) for x in obj]
    if isinstance(obj, dict):
        return {k: enforce_english_digits(v) for k, v in obj.items()}
    return obj


def local_name(tag):
    return tag.rsplit("}", 1)[-1].lower()


def child_text(node, names):
    for child in list(node):
        if local_name(child.tag) in names and child.text:
            return child.text.strip()
    return ""


def is_mutual_fund_nav_spam(title, description, scripcode=""):
    t_low = (title + " " + description).lower()
    if str(scripcode).startswith("90") and len(str(scripcode)) >= 6:
        return True
    spam_phrases = (
        "nav as on", "nav as of", "current expense ratio", "monthly portfolio",
        "idcw reinvest", "direct plan - growth", "regular plan - growth",
        "municipal corporation",
    )
    return any(p in t_low for p in spam_phrases)


def clean_text(value):
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", str(value).replace("\x00", " "))).strip()


def extract_scrip_code(text):
    m = re.search(r"\b(5\d{5})\b", str(text))
    return m.group(1) if m else ""


def clean_company_core_name(raw_title):
    if not raw_title:
        return ""
    clean = html.unescape(str(raw_title))
    clean = re.sub(r"\(\d+\)", " ", clean)
    clean = clean.split("|")[0].split(":")[0].split(" - ")[0].split(" – ")[0]
    clean = re.sub(r"\b\d+(?:\.\d+)?%?\b", " ", clean)
    clean = STOP_WORDS_REGEX.sub(" ", clean)
    words = [re.sub(r"[^a-zA-Z]", "", w).lower() for w in clean.split()]
    words = [w for w in words if len(w) >= 2]
    if not words:
        fallback = re.sub(r"[^a-zA-Z0-9]", "", str(raw_title).split()[0] if str(raw_title).split() else "").lower()
        return fallback
    return "".join(words[:2])


def normalize_company_key(title, doc_type="result"):
    core = clean_company_core_name(title)
    if not core:
        return ""
    return f"{doc_type}_{core}" if doc_type else core


def extract_file_key(url):
    if not url:
        return ""
    path = urlparse(url).path.lower()
    fname = path.rsplit("/", 1)[-1].strip()
    return fname if fname.endswith((".pdf", ".xml", ".xbrl")) else ""


def classify_market_cap_label(mcap_cr):
    if mcap_cr >= 20000:
        return "Large Cap"
    if mcap_cr >= 5000:
        return "Mid Cap"
    if mcap_cr >= 500:
        return "Small Cap"
    return "Micro Cap"


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS posted (
                item_id TEXT PRIMARY KEY,
                company_key TEXT,
                scrip_key TEXT,
                file_key TEXT,
                title TEXT,
                source_url TEXT,
                posted_at TEXT
            )
        """)
        for col in ("company_key", "scrip_key", "file_key"):
            try:
                conn.execute(f"ALTER TABLE posted ADD COLUMN {col} TEXT")
            except sqlite3.OperationalError:
                pass
        conn.commit()


def was_posted_in_db(item_id, comp_key, scrip_key, file_key):
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            """SELECT 1 FROM posted WHERE item_id = ? OR (file_key != '' AND file_key = ?)
               OR (company_key != '' AND company_key = ?) OR (scrip_key != '' AND scrip_key = ?)""",
            (item_id, file_key, comp_key, scrip_key),
        ).fetchone()
        return row is not None


def mark_posted(item_id, comp_key, scrip_key, file_key, title, source_url):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO posted(item_id, company_key, scrip_key, file_key, title, source_url, posted_at) VALUES(?, ?, ?, ?, ?, ?, ?)",
            (item_id, comp_key, scrip_key, file_key, title, source_url, datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()


def get_url(url, extra_headers=None):
    profiles = ["chrome120", "chrome110", "edge101", "chrome104"]
    is_nse = "nseindia.com" in url.lower()
    last_err = None
    for attempt in range(3):
        try:
            profile = profiles[attempt % len(profiles)]
            headers = {
                "Accept": "application/json, application/rss+xml, application/xml, text/xml, application/pdf, text/html, */*",
                "Accept-Language": "en-IN,en;q=0.9",
                "Referer": "https://www.nseindia.com/" if is_nse else "https://www.bseindia.com/",
                "Origin": "https://www.nseindia.com" if is_nse else "https://www.bseindia.com",
            }
            if extra_headers:
                headers.update(extra_headers)
            response = c_requests.get(url, impersonate=profile, headers=headers, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            return response
        except Exception as exc:
            last_err = exc
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Could not fetch {url}: {last_err}")


def to_float(val):
    try:
        if val is None:
            return 0.0
        s = str(val).strip()
        if not s or s.upper() in ("N/A", "NA", "-", "NONE", "NULL"):
            return 0.0
        cleaned = re.sub(r"[^\d.-]", "", s)
        num = float(cleaned) if cleaned and cleaned not in ("-", ".", "-.") else 0.0
        return int(round(num)) if abs(num - round(num)) < 0.01 else round(num, 2)
    except Exception:
        return 0.0


def fmt_num(val):
    num = to_float(val)
    if isinstance(num, int) or float(num).is_integer():
        return f"{int(num):,}"
    return f"{num:,.2f}"


def shorten_period_label(lbl):
    s = str(lbl or "").strip()
    if not s:
        return "Current"
    m_date = re.search(r"(?:30|31|28|29)?[\s./-]*(0?3|0?6|0?9|12)[\s./-]*(20\d{2}|\d{2})\b", s)
    if m_date:
        mm = int(m_date.group(1))
        yy = m_date.group(2)
        if len(yy) == 2:
            yy = "20" + yy
        month_map = {3: "Mar", 6: "Jun", 9: "Sep", 12: "Dec"}
        return f"{month_map.get(mm, 'Sep')} {yy}"

    m_word = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s,/-]*(\d{1,2}[\s,/-]*)?(20\d{2}|\d{2})\b", s, flags=re.I)
    if m_word:
        mon = m_word.group(1).capitalize()[:3]
        yy = m_word.group(3)
        if len(yy) == 2:
            yy = "20" + yy
        return f"{mon} {yy}"
    return s[:12]


# ==========================================
# 4. CUSTOM AUTO-THUMBNAIL GENERATOR (SAFE LEFT MARGIN — NO CROPPING)
# ==========================================
def load_author_photo():
    for fname in AUTHOR_IMAGE_CANDIDATES:
        if os.path.exists(fname):
            return Image.open(fname).convert("RGBA")
    for fname in sorted(os.listdir(".")):
        if fname.lower().endswith((".png", ".jpg", ".jpeg", ".webp")) and not fname.startswith("thumb_"):
            return Image.open(fname).convert("RGBA")
    return None


def remove_white_bg_numpy(img_rgba, threshold=236):
    data = np.array(img_rgba)
    r, g, b, a = data[:, :, 0], data[:, :, 1], data[:, :, 2], data[:, :, 3]
    white_mask = (r >= threshold) & (g >= threshold) & (b >= threshold)
    data[white_mask, 3] = 0
    near_white = (~white_mask) & (r >= threshold - 20) & (g >= threshold - 20) & (b >= threshold - 20) & (a > 0)
    avg = ((r[near_white].astype(np.int32) + g[near_white].astype(np.int32) + b[near_white].astype(np.int32)) // 3)
    data[near_white, 3] = np.clip((threshold - avg) * 12, 0, 255).astype(np.uint8)
    return Image.fromarray(data)


def load_thumb_font(size, bold=True):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "arialbd.ttf",
        "arial.ttf",
    ]
    for p in candidates:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def wrap_lines_to_px(draw, text, font, max_w):
    words = text.split()
    lines, cur = [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if (bbox[2] - bbox[0]) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit_text_box(draw, text, max_w, start_sz=50, min_sz=26, max_lines=2):
    for sz in range(start_sz, min_sz - 1, -2):
        fnt = load_thumb_font(sz, bold=True)
        lines = wrap_lines_to_px(draw, text, fnt, max_w)
        if len(lines) <= max_lines and all((draw.textbbox((0, 0), l, font=fnt)[2] - draw.textbbox((0, 0), l, font=fnt)[0]) <= max_w for l in lines):
            return fnt, lines
    fnt = load_thumb_font(min_sz, bold=True)
    return fnt, wrap_lines_to_px(draw, text, fnt, max_w)[:max_lines]


def draw_subtle_market_bg(canvas, th, seed_str):
    W, H = canvas.size
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    for x in range(0, W, 64):
        odraw.line([(x, 0), (x, H)], fill=(255, 255, 255, 13), width=1)
    for y in range(0, H, 64):
        odraw.line([(0, y), (W, y)], fill=(255, 255, 255, 13), width=1)

    rng = random.Random(seed_str)
    pts = []
    base_y = 560
    for i in range(18):
        cx = 45 + i * 44
        base_y = max(210, min(585, base_y + rng.randint(-36, 20)))
        body_h = rng.randint(24, 68)
        is_green = rng.random() > 0.32
        col = (34, 197, 94, 46) if is_green else (239, 68, 68, 38)
        odraw.line([(cx, max(150, base_y - body_h // 2 - 22)), (cx, min(635, base_y + body_h // 2 + 22))], fill=col, width=3)
        odraw.rounded_rectangle([cx - 8, base_y - body_h // 2, cx + 8, base_y + body_h // 2], radius=3, fill=col)
        pts.append((cx, base_y - 18))

    if len(pts) >= 2:
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(glow).line(pts, fill=(*th["chart"], 130), width=7)
        glow = glow.filter(ImageFilter.GaussianBlur(radius=6))
        overlay = Image.alpha_composite(overlay, glow)
        ImageDraw.Draw(overlay).line(pts, fill=(*th["chart"], 195), width=3)

    return Image.alpha_composite(canvas, overlay)


def create_local_thumbnail(comp_short, thumb_headline, badge_text, cap_label, price_disp, slug_id, theme_index=0, exchange="BSE"):
    """FIX: ડાબી બાજુ 125px સેફ માર્જિન રાખ્યું છે જેથી મોબાઈલ/હોમપેજ કાર્ડમાં કોઈ અક્ષર ન કપાય."""
    W, H = 1280, 720
    th = THUMB_THEMES[theme_index % len(THUMB_THEMES)]

    canvas = Image.new("RGBA", (W, H), (*th["bg1"], 255))
    draw = ImageDraw.Draw(canvas)
    for y in range(H):
        t = y / H
        r = int(th["bg1"][0] + (th["bg2"][0] - th["bg1"][0]) * t)
        g = int(th["bg1"][1] + (th["bg2"][1] - th["bg1"][1]) * t)
        b = int(th["bg1"][2] + (th["bg2"][2] - th["bg1"][2]) * t)
        draw.line([(0, y), (W, y)], fill=(r, g, b, 255))

    canvas = draw_subtle_market_bg(canvas, th, slug_id)

    lights = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(lights)
    ldraw.ellipse([730, 30, 1310, 650], fill=(*th["glow"], 95))
    ldraw.ellipse([820, 110, 1220, 560], fill=(*th["accent"], 75))
    ldraw.ellipse([-120, -80, 780, 740], fill=(4, 10, 22, 145))
    lights = lights.filter(ImageFilter.GaussianBlur(radius=45))
    canvas = Image.alpha_composite(canvas, lights)

    author = load_author_photo()
    if author is not None:
        try:
            w_a, h_a = author.size
            corners = [author.getpixel((2, 2)), author.getpixel((w_a - 3, 2)), author.getpixel((2, h_a - 3)), author.getpixel((w_a - 3, h_a - 3))]
            if sum(1 for r, g, b, a in corners if a > 220 and r > 230 and g > 230 and b > 230) >= 2:
                author = remove_white_bg_numpy(author)
            bbox = author.getbbox()
            if bbox:
                author = author.crop(bbox)

            rgb_p = author.convert("RGB")
            rgb_p = ImageEnhance.Contrast(rgb_p).enhance(1.07)
            rgb_p = ImageEnhance.Color(rgb_p).enhance(1.06)
            rgb_p = ImageEnhance.Sharpness(rgb_p).enhance(1.16)
            author_enh = rgb_p.convert("RGBA")
            author_enh.putalpha(author.getchannel("A"))
            author = author_enh

            target_h = 590
            ratio = target_h / author.height
            target_w = int(author.width * ratio)
            if target_w > 490:
                scale = 490 / target_w
                target_w = 490
                target_h = int(target_h * scale)

            author = author.resize((target_w, target_h), Image.Resampling.LANCZOS)
            paste_x = W - target_w - 30
            paste_y = H - target_h - 44

            rim_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            rim_fill = Image.new("RGBA", author.size, (*th["accent"], 210))
            rim_fill.putalpha(author.getchannel("A"))
            rim_layer.paste(rim_fill, (paste_x - 6, paste_y - 4))
            rim_layer = rim_layer.filter(ImageFilter.GaussianBlur(radius=18))
            canvas = Image.alpha_composite(canvas, rim_layer)
            canvas.paste(author, (paste_x, paste_y), author)
        except Exception as exc:
            log.warning("Thumbnail author photo warning: %s", exc)

    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, 0, W, 9], fill=(*th["accent"], 255))

    TEXT_X = 125
    MAX_W = 585

    clean_badge = re.sub(r"[^A-Za-z0-9\s\-&|]", "", f"{badge_text} | {cap_label}").strip().upper()[:28]
    f_badge = load_thumb_font(22, bold=True)
    tb = draw.textbbox((0, 0), clean_badge, font=f_badge)
    bw = min(MAX_W, (tb[2] - tb[0]) + 48)
    draw.rounded_rectangle([TEXT_X, 52, TEXT_X + bw, 100], radius=10, fill=(*th["badge"], 255))
    draw.text((TEXT_X + 24, 62), clean_badge, font=f_badge, fill=(255, 255, 255, 255))

    clean_comp = " ".join(re.sub(r"[^\x20-\x7E&]", "", str(comp_short)).split()).upper()[:24]
    f_comp, comp_lines = fit_text_box(draw, clean_comp, MAX_W - 24, start_sz=48, min_sz=30, max_lines=2)
    y_cur = 132
    for idx, line in enumerate(comp_lines):
        lb = draw.textbbox((0, 0), line, font=f_comp)
        lw, lh = lb[2] - lb[0], lb[3] - lb[1]
        if idx == 0:
            draw.rounded_rectangle([TEXT_X - 4, y_cur - 6, TEXT_X + lw + 22, y_cur + lh + 16], radius=10, fill=(*th["accent"], 255))
            draw.text((TEXT_X + 9, y_cur), line, font=f_comp, fill=(*th["accent_txt"], 255))
            y_cur += lh + 30
        else:
            draw.text((TEXT_X + 3, y_cur + 3), line, font=f_comp, fill=(0, 0, 0, 220))
            draw.text((TEXT_X, y_cur), line, font=f_comp, fill=(255, 255, 255, 255))
            y_cur += lh + 20

    clean_hl = " ".join(re.sub(r"[^\x20-\x7E₹%+.-]", "", str(thumb_headline)).split()).upper()
    f_hl, hl_lines = fit_text_box(draw, clean_hl, MAX_W, start_sz=40, min_sz=26, max_lines=3)
    y_cur += 12
    for line in hl_lines:
        lb = draw.textbbox((0, 0), line, font=f_hl)
        lh = lb[3] - lb[1]
        draw.text((TEXT_X + 3, y_cur + 3), line, font=f_hl, fill=(0, 0, 0, 230))
        draw.text((TEXT_X, y_cur), line, font=f_hl, fill=(255, 255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0, 220))
        y_cur += lh + 18

    clean_price = re.sub(r"[^\x20-\x7E₹,.]", "", str(price_disp)).strip()
    if clean_price and "LIVE" not in clean_price.upper():
        f_sub = load_thumb_font(22, bold=True)
        sub_txt = f"PRICE: {clean_price}  |  OFFICIAL {exchange} FILING"
        draw.text((TEXT_X, min(H - 122, y_cur + 14)), sub_txt, font=f_sub, fill=(203, 213, 225, 255))

    bar_y = H - 72
    draw.rectangle([0, bar_y, W, H], fill=(10, 15, 28, 248))
    draw.rectangle([0, bar_y, W, bar_y + 4], fill=(*th["accent"], 255))

    f_brand = load_thumb_font(25, bold=True)
    f_meta = load_thumb_font(22, bold=False)
    draw.rounded_rectangle([TEXT_X, bar_y + 14, TEXT_X + 260, H - 12], radius=7, fill=(*th["accent"], 255))
    draw.text((TEXT_X + 16, bar_y + 22), "MARKET MUNAFA", font=f_brand, fill=(15, 23, 42, 255))

    date_str = get_ist_now().strftime("%d %b %Y").upper()
    draw.text((TEXT_X + 280, bar_y + 24), f"{exchange} RESULTS  •  {date_str}", font=f_meta, fill=(226, 232, 240, 255))

    filename = f"thumb_res_{slug_id}.jpg"
    out_path = os.path.join(THUMBNAIL_DIR, filename)
    canvas.convert("RGB").save(out_path, "JPEG", quality=90, optimize=True)
    log.info("Generated safe-margin thumbnail: %s", out_path)
    return out_path


# ==========================================
# 5. SCREENER FUNDAMENTALS (CONSOLIDATED PRIORITY)
# ==========================================
def _extract_quarters_from_soup(soup):
    q_data = {
        "quarters_text": "", "q_all_labels": [], "q_all_rev": [], "q_all_gp": [], "q_all_np": [],
        "q_labels": [], "q_rev": [], "q_gp": [], "q_np": [],
    }
    q_sec = soup.find("section", id="quarters")
    if not q_sec:
        return q_data

    q_lines, headers = [], []
    for row in q_sec.find_all("tr"):
        cols = [" ".join(c.get_text(" ", strip=True).split()) for c in row.find_all(["th", "td"])]
        if not cols:
            continue
        if not headers and len(cols) > 3:
            headers = cols[1:]
            q_data["q_all_labels"] = headers
            q_data["q_labels"] = headers[-5:]
            continue

        r_title = cols[0].lower().replace("+", "").strip()
        all_nums = [to_float(c_val) for c_val in cols[1:]]
        nums = all_nums[-5:]

        if r_title in ("sales", "revenue", "revenue from operations", "interest earned") and any(all_nums):
            q_data["q_all_rev"], q_data["q_rev"] = all_nums, nums
            q_lines.append(" | ".join(cols))
        elif r_title in ("operating profit", "ebitda", "financing profit") and any(all_nums):
            q_data["q_all_gp"], q_data["q_gp"] = all_nums, nums
            q_lines.append(" | ".join(cols))
        elif r_title in ("net profit", "profit after tax") and any(all_nums):
            q_data["q_all_np"], q_data["q_np"] = all_nums, nums
            q_lines.append(" | ".join(cols))

    if headers and q_lines:
        q_data["quarters_text"] = "Quarters Header: " + " | ".join(headers) + "\n" + "\n".join(q_lines)
    return q_data


def get_screener_fundamentals(comp_title, scrip_code=""):
    clean_name = re.sub(r"\(\d+\)", "", comp_title).split("-")[0].strip()
    clean_name = re.sub(r"\b(ltd|limited|india|industries|corp|corporation|pvt)\b", "", clean_name, flags=re.I).strip()
    words = [w for w in clean_name.split() if len(w) > 1]

    queries = []
    if scrip_code:
        queries.append(str(scrip_code).strip())
    if clean_name:
        queries.append(clean_name)

    info = {
        "screener_company_name": "", "nse_bse_symbol": scrip_code or "NSE/BSE", "bse_code": scrip_code or "",
        "price_str": "Live on Exchange", "price_num": 0.0,
        "high_52w": "N/A", "high_52w_num": 0.0, "low_52w": "N/A", "low_52w_num": 0.0,
        "dist_from_high": "N/A", "dist_from_low": "N/A",
        "market_cap": "N/A", "market_cap_num": 0.0, "cap_label": "Small Cap", "is_eligible_stock": False,
        "pe_ratio": "N/A", "pe_num": 0.0, "pb_ratio": "N/A",
        "industry_pe": "N/A", "ind_pe_num": 0.0, "roe": "N/A", "roce": "N/A",
        "eps": "N/A", "div_yield": "N/A", "book_value": "N/A",
        "total_debt": "₹0 Cr", "curr_debt_num": 0, "prev_debt_num": 0,
        "debt_to_equity": "0.00", "debt_to_equity_num": 0.0, "face_value": "N/A",
        "quarters_text": "", "q_all_labels": [], "q_all_rev": [], "q_all_gp": [], "q_all_np": [],
        "q_labels": [], "q_rev": [], "q_gp": [], "q_np": [],
    }

    seen_q = set()
    for q in queries:
        if not q or q.lower() in seen_q:
            continue
        seen_q.add(q.lower())
        try:
            search_url = f"https://www.screener.in/api/company/search/?q={urllib.parse.quote(q)}"
            res = c_requests.get(search_url, impersonate="chrome120", timeout=12)
            if res.status_code == 200 and isinstance(res.json(), list) and len(res.json()) > 0:
                first_hit = res.json()[0]
                hit_name = str(first_hit.get("name") or "").strip()

                if q != scrip_code and words:
                    if words[0].lower() not in hit_name.lower():
                        continue

                raw_url = str(first_hit["url"]).strip()
                base_clean_url = re.sub(r"/consolidated/?$", "/", raw_url)
                cons_url = base_clean_url.rstrip("/") + "/consolidated/"

                c_res = c_requests.get("https://www.screener.in" + cons_url, impersonate="chrome120", timeout=15)
                if c_res.status_code != 200:
                    c_res = c_requests.get("https://www.screener.in" + raw_url, impersonate="chrome120", timeout=15)
                if c_res.status_code != 200:
                    continue

                page_html = c_res.text
                if scrip_code and not re.search(rf"\b{re.escape(str(scrip_code))}\b", page_html):
                    continue

                if not info["bse_code"]:
                    m_bse = re.search(r"BSE:\s*(\d{6})", page_html, flags=re.I)
                    if m_bse:
                        info["bse_code"] = m_bse.group(1)

                soup = BeautifulSoup(c_res.content, "html.parser")
                q_extracted = _extract_quarters_from_soup(soup)

                if not any(q_extracted["q_all_rev"]) and not any(q_extracted["q_all_np"]):
                    st_res = c_requests.get("https://www.screener.in" + base_clean_url, impersonate="chrome120", timeout=15)
                    if st_res.status_code == 200:
                        st_soup = BeautifulSoup(st_res.content, "html.parser")
                        st_q = _extract_quarters_from_soup(st_soup)
                        if any(st_q["q_all_rev"]) or any(st_q["q_all_np"]):
                            soup = st_soup
                            q_extracted = st_q

                info.update(q_extracted)
                info["screener_company_name"] = hit_name

                top_ratios = soup.find("ul", id="top-ratios")
                if top_ratios:
                    for li in top_ratios.find_all("li"):
                        t = " ".join(li.get_text(" ", strip=True).split())
                        nums = [s.get_text(strip=True) for s in li.find_all("span", class_="number") if s.get_text(strip=True)]
                        num_txt = nums[0] if nums else ""

                        if "Current Price" in t and num_txt:
                            info["price_str"] = f"₹{num_txt}"
                            info["price_num"] = to_float(num_txt)
                        elif "High / Low" in t and len(nums) >= 2:
                            info["high_52w"] = f"₹{nums[0]}"
                            info["high_52w_num"] = to_float(nums[0])
                            info["low_52w"] = f"₹{nums[1]}"
                            info["low_52w_num"] = to_float(nums[1])
                        elif "Market Cap" in t and num_txt:
                            info["market_cap"] = f"₹{num_txt} Cr"
                            info["market_cap_num"] = to_float(num_txt)
                            info["cap_label"] = classify_market_cap_label(info["market_cap_num"])
                        elif ("Stock P/E" in t or t.startswith("P/E")) and num_txt:
                            info["pe_ratio"] = num_txt
                            info["pe_num"] = float(to_float(num_txt))
                        elif "Book Value" in t and num_txt:
                            info["book_value"] = f"₹{num_txt}"
                        elif "Div Yield" in t and num_txt:
                            info["div_yield"] = f"{num_txt}%"
                        elif "ROCE" in t and num_txt:
                            info["roce"] = f"{num_txt}%"
                        elif "ROE" in t and num_txt:
                            info["roe"] = f"{num_txt}%"
                        elif "Face Value" in t and num_txt:
                            info["face_value"] = num_txt
                        elif ("Debt to equity" in t or t.startswith("Debt to")) and num_txt:
                            info["debt_to_equity"] = num_txt
                            info["debt_to_equity_num"] = float(to_float(num_txt))
                        elif "Industry P/E" in t and num_txt:
                            info["industry_pe"] = num_txt
                            info["ind_pe_num"] = float(to_float(num_txt))
                        elif "EPS" in t and num_txt:
                            info["eps"] = num_txt
                        elif ("P/B" in t or "Price to book" in t) and num_txt:
                            info["pb_ratio"] = num_txt

                if info["market_cap_num"] >= MIN_MARKET_CAP_CR:
                    info["is_eligible_stock"] = True

                if info["price_num"] > 0:
                    if info["high_52w_num"] > 0:
                        diff_h = ((info["price_num"] - info["high_52w_num"]) / info["high_52w_num"]) * 100
                        info["dist_from_high"] = f"{diff_h:+.1f}% vs 52W High"
                    if info["low_52w_num"] > 0:
                        diff_l = ((info["price_num"] - info["low_52w_num"]) / info["low_52w_num"]) * 100
                        info["dist_from_low"] = f"{diff_l:+.1f}% vs 52W Low"

                borrowings, equity = None, None
                bs_sec = soup.find("section", id="balance-sheet")
                if bs_sec:
                    for row in bs_sec.find_all("tr"):
                        cols = [c.get_text(" ", strip=True).replace("+", "").replace(",", "").strip() for c in row.find_all(["td", "th"])]
                        if len(cols) >= 2:
                            r_name = cols[0].lower()
                            if "borrowings" in r_name or r_name == "debt":
                                try:
                                    borrowings = float(cols[-1])
                                    info["curr_debt_num"] = to_float(cols[-1])
                                    info["prev_debt_num"] = to_float(cols[-2]) if len(cols) >= 3 else info["curr_debt_num"]
                                    info["total_debt"] = f"₹{borrowings:,.0f} Cr"
                                except Exception:
                                    pass
                            elif "equity capital" in r_name or "share capital" in r_name or "reserves" in r_name:
                                try:
                                    equity = (equity or 0.0) + float(cols[-1])
                                except Exception:
                                    pass

                if info["debt_to_equity"] in ("N/A", "0.00") and borrowings is not None and equity and equity > 0:
                    de_calc = borrowings / equity
                    info["debt_to_equity"] = f"{de_calc:.2f}"
                    info["debt_to_equity_num"] = round(de_calc, 2)
                break
        except Exception as exc:
            log.warning("Screener lookup warning for %s: %s", q, exc)
    return info


# ==========================================
# 6. BSE & NSE RESULT FEEDS, PDF RESOLVER & 100x UNIT GUARD
# ==========================================
def fetch_bse_pdf_url_by_scrip(scrip_code):
    if not scrip_code:
        return "", ""
    ist_now = get_ist_now()
    today_str = ist_now.strftime("%Y%m%d")
    prev_str = (ist_now - timedelta(days=5)).strftime("%Y%m%d")

    for cat in ("Result", "-1"):
        api_url = (
            f"https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
            f"?pageno=1&strCat={cat}&strPrevDate={prev_str}&strScrip={scrip_code}&strSearch=P&strToDate={today_str}&strType=C&subcategory=-1"
        )
        try:
            res = get_url(api_url)
            rows = res.json().get("Table", []) if isinstance(res.json(), dict) else []
            for r in rows:
                attach = str(r.get("ATTACHMENTNAME") or "").strip()
                if attach and attach.lower().endswith(".pdf"):
                    return f"https://www.bseindia.com/xml-data/corpfiling/AttachLive/{attach}", attach
        except Exception:
            pass
    return "", ""


def fetch_bse_json_results():
    """માત્ર BSE Financial Results API (પેજ 1-3) માંથી તાજા રિઝલ્ટ્સ લાવે છે."""
    ist_now = get_ist_now()
    today_str = ist_now.strftime("%Y%m%d")
    prev_str = (ist_now - timedelta(days=2)).strftime("%Y%m%d")
    output = []
    count = 0

    for page_no in (1, 2, 3):
        api_url = (
            f"https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
            f"?pageno={page_no}&strCat=Result&strPrevDate={prev_str}&strScrip=&strSearch=P&strToDate={today_str}&strType=C&subcategory=-1"
        )
        try:
            res = get_url(api_url)
            rows = res.json().get("Table", []) if isinstance(res.json(), dict) else []
            if not rows:
                break
            for r in rows:
                comp = str(r.get("SLONGNAME") or "").strip()
                scrip = str(r.get("SCRIP_CD") or "").strip()
                sub = str(r.get("NEWSSUB") or "").strip()
                head = str(r.get("HEADLINE") or "").strip()
                more = str(r.get("MORE") or "").strip()
                subcat = str(r.get("SUBCATNAME") or "").strip()
                attach = str(r.get("ATTACHMENTNAME") or "").strip()
                news_id = str(r.get("NEWSID") or "").strip()
                title = f"{comp} ({scrip}) - {sub}" if comp else sub
                desc = " | ".join(filter(None, [subcat, head, more]))
                if not title or is_mutual_fund_nav_spam(title, desc, scrip):
                    continue
                pdf_link = f"https://www.bseindia.com/xml-data/corpfiling/AttachLive/{attach}" if attach else ""
                output.append({
                    "kind": "result",
                    "exchange": "BSE",
                    "title": html.unescape(re.sub(r"<[^>]+>", " ", title)).strip(),
                    "company_raw": comp,
                    "scrip_code": scrip,
                    "description": html.unescape(re.sub(r"<[^>]+>", " ", desc)).strip(),
                    "link": pdf_link,
                    "attachment_name": attach,
                    "guid": news_id or pdf_link or title,
                })
                count += 1
                if count >= MAX_ITEMS_PER_FEED:
                    break
            if count >= MAX_ITEMS_PER_FEED:
                break
        except Exception as exc:
            log.warning("BSE JSON API warning (Result p%d): %s", page_no, exc)
            break
    log.info("BSE JSON API (Result): %d items fetched", count)
    return output


def parse_feed(feed_url, feed_kind):
    response = get_url(feed_url)
    root = ET.fromstring(response.content)
    exchange = "NSE" if "nseindia.com" in feed_url.lower() else "BSE"
    output = []
    for node in [n for n in root.iter() if local_name(n.tag) in ("item", "entry")]:
        title = child_text(node, {"title"})
        description = child_text(node, {"description", "summary", "content", "encoded"})
        scrip = child_text(node, {"scripcode"}) or extract_scrip_code(title)
        links = []
        for n in node.iter():
            if local_name(n.tag) in ("link", "enclosure") and (n.attrib.get("href") or n.attrib.get("url")):
                links.append((n.attrib.get("href") or n.attrib.get("url")).strip())
            elif local_name(n.tag) == "link" and n.text and str(n.text).strip().startswith("http"):
                links.append(str(n.text).strip())
        if not title or is_mutual_fund_nav_spam(title, description, scrip):
            continue
        direct = [u for u in links if urlparse(u).path.lower().endswith((".pdf", ".xml", ".xbrl", ".html", ".htm"))]
        link = direct[0] if direct else (links[0] if links else "")
        clean_t = html.unescape(re.sub(r"<[^>]+>", " ", title)).strip()
        output.append({
            "kind": feed_kind,
            "exchange": exchange,
            "title": clean_t,
            "company_raw": clean_t.split("(")[0].split("-")[0].split(":")[0].strip(),
            "scrip_code": str(scrip).strip(),
            "description": html.unescape(re.sub(r"<[^>]+>", " ", description)).strip(),
            "link": urljoin(feed_url, link) if link else "",
            "guid": child_text(node, {"guid", "id"}) or link or title,
        })
        if len(output) >= MAX_ITEMS_PER_FEED:
            break
    log.info("%s RSS (%s): %d items fetched", exchange, feed_kind, len(output))
    return output


def get_document_payload(item, scrip_code=""):
    parts = [f"COMPANY TITLE: {item['title']}"]
    pdf_bytes = None
    extracted_pdf_text = ""
    if item["description"]:
        parts.append("FEED DESCRIPTION:\n" + item["description"])

    url = item.get("link") or ""
    attach_name = item.get("attachment_name") or ""

    if (not url or not urlparse(url).path.lower().endswith(".pdf")) and scrip_code:
        resolved_url, resolved_attach = fetch_bse_pdf_url_by_scrip(scrip_code)
        if resolved_url:
            url = resolved_url
            attach_name = resolved_attach
            item["link"] = resolved_url
            item["attachment_name"] = resolved_attach

    if url and urlparse(url).path.lower().endswith(".pdf"):
        try:
            try:
                response = get_url(url)
            except Exception:
                if attach_name and "AttachLive" in url:
                    url = f"https://www.bseindia.com/xml-data/corpfiling/AttachHis/{attach_name}"
                    response = get_url(url)
                    item["link"] = url
                else:
                    raise
            if response.content[:4] == b"%PDF" or "pdf" in response.headers.get("Content-Type", "").lower():
                pdf_bytes = response.content
                text_parts = []
                with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
                    tmp.write(pdf_bytes)
                    tmp.flush()
                    with open(tmp.name, "rb") as f:
                        for page in PyPDF2.PdfReader(f).pages[:MAX_PDF_PAGES]:
                            text_parts.append(page.extract_text() or "")
                extracted_pdf_text = clean_text("\n".join(text_parts))[:MAX_TEXT_CHARS]
                if extracted_pdf_text:
                    parts.append("EXTRACTED PDF TEXT:\n" + extracted_pdf_text)
        except Exception as exc:
            log.warning("Attachment download warning for %s: %s", url, exc)
    return clean_text("\n\n".join(parts))[:MAX_TEXT_CHARS], pdf_bytes, len(extracted_pdf_text)


def is_valid_result_item(item):
    td = (item["title"] + " " + item["description"]).lower()
    ignore_words = (
        "investor meet", "earning call", "earnings call", "conference call",
        "audio recording", "transcript of", "prior intimation", "newspaper publication",
        "trading window", "loss of share", "postal ballot", "scrutinizer report",
        "regulation 74(5)", "independent director", "composition of board",
        "municipal corporation", "iepf", "unclaimed dividend",
        "re-lodgement", "relodgement", "change of address", "corporate office address",
        "board meeting intimation", "intimation of board meeting", "outcome of agm",
    )
    if any(w in td for w in ignore_words):
        return False
    result_words = (
        "financial result", "unaudited financial", "audited financial",
        "quarterly result", "half year result", "annual result", "financial results",
        "standalone result", "consolidated result",
    )
    return item["kind"] == "result" or any(w in td for w in result_words)


def make_item_id(comp_key, file_key, item):
    return hashlib.sha256((file_key or comp_key or item["guid"] or item["title"]).encode("utf-8")).hexdigest()


def compute_metric_dict(curr_val, prev_val):
    """FIX: નેગેટિવથી પોઝિટિવ થતા +21712% જેવા અવાસ્તવિક આંકડાને બદલે 'Turnaround' બતાવે છે."""
    c, p = float(to_float(curr_val)), float(to_float(prev_val))
    diff = round(c - p, 2)
    diff_str = f"{'+' if diff > 0 else ''}{fmt_num(diff)} Cr"

    if p == 0:
        g_str = "N/A"
    elif p < 0 and c > 0:
        g_str = "Turnaround"
    elif p > 0 and c < 0:
        g_str = "Swing to Loss"
    elif p < 0 and c < 0:
        g_str = "Loss Reduced" if c > p else "Loss Widened"
    else:
        pct = ((c - p) / abs(p)) * 100.0
        if pct > 999.0:
            g_str = "999%+ (Low Base)"
        elif pct < -999.0:
            g_str = "-999%+"
        else:
            g_str = f"{'+' if pct > 0 else ''}{pct:.1f}%"

    return {"curr": fmt_num(c), "prev": fmt_num(p), "difference": diff_str, "growth": g_str}


def auto_fix_and_verify_units(ai_data, screener_info):
    """
    FIX (100x Lakhs-to-Crores Bug Guard):
    જો PDF ના આંકડા ₹ Lakhs માં હોય અને Gemini 100 થી ભાગવાનું ભૂલી જાય (જેમ Prabhatam Infra માં 8.89 Cr ને બદલે 888.86 Cr થયું),
    તો Screener ના પાછલા ક્વાર્ટર સાથે સરખાવીને જાતે 100 થી ભાગીને સાચા ₹ Crore કરી દે છે.
    """
    rev = ai_data.get("revenue") or {}
    gp = ai_data.get("gross_profit") or {}
    np_d = ai_data.get("net_profit") or {}

    r_c, r_p = float(to_float(rev.get("curr"))), float(to_float(rev.get("prev")))
    g_c, g_p = float(to_float(gp.get("curr"))), float(to_float(gp.get("prev")))
    n_c, n_p = float(to_float(np_d.get("curr"))), float(to_float(np_d.get("prev")))

    scr_revs = [float(x) for x in (screener_info.get("q_all_rev") or []) if float(x) > 0]
    mcap_cr = float(screener_info.get("market_cap_num") or 0)
    scale_div = 1.0

    if scr_revs and r_c > 0:
        recent_med = sorted(scr_revs[-4:])[len(scr_revs[-4:]) // 2]
        if recent_med > 0:
            ratio_100 = (r_c / 100.0) / recent_med
            ratio_10 = (r_c / 10.0) / recent_med
            if r_c > recent_med * 15.0 and 0.15 <= ratio_100 <= 5.5:
                scale_div = 100.0
                log.warning("UNIT GUARD: Auto-converted PDF figures from Lakhs to Crores (÷100): %.2f -> %.2f Cr (Screener ref: %.2f Cr)", r_c, r_c / 100.0, recent_med)
            elif r_c > recent_med * 6.0 and 0.3 <= ratio_10 <= 3.0 and "million" in str(ai_data.get("pdf_original_unit", "")).lower():
                scale_div = 10.0
                log.warning("UNIT GUARD: Auto-converted PDF figures from Millions to Crores (÷10): %.2f -> %.2f Cr", r_c, r_c / 10.0)
    elif mcap_cr > 0 and n_c > mcap_cr * 0.45 and "lakh" in str(ai_data.get("pdf_original_unit", "")).lower():
        scale_div = 100.0
        log.warning("UNIT GUARD: Single-quarter PAT (%.2f) exceeded 45%% of MCap (%.2f Cr) with Lakhs PDF. Dividing by 100.", n_c, mcap_cr)

    if scale_div > 1.0:
        r_c, r_p = round(r_c / scale_div, 2), round(r_p / scale_div, 2)
        g_c, g_p = round(g_c / scale_div, 2), round(g_p / scale_div, 2)
        n_c, n_p = round(n_c / scale_div, 2), round(n_p / scale_div, 2)

    curr_lbl = shorten_period_label(ai_data.get("curr_period_label", "Sep 2026"))
    prev_lbl = shorten_period_label(ai_data.get("prev_period_label", "Sep 2025"))
    ai_data["curr_period_label"] = curr_lbl
    ai_data["prev_period_label"] = prev_lbl

    ai_data["revenue"] = compute_metric_dict(r_c, r_p)
    ai_data["gross_profit"] = compute_metric_dict(g_c, g_p)
    ai_data["net_profit"] = compute_metric_dict(n_c, n_p)

    # Multi-quarter chart alignment (prevent mixed-scale distortion)
    q_labels = list(screener_info.get("q_labels", []))
    q_rev = list(screener_info.get("q_rev", []))
    q_gp = list(screener_info.get("q_gp", []))
    q_np = list(screener_info.get("q_np", []))

    if curr_lbl and r_c > 0:
        if not q_labels or shorten_period_label(q_labels[-1]).lower() != curr_lbl.lower():
            q_labels.append(curr_lbl)
            q_rev.append(r_c)
            q_gp.append(g_c)
            q_np.append(n_c)
        else:
            q_rev[-1] = r_c
            q_gp[-1] = g_c
            q_np[-1] = n_c

    ai_data["quarter_chart_labels"] = q_labels[-6:] if q_labels else [prev_lbl, curr_lbl]
    ai_data["quarter_chart_revenue"] = q_rev[-6:] if q_rev else [r_p, r_c]
    ai_data["quarter_chart_gross_profit"] = q_gp[-6:] if q_gp else [g_p, g_c]
    ai_data["quarter_chart_net_profit"] = q_np[-6:] if q_np else [n_p, n_c]
    ai_data["_unit_corrected"] = (scale_div > 1.0)
    return ai_data


# ==========================================
# 7. SEBI-SAFE FORWARD DATA OUTLOOK CALCULATOR (NO PRICE TARGETS)
# ==========================================
def compute_sebi_safe_result_analytics(ai_data, screener_info):
    """સંપૂર્ણપણે ફેક્ટ-બેઝ્ડ Margin, Valuation, Debt Health અને 52W Price Zone ગણતરી."""
    rev_c = float(to_float((ai_data.get("revenue") or {}).get("curr")))
    rev_p = float(to_float((ai_data.get("revenue") or {}).get("prev")))
    gp_c = float(to_float((ai_data.get("gross_profit") or {}).get("curr")))
    gp_p = float(to_float((ai_data.get("gross_profit") or {}).get("prev")))
    np_c = float(to_float((ai_data.get("net_profit") or {}).get("curr")))
    np_p = float(to_float((ai_data.get("net_profit") or {}).get("prev")))

    ebitda_m_c = round((gp_c / rev_c) * 100.0, 1) if rev_c > 0 else None
    ebitda_m_p = round((gp_p / rev_p) * 100.0, 1) if rev_p > 0 else None
    ebitda_bps = int(round((ebitda_m_c - ebitda_m_p) * 100)) if (ebitda_m_c is not None and ebitda_m_p is not None) else None

    pat_m_c = round((np_c / rev_c) * 100.0, 1) if rev_c > 0 else None
    pat_m_p = round((np_p / rev_p) * 100.0, 1) if rev_p > 0 else None

    # Debt Health Badge
    de_num = float(screener_info.get("debt_to_equity_num") or 0.0)
    if de_num <= 0.15:
        debt_en, debt_gu, debt_hi, debt_col = "Virtually Debt-Free", "લગભગ દેવામુક્ત (Debt-Free)", "लगभग कर्ज-मुक्त (Debt-Free)", "#059669"
    elif de_num <= 0.50:
        debt_en, debt_gu, debt_hi, debt_col = "Low Leverage (Healthy)", "ઓછું દેવું (મજબૂત બેલેન્સ શીટ)", "कम कर्ज (मजबूत बैलेंस शीट)", "#0284c7"
    elif de_num <= 1.00:
        debt_en, debt_gu, debt_hi, debt_col = "Moderate Debt", "મધ્યમ દેવું", "मध्यम कर्ज", "#d97706"
    else:
        debt_en, debt_gu, debt_hi, debt_col = "High Leverage (Watch Debt)", "વધુ દેવું (સાવચેતી જરૂરી)", "उच्च कर्ज (सावधानी आवश्यक)", "#dc2626"

    # Valuation vs Industry P/E
    pe_n = float(screener_info.get("pe_num") or 0.0)
    ind_n = float(screener_info.get("ind_pe_num") or 0.0)
    if pe_n > 0 and ind_n > 0:
        if pe_n < ind_n * 0.9:
            val_en = f"Stock P/E ({pe_n:.1f}x) trades below Industry P/E ({ind_n:.1f}x)"
            val_gu = f"Stock P/E ({pe_n:.1f}x) હાલ Industry P/E ({ind_n:.1f}x) કરતા નીચો છે"
            val_hi = f"Stock P/E ({pe_n:.1f}x) वर्तमान में Industry P/E ({ind_n:.1f}x) से कम है"
        elif pe_n > ind_n * 1.15:
            val_en = f"Stock P/E ({pe_n:.1f}x) trades at a premium to Industry P/E ({ind_n:.1f}x)"
            val_gu = f"Stock P/E ({pe_n:.1f}x) હાલ Industry P/E ({ind_n:.1f}x) કરતા પ્રીમિયમ પર છે"
            val_hi = f"Stock P/E ({pe_n:.1f}x) वर्तमान में Industry P/E ({ind_n:.1f}x) से प्रीमियम पर है"
        else:
            val_en = f"Stock P/E ({pe_n:.1f}x) is broadly in line with Industry P/E ({ind_n:.1f}x)"
            val_gu = f"Stock P/E ({pe_n:.1f}x) લગભગ Industry P/E ({ind_n:.1f}x) ની આસપાસ છે"
            val_hi = f"Stock P/E ({pe_n:.1f}x) लगभग Industry P/E ({ind_n:.1f}x) के आसपास है"
    else:
        val_en = f"Stock P/E: {screener_info.get('pe_ratio', 'N/A')} | ROE: {screener_info.get('roe', 'N/A')}"
        val_gu = f"Stock P/E: {screener_info.get('pe_ratio', 'N/A')} | ROE: {screener_info.get('roe', 'N/A')}"
        val_hi = f"Stock P/E: {screener_info.get('pe_ratio', 'N/A')} | ROE: {screener_info.get('roe', 'N/A')}"

    # 52W Price Zone
    cmp_v = float(screener_info.get("price_num") or 0)
    h52 = float(screener_info.get("high_52w_num") or 0)
    l52 = float(screener_info.get("low_52w_num") or 0)
    from_h = round(((h52 - cmp_v) / h52) * 100.0, 1) if (cmp_v > 0 and h52 > 0) else None
    from_l = round(((cmp_v - l52) / l52) * 100.0, 1) if (cmp_v > 0 and l52 > 0) else None

    return {
        "ebitda_m_c": ebitda_m_c, "ebitda_bps": ebitda_bps, "pat_m_c": pat_m_c, "pat_m_p": pat_m_p,
        "de_num": de_num, "debt_en": debt_en, "debt_gu": debt_gu, "debt_hi": debt_hi, "debt_col": debt_col,
        "val_en": val_en, "val_gu": val_gu, "val_hi": val_hi,
        "cmp": cmp_v, "h52": h52, "l52": l52, "from_h": from_h, "from_l": from_l,
    }


# ==========================================
# 8. AI API CALLER & 200/200 QUALITY GATE
# ==========================================
class DummyResponse:
    def __init__(self, text):
        self.text = text


def _invoke_gemini_once(active_key, model_name, prompt_text, pdf_bytes, temperature):
    if genai_new is not None and genai_types is not None:
        client = genai_new.Client(api_key=active_key)
        contents = prompt_text
        if pdf_bytes and len(pdf_bytes) < 19 * 1024 * 1024:
            contents = [
                prompt_text,
                genai_types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
            ]
        return client.models.generate_content(
            model=model_name,
            contents=contents,
            config=genai_types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=temperature,
            ),
        )

    if genai_legacy is not None:
        genai_legacy.configure(api_key=active_key)
        model = genai_legacy.GenerativeModel(
            model_name,
            generation_config={"temperature": temperature, "response_mime_type": "application/json"},
        )
        if pdf_bytes and len(pdf_bytes) < 19 * 1024 * 1024:
            return model.generate_content([prompt_text, {"mime_type": "application/pdf", "data": pdf_bytes}])
        return model.generate_content(prompt_text)

    raise RuntimeError("Neither google-genai nor google-generativeai is installed.")


def call_ai_api(prompt_text, pdf_bytes=None, require_pdf_vision=False, temperature=0.25):
    est_tokens = max(3000, int(len(prompt_text) / 3.5) + (4000 if pdf_bytes else 0))

    if GEMINI_API_KEYS:
        if not GEMINI_LIMITER.wait_and_record():
            raise DailyGeminiQuotaExhausted(
                f"Daily Gemini limit ({GEMINI_MAX_PER_DAY}/day) reached for {GEMINI_LIMITER._today_str()}."
            )

        gemini_models = list(dict.fromkeys([m for m in [GEMINI_MODEL, "gemini-3.5-flash-lite"] if m]))

        for attempt_round in range(2):
            for _ in range(len(GEMINI_ROTATOR.keys)):
                key_idx, active_key = GEMINI_ROTATOR.acquire_key(estimated_tokens=est_tokens)
                if active_key is None:
                    break

                key_error = False
                for m_name in gemini_models:
                    try:
                        resp = _invoke_gemini_once(active_key, m_name, prompt_text, pdf_bytes, temperature)
                        if resp and getattr(resp, "text", None):
                            return resp
                    except Exception as exc:
                        err_str = str(exc).lower()
                        log.warning("Gemini error (%s): %s", m_name, str(exc)[:140])
                        if any(w in err_str for w in ("429", "quota", "rate", "depleted", "exhausted", "invalid", "400", "403")):
                            GEMINI_ROTATOR.mark_key_rate_limited(key_idx, str(exc), 45.0)
                            key_error = True
                            break
                if not key_error:
                    break
            if attempt_round == 0:
                time.sleep(10)

    if not require_pdf_vision and OpenAI is not None and OPENROUTER_KEYS:
        or_models = ["google/gemini-2.5-flash", "google/gemma-3-27b-it:free"]
        for _ in range(len(OPENROUTER_ROTATOR.keys)):
            or_idx, or_key = OPENROUTER_ROTATOR.acquire_key(estimated_tokens=est_tokens)
            if or_key is None:
                break
            for or_model in or_models:
                try:
                    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=or_key)
                    completion = client.chat.completions.create(
                        model=or_model,
                        messages=[{"role": "user", "content": prompt_text}],
                        temperature=temperature,
                        max_tokens=4096,
                    )
                    txt = completion.choices[0].message.content
                    if txt and "{" in txt:
                        return DummyResponse(txt)
                except Exception as exc:
                    err_s = str(exc).lower()
                    if any(w in err_s for w in ("401", "402", "403", "429", "rate", "quota", "credits", "invalid")):
                        OPENROUTER_ROTATOR.mark_key_rate_limited(or_idx, str(exc), 65.0)
                        break
                    continue
    return None


def parse_json_safely(raw_text):
    if not raw_text:
        return None
    s = re.sub(r"^```json\s*|\s*```$", "", raw_text.strip(), flags=re.I).strip()
    m = re.search(r"\{.*\}", s, flags=re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def script_stats(text, unicode_range):
    plain = re.sub(r"<[^>]+>", " ", str(text or ""))
    target_chars = len(re.findall(f"[{unicode_range}]", plain))
    latin_chars = len(re.findall(r"[A-Za-z]", plain))
    total = target_chars + latin_chars
    return target_chars, (target_chars / total if total > 0 else 0.0)


def find_copyright_overlaps(source_text, draft_text, ngram_size=12):
    if not source_text or len(source_text) < 200:
        return []
    src_w = re.findall(r"[a-z0-9]+", source_text.lower())
    drf_w = re.findall(r"[a-z0-9]+", draft_text.lower())
    if len(src_w) < ngram_size or len(drf_w) < ngram_size:
        return []
    src_grams = {" ".join(src_w[i:i + ngram_size]) for i in range(len(src_w) - ngram_size + 1)}
    matches = []
    for i in range(len(drf_w) - ngram_size + 1):
        gram = " ".join(drf_w[i:i + ngram_size])
        if gram in src_grams and gram not in matches:
            if any(legal in gram for legal in ("regulation 30", "regulation 33", "sebi listing obligations", "disclosure requirements")):
                continue
            matches.append(gram)
            if len(matches) >= 5:
                break
    return matches


def flatten_lang_pack(pack):
    parts = [str(pack.get("lead", ""))]
    parts.extend(str(x) for x in (pack.get("highlights") or []))
    parts.extend(str(x) for x in (pack.get("hooks") or []))
    parts.extend(str(x) for x in (pack.get("outlook_triggers") or []))
    parts.extend(str(x) for x in (pack.get("outlook_risks") or []))
    for sec in (pack.get("sections") or []):
        parts.append(str(sec.get("heading", "")))
        parts.append(str(sec.get("body", "")))
    for fq in (pack.get("faqs") or []):
        parts.append(str(fq.get("q", "")))
        parts.append(str(fq.get("a", "")))
    return " ".join(parts)


def run_hard_python_gate(bundle, source_text, screener_info):
    failures = []
    packs = bundle.get("lang_packs") or {}

    en_pack = packs.get("en") or {}
    en_flat = flatten_lang_pack(en_pack)
    en_words = len(re.findall(r"[A-Za-z0-9]+", en_flat))
    if en_words < MIN_ENGLISH_WORDS:
        failures.append(f"English article too short ({en_words} words; minimum {MIN_ENGLISH_WORDS} required).")
    if len(en_pack.get("sections") or []) < 3:
        failures.append("English pack must have 3 complete analysis sections.")
    if len(en_pack.get("faqs") or []) < 3:
        failures.append("English pack must have at least 3 FAQs.")
    if re.search(r"[\u0900-\u0D7F]", en_flat):
        failures.append("English pack contains non-English Indic characters.")

    gu_pack = packs.get("gu") or {}
    gu_lead_c, gu_lead_r = script_stats(gu_pack.get("lead", ""), r"\u0A80-\u0AFF")
    if gu_lead_c < 35 or gu_lead_r < 0.35:
        failures.append(f"Gujarati lead is not in natural Gujarati script (gu_chars={gu_lead_c}, ratio={gu_lead_r:.2f}).")
    for idx, item in enumerate((gu_pack.get("highlights") or [])[:4], 1):
        c, r = script_stats(item, r"\u0A80-\u0AFF")
        if c < 14 or r < 0.25:
            failures.append(f"Gujarati highlight #{idx} leaked into English.")
    gu_all_c, gu_all_r = script_stats(flatten_lang_pack(gu_pack), r"\u0A80-\u0AFF")
    if gu_all_c < 900 or gu_all_r < 0.45:
        failures.append(f"Gujarati full article too short or too much English (gu_chars={gu_all_c}, ratio={gu_all_r:.2f}).")
    if script_stats(bundle.get("gujarati_summary", ""), r"\u0A80-\u0AFF")[0] < 30:
        failures.append("gujarati_summary must be written in natural Gujarati script.")

    hi_pack = packs.get("hi") or {}
    hi_lead_c, hi_lead_r = script_stats(hi_pack.get("lead", ""), r"\u0900-\u097F")
    if hi_lead_c < 35 or hi_lead_r < 0.35:
        failures.append(f"Hindi lead is not in natural Devanagari Hindi script (hi_chars={hi_lead_c}, ratio={hi_lead_r:.2f}).")
    for idx, item in enumerate((hi_pack.get("highlights") or [])[:4], 1):
        c, r = script_stats(item, r"\u0900-\u097F")
        if c < 14 or r < 0.25:
            failures.append(f"Hindi highlight #{idx} leaked into English.")
    hi_all_c, hi_all_r = script_stats(flatten_lang_pack(hi_pack), r"\u0900-\u097F")
    if hi_all_c < 900 or hi_all_r < 0.45:
        failures.append(f"Hindi full article too short or too much English (hi_chars={hi_all_c}, ratio={hi_all_r:.2f}).")

    all_combined = " ".join([en_flat, flatten_lang_pack(gu_pack), flatten_lang_pack(hi_pack), str(bundle.get("seo_title", ""))])
    if "**" in all_combined or "##" in all_combined:
        failures.append("Raw markdown (** or ##) found in text. Remove all markdown symbols.")
    low_combined = all_combined.lower()
    banned_hits = [p for p in BANNED_AI_AND_POLICY_PHRASES if p in low_combined]
    if banned_hits:
        failures.append(f"SEBI-unsafe or robotic AI phrases found: {banned_hits}. Remove completely.")

    overlaps = find_copyright_overlaps(source_text, en_flat, ngram_size=12)
    if overlaps:
        failures.append(f"Copyright overlap (12+ words matched source): {overlaps[:3]}.")

    seo_t = str(bundle.get("seo_title", "")).strip()
    if len(seo_t) < 40 or len(seo_t) > 90:
        failures.append(f"seo_title length ({len(seo_t)}) should be 45-82 chars.")
    th_hl = str(bundle.get("thumb_headline", "")).strip()
    if not th_hl or len(th_hl.split()) > 8:
        failures.append("thumb_headline must be a crisp 3-7 word English headline for the thumbnail.")

    # આંકડાનું અંતિમ સેનિટી ચેક (Lakhs-vs-Crores 100x ભૂલ રોકવા)
    r_c = float(to_float((bundle.get("revenue") or {}).get("curr")))
    n_c = float(to_float((bundle.get("net_profit") or {}).get("curr")))
    mcap_cr = float(screener_info.get("market_cap_num") or 0)
    if r_c == 0 and n_c == 0:
        failures.append("Result figures (Revenue and PAT) cannot both be zero.")
    if mcap_cr > 0 and n_c > mcap_cr * 0.45:
        failures.append(f"CRITICAL UNIT ERROR: Single-quarter PAT (₹{n_c} Cr) exceeds 45% of Market Cap (₹{mcap_cr} Cr). Verify PDF unit (Lakhs ÷ 100 = Crores) and fix ALL figures in text & JSON!")

    py_score = 100 if not failures else max(0, 100 - len(failures) * 15)
    return py_score, failures


def step1_draft_organic_english(company_title, scrip_code, source_text, pdf_bytes, screener_info, pdf_text_len, exchange="BSE"):
    c_clean = screener_info.get("screener_company_name") or re.sub(r"\(\d+\)", "", company_title).split("-")[0].strip()
    ist_today = get_ist_now().strftime("%B %d, %Y")
    scr_q_ref = screener_info.get("quarters_text") or "No Screener historical quarters available"

    prompt = f"""
You are a senior Indian Chartered Accountant and business journalist (writing in the calm, authoritative, natural human voice of Mint or Business Standard) for 'Market Munafa'.
Inspect EVERY PAGE of the attached official {exchange} Financial Results PDF for {c_clean} ({exchange}{': ' + scrip_code if scrip_code else ''}).

CRITICAL UNIT CONVERSION RULE (ZERO 100x ERRORS):
- FIRST check the table header unit in the PDF (e.g., "Rs. in Lakhs", "Rs. in Millions", "Rs. in Thousands", or "Rs. in Crores").
- Cross-check your extracted Crores figure against Screener's historical quarterly scale below!
  SCREENER HISTORICAL QUARTERS (IN ₹ CRORES — USE FOR SCALE VERIFICATION):
  {scr_q_ref}
- CONVERT STRICTLY INTO ₹ CRORES:
  • If PDF says "Lakhs" -> DIVIDE BY 100 (e.g., 888.86 Lakhs = 8.89 Cr, NEVER 888.86 Cr!)
  • If PDF says "Millions" -> DIVIDE BY 10
  • If PDF says "Thousands" -> DIVIDE BY 10,000
- Pick the 3-Month Quarter Ended columns: latest quarter (`curr_period_label`, e.g., "Sep 2026") vs same quarter last year (`prev_period_label`, e.g., "Sep 2025"). Prefer Consolidated over Standalone.

STRICT JOURNALISTIC, SEBI-NEUTRAL & GOOGLE NEWS RULES:
1. HUMAN ORGANIC WRITING: Direct, specific, natural prose. Zero clickbait, zero robotic clichés, zero markdown (** or ##).
2. STRICT SEBI COMPLIANCE: NEVER give price targets, stock-price predictions ("stock will rally/surge"), multibagger claims, or Buy/Sell/Hold advice.
3. SEBI-SAFE FORWARD BUSINESS OUTLOOK: Include 2 factual `outlook_triggers` (revenue/margin/order-book/debt drivers to track in upcoming quarters) and 2 factual `outlook_risks` (cost pressure, leverage/D/E ratio, valuation premium, or working-capital checkpoints).
4. QUALITY FILTER: Set `"skip_stock": false` ONLY IF the PDF shows strong, material performance (positive YoY PAT growth >= 5%, turnaround to profit, or revenue growth >= 15%). Otherwise set `"skip_stock": true`.
5. ZERO COPYRIGHT OVERLAP: Never copy sentences verbatim from the PDF.

Company: {c_clean} | Exchange: {exchange} | Category: {screener_info['cap_label']}
Verified Screener Data:
- Share Price: {screener_info['price_str']} | 52W High: {screener_info['high_52w']} ({screener_info['dist_from_high']}) | 52W Low: {screener_info['low_52w']} ({screener_info['dist_from_low']})
- Market Cap: {screener_info['market_cap']} | Stock P/E: {screener_info['pe_ratio']} | Industry P/E: {screener_info['industry_pe']} | P/B: {screener_info['pb_ratio']}
- ROE: {screener_info['roe']} | ROCE: {screener_info['roce']} | EPS (TTM): {screener_info['eps']} | Book Value: {screener_info['book_value']}
- Total Debt: {screener_info['total_debt']} | Debt-to-Equity: {screener_info['debt_to_equity']} | Div Yield: {screener_info['div_yield']} | FV: {screener_info['face_value']}

Return ONLY valid JSON:
{{
  "pdf_table_verified": true,
  "pdf_original_unit": "Lakhs or Crores or Millions or Thousands",
  "skip_stock": false,
  "seo_title": "Keyword-first 55-78 char factual English Google News headline starting with '{c_clean}' with exact ₹ Cr figure",
  "meta_description": "140-152 char crisp English meta summary with exact ₹ Cr figure and debt ratio",
  "company_short_name": "Clean short brand name <= 20 chars (e.g., '{c_clean[:20]}')",
  "thumb_headline": "Factual 3-6 word English headline for thumbnail (e.g., 'PAT UP 42% YoY | REV ₹410 Cr')",
  "thumb_badge": "2-word neutral badge e.g. 'Q2 RESULTS'",
  "result_date": "{ist_today}",
  "price_display": "{screener_info['price_str']}",
  "quarter_label": "Q2 FY27",
  "curr_period_label": "Sep 2026",
  "prev_period_label": "Sep 2025",
  "result_type": "Consolidated",
  "revenue": {{"curr": "0", "prev": "0", "growth": "0%", "difference": "0 Cr"}},
  "gross_profit": {{"curr": "0", "prev": "0", "growth": "0%", "difference": "0 Cr"}},
  "net_profit": {{"curr": "0", "prev": "0", "growth": "0%", "difference": "0 Cr"}},
  "debt_comparison": {{"curr": "{screener_info['curr_debt_num']}", "prev": "{screener_info['prev_debt_num']}"}},
  "fundamental_impact_note": "1-2 calm factual sentences on balance-sheet and earnings data without investment advice.",
  "market_position_note": "1-2 factual sentences noting trading level relative to 52W High ({screener_info['high_52w']}) and Low ({screener_info['low_52w']}).",
  "en_pack": {{
    "lead": "60-75 word crisp news lead summarizing exact ₹ Cr PDF numbers, share price ({screener_info['price_str']}), ROE ({screener_info['roe']}), and debt ratio.",
    "highlights": [
      "Exact verified Revenue & PAT YoY figures (in ₹ Cr).",
      "52-Week range ({screener_info['high_52w']} / {screener_info['low_52w']}) vs Current Price ({screener_info['price_str']}).",
      "Balance sheet: Total Debt ({screener_info['total_debt']}) and Debt-to-Equity ({screener_info['debt_to_equity']}).",
      "Valuation: Stock P/E ({screener_info['pe_ratio']}) vs Industry P/E ({screener_info['industry_pe']}) and ROE ({screener_info['roe']})."
    ],
    "hooks": [
      "Crisp factual point 1 with exact ₹ Cr revenue/profit figure.",
      "Crisp factual point 2 on operating margin / EBITDA performance.",
      "Crisp factual point 3 on Debt-to-Equity ({screener_info['debt_to_equity']}) and ROE ({screener_info['roe']}).",
      "Crisp factual point 4 comparing valuation metrics with sector peers."
    ],
    "outlook_triggers": [
      "SEBI-safe forward business/margin/demand driver 1 to track in coming quarters.",
      "SEBI-safe operational/balance-sheet strength 2."
    ],
    "outlook_risks": [
      "Key margin, raw-material cost, or debt-servicing risk 1 to monitor.",
      "Valuation or earnings sustainability checkpoint 2."
    ],
    "sections": [
      {{"heading": "{c_clean} {exchange} Filing Breakdown: Revenue, EBITDA & PAT", "body": "150-175 words of organic financial reporting explaining exact verified ₹ Cr PDF numbers and margin movement."}},
      {{"heading": "Valuation Check, 52-Week Position & Balance Sheet", "body": "150-175 words objectively comparing Stock P/E ({screener_info['pe_ratio']}), Industry P/E ({screener_info['industry_pe']}), Book Value ({screener_info['book_value']}), ROE ({screener_info['roe']}), and Total Debt ({screener_info['total_debt']})."}},
      {{"heading": "Business Outlook: Key Operational Factors to Track Ahead", "body": "120-150 words on execution milestones, margin stability, and working capital discipline strictly neutrally without buy/sell advice."}}
    ],
    "faqs": [
      {{"q": "What did {c_clean} report in its latest {exchange} quarterly results?", "a": "Direct 2-sentence factual answer with exact verified ₹ Cr PDF numbers."}},
      {{"q": "What is the debt-to-equity ratio and total debt of {c_clean}?", "a": "Direct factual answer citing Total Debt ({screener_info['total_debt']}) and Debt-to-Equity ({screener_info['debt_to_equity']})."}},
      {{"q": "How is {c_clean} valued compared to its industry peers?", "a": "Direct factual answer comparing Stock P/E ({screener_info['pe_ratio']}), Industry P/E ({screener_info['industry_pe']}), and ROE ({screener_info['roe']})."}}
    ]
  }}
}}

Supplementary Extracted Filing Text:
{source_text[:MAX_TEXT_CHARS]}
"""
    require_vision = (pdf_bytes is not None and pdf_text_len < 400)
    resp = call_ai_api(prompt, pdf_bytes=pdf_bytes, require_pdf_vision=require_vision, temperature=0.2)
    parsed = parse_json_safely(getattr(resp, "text", ""))
    if not parsed:
        return None
    return auto_fix_and_verify_units(parsed, screener_info)


def step2_write_native_indic_pack(en_pack, comp_name, lang_code, lang_name):
    style = (
        "Divya Bhaskar Business / Gujarat Samachar Business (natural everyday Gujarati used by Gujarati investors today, never textbook or translated-sounding)"
        if lang_code == "gu"
        else "Mint Hindi / Economic Times Hindi (natural contemporary Hindi used by Indian investors today, never robotic translations)"
    )
    extra_keys = (
        ',\n  "gujarati_summary": "3 natural neutral Gujarati sentences for Telegram alert summarizing exact ₹ Cr figures",\n  "gujarati_balance_view": "2 natural neutral Gujarati sentences on Debt-to-Equity, P/E, and ROE factually without investment advice"'
        if lang_code == "gu"
        else ""
    )

    prompt = f"""
You are a veteran native {lang_name} stock market journalist writing in the crisp, neutral newspaper style of {style}.
Rewrite the verified English quarterly result report, forward business outlook (triggers & risks), and FAQs below into 100% authentic, natural, fluent {lang_name}.

NON-NEGOTIABLE RULES:
1. WRITE EVERY SINGLE SENTENCE IN {lang_name} SCRIPT: `lead`, EVERY item in `highlights`, `hooks`, `outlook_triggers`, `outlook_risks`, EVERY section `heading` & `body`, and EVERY FAQ `q` & `a` MUST be in natural {lang_name} script.
2. KEEP ENGLISH DIGITS (0-9) & COMPANY/STOCK NAMES ONLY:
   - Keep ALL numbers in English digits (`0-9`, e.g., `₹450 Cr`, `+24.5%`, `Q2 FY27`, `52W`).
   - Keep company/stock names and standard market acronyms in English (`{comp_name}`, `BSE`, `NSE`, `SEBI`, `PAT`, `EBITDA`, `ROE`, `P/E`, `EPS`, `YoY`).
3. STRICT SEBI NEUTRALITY: Do not add price targets, buy/sell advice, or speculative stock predictions. Zero markdown (`**`, `##`).

VERIFIED ENGLISH REPORT:
{json.dumps(en_pack, ensure_ascii=False)}

Return ONLY valid JSON:
{{
  "pack": {{
    "lead": "Natural {lang_name} lead paragraph",
    "highlights": ["Highlight 1", "Highlight 2", "Highlight 3", "Highlight 4"],
    "hooks": ["Point 1", "Point 2", "Point 3", "Point 4"],
    "outlook_triggers": ["Natural {lang_name} growth driver 1", "Driver 2"],
    "outlook_risks": ["Natural {lang_name} risk checkpoint 1", "Risk 2"],
    "sections": [
      {{"heading": "Heading 1", "body": "Full natural {lang_name} paragraph"}},
      {{"heading": "Heading 2", "body": "Full natural {lang_name} paragraph"}},
      {{"heading": "Heading 3", "body": "Full natural {lang_name} paragraph"}}
    ],
    "faqs": [
      {{"q": "Question 1?", "a": "Answer 1"}},
      {{"q": "Question 2?", "a": "Answer 2"}},
      {{"q": "Question 3?", "a": "Answer 3"}}
    ]
  }}{extra_keys}
}}
"""
    resp = call_ai_api(prompt, pdf_bytes=None, require_pdf_vision=False, temperature=0.3)
    parsed = parse_json_safely(getattr(resp, "text", ""))
    return enforce_english_digits(parsed) if parsed else None


def step3_chief_editor_audit_and_fix(bundle, source_text, screener_info, py_failures, exchange="BSE"):
    alerts = (
        "CRITICAL HARD ERRORS FROM PYTHON GATE (MUST FIX 100% OF THESE):\n- " + "\n- ".join(py_failures)
        if py_failures else "Automated Python Gate passed 100/100! Perform final strict factual, unit-conversion (₹ Crores), SEBI-neutrality, and readability audit."
    )
    unit_note = ""
    if bundle.get("_unit_corrected"):
        unit_note = (
            f"\nIMPORTANT: Python Unit Guard corrected PDF Lakhs figures into ₹ Crores: "
            f"Revenue=₹{bundle['revenue']['curr']} Cr (prev ₹{bundle['revenue']['prev']} Cr), "
            f"EBITDA=₹{bundle['gross_profit']['curr']} Cr, PAT=₹{bundle['net_profit']['curr']} Cr. "
            f"ENSURE seo_title, thumb_headline, meta_description, and ALL 3 language texts use ONLY these exact ₹ Crore numbers!\n"
        )

    prompt = f"""
You are the Ruthless Chief Editor, Chartered Accountant, and Google News SEO Auditor for 'Market Munafa'.
Deeply inspect this complete trilingual financial report JSON against the Official {exchange} Filing Text and Verified Screener Ratios, and FIX EVERY SINGLE ISSUE.

{alerts}
{unit_note}

MANDATORY 100-POINT AUDIT CHECKLIST:
1. FACT & UNIT ACCURACY (₹ CRORES ONLY): Ensure Revenue (₹{bundle['revenue']['curr']} Cr), EBITDA (₹{bundle['gross_profit']['curr']} Cr), PAT (₹{bundle['net_profit']['curr']} Cr), Share Price ({screener_info['price_str']}), P/E ({screener_info['pe_ratio']}), ROE ({screener_info['roe']}), and Debt-to-Equity ({screener_info['debt_to_equity']}) match 100% across `seo_title`, `thumb_headline`, and all 3 languages.
2. NATURAL HUMAN JOURNALISM: Remove stiff phrasing, AI clichés, or robotic Gujarati/Hindi.
3. STRICT SCRIPT PURITY: `lang_packs.gu` in Gujarati script, `lang_packs.hi` in Devanagari Hindi script, `lang_packs.en` in crisp Indian English (>= 460 words).
4. STRICT SEBI & ADSENSE SAFETY: Zero buy/sell/hold advice, zero price targets, zero multibagger/will-surge claims, zero markdown (`**` or `##`).
5. HONEST SCORING: Give `"editor_score": 100` ONLY IF every single criterion is genuinely 100% flawless AFTER your fixes.

OFFICIAL {exchange} FILING EXCERPT:
{source_text[:6500]}

CURRENT REPORT BUNDLE TO AUDIT & FIX:
{json.dumps({k: v for k, v in bundle.items() if not k.startswith('_')}, ensure_ascii=False)}

Return ONLY valid JSON containing ALL original keys of the bundle PLUS `"editor_score"` (int 0-100) and `"issues_found"` (list of strings).
"""
    resp = call_ai_api(prompt, pdf_bytes=None, require_pdf_vision=False, temperature=0.1)
    parsed = parse_json_safely(getattr(resp, "text", ""))
    return enforce_english_digits(parsed) if parsed else None


def generate_and_verify_200_of_200(company_title, scrip_code, source_text, pdf_bytes, screener_info, pdf_text_len, exchange="BSE"):
    log.info("Step 1/3: Reading official %s PDF & drafting organic English report for %s...", exchange, company_title)
    en_base = step1_draft_organic_english(company_title, scrip_code, source_text, pdf_bytes, screener_info, pdf_text_len, exchange=exchange)
    if not en_base or en_base.get("pdf_table_verified") is False or en_base.get("skip_stock") is True:
        log.info("Skipping stock (weak result / unverified PDF table): %s", company_title)
        return None

    r_curr = to_float((en_base.get("revenue") or {}).get("curr"))
    np_curr = to_float((en_base.get("net_profit") or {}).get("curr"))
    curr_p = str(en_base.get("curr_period_label", "")).lower()
    if (r_curr == 0 and np_curr == 0) or any(old_q in curr_p for old_q in ("jun 2026", "mar 2026", "dec 2025")):
        log.warning("Skipping result due to old period (%s) or zero figures: %s", curr_p, company_title)
        return None

    comp_name = str(en_base.get("company_short_name") or screener_info.get("screener_company_name") or company_title).strip()
    en_pack = en_base.pop("en_pack", {})
    time.sleep(2)

    log.info("Step 2/3: Writing native Gujarati editorial report for %s...", comp_name)
    gu_res = step2_write_native_indic_pack(en_pack, comp_name, "gu", "Gujarati")
    if not gu_res or not gu_res.get("pack"):
        log.warning("Native Gujarati generation failed for %s. Rejecting post.", comp_name)
        return None
    time.sleep(2)

    log.info("Step 3/3: Writing native Hindi editorial report for %s...", comp_name)
    hi_res = step2_write_native_indic_pack(en_pack, comp_name, "hi", "Hindi")
    if not hi_res or not hi_res.get("pack"):
        log.warning("Native Hindi generation failed for %s. Rejecting post.", comp_name)
        return None
    time.sleep(2)

    bundle = dict(en_base)
    bundle["lang_packs"] = {"en": en_pack, "gu": gu_res["pack"], "hi": hi_res["pack"]}
    bundle["gujarati_summary"] = gu_res.get("gujarati_summary", "")
    bundle["gujarati_balance_view"] = gu_res.get("gujarati_balance_view", "")
    bundle = enforce_english_digits(bundle)

    for rnd in range(1, MAX_AUDIT_FIX_ROUNDS + 1):
        pre_py_score, pre_py_failures = run_hard_python_gate(bundle, source_text, screener_info)
        log.info("Audit Round %d/%d | Pre-Fix Python Gate: %d/100 | Failures: %d", rnd, MAX_AUDIT_FIX_ROUNDS, pre_py_score, len(pre_py_failures))

        audited = step3_chief_editor_audit_and_fix(bundle, source_text, screener_info, pre_py_failures, exchange=exchange)
        if not audited:
            log.warning("Audit Round %d returned invalid JSON; retrying...", rnd)
            time.sleep(2)
            continue

        audited = auto_fix_and_verify_units(audited, screener_info)
        editor_score = int(audited.get("editor_score", 0))
        issues = audited.get("issues_found") or []

        post_py_score, post_py_failures = run_hard_python_gate(audited, source_text, screener_info)
        total_score = post_py_score + editor_score
        log.info("Round %d Score -> Python: %d/100 + Editor: %d/100 = %d/200", rnd, post_py_score, editor_score, total_score)
        if post_py_failures:
            log.info("   Remaining Python Gate Errors: %s", post_py_failures[:3])
        if issues:
            log.info("   Editor Notes: %s", issues[:3])

        if total_score >= REQUIRED_TOTAL_SCORE and post_py_score == 100 and editor_score == 100 and not post_py_failures:
            log.info("✅ PASSED 200/200 ZERO-ERROR ORGANIC QUALITY GATE for %s!", comp_name)
            return audited

        bundle = {k: v for k, v in audited.items() if k not in ("editor_score", "issues_found")}
        time.sleep(3)

    log.warning("❌ REJECTED '%s': Did not achieve strict 200/200 score after %d fix rounds.", comp_name, MAX_AUDIT_FIX_ROUNDS)
    return None


# ==========================================
# 9. CHARTS & MOBILE-SAFE NEWSPAPER HTML BUILDER
# ==========================================
def build_quarterly_column_chart_url(comp_name, labels, rev_list, gp_list, np_list):
    datasets = [
        {"label": "Revenue", "backgroundColor": "#1b5e20", "data": [to_float(x) for x in rev_list]},
        {"label": "Net Profit", "backgroundColor": "#2563eb", "data": [to_float(x) for x in np_list]},
    ]
    if gp_list and any(to_float(x) != 0 for x in gp_list):
        datasets.insert(1, {"label": "EBITDA", "backgroundColor": "#90a4ae", "data": [to_float(x) for x in gp_list]})

    chart_config = {
        "type": "bar",
        "data": {"labels": labels, "datasets": datasets},
        "options": {
            "layout": {"padding": {"top": 26, "right": 12, "left": 8, "bottom": 8}},
            "title": {"display": True, "text": f"{comp_name} - Multi-Quarter Trend (Rs.Cr.)", "fontSize": 16, "fontColor": "#334155", "padding": 14},
            "legend": {"display": True, "position": "top", "labels": {"fontSize": 12, "fontColor": "#334155"}},
            "scales": {"yAxes": [{"ticks": {"beginAtZero": True, "padding": 6}}], "xAxes": [{"ticks": {"fontSize": 12, "fontColor": "#334155"}}]},
            "plugins": {"datalabels": {"display": True, "anchor": "end", "align": "top", "offset": 2, "clip": False, "color": "#000000", "font": {"weight": "bold", "size": 11}}},
        },
    }
    return f"https://quickchart.io/chart?w=750&h=420&bkg=white&c={urllib.parse.quote(json.dumps(chart_config))}"


def build_yoy_comparison_chart_url(comp_name, prev_lbl, curr_lbl, rev, gp, np_d, debt_comp):
    labels = ["Revenue", "EBITDA", "Net Profit", "Total Debt"]
    curr_data = [to_float(rev.get("curr")), to_float(gp.get("curr")), to_float(np_d.get("curr")), to_float(debt_comp.get("curr"))]
    prev_data = [to_float(rev.get("prev")), to_float(gp.get("prev")), to_float(np_d.get("prev")), to_float(debt_comp.get("prev"))]

    chart_config = {
        "type": "bar",
        "data": {
            "labels": labels,
            "datasets": [
                {"label": str(curr_lbl), "backgroundColor": "#1b5e20", "data": curr_data},
                {"label": str(prev_lbl), "backgroundColor": "#90a4ae", "data": prev_data},
            ],
        },
        "options": {
            "layout": {"padding": {"top": 26, "right": 14, "left": 10, "bottom": 8}},
            "title": {"display": True, "text": f"{comp_name} - {curr_lbl} vs {prev_lbl} YoY (Rs.Cr.)", "fontSize": 16, "fontColor": "#475569", "padding": 14},
            "legend": {"display": True, "position": "top", "labels": {"fontSize": 13, "fontColor": "#475569"}},
            "scales": {"yAxes": [{"ticks": {"beginAtZero": True, "padding": 6}}], "xAxes": [{"ticks": {"fontSize": 13, "fontColor": "#475569"}}]},
            "plugins": {"datalabels": {"display": True, "anchor": "end", "align": "top", "offset": 2, "clip": False, "color": "#000000", "font": {"weight": "bold", "size": 12}}},
        },
    }
    return f"https://quickchart.io/chart?w=750&h=420&bkg=white&c={urllib.parse.quote(json.dumps(chart_config))}"


def render_sebi_safe_result_outlook_box(analytics, pack, lang_code, comp_name_raw):
    """SEBI-સેફ Data-Backed Margin, Valuation, Debt Health, 52W Zone અને Growth Triggers vs Risks બોક્સ."""
    triggers = [str(x).strip() for x in (pack.get("outlook_triggers") or []) if str(x).strip()]
    risks = [str(x).strip() for x in (pack.get("outlook_risks") or []) if str(x).strip()]

    eb_str = f"{analytics['ebitda_m_c']:.1f}%" if analytics["ebitda_m_c"] is not None else "N/A"
    if analytics["ebitda_bps"] is not None:
        sign = "+" if analytics["ebitda_bps"] > 0 else ""
        eb_str += f" ({sign}{analytics['ebitda_bps']} bps YoY)"
    pat_str = f"{analytics['pat_m_c']:.1f}%" if analytics["pat_m_c"] is not None else "N/A"

    if lang_code == "gu":
        box_title = f"Market Munafa ડેટા આઉટલુક: {comp_name_raw} માટે આગળ શું જોવું?"
        m_lbl = "પ્રોફિટેબિલિટી અને માર્જિન (EBITDA / PAT)"
        v_lbl = "વેલ્યુએશન તુલના (P/E vs Industry)"
        d_lbl = "બેલેન્સ શીટ અને દેવાની સ્થિતિ"
        z_lbl = "52-સપ્તાહ પ્રાઈસ ઝોન"
        t_lbl = "આગળના પોઝિટિવ ગ્રોથ ટ્રિગર્સ"
        r_lbl = "ધ્યાનમાં રાખવાના મુખ્ય જોખમો"
        val_txt = analytics["val_gu"]
        debt_badge = analytics["debt_gu"]
        note_txt = "નોંધ: આ સત્તાવાર ફાઈલિંગ અને પબ્લિક રેશિયો પર આધારિત શૈક્ષણિક વિશ્લેષણ છે — કોઈ શેર પ્રાઈસ ટાર્ગેટ કે ખરીદ-વેચાણની સલાહ નથી."
        zone_txt = (
            f"CMP ₹{analytics['cmp']:,.2f} — 52W હાઈ (₹{analytics['h52']:,.2f}) થી {analytics['from_h']:.1f}% નીચે | 52W લો (₹{analytics['l52']:,.2f}) થી {analytics['from_l']:.1f}% ઉપર"
            if analytics["from_h"] is not None else ""
        )
    elif lang_code == "hi":
        box_title = f"Market Munafa डेटा आउटलुक: {comp_name_raw} में आगे क्या देखें?"
        m_lbl = "प्रॉफिटेबिलिटी और मार्जिन (EBITDA / PAT)"
        v_lbl = "वैल्यूएशन तुलना (P/E vs Industry)"
        d_lbl = "बैलेंस शीट और कर्ज की स्थिति"
        z_lbl = "52-सप्ताह प्राइस ज़ोन"
        t_lbl = "आगे के पॉजिटिव ग्रोथ ट्रिगर्स"
        r_lbl = "ध्यान रखने योग्य मुख्य जोखिम"
        val_txt = analytics["val_hi"]
        debt_badge = analytics["debt_hi"]
        note_txt = "नोट: यह आधिकारिक फाइलिंग और पब्लिक रेशियो पर आधारित शैक्षणिक विश्लेषण है — यह कोई प्राइस टारगेट या खरीद-बिक्री की सलाह नहीं है।"
        zone_txt = (
            f"CMP ₹{analytics['cmp']:,.2f} — 52W हाई (₹{analytics['h52']:,.2f}) से {analytics['from_h']:.1f}% नीचे | 52W लो (₹{analytics['l52']:,.2f}) से {analytics['from_l']:.1f}% ऊपर"
            if analytics["from_h"] is not None else ""
        )
    else:
        box_title = f"Market Munafa Data Outlook: Key Checkpoints for {comp_name_raw}"
        m_lbl = "Profitability & Margins (EBITDA / PAT)"
        v_lbl = "Valuation Check (P/E vs Industry)"
        d_lbl = "Balance Sheet & Debt Health"
        z_lbl = "52-Week Price Zone Position"
        t_lbl = "Positive Growth Drivers (What to Track)"
        r_lbl = "Key Risks to Watch (Checkpoints)"
        val_txt = analytics["val_en"]
        debt_badge = analytics["debt_en"]
        note_txt = "Note: Purely data-backed educational analysis based on official exchange filings and public ratios. Not a price target or buy/sell recommendation."
        zone_txt = (
            f"CMP ₹{analytics['cmp']:,.2f} — Trading {analytics['from_h']:.1f}% below 52W High (₹{analytics['h52']:,.2f}) and {analytics['from_l']:.1f}% above 52W Low (₹{analytics['l52']:,.2f})"
            if analytics["from_h"] is not None else ""
        )

    trig_li = "".join(f"<li style='margin-bottom:6px;'>{html.escape(t)}</li>" for t in triggers[:2])
    risk_li = "".join(f"<li style='margin-bottom:6px;'>{html.escape(r)}</li>" for r in risks[:2])

    tr_block = ""
    if trig_li or risk_li:
        tr_block = f"""
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(230px, 1fr)); gap:12px; margin-top:14px;">
          <div style="background:#f0fdf4; border:1px solid #bbf7d0; border-radius:8px; padding:12px 14px;">
            <div style="font-size:13.5px; font-weight:800; color:#166534; margin-bottom:7px;">&#9650; {html.escape(t_lbl)}</div>
            <ul style="margin:0; padding-left:18px; font-size:13.5px; color:#1e293b; line-height:1.65;">{trig_li}</ul>
          </div>
          <div style="background:#fffbeb; border:1px solid #fde68a; border-radius:8px; padding:12px 14px;">
            <div style="font-size:13.5px; font-weight:800; color:#92400e; margin-bottom:7px;">&#9888; {html.escape(r_lbl)}</div>
            <ul style="margin:0; padding-left:18px; font-size:13.5px; color:#1e293b; line-height:1.65;">{risk_li}</ul>
          </div>
        </div>
        """

    return f"""
    <div style="margin:22px 0; background:#ffffff; border:1.5px solid #cbd5e1; border-top:4px solid #0f172a; border-radius:10px; padding:16px 18px; box-shadow:0 2px 8px rgba(15,23,42,0.04);">
      <div style="font-size:17px; font-weight:800; color:#0f172a; margin-bottom:12px;">{html.escape(box_title)}</div>
      <div style="display:grid; gap:8px; font-size:14px; color:#334155;">
        <div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:6px; padding:9px 12px;">
          <span style="color:#64748b; font-weight:700;">{html.escape(m_lbl)}:</span> <strong style="color:#0f172a;">EBITDA {html.escape(eb_str)} | PAT {html.escape(pat_str)}</strong>
        </div>
        <div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:6px; padding:9px 12px;">
          <span style="color:#64748b; font-weight:700;">{html.escape(v_lbl)}:</span> <strong style="color:#0f172a;">{html.escape(val_txt)}</strong>
        </div>
        <div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:6px; padding:9px 12px;">
          <span style="color:#64748b; font-weight:700;">{html.escape(d_lbl)}:</span> <strong style="color:#0f172a;">D/E {analytics['de_num']:.2f}</strong>
          <span style="display:inline-block; background:{analytics['debt_col']}; color:#ffffff; font-size:11.5px; font-weight:700; padding:2px 8px; border-radius:4px; margin-left:6px;">{html.escape(debt_badge)}</span>
        </div>
        {f'<div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:6px; padding:9px 12px;"><span style="color:#64748b; font-weight:700;">{html.escape(z_lbl)}:</span> <strong style="color:#0f172a;">{html.escape(zone_txt)}</strong></div>' if zone_txt else ''}
      </div>
      {tr_block}
      <p style="margin:12px 0 0 0; font-size:12px; color:#64748b; line-height:1.5;">{html.escape(note_txt)}</p>
    </div>
    """


def _render_top_intro_panel_html(lang_code, is_default, summary_label, highlight_label, badge_title, lead_txt, high_list, hooks_list):
    disp = "block" if is_default else "none"
    hid = "" if is_default else ' hidden="hidden"'
    h2_tag = "h2" if is_default else "div"
    high_li = "".join(f"<li style='margin-bottom:8px; color:#1e293b; line-height:1.7;'>{html.escape(str(k))}</li>" for k in high_list if k)
    hook_li = "".join(f"<li style='margin-bottom:8px; color:#1e293b; line-height:1.7;'>{html.escape(str(h))}</li>" for h in hooks_list if h)

    return f"""
    <div class="mm-lang-pane" data-lang="{lang_code}" lang="{lang_code}" style="display:{disp};"{hid}>
      <p style="font-size: 16px; line-height: 1.85; color: #0f172a; background: #f8fafc; padding: 15px 18px; border-radius: 8px; border: 1px solid #e2e8f0; border-left: 4px solid #1d4ed8; margin-bottom: 18px;">
        <strong>{html.escape(summary_label)}:</strong> {html.escape(str(lead_txt))}
      </p>
      <div style="background: #ffffff; border: 1px solid #e2e8f0; border-left: 4px solid #0f766e; border-radius: 8px; padding: 15px 18px; margin-bottom: 18px;">
        <{h2_tag} style="margin: 0 0 10px 0; font-size: 18px; font-weight: 800; color: #0f172a;">{html.escape(highlight_label)}</{h2_tag}>
        <ul style="margin: 0; padding-left: 20px; font-size: 15px;">{high_li}</ul>
      </div>
      <div style="background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 15px 18px; margin-bottom: 20px;">
        <div style="margin: 0 0 10px 0; font-size: 16.5px; font-weight: 800; color: #0f172a; border-bottom: 1px solid #cbd5e1; padding-bottom: 6px;">{html.escape(badge_title)}</div>
        <ul style="margin: 0; padding-left: 20px; font-size: 14.5px;">{hook_li}</ul>
      </div>
    </div>
    """


def _render_bottom_analysis_panel_html(lang_code, is_default, faq_label, outlook_html, sections_list, faqs_list):
    disp = "block" if is_default else "none"
    hid = "" if is_default else ' hidden="hidden"'
    h2_tag = "h2" if is_default else "div"
    h3_tag = "h3" if is_default else "div"
    sec_html = ""
    for s in sections_list:
        if s.get("body"):
            sec_html += (
                f"<{h2_tag} style='font-size:19px; font-weight:800; color:#0f172a; margin:24px 0 10px 0; border-left:4px solid #1d4ed8; padding-left:10px; line-height:1.4;'>{html.escape(str(s.get('heading', '')))}</{h2_tag}>"
                f"<p style='color:#1e293b; font-size:15.5px; line-height:1.85; margin-bottom:14px;'>{html.escape(str(s.get('body', '')))}</p>"
            )

    faq_html = ""
    for f_item in faqs_list:
        if f_item.get("q") and f_item.get("a"):
            faq_html += (
                f"<div style='background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:13px 15px; margin-bottom:11px;'>"
                f"<{h3_tag} style='margin:0 0 6px 0; font-size:15.5px; font-weight:700; color:#0f172a;'>Q: {html.escape(str(f_item['q']))}</{h3_tag}>"
                f"<p style='margin:0; color:#334155; font-size:14.5px; line-height:1.7;'>{html.escape(str(f_item['a']))}</p>"
                f"</div>"
            )

    return f"""
    <div class="mm-lang-pane" data-lang="{lang_code}" lang="{lang_code}" style="display:{disp};"{hid}>
      {outlook_html}
      {sec_html}
      <div style="margin: 24px 0;">
        <{h2_tag} style="font-size: 19px; font-weight: 800; color: #0f172a; margin-bottom: 12px; border-left:4px solid #0f766e; padding-left:10px;">{html.escape(faq_label)}</{h2_tag}>
        {faq_html}
      </div>
    </div>
    """


def build_post_html(data, screener_info, analytics, source_url, related_posts, comp_key="", scrip_key="", file_key="", scrip_code="", exchange="BSE"):
    comp_name_raw = html.unescape(str(data.get("company_short_name", "Company"))).strip()
    comp_name = html.escape(comp_name_raw)
    res_date = html.escape(str(data.get("result_date", get_ist_now().strftime("%B %d, %Y"))))
    ist_now = get_ist_now()
    ist_time_str = ist_now.strftime("%B %d, %Y, %I:%M %p IST")
    iso_time = ist_now.isoformat(timespec="seconds")

    price_disp = html.escape(str(data.get("price_display", screener_info["price_str"])))
    qtr_lbl = html.escape(str(data.get("quarter_label", "Quarterly")))
    curr_lbl = html.escape(shorten_period_label(data.get("curr_period_label", "Sep 2026")))
    prev_lbl = html.escape(shorten_period_label(data.get("prev_period_label", "Sep 2025")))
    res_type = html.escape(str(data.get("result_type", "Consolidated")))

    mkt_cap = html.escape(str(screener_info["market_cap"]))
    cap_label = html.escape(str(screener_info.get("cap_label", "Listed")))
    pe_ratio = html.escape(str(screener_info["pe_ratio"]))
    pb_ratio = html.escape(str(screener_info["pb_ratio"]))
    ind_pe = html.escape(str(screener_info["industry_pe"]))
    roe = html.escape(str(screener_info["roe"]))
    eps = html.escape(str(screener_info["eps"]))
    div_yield = html.escape(str(screener_info["div_yield"]))
    book_value = html.escape(str(screener_info["book_value"]))
    total_debt = html.escape(str(screener_info["total_debt"]))
    de_ratio = html.escape(str(screener_info["debt_to_equity"]))
    face_val = html.escape(str(screener_info["face_value"]))
    high_52w = html.escape(str(screener_info.get("high_52w", "N/A")))
    low_52w = html.escape(str(screener_info.get("low_52w", "N/A")))
    dist_high = html.escape(str(screener_info.get("dist_from_high", "N/A")))
    dist_low = html.escape(str(screener_info.get("dist_from_low", "N/A")))
    fund_impact = html.escape(str(data.get("fundamental_impact_note", "")))
    market_pos = html.escape(str(data.get("market_position_note", "")))

    uid = hashlib.md5((comp_name_raw + res_date + scrip_code + exchange).encode("utf-8")).hexdigest()[:8]
    hero_placeholder = "__MM_THUMB_URL__"

    rev = data.get("revenue", {"curr": "0", "prev": "0", "growth": "N/A", "difference": "0 Cr"})
    gp = data.get("gross_profit", {"curr": "0", "prev": "0", "growth": "N/A", "difference": "0 Cr"})
    np_d = data.get("net_profit", {"curr": "0", "prev": "0", "growth": "N/A", "difference": "0 Cr"})
    debt_comp = data.get("debt_comparison") or {"curr": screener_info["curr_debt_num"], "prev": screener_info["prev_debt_num"]}

    q_labels = data.get("quarter_chart_labels") or [prev_lbl, curr_lbl]
    q_rev = data.get("quarter_chart_revenue") or [to_float(rev.get("prev")), to_float(rev.get("curr"))]
    q_gp = data.get("quarter_chart_gross_profit") or [to_float(gp.get("prev")), to_float(gp.get("curr"))]
    q_np = data.get("quarter_chart_net_profit") or [to_float(np_d.get("prev")), to_float(np_d.get("curr"))]

    quarter_chart_url = build_quarterly_column_chart_url(comp_name_raw, q_labels, q_rev, q_gp, q_np)
    yoy_chart_url = build_yoy_comparison_chart_url(comp_name_raw, prev_lbl, curr_lbl, rev, gp, np_d, debt_comp)

    def growth_color(growth_str):
        gs = str(growth_str).lower()
        return "#b91c1c" if ("-" in gs or "loss" in gs and "reduced" not in gs) else "#0f766e"

    # FIX: મોબાઈલમાં ડાબી કોલમ ક્યારેય ન કપાય તે માટે 4 ક્લીન કોલમ અને table-layout: fixed
    result_card = f"""
    <div style="background: #ffffff; border: 1px solid #cbd5e1; border-radius: 10px; padding: 14px; margin-bottom: 24px; box-sizing: border-box;">
      <h2 style="margin: 0 0 8px 0; font-size: 18px; color: #0f172a; border-left:4px solid #0f766e; padding-left:10px;">{comp_name} {qtr_lbl} Official {exchange} Results ({res_type})</h2>
      <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; color: #64748b; font-size: 12.5px; margin-bottom: 10px;">
        <span>{res_date} | Price: <strong style="color:#0f172a;">{price_disp}</strong></span>
        <span>Figures in ₹ Crore</span>
      </div>
      <table style="width: 100%; table-layout: fixed; border-collapse: collapse; font-size: 12.5px; text-align: right;">
        <thead>
          <tr style="border-top: 1px solid #cbd5e1; border-bottom: 1px solid #cbd5e1; color: #0f172a; font-weight: 700; background: #f8fafc;">
            <th style="text-align: left; padding: 8px 4px; width: 28%;">Metric</th>
            <th style="padding: 8px 4px; width: 24%;">{curr_lbl}</th>
            <th style="padding: 8px 4px; width: 24%;">{prev_lbl}</th>
            <th style="padding: 8px 4px; width: 24%;">YoY %</th>
          </tr>
        </thead>
        <tbody>
          <tr style="border-bottom: 1px solid #e2e8f0;">
            <td style="text-align: left; padding: 9px 4px; color: #1e293b; font-weight: 700;">Revenue</td>
            <td style="padding: 9px 4px; font-weight: 700; color: #0f172a;">₹{html.escape(str(rev.get('curr', '0')))}</td>
            <td style="padding: 9px 4px; color: #64748b;">₹{html.escape(str(rev.get('prev', '0')))}</td>
            <td style="padding: 9px 4px; font-weight: 700; color: {growth_color(rev.get('growth', ''))};">{html.escape(str(rev.get('growth', 'N/A')))}</td>
          </tr>
          <tr style="border-bottom: 1px solid #e2e8f0; background:#f8fafc;">
            <td style="text-align: left; padding: 9px 4px; color: #1e293b; font-weight: 700;">EBITDA</td>
            <td style="padding: 9px 4px; font-weight: 700; color: #0f172a;">₹{html.escape(str(gp.get('curr', '0')))}</td>
            <td style="padding: 9px 4px; color: #64748b;">₹{html.escape(str(gp.get('prev', '0')))}</td>
            <td style="padding: 9px 4px; font-weight: 700; color: {growth_color(gp.get('growth', ''))};">{html.escape(str(gp.get('growth', 'N/A')))}</td>
          </tr>
          <tr>
            <td style="text-align: left; padding: 9px 4px; color: #1e293b; font-weight: 700;">Net Profit</td>
            <td style="padding: 9px 4px; font-weight: 700; color: #0f172a;">₹{html.escape(str(np_d.get('curr', '0')))}</td>
            <td style="padding: 9px 4px; color: #64748b;">₹{html.escape(str(np_d.get('prev', '0')))}</td>
            <td style="padding: 9px 4px; font-weight: 700; color: {growth_color(np_d.get('growth', ''))};">{html.escape(str(np_d.get('growth', 'N/A')))}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div style="background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px; margin-bottom: 22px; text-align: center;">
      <h3 style="margin: 0 0 12px 0; font-size: 16.5px; color: #0f172a;">{comp_name} YoY Revenue, PAT &amp; Debt Comparison</h3>
      <img src="{yoy_chart_url}" alt="{comp_name} Quarterly Results YoY Chart" width="750" height="420" loading="lazy" style="max-width: 100%; height: auto; border-radius: 8px;" />
    </div>
    <div style="background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px; margin-bottom: 22px; text-align: center;">
      <h3 style="margin: 0 0 12px 0; font-size: 16.5px; color: #0f172a;">{comp_name} Multi-Quarter Earnings Trend</h3>
      <img src="{quarter_chart_url}" alt="{comp_name} Multi-Quarter Profit Trend" width="750" height="420" loading="lazy" style="max-width: 100%; height: auto; border-radius: 8px;" />
    </div>
    """

    fundamentals_card = f"""
    <div style="background: #ffffff; border: 1px solid #cbd5e1; border-radius: 10px; padding: 16px; margin-bottom: 24px; box-sizing: border-box;">
      <h2 style="margin: 0 0 12px 0; font-size: 18px; color: #0f172a; border-left:4px solid #1d4ed8; padding-left:10px;">{comp_name} Valuation Ratios &amp; 52-Week Range</h2>
      <table style="width: 100%; border-collapse: collapse; font-size: 13px;">
        <tbody>
          <tr style="border-bottom: 1px solid #e2e8f0;">
            <td style="padding: 8px 5px; color: #64748b;">Share Price</td><td style="padding: 8px 5px; text-align: right; font-weight: 700; color: #0f172a;">{price_disp}</td>
            <td style="padding: 8px 5px; color: #64748b; border-left: 1px solid #e2e8f0;">52W High / Low</td><td style="padding: 8px 5px; text-align: right; font-weight: 600; color: #0f172a;">{high_52w} / {low_52w}</td>
          </tr>
          <tr style="border-bottom: 1px solid #e2e8f0; background:#f8fafc;">
            <td style="padding: 8px 5px; color: #64748b;">52W Position</td><td style="padding: 8px 5px; text-align: right; font-weight: 600; color: #0f172a;">{dist_high}</td>
            <td style="padding: 8px 5px; color: #64748b; border-left: 1px solid #e2e8f0;">From 52W Low</td><td style="padding: 8px 5px; text-align: right; font-weight: 600; color: #0f766e;">{dist_low}</td>
          </tr>
          <tr style="border-bottom: 1px solid #e2e8f0;">
            <td style="padding: 8px 5px; color: #64748b;">Market Cap</td><td style="padding: 8px 5px; text-align: right; font-weight: 600; color: #0f172a;">{mkt_cap} ({cap_label})</td>
            <td style="padding: 8px 5px; color: #64748b; border-left: 1px solid #e2e8f0;">ROE</td><td style="padding: 8px 5px; text-align: right; font-weight: 600; color: #0f172a;">{roe}</td>
          </tr>
          <tr style="border-bottom: 1px solid #e2e8f0; background:#f8fafc;">
            <td style="padding: 8px 5px; color: #64748b;">Stock P/E</td><td style="padding: 8px 5px; text-align: right; font-weight: 600; color: #0f172a;">{pe_ratio}</td>
            <td style="padding: 8px 5px; color: #64748b; border-left: 1px solid #e2e8f0;">Industry P/E</td><td style="padding: 8px 5px; text-align: right; font-weight: 600; color: #0f172a;">{ind_pe}</td>
          </tr>
          <tr style="border-bottom: 1px solid #e2e8f0;">
            <td style="padding: 8px 5px; color: #64748b;">EPS (TTM)</td><td style="padding: 8px 5px; text-align: right; font-weight: 600; color: #0f172a;">{eps}</td>
            <td style="padding: 8px 5px; color: #64748b; border-left: 1px solid #e2e8f0;">Book Value</td><td style="padding: 8px 5px; text-align: right; font-weight: 600; color: #0f172a;">{book_value} ({pb_ratio}x)</td>
          </tr>
          <tr style="background:#f8fafc;">
            <td style="padding: 8px 5px; color: #64748b;">Debt / Equity</td><td style="padding: 8px 5px; text-align: right; font-weight: 600; color: #0f172a;">{de_ratio} ({total_debt})</td>
            <td style="padding: 8px 5px; color: #64748b; border-left: 1px solid #e2e8f0;">Div Yield / FV</td><td style="padding: 8px 5px; text-align: right; font-weight: 600; color: #0f172a;">{div_yield} (₹{face_val})</td>
          </tr>
        </tbody>
      </table>
      <p style="margin: 11px 0 0 0; font-size: 14px; color: #334155; line-height:1.65;"><strong>Fundamental Overview:</strong> {market_pos} {fund_impact}</p>
    </div>
    """

    lang_packs = data.get("lang_packs") or {}
    en_p = lang_packs.get("en") or {}
    gu_p = lang_packs.get("gu") or {}
    hi_p = lang_packs.get("hi") or {}

    top_en = _render_top_intro_panel_html("en", True, "Executive Summary", "Key Financial Highlights", f"{comp_name_raw} at a Glance", en_p.get("lead", ""), en_p.get("highlights", []), en_p.get("hooks", []))
    top_gu = _render_top_intro_panel_html("gu", False, "મુખ્ય સારાંશ", "રોકાણકારો માટે મહત્વના મુદ્દા", f"{comp_name_raw} એક નજરમાં", gu_p.get("lead", ""), gu_p.get("highlights", []), gu_p.get("hooks", []))
    top_hi = _render_top_intro_panel_html("hi", False, "मुख्य सारांश", "निवेशकों के लिए प्रमुख बिंदु", f"{comp_name_raw} एक नज़र में", hi_p.get("lead", ""), hi_p.get("highlights", []), hi_p.get("hooks", []))

    out_en = render_sebi_safe_result_outlook_box(analytics, en_p, "en", comp_name_raw)
    out_gu = render_sebi_safe_result_outlook_box(analytics, gu_p, "gu", comp_name_raw)
    out_hi = render_sebi_safe_result_outlook_box(analytics, hi_p, "hi", comp_name_raw)

    bot_en = _render_bottom_analysis_panel_html("en", True, f"Frequently Asked Questions ({comp_name_raw})", out_en, en_p.get("sections", []), en_p.get("faqs", []))
    bot_gu = _render_bottom_analysis_panel_html("gu", False, f"{comp_name_raw} શેર વિશે વારંવાર પૂછાતા પ્રશ્નો (FAQs)", out_gu, gu_p.get("sections", []), gu_p.get("faqs", []))
    bot_hi = _render_bottom_analysis_panel_html("hi", False, f"{comp_name_raw} शेयर से जुड़े मुख्य प्रश्न (FAQs)", out_hi, hi_p.get("sections", []), hi_p.get("faqs", []))

    related_li = ""
    for rp in (related_posts or [])[:3]:
        rp_url = rp.get("url", "")
        if rp_url.startswith("/"):
            rp_url = f"{BLOG_BASE_URL}{rp_url}"
        if rp_url and rp.get("title"):
            related_li += f"<li style='margin-bottom:7px;'><a href='{html.escape(rp_url, quote=True)}' style='color:#1d4ed8; font-weight:600; text-decoration:none;'>{html.escape(rp.get('title', ''))}</a></li>"

    internal_links_html = f"""
    <div style="background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 15px 18px; margin: 22px 0; font-size: 14.5px; color: #0f172a;">
      <strong>Also Read on Market Munafa</strong>
      <ul style="margin: 8px 0 0 0; padding-left: 20px; line-height: 1.75;">
        {related_li}
        <li style="margin-bottom:6px;"><a href="{BLOG_BASE_URL}/results.html" style="color:#0f766e; font-weight:700; text-decoration:none;">Live Quarterly Financial Results Dashboard (YoY, QoQ &amp; Debt-Free)</a></li>
        <li style="margin-bottom:6px;"><a href="{BLOG_BASE_URL}/orders.html" style="color:#1d4ed8; font-weight:700; text-decoration:none;">Corporate Order Wins Tracker (1M, 3M, 6M &amp; 1Y)</a></li>
        <li><a href="{BLOG_BASE_URL}/tools.html" style="color:#1d4ed8; font-weight:600; text-decoration:none;">Fundamental Scorecard, Stock Average, Pivot Point &amp; SIP Calculators</a></li>
      </ul>
    </div>
    """

    source_link_html = (
        f'<p style="margin-top:14px; font-size:14px;"><strong>Official Reference:</strong> <a href="{html.escape(source_url, quote=True)}" target="_blank" rel="nofollow noopener" style="color:#1d4ed8; font-weight:600; text-decoration:none;">View Official {exchange} Exchange Filing PDF</a></p>'
        if source_url else ""
    )

    meta_desc_clean = html.unescape(str(data.get("meta_description") or en_p.get("lead") or "")).strip()[:155]
    headline_clean = html.unescape(str(data.get("seo_title") or f"{comp_name_raw} Quarterly Results & Fundamental Analysis")).strip()[:110]

    faq_schema_entities = [
        {
            "@type": "Question",
            "name": html.unescape(str(f_item["q"])).strip(),
            "acceptedAnswer": {"@type": "Answer", "text": html.unescape(str(f_item["a"])).strip()},
        }
        for f_item in (en_p.get("faqs") or [])
        if isinstance(f_item, dict) and f_item.get("q") and f_item.get("a")
    ]

    schema_bundle = [
        {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": headline_clean,
            "description": meta_desc_clean,
            "articleSection": "Indian Stock Market",
            "inLanguage": "en-IN",
            "isAccessibleForFree": True,
            "datePublished": iso_time,
            "dateModified": iso_time,
            "image": [hero_placeholder],
            "author": {
                "@type": "Person",
                "name": AUTHOR_NAME,
                "url": f"{BLOG_BASE_URL}/about.html",
                "jobTitle": "Founder & Financial Editor, Market Munafa",
            },
            "publisher": {
                "@type": "Organization",
                "name": "Market Munafa",
                "url": BLOG_BASE_URL,
                "logo": {"@type": "ImageObject", "url": SITE_LOGO_URL},
            },
        }
    ]
    if faq_schema_entities:
        schema_bundle.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": faq_schema_entities})

    ex_code = f"{exchange}: {html.escape(str(scrip_code))}" if scrip_code else f"{exchange} Listed"
    esc_hl_attr = html.escape(headline_clean, quote=True)
    thumb_block = f"""
    <figure style="margin: 0 0 18px 0; text-align: center;">
      <img src="{hero_placeholder}" alt="{esc_hl_attr}" title="{esc_hl_attr}" width="1280" height="720" loading="eager" fetchpriority="high" style="width: 100%; height: auto; border-radius: 12px; box-shadow: 0 4px 16px rgba(15,23,42,0.12);" />
      <figcaption style="font-size: 12.5px; color: #64748b; margin-top: 6px;">{comp_name} ({ex_code}) | {cap_label} | Market Munafa</figcaption>
    </figure>
    """

    meta_comment = f"<!-- MM_META:type=result|comp_key={comp_key}|scrip={scrip_key}|file={file_key}|comp_name={comp_name} -->"

    html_body = f"""
    {meta_comment}
    <article id="mm-post-{uid}" style="font-family: 'Noto Sans Gujarati', 'Noto Sans Devanagari', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; max-width: 800px; margin: 0 auto; color: #1e293b; box-sizing: border-box;">
      <style>
        #mm-post-{uid} .mm-langbar {{
          display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: center;
          background: #f8fafc; padding: 10px 12px; border-radius: 8px;
          border: 1px solid #e2e8f0; margin-bottom: 18px;
        }}
        #mm-post-{uid} .mm-lbtn {{
          cursor: pointer; padding: 8px 20px; border-radius: 6px; font-size: 14px; font-weight: 700;
          background: #ffffff; color: #0f172a; border: 1px solid #cbd5e1; transition: 0.2s;
        }}
        #mm-post-{uid} .mm-lbtn.active, #mm-post-{uid} .mm-lbtn:hover {{
          background: #0f172a; color: #ffffff; border-color: #0f172a;
        }}
      </style>

      {thumb_block}

      <div style="font-size: 13px; color: #64748b; text-align: center; margin-bottom: 14px;">
        Updated: <time datetime="{iso_time}">{ist_time_str}</time> &nbsp;|&nbsp; By {html.escape(AUTHOR_NAME)} (Market Munafa Desk)
      </div>

      <div class="mm-langbar">
        <button type="button" class="mm-lbtn active" onclick="mmSwitchBseLang('{uid}','en',this)">English</button>
        <button type="button" class="mm-lbtn" onclick="mmSwitchBseLang('{uid}','gu',this)">ગુજરાતી</button>
        <button type="button" class="mm-lbtn" onclick="mmSwitchBseLang('{uid}','hi',this)">हिन्दी</button>
      </div>

      {top_en}
      {top_gu}
      {top_hi}

      {result_card}
      {fundamentals_card}

      {bot_en}
      {bot_gu}
      {bot_hi}

      {internal_links_html}
      {source_link_html}

      <script type="application/ld+json">{json.dumps(schema_bundle, ensure_ascii=False)}</script>
      <script>
        function mmSwitchBseLang(uid, code, btn) {{
          var root = document.getElementById("mm-post-" + uid);
          if (!root) return;
          root.querySelectorAll(".mm-lang-pane").forEach(function(sec) {{
            var match = sec.getAttribute("data-lang") === code;
            sec.style.display = match ? "block" : "none";
            sec.hidden = !match;
          }});
          root.querySelectorAll(".mm-lbtn").forEach(function(b) {{ b.classList.remove("active"); }});
          if (btn) btn.classList.add("active");
        }}
      </script>

      <hr style="border: none; border-top: 1px solid #e2e8f0; margin: 22px 0;" />
      <p style="font-size: 12.5px; color: #64748b; line-height: 1.6;">
        <strong>Disclaimer:</strong> This equity filing report on Market Munafa is prepared strictly from publicly disclosed {exchange} filings and financial ratios for informational and educational purposes only. It is not SEBI-registered investment advice; please consult a SEBI-registered financial advisor before making any investment decision.
      </p>
    </article>
    """
    return html_body, yoy_chart_url, meta_desc_clean


# ==========================================
# 10. TELEGRAM & WEBSITE PUBLISHER
# ==========================================
def send_telegram_gujarati(data, screener_info, live_url, source_url, local_thumb_path, chart_url, exchange="BSE"):
    if not SEND_TO_TELEGRAM or not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    comp_name = html.escape(str(data.get("company_short_name", "Company")))
    res_date = html.escape(str(data.get("result_date", "")))
    price_disp = html.escape(str(data.get("price_display", screener_info["price_str"])))
    qtr_lbl = html.escape(str(data.get("quarter_label", "Quarterly")))
    curr_lbl = html.escape(shorten_period_label(data.get("curr_period_label", "Sep 2026")))
    prev_lbl = html.escape(shorten_period_label(data.get("prev_period_label", "Sep 2025")))
    mkt_cap = html.escape(str(screener_info["market_cap"]))
    pe_ratio = html.escape(str(screener_info["pe_ratio"]))
    roe = html.escape(str(screener_info["roe"]))
    de_ratio = html.escape(str(screener_info["debt_to_equity"]))
    total_debt = html.escape(str(screener_info["total_debt"]))
    high_52w = html.escape(str(screener_info.get("high_52w", "N/A")))
    low_52w = html.escape(str(screener_info.get("low_52w", "N/A")))
    guj_summary = html.escape(str(data.get("gujarati_summary", "")))
    guj_view = html.escape(str(data.get("gujarati_balance_view", "")))

    rev = data.get("revenue", {"curr": "0", "prev": "0", "growth": "N/A"})
    gp = data.get("gross_profit", {"curr": "0", "prev": "0", "growth": "N/A"})
    np_d = data.get("net_profit", {"curr": "0", "prev": "0", "growth": "N/A"})

    msg_html = (
        f"📊 <b>{comp_name} - {qtr_lbl} ઓફિશિયલ {exchange} PDF રિઝલ્ટ</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📅 <b>તારીખ:</b> {res_date} | 💰 <b>ભાવ:</b> {price_disp}\n"
        f"📊 <b>52W High/Low:</b> {high_52w} / {low_52w}\n\n"
        f"📈 <b>નાણાકીય કામગીરી ({curr_lbl} vs {prev_lbl}):</b>\n"
        f"• <b>આવક (Revenue):</b> ₹{html.escape(str(rev.get('curr', '0')))} Cr ({html.escape(str(rev.get('growth', 'N/A')))} YoY)\n"
        f"• <b>EBITDA:</b> ₹{html.escape(str(gp.get('curr', '0')))} Cr ({html.escape(str(gp.get('growth', 'N/A')))} YoY)\n"
        f"• <b>ચોખ્ખો નફો (PAT):</b> ₹{html.escape(str(np_d.get('curr', '0')))} Cr (<b>{html.escape(str(np_d.get('growth', 'N/A')))} YoY</b>)\n\n"
        f"🔍 <b>Mkt Cap:</b> {mkt_cap} | <b>P/E:</b> {pe_ratio} | <b>ROE:</b> {roe}\n"
        f"🏦 <b>Debt-to-Equity:</b> {de_ratio} ({total_debt})\n\n"
        f"📝 <b>સારાંશ:</b> {guj_summary}\n"
        f"💡 <b>ફંડામેન્ટલ નોંધ:</b> {guj_view}\n"
    )

    if live_url:
        msg_html += f"\n🌐 <a href=\"{html.escape(live_url, quote=True)}\"><b>ગુજરાતી, હિન્દી અને English માં પૂરો રિપોર્ટ વાંચો</b></a>"
    if source_url:
        msg_html += f" | <a href=\"{html.escape(source_url, quote=True)}\"><b>{exchange} PDF</b></a>"
    msg_html += "\n\n✅ <b>Market Munafa</b> (માત્ર માહિતી હેતુ, રોકાણની સલાહ નથી)"

    try:
        if local_thumb_path and os.path.exists(local_thumb_path):
            with open(local_thumb_path, "rb") as photo_f:
                requests.post(
                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto",
                    data={"chat_id": TELEGRAM_CHAT_ID, "caption": f"📊 {comp_name} - Market Munafa Report"},
                    files={"photo": photo_f},
                    timeout=20,
                )
        elif chart_url:
            requests.post(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto",
                data={"chat_id": TELEGRAM_CHAT_ID, "photo": chart_url, "caption": f"📊 {comp_name} - Market Munafa Report"},
                timeout=15,
            )
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            data={"chat_id": TELEGRAM_CHAT_ID, "text": msg_html, "parse_mode": "HTML", "disable_web_page_preview": False},
            timeout=20,
        )
    except Exception as exc:
        log.warning("Telegram send warning: %s", exc)


def get_existing_site_posts():
    state = {"comp_keys": set(), "scrip_keys": set(), "file_keys": set(), "recent_posts": []}
    try:
        posts = fetch_existing_posts(limit=MAX_SITE_POSTS_TO_SCAN)
        for post in posts:
            title_str = post.get("title", "")
            labels_list = post.get("labels", [])
            t_low = title_str.lower()
            lbl_low = " ".join(str(x).lower() for x in (labels_list or []))
            if "stocks result" in lbl_low or any(w in t_low for w in ("q1", "q2", "q3", "q4", "result", "revenue", "pat")):
                title_ck = normalize_company_key(title_str, "result")
                if title_ck:
                    state["comp_keys"].add(title_ck)

            if len(state["recent_posts"]) < 30 and title_str and post.get("url"):
                state["recent_posts"].append({
                    "title": title_str,
                    "url": post.get("url", ""),
                    "labels": labels_list,
                })
    except Exception as exc:
        log.warning("Website index scan warning: %s", exc)
    return state


def is_already_on_site_or_db(item_id, comp_key, scrip_key, file_key, site_state):
    if file_key and file_key in site_state["file_keys"]:
        return True, f"file_key={file_key}"
    if scrip_key and scrip_key in site_state["scrip_keys"]:
        return True, f"scrip_key={scrip_key}"
    if comp_key and comp_key in site_state["comp_keys"]:
        return True, f"comp_key={comp_key}"
    if was_posted_in_db(item_id, comp_key, scrip_key, file_key):
        return True, "local_sqlite_db"
    return False, ""


def select_approved_labels(screener_info):
    labels = ["STOCKS RESULT", "MARKET NEWS"]
    if screener_info.get("debt_to_equity_num", 1.0) <= 0.25:
        labels.append("DEBT FREE 10 STOCKS")
    return [lb for lb in labels if lb in APPROVED_LABELS][:3]


def pick_related_posts(recent_posts, labels, max_links=3):
    if not recent_posts:
        return []
    lset = {str(l).lower() for l in labels}
    scored = []
    for rp in recent_posts:
        rset = {str(x).lower() for x in (rp.get("labels") or [])}
        scored.append((len(lset & rset), rp))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [p for _, p in scored[:max_links]]


def publish_item(item, ai_data, screener_info, site_state, item_id, comp_key, scrip_key, file_key, scrip_code, theme_index):
    source_url = item["link"]
    exchange = item.get("exchange", "BSE")
    c_short = ai_data.get("company_short_name") or screener_info.get("screener_company_name") or item["title"]
    raw_title = ai_data.get("seo_title") or f"{c_short} Quarterly Results & Fundamental Analysis"
    clean_title = re.sub(r"[\r\n\t]+", " ", re.sub(r"<[^>]+>", "", html.unescape(str(raw_title)))).strip()[:120]
    labels = select_approved_labels(screener_info)
    related_posts = pick_related_posts(site_state.get("recent_posts", []), labels, max_links=3)

    analytics = compute_sebi_safe_result_analytics(ai_data, screener_info)

    slug_id = hashlib.md5(f"{c_short}|{scrip_code}|{item_id}".encode("utf-8")).hexdigest()[:10]
    thumb_badge = ai_data.get("thumb_badge") or "Q2 RESULTS"
    thumb_hl = ai_data.get("thumb_headline") or clean_title[:45]
    local_thumb_path = create_local_thumbnail(
        comp_short=c_short,
        thumb_headline=thumb_hl,
        badge_text=thumb_badge,
        cap_label=screener_info.get("cap_label", "Listed"),
        price_disp=ai_data.get("price_display", screener_info["price_str"]),
        slug_id=slug_id,
        theme_index=theme_index,
        exchange=exchange,
    )

    article_html, yoy_chart_url, meta_desc = build_post_html(
        ai_data,
        screener_info,
        analytics,
        source_url,
        related_posts=related_posts,
        comp_key=comp_key,
        scrip_key=scrip_key,
        file_key=file_key,
        scrip_code=scrip_code,
        exchange=exchange,
    )

    live_url = ""
    if POST_TO_WEBSITE:
        live_url = publish_to_website(
            title=clean_title,
            article_html=article_html,
            labels=labels,
            meta_desc=meta_desc,
            thumb_url="",
            local_thumb_path=local_thumb_path,
        )
        if live_url:
            mark_posted(item_id, comp_key, scrip_key, file_key, item["title"], source_url)
            site_state["recent_posts"].insert(0, {"title": clean_title, "url": live_url, "labels": labels})
            log.info("✅ Published 200/200 Verified RESULT Post on marketmunafa.com (%s) | Labels: %s | URL: %s", exchange, labels, live_url)

    send_telegram_gujarati(ai_data, screener_info, live_url, source_url, local_thumb_path, yoy_chart_url, exchange=exchange)
    return bool(live_url)


# ==========================================
# 11. MAIN RUNNER (BSE + NSE FINANCIAL RESULTS ONLY)
# ==========================================
def run():
    init_db()
    log.info(
        "⏱️ Gemini Quota Remaining Today: %d/%d (Cap: %d/min)",
        GEMINI_LIMITER.remaining_today(),
        GEMINI_MAX_PER_DAY,
        GEMINI_MAX_PER_MINUTE,
    )

    if not GEMINI_LIMITER.can_call():
        log.warning("🛑 Daily Gemini limit (%d/day) reached. Stopping cleanly.", GEMINI_MAX_PER_DAY)
        return

    log.info("Scanning existing posts on Market Munafa Website...")
    site_state = get_existing_site_posts()

    all_items = fetch_bse_json_results()
    for kind, feed_url in FEEDS:
        try:
            items = parse_feed(feed_url, kind)
            all_items.extend(items)
        except Exception as exc:
            log.warning("Feed fetch skipped (%s): %s", feed_url, exc)

    if not all_items:
        log.warning("No feed items retrieved.")
        return

    published_count = 0
    seen_in_run = set()

    for item in all_items:
        if published_count >= MAX_POSTS_PER_RUN:
            log.info("Reached MAX_POSTS_PER_RUN (%d). Stopping cleanly.", MAX_POSTS_PER_RUN)
            break

        if not GEMINI_LIMITER.can_call():
            log.warning("🛑 Daily Gemini limit (%d/day) reached mid-run. Stopping cleanly.", GEMINI_MAX_PER_DAY)
            break

        if not is_valid_result_item(item):
            continue

        exchange = item.get("exchange", "BSE")
        comp_basis = item.get("company_raw") or item["title"]
        comp_key = normalize_company_key(comp_basis, "result")
        scrip_code = item.get("scrip_code") or extract_scrip_code(item["title"])
        scrip_key = f"result_{scrip_code}" if scrip_code else ""
        file_key = extract_file_key(item["link"])
        item_id = make_item_id(comp_key, file_key, item)

        run_dedup_token = scrip_key or comp_key or item_id
        if run_dedup_token in seen_in_run:
            continue
        seen_in_run.add(run_dedup_token)

        is_dup, _ = is_already_on_site_or_db(item_id, comp_key, scrip_key, file_key, site_state)
        if is_dup:
            continue

        try:
            screener_info = get_screener_fundamentals(item["title"], scrip_code=scrip_code)

            if not screener_info["is_eligible_stock"]:
                log.info("Skipping Micro-Cap/Unlisted/Mismatched Stock (Mkt Cap: %s): %s", screener_info["market_cap"], item["title"])
                continue

            effective_scrip = scrip_code or screener_info.get("bse_code", "")
            effective_scrip_key = f"result_{effective_scrip}" if effective_scrip else scrip_key
            if effective_scrip_key and effective_scrip_key in site_state["scrip_keys"]:
                continue

            if screener_info.get("screener_company_name"):
                scr_comp_key = normalize_company_key(screener_info["screener_company_name"], "result")
                if scr_comp_key and scr_comp_key in site_state["comp_keys"]:
                    continue

            source_text, pdf_bytes, pdf_text_len = get_document_payload(item, scrip_code=effective_scrip)
            file_key = extract_file_key(item["link"]) or file_key

            if not pdf_bytes:
                log.warning("Skipping %s because official %s PDF could not be downloaded.", item["title"], exchange)
                continue

            ai_data = generate_and_verify_200_of_200(
                item["title"], effective_scrip, source_text, pdf_bytes, screener_info, pdf_text_len, exchange=exchange
            )
            if not ai_data:
                continue

            ai_comp_name = str(ai_data.get("company_short_name") or "").strip()
            ai_comp_key = normalize_company_key(ai_comp_name, "result") if ai_comp_name else ""
            if ai_comp_key and ai_comp_key in site_state["comp_keys"]:
                continue

            final_comp_key = ai_comp_key or comp_key
            ok = publish_item(
                item=item,
                ai_data=ai_data,
                screener_info=screener_info,
                site_state=site_state,
                item_id=item_id,
                comp_key=final_comp_key,
                scrip_key=effective_scrip_key,
                file_key=file_key,
                scrip_code=effective_scrip,
                theme_index=published_count,
            )

            if comp_key:
                site_state["comp_keys"].add(comp_key)
            if ai_comp_key:
                site_state["comp_keys"].add(ai_comp_key)
            if effective_scrip_key:
                site_state["scrip_keys"].add(effective_scrip_key)
            if file_key:
                site_state["file_keys"].add(file_key)

            if ok:
                published_count += 1
            time.sleep(15)
        except DailyGeminiQuotaExhausted as qe:
            log.warning("🛑 %s", qe)
            break
        except Exception:
            log.exception("Item processing failed: %s", item["title"])

    log.info("Run finished cleanly. Total 200/200 verified RESULT posts published on marketmunafa.com: %d", published_count)


if __name__ == "__main__":
    run()
