import os
import re
import time
import json
import html
import hashlib
import logging
import sqlite3
import tempfile
import warnings
import urllib.parse
from collections import deque
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse
import xml.etree.ElementTree as ET

warnings.filterwarnings("ignore")

from curl_cffi import requests as c_requests
import requests
try:
    from pypdf import PdfReader as _PdfReader
except ImportError:
    from PyPDF2 import PdfReader as _PdfReader
from bs4 import BeautifulSoup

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

from web_publisher import fetch_existing_posts, publish_multilingual_to_website
from news_photo_thumb import create_editorial_news_thumbnail

# ==========================================
# 1. CONFIGURATION & CREDENTIALS
# ==========================================
IST_TZ = timezone(timedelta(hours=5, minutes=30))
SITE_BASE_URL = (os.getenv("SITE_BASE_URL") or "https://marketmunafa.com").strip('"\' ').rstrip("/")
SITE_LOGO_URL = os.getenv("SITE_LOGO_URL", f"{SITE_BASE_URL}/logo.png").strip('"\' ')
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
DAILY_RESULTS_STATE_FILE = os.getenv("DAILY_RESULTS_STATE_FILE", ".daily_results_digest_state.json")
DB_PATH = os.getenv("DB_PATH", "marketmunafa_seen.sqlite3")
THUMBNAIL_DIR = "thumbnails"
os.makedirs(THUMBNAIL_DIR, exist_ok=True)

MIN_MARKET_CAP_CR = float(os.getenv("MIN_MARKET_CAP_CR", "500.0"))
MAX_NEW_RESULTS_PER_RUN = int(os.getenv("MAX_NEW_RESULTS_PER_RUN", "10"))
MAX_ITEMS_PER_FEED = int(os.getenv("MAX_ITEMS_PER_FEED", "100"))
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", "20"))
MAX_TEXT_CHARS = int(os.getenv("MAX_TEXT_CHARS", "20000"))
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "35"))
MAX_FIX_ROUNDS = 2
RESULTS_LAYOUT_VERSION = 3  # Bump to trigger 1-time clean refresh of today's Results Digest

POST_TO_WEBSITE = os.getenv("POST_TO_WEBSITE", "true").lower() == "true"
SEND_TO_TELEGRAM = os.getenv("SEND_TO_TELEGRAM", "true").lower() == "true"

ALL_SUPPORTED_LANGS = ("en", "gu", "hi", "ta", "te")
_env_langs = [x.strip().lower() for x in os.getenv("PUBLISH_LANGS", "en,hi").split(",") if x.strip()]
ACTIVE_LANGS = tuple(lc for lc in ALL_SUPPORTED_LANGS if lc in _env_langs) or ALL_SUPPORTED_LANGS
if "en" not in ACTIVE_LANGS:
    ACTIVE_LANGS = ("en",) + ACTIVE_LANGS

SCRIPT_RANGES = {
    "gu": r"\u0A80-\u0AFF",
    "hi": r"\u0900-\u097F",
    "ta": r"\u0B80-\u0BFF",
    "te": r"\u0C00-\u0C7F",
}
ARABIC_URDU_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
UNSUPPORTED_SCRIPT_RE = re.compile(r"[\u0980-\u0A7F\u0B00-\u0B7F\u0C80-\u0D7F\u0400-\u04FF\u4E00-\u9FFF]")
INDIC_DIGIT_TRANS = str.maketrans({
    chr(base + d): str(d)
    for base in [0x0966, 0x0AE6, 0x0BE6, 0x0C66]
    for d in range(10)
})

FEEDS = [
    ("result", "https://www.bseindia.com/Data/XML/FinancialResultsFeed.aspx"),
    ("result", "https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml"),
]

LANG_UI = {
    "en": {
        "name": "English", "btn": "English", "in_lang": "en-IN",
        "font_css": "'Inter', 'Segoe UI', Roboto, Arial, sans-serif",
        "kicker": "Daily Quarterly Results Digest • Official BSE/NSE Filings",
        "table_title": "Today's Quarterly Results at a Glance",
        "th_company": "Company", "th_rev": "Revenue (YoY)", "th_pat": "Net Profit (YoY)", "th_period": "Period",
        "briefs_title": "Company-Wise Key Facts",
        "lbl_rev": "Revenue", "lbl_ebitda": "EBITDA", "lbl_pat": "Net Profit (PAT)",
        "lbl_mcap": "Market Cap", "lbl_pe": "Stock P/E", "lbl_de": "Debt / Equity",
        "lbl_filing": "Official Exchange Filing PDF",
        "faq_title": "Quick FAQs on Today's Results", "q_prefix": "Q:",
        "also_read": "Also Read on Market Munafa",
        "res_dash": "Live Quarterly Results Dashboard",
        "ord_dash": "Corporate Order Wins Tracker",
        "live_dash": "Live Market Screener (NSE/BSE)",
        "disclaimer_lbl": "Disclaimer",
        "disclaimer_txt": "This daily results digest compiles verified BSE/NSE financial filings and public ratios purely for informational and educational purposes. It is not SEBI-registered investment advice or a buy/sell recommendation.",
    },
    "gu": {
        "name": "Gujarati", "btn": "ગુજરાતી", "in_lang": "gu-IN",
        "font_css": "'Noto Sans Gujarati', 'Inter', 'Segoe UI', Roboto, Arial, sans-serif",
        "kicker": "આજના તમામ કંપની રિઝલ્ટ — ટૂંકી હકીકત (BSE/NSE)",
        "table_title": "એક નજરમાં આજના તમામ ક્વાર્ટરલી રિઝલ્ટ",
        "th_company": "કંપની", "th_rev": "આવક (YoY)", "th_pat": "ચોખ્ખો નફો (YoY)", "th_period": "ક્વાર્ટર",
        "briefs_title": "કંપની મુજબ ટૂંકી હકીકત",
        "lbl_rev": "આવક (Revenue)", "lbl_ebitda": "EBITDA", "lbl_pat": "ચોખ્ખો નફો (PAT)",
        "lbl_mcap": "માર્કેટ કેપ", "lbl_pe": "સ્ટોક P/E", "lbl_de": "ડેબ્ટ / ઇક્વિટી",
        "lbl_filing": "સત્તાવાર રિઝલ્ટ PDF ફાઈલિંગ",
        "faq_title": "આજના રિઝલ્ટ અંગે મુખ્ય સવાલો (FAQs)", "q_prefix": "પ્ર:",
        "also_read": "Market Munafa પર વધુ વાંચો",
        "res_dash": "લાઈવ ક્વાર્ટરલી રિઝલ્ટ્સ ડેશબોર્ડ",
        "ord_dash": "કોર્પોરેટ ઓર્ડર ટ્રેકર",
        "live_dash": "લાઈવ માર્કેટ સ્ક્રીનર (NSE/BSE)",
        "disclaimer_lbl": "ડિસ્ક્લેમર",
        "disclaimer_txt": "આ દૈનિક રિઝલ્ટ અહેવાલ માત્ર માહિતી અને શૈક્ષણિક હેતુ માટે સત્તાવાર BSE/NSE ફાઈલિંગ અને પબ્લિક ડેટા પર આધારિત છે. આ કોઈ SEBI-રજિસ્ટર્ડ રોકાણ સલાહ નથી.",
    },
    "hi": {
        "name": "Hindi", "btn": "हिन्दी", "in_lang": "hi-IN",
        "font_css": "'Noto Sans Devanagari', 'Inter', 'Segoe UI', Roboto, Arial, sans-serif",
        "kicker": "आज के सभी तिमाही नतीजे — संक्षिप्त तथ्य (BSE/NSE)",
        "table_title": "एक नज़र में आज के सभी तिमाही नतीजे",
        "th_company": "कंपनी", "th_rev": "आय (YoY)", "th_pat": "शुद्ध मुनाफा (YoY)", "th_period": "तिमाही",
        "briefs_title": "कंपनी-वार मुख्य बातें",
        "lbl_rev": "आय (Revenue)", "lbl_ebitda": "EBITDA", "lbl_pat": "शुद्ध मुनाफा (PAT)",
        "lbl_mcap": "मार्केट कैप", "lbl_pe": "स्टॉक P/E", "lbl_de": "डेट / इक्विटी",
        "lbl_filing": "आधिकारिक रिजल्ट PDF फाइलिंग",
        "faq_title": "आज के नतीजों से जुड़े मुख्य सवाल (FAQs)", "q_prefix": "प्र:",
        "also_read": "Market Munafa पर यह भी पढ़ें",
        "res_dash": "लाइव तिमाही नतीजे डैशबोर्ड",
        "ord_dash": "कॉर्पोरेट ऑर्डर ट्रैकर",
        "live_dash": "लाइव मार्केट स्क्रीनर (NSE/BSE)",
        "disclaimer_lbl": "डिस्क्लेमर",
        "disclaimer_txt": "यह दैनिक रिपोर्ट केवल जानकारी और शैक्षणिक उद्देश्य के लिए आधिकारिक BSE/NSE फाइलिंग और पब्लिक डेटा पर आधारित है। यह कोई SEBI-रजिस्टर्ड निवेश सलाह नहीं है।",
    },
    "ta": {
        "name": "Tamil", "btn": "தமிழ்", "in_lang": "ta-IN",
        "font_css": "'Noto Sans Tamil', 'Inter', 'Segoe UI', Roboto, Arial, sans-serif",
        "kicker": "இன்றைய காலாண்டு நிதி முடிவுகள் — சுருக்கமான விவரம் (BSE/NSE)",
        "table_title": "இன்றைய காலாண்டு முடிவுகள் ஒரு பார்வையில்",
        "th_company": "நிறுவனம்", "th_rev": "வருவாய் (YoY)", "th_pat": "நிகர லாபம் (YoY)", "th_period": "காலாண்டு",
        "briefs_title": "நிறுவனம் வாரியான முக்கிய விவரங்கள்",
        "lbl_rev": "வருவாய்", "lbl_ebitda": "EBITDA", "lbl_pat": "நிகர லாபம் (PAT)",
        "lbl_mcap": "சந்தை மதிப்பு", "lbl_pe": "பங்கு P/E", "lbl_de": "கடன் / பங்கு",
        "lbl_filing": "அதிகாரப்பூர்வ PDF அறிக்கை",
        "faq_title": "இன்றைய முடிவுகள் குறித்த கேள்விகள் (FAQs)", "q_prefix": "கே:",
        "also_read": "Market Munafa-வில் மேலும் படிக்க",
        "res_dash": "நேரடி காலாண்டு முடிவுகள்",
        "ord_dash": "கார்ப்பரேட் ஆர்டர் டிராக்கர்",
        "live_dash": "நேரலை சந்தை ஸ்கிரீனர்",
        "disclaimer_lbl": "பொறுப்புத் துறப்பு",
        "disclaimer_txt": "இந்த தினசரி தொகுப்பு அதிகாரப்பூர்வ BSE/NSE அறிக்கைகளின் அடிப்படையில் தகவல் நோக்கத்திற்காக மட்டுமே. இது முதலீட்டு ஆலோசனை அல்ல.",
    },
    "te": {
        "name": "Telugu", "btn": "తెలుగు", "in_lang": "te-IN",
        "font_css": "'Noto Sans Telugu', 'Inter', 'Segoe UI', Roboto, Arial, sans-serif",
        "kicker": "నేటి త్రైమాసిక ఫలితాలు — సంక్షిప్త వివరాలు (BSE/NSE)",
        "table_title": "ఒకే చూపులో నేటి త్రైమాసిక ఫలితాలు",
        "th_company": "కంపెనీ", "th_rev": "ఆదాయం (YoY)", "th_pat": "నికర లాభం (YoY)", "th_period": "త్రైమాసికం",
        "briefs_title": "కంపెనీ వారీ ముఖ్య వివరాలు",
        "lbl_rev": "ఆదాయం", "lbl_ebitda": "EBITDA", "lbl_pat": "నికర లాభం (PAT)",
        "lbl_mcap": "మార్కెట్ క్యాప్", "lbl_pe": "స్టాక్ P/E", "lbl_de": "డెట్ / ఈక్విటీ",
        "lbl_filing": "అధికారిక ఫలితాల PDF",
        "faq_title": "నేటి ఫలితాలపై ముఖ్య ప్రశ్నలు (FAQs)", "q_prefix": "ప్ర:",
        "also_read": "Market Munafa లో మరిన్ని వార్తలు",
        "res_dash": "లైవ్ త్రైమాసిక ఫలితాలు",
        "ord_dash": "కార్పొరేట్ ఆర్డర్ ట్రాకర్",
        "live_dash": "లైవ్ మార్కెట్ స్క్రీనర్",
        "disclaimer_lbl": "గమనిక (Disclaimer)",
        "disclaimer_txt": "ఈ రోజువారీ నివేదిక అధికారిక BSE/NSE ఫైలింగ్స్ ఆధారంగా కేవలం సమాచారం కోసం మాత్రమే. ఇది పెట్టుబడి సలహా కాదు.",
    },
}

BANNED_AI_AND_SEBI_PHRASES = [
    "delve into", "tapestry", "in conclusion", "in summary", "game-changer",
    "testament to", "ever-evolving", "pivotal moment", "in a significant development",
    "in a major development", "further cementing", "marks a major milestone",
    "serving as a catalyst", "looking ahead,", "going forward,", "moving forward,",
    "moreover,", "furthermore,", "additionally,", "notably,", "crucially,",
    "in this article", "let's explore", "poised to benefit", "all eyes are on",
    "buy now", "strong buy", "sell now", "target price", "price target", "stop loss",
    "multibagger", "will surge", "will rally", "guaranteed profit", "should buy",
    "ai-generated", "automated bot", "chatgpt", "gemini ai", "બોટ દ્વારા", "बॉट द्वारा",
    "ટાર્ગેટ પ્રાઇસ", "શેર વધશે", "મલ્ટીબેગર", "ખરીદી કરો",
    "टारगेट प्राइस", "शेयर भागेगा", "मल्टीबैगर", "खरीदारी करें",
    "વધુમાં,", "વધુમાં જણાવીએ તો", "તદુપરાંત", "આ ઉપરાંત,", "નોંધનીય છે કે",
    "ઉલ્લેખનીય છે કે", "એકંદરે,", "અંતમાં,", "આ લેખમાં", "ચાલો જાણીએ",
    "इसके अलावा", "इसके अतिरिक्त", "गौरतलब है कि", "उल्लेखनीय है कि",
    "निष्कर्ष के तौर पर", "संक्षेप में,", "कुल मिलाकर,", "अंत में,", "इस लेख में", "आइए जानते हैं",
]

AUTO_CLEAN_PATTERNS = [
    (r"\bmoreover,\s*", ""),
    (r"\bfurthermore,\s*", ""),
    (r"\badditionally,\s*", ""),
    (r"\bnotably,\s*", ""),
    (r"\bcrucially,\s*", ""),
    (r"\bin conclusion,?\s*", ""),
    (r"\bin summary,?\s*", ""),
    (r"\blooking ahead,?\s*", ""),
    (r"\bgoing forward,?\s*", ""),
    (r"\bbolsters\b", "adds to"),
    (r"\breinforces\b", "supports"),
    (r"ત્રૈમાસિક", "ક્વાર્ટરલી"),
    (r"त्रैमासिक", "तिमाही"),
    (r"વધુમાં જણાવીએ તો,?\s*", ""),
    (r"નોંધનીય છે કે,?\s*", ""),
    (r"ઉલ્લેખનીય છે કે,?\s*", ""),
    (r"તદુપરાંત,?\s*", ""),
    (r"આ ઉપરાંત,?\s*", ""),
    (r"ચાલો જાણીએ,?\s*", ""),
    (r"इसके अलावा,?\s*", ""),
    (r"इसके अतिरिक्त,?\s*", ""),
    (r"गौरतलब है कि,?\s*", ""),
    (r"उल्लेखनीय है कि,?\s*", ""),
    (r"निष्कर्ष के तौर पर,?\s*", ""),
    (r"आइए जानते हैं,?\s*", ""),
]

HUMAN_RESULT_DIGEST_MANDATE = """
STRICT 100% HUMAN-WRITTEN NEWSPAPER RESULTS DIGEST RULES (ZERO AI / ZERO BOT FEEL):
- Write like a real senior Indian business journalist (Mint / Economic Times / Divya Bhaskar / Gujarat Samachar / Dainik Bhaskar) filing a crisp, factual "Daily Quarterly Results — Quick Facts" brief.
- SHORT, CRISP & TO THE POINT ("ટૂંકી હકીકત"): No long textbook essays, no corporate fluff. Give exact Revenue, Net Profit (PAT), YoY % change, and balance-sheet/valuation context directly in 2-3 clear sentences per company.
- ZERO AI PHRASES: Strictly ban "delve", "robust", "pivotal", "bolsters", "reinforces", "moreover", "furthermore", "additionally", "notably", "in conclusion", "looking ahead", "in this article", "વધુમાં,", "તદુપરાંત", "નોંધનીય છે કે", "એકંદરે,", "અંતમાં,", "આ લેખમાં", "ચાલો જાણીએ", "इसके अलावा", "गौरतलब है कि", "निष्कर्ष के तौर पर", "कुल मिलाकर".
- ZERO SEBI VIOLATIONS: Never write buy/sell tips, price targets, stop-loss, or stock price predictions.
- ZERO HALLUCINATED NUMBERS: Use ONLY the exact verified ₹ Crore figures and ratios given in the JSON below. Keep all numbers in English digits (0-9).
- At most 1 em-dash ("—") in the entire text.
""".strip()

REVISED_RESULT_PATTERN = re.compile(
    r"\b(revised|corrigendum|rectification|errata|addendum|re-?submission|resubmission|re-?filed|refiled|clarification\s+on\s+(?:financial\s+)?results?)\b",
    flags=re.I,
)

STOP_WORDS_REGEX = re.compile(
    r"\b(q1|q2|q3|q4|fy\d+|results|result|consolidated|standalone|pat|net|profit|revenue|sales|income|ebitda|"
    r"ltd|limited|india|indian|industries|industry|pvt|private|corp|corporation|company|co|enterprises|group)\b",
    flags=re.I,
)

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("marketmunafa_results")


# ==========================================
# 2. RATE LIMITER & CORE HELPERS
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

    def can_call(self, min_needed=1):
        return self.remaining_today() >= min_needed

    def wait_and_record(self):
        if not self.can_call(1):
            return False
        now = time.monotonic()
        while self.minute_timestamps and (now - self.minute_timestamps[0]) >= 60.0:
            self.minute_timestamps.popleft()
        if len(self.minute_timestamps) >= self.max_per_minute:
            sleep_for = 60.0 - (now - self.minute_timestamps[0]) + 0.3
            if sleep_for > 0:
                log.info("Gemini rate limit (%d/min). Sleeping %.1fs...", self.max_per_minute, sleep_for)
                time.sleep(sleep_for)
        self.minute_timestamps.append(time.monotonic())
        self.state["count"] = int(self.state.get("count", 0)) + 1
        self._save_state()
        return True


class DailyGeminiQuotaExhausted(RuntimeError):
    pass


GEMINI_LIMITER = GeminiRateLimiter(GEMINI_MAX_PER_MINUTE, GEMINI_MAX_PER_DAY, GEMINI_STATE_FILE)


def get_ist_now():
    return datetime.now(IST_TZ)


def strip_html(html_str):
    return " ".join(re.sub(r"<[^>]+>", " ", str(html_str or "")).split())


def clean_text(value):
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", str(value).replace("\x00", " "))).strip()


def clean_short_company_name(name, max_len=28):
    """Trims company name cleanly on word boundaries without ever cutting a word in half."""
    s = " ".join(str(name or "").split()).strip()
    if len(s) <= max_len:
        return s
    no_suffix = re.sub(r"\b(?:private\s+limited|pvt\.?\s*ltd\.?|limited|ltd\.?)\b\.?$", "", s, flags=re.I).strip(" ,.-")
    if no_suffix and len(no_suffix) <= max_len:
        return no_suffix
    cand = no_suffix or s
    if len(cand) <= max_len:
        return cand
    cut = cand[:max_len].rsplit(" ", 1)[0].strip(" ,.-")
    return cut if len(cut) >= 4 else cand[:max_len].strip()


def clean_human_text(obj):
    if isinstance(obj, str):
        s = obj.translate(INDIC_DIGIT_TRANS)
        if s.count("—") > 1:
            parts = s.split("—")
            s = parts[0] + "—" + " - ".join(parts[1:])
        for pat, rep in AUTO_CLEAN_PATTERNS:
            s = re.sub(pat, rep, s, flags=re.IGNORECASE)
        return s.strip()
    if isinstance(obj, list):
        return [clean_human_text(x) for x in obj]
    if isinstance(obj, dict):
        return {k: clean_human_text(v) for k, v in obj.items()}
    return obj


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
    m_dmy4 = re.search(
        r"\b(?:\d{1,2}(?:st|nd|rd|th)?[\s,./-]+)?(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s,./-]+(?:\d{1,2}(?:st|nd|rd|th)?[\s,./-]+)?(20\d{2})\b",
        s, flags=re.I,
    )
    if m_dmy4:
        return f"{m_dmy4.group(1).capitalize()[:3]} {m_dmy4.group(2)}"
    m_date = re.search(r"\b(?:30|31|28|29)[\s./-]+(0?3|0?6|0?9|12)[\s./-]+(20\d{2}|\d{2})\b", s)
    if m_date:
        mm = int(m_date.group(1))
        yy = "20" + m_date.group(2) if len(m_date.group(2)) == 2 else m_date.group(2)
        return f"{({3: 'Mar', 6: 'Jun', 9: 'Sep', 12: 'Dec'}.get(mm, 'Sep'))} {yy}"
    m_word2 = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s,/-]+(\d{2})\b", s, flags=re.I)
    if m_word2 and 20 <= int(m_word2.group(2)) <= 29:
        return f"{m_word2.group(1).capitalize()[:3]} 20{m_word2.group(2)}"
    return s[:12]


def _period_to_ym(period_label):
    s = str(period_label or "").strip()
    if not s:
        return None
    short = shorten_period_label(s)
    m = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(20\d{2})\b", short, flags=re.I)
    if m:
        mon_map = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
        return (int(m.group(2)), mon_map[m.group(1).lower()[:3]])
    mq = re.search(r"\bQ([1-4])\s*FY\s*(\d{2,4})\b", s, flags=re.I)
    if mq:
        q_num, fy_raw = int(mq.group(1)), int(mq.group(2))
        fy_year = (2000 + fy_raw) if fy_raw < 100 else fy_raw
        return {1: (fy_year - 1, 6), 2: (fy_year - 1, 9), 3: (fy_year - 1, 12), 4: (fy_year, 3)}[q_num]
    return None


def is_stale_result_period(period_label):
    ym = _period_to_ym(period_label)
    if not ym:
        return False
    try:
        return (get_ist_now() - datetime(ym[0], ym[1], 28, tzinfo=IST_TZ)).days > 170
    except Exception:
        return False


def extract_quarter_period_from_text(text):
    s = str(text or "")
    m_end = re.search(
        r"(?:ended|ending)\s*(?:on\s*)?"
        r"((?:\d{1,2}(?:st|nd|rd|th)?[\s,./-]+)?(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s,./-]+(?:\d{1,2}(?:st|nd|rd|th)?[\s,./-]+)?(?:20\d{2})"
        r"|(?:30|31|28|29)[\s./-]+(?:0?3|0?6|0?9|12)[\s./-]+(?:20\d{2}|\d{2}))",
        s, flags=re.I,
    )
    if m_end:
        parsed = shorten_period_label(m_end.group(1))
        if _period_to_ym(parsed):
            return parsed
    mq = re.search(r"\b(Q[1-4]\s*FY\s*\d{2,4})\b", s, flags=re.I)
    if mq:
        ym = _period_to_ym(mq.group(1))
        if ym:
            return f"{({3: 'Mar', 6: 'Jun', 9: 'Sep', 12: 'Dec'}.get(ym[1], 'Sep'))} {ym[0]}"
    return ""


# ==========================================
# 3. SQLITE SEEN DB & DAILY DIGEST STATE
# ==========================================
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


def get_daily_results_slug(now_ist=None):
    dt = now_ist or get_ist_now()
    return f"today-quarterly-results-{dt.strftime('%d-%b-%Y').lower()}"


def build_dynamic_results_digest_slug(results, now_ist=None):
    """Builds a crisp SEO slug anchored to today's top/largest quarterly result company."""
    dt = now_ist or get_ist_now()
    date_part = dt.strftime("%d-%b-%Y").lower()
    valid = [r for r in (results or []) if isinstance(r, dict) and r.get("company_name")]
    if not valid:
        return get_daily_results_slug(dt)
    ranked = sorted(
        valid,
        key=lambda x: (float(x.get("market_cap_num") or 0), float((x.get("net_profit") or {}).get("curr_num") or 0)),
        reverse=True,
    )
    def _co_slug(name):
        s = re.sub(r"\b(?:private\s+limited|pvt\.?\s*ltd\.?|limited|ltd\.?|india)\b", " ", str(name or ""), flags=re.I)
        toks = [w for w in re.sub(r"[^a-z0-9]+", " ", s.lower()).split() if len(w) >= 2]
        return "-".join(toks[:2]).strip("-")
    lead_s = _co_slug(ranked[0].get("company_name"))
    if not lead_s:
        return get_daily_results_slug(dt)
    q_tag = re.sub(r"[^a-z0-9]+", "-", str(ranked[0].get("quarter_label") or "").lower()).strip("-")
    q_part = q_tag if re.fullmatch(r"q[1-4]-fy\d{2}", q_tag) else "quarterly"
    if len(ranked) >= 2:
        sec_s = _co_slug(ranked[1].get("company_name"))
        if sec_s and sec_s != lead_s:
            cand2 = f"{lead_s}-{sec_s}-{q_part}-results-{date_part}"
            if len(cand2) <= 68:
                return cand2
    cand = f"{lead_s}-{q_part}-results-{date_part}"
    return re.sub(r"-{2,}", "-", cand).strip("-")[:68].rstrip("-")


def load_daily_results_state():
    now_ist = get_ist_now()
    today_str = now_ist.strftime("%Y-%m-%d")
    slug = get_daily_results_slug(now_ist)
    state = {
        "date": today_str,
        "slug": slug,
        "prev_slugs": [],
        "layout_ver": 1,
        "results": [],
        "published_langs": [],
        "last_published_count": 0,
        "thumb_url": "",
    }
    if os.path.exists(DAILY_RESULTS_STATE_FILE):
        try:
            with open(DAILY_RESULTS_STATE_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict) and saved.get("date") == today_str:
                state.update(saved)
        except Exception as exc:
            log.warning("Daily results state load warning: %s", exc)
    for r in state["results"]:
        if isinstance(r, dict) and r.get("company_name"):
            r["short_company_name"] = clean_short_company_name(r.get("short_company_name") or r["company_name"])
    if state["results"]:
        state["slug"] = build_dynamic_results_digest_slug(state["results"], now_ist)
    else:
        state["slug"] = slug
    return state


def save_daily_results_state(state):
    try:
        with open(DAILY_RESULTS_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        log.warning("Daily results state save warning: %s", exc)


# ==========================================
# 4. NETWORK, SCREENER & BSE/NSE FEEDS
# ==========================================
def get_url(url, extra_headers=None):
    profiles = ["chrome120", "chrome110", "edge101", "chrome104"]
    is_nse = "nseindia.com" in url.lower()
    last_err = None
    for attempt in range(3):
        try:
            headers = {
                "Accept": "application/json, application/rss+xml, application/xml, text/xml, application/pdf, text/html, */*",
                "Accept-Language": "en-IN,en;q=0.9",
                "Referer": "https://www.nseindia.com/" if is_nse else "https://www.bseindia.com/",
                "Origin": "https://www.nseindia.com" if is_nse else "https://www.bseindia.com",
            }
            if extra_headers:
                headers.update(extra_headers)
            resp = c_requests.get(url, impersonate=profiles[attempt % len(profiles)], headers=headers, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            return resp
        except Exception as exc:
            last_err = exc
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Could not fetch {url}: {last_err}")


def local_name(tag):
    return tag.rsplit("}", 1)[-1].lower()


def child_text(node, names):
    for child in list(node):
        if local_name(child.tag) in names and child.text:
            return child.text.strip()
    return ""


def extract_scrip_code(text):
    m = re.search(r"\b(5\d{5})\b", str(text))
    return m.group(1) if m else ""


def clean_company_core_name(raw_title):
    if not raw_title:
        return ""
    clean = re.sub(r"\(\d+\)", " ", html.unescape(str(raw_title)))
    clean = clean.split("|")[0].split(":")[0].split(" - ")[0].split(" – ")[0]
    clean = STOP_WORDS_REGEX.sub(" ", re.sub(r"\b\d+(?:\.\d+)?%?\b", " ", clean))
    words = [re.sub(r"[^a-zA-Z]", "", w).lower() for w in clean.split() if len(re.sub(r"[^a-zA-Z]", "", w)) >= 2]
    return "".join(words[:2]) if words else ""


def normalize_company_key(title, doc_type="result"):
    core = clean_company_core_name(title)
    return f"{doc_type}_{core}" if (core and doc_type) else core


def extract_file_key(url):
    if not url:
        return ""
    fname = urlparse(url).path.lower().rsplit("/", 1)[-1].strip()
    return fname if fname.endswith((".pdf", ".xml", ".xbrl")) else ""


def is_mutual_fund_nav_spam(title, description, scripcode=""):
    t_low = (title + " " + description).lower()
    if str(scripcode).startswith("90") and len(str(scripcode)) >= 6:
        return True
    return any(p in t_low for p in ("nav as on", "nav as of", "current expense ratio", "monthly portfolio", "idcw reinvest", "direct plan - growth", "municipal corporation"))


def is_revised_or_corrigendum_filing(item, source_text=""):
    if REVISED_RESULT_PATTERN.search(f"{item.get('title', '')} {item.get('description', '')}"):
        return True
    if source_text and re.search(r"\b(revised\s+(?:unaudited|audited|standalone|consolidated|financial)\s+results?|corrigendum\s+to\s+(?:the\s+)?financial\s+results?)\b", str(source_text)[:1800], flags=re.I):
        return True
    return False


def is_valid_result_item(item):
    td = (item["title"] + " " + item["description"]).lower()
    if is_revised_or_corrigendum_filing(item):
        return False
    ignore = ("investor meet", "earning call", "earnings call", "conference call", "audio recording", "transcript of", "prior intimation", "newspaper publication", "trading window", "loss of share", "postal ballot", "scrutinizer report", "regulation 74(5)", "independent director", "board meeting intimation", "intimation of board meeting", "outcome of agm")
    if any(w in td for w in ignore):
        return False
    res_words = ("financial result", "unaudited financial", "audited financial", "quarterly result", "half year result", "annual result", "standalone result", "consolidated result")
    return item["kind"] == "result" or any(w in td for w in res_words)


def _extract_quarters_from_soup(soup):
    q_data = {"quarters_text": "", "q_all_labels": [], "q_all_rev": [], "q_all_np": []}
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
            continue
        r_title = cols[0].lower().replace("+", "").strip()
        all_nums = [to_float(c_val) for c_val in cols[1:]]
        if r_title in ("sales", "revenue", "revenue from operations", "interest earned") and any(all_nums):
            q_data["q_all_rev"] = all_nums
            q_lines.append(" | ".join(cols))
        elif r_title in ("net profit", "profit after tax") and any(all_nums):
            q_data["q_all_np"] = all_nums
            q_lines.append(" | ".join(cols))
    if headers and q_lines:
        q_data["quarters_text"] = "Quarters Header: " + " | ".join(headers) + "\n" + "\n".join(q_lines)
    return q_data


def get_screener_fundamentals(comp_title, scrip_code=""):
    clean_name = re.sub(r"\b(ltd|limited|india|industries|corp|corporation|pvt)\b", "", re.sub(r"\(\d+\)", "", comp_title).split("-")[0].strip(), flags=re.I).strip()
    words = [w for w in clean_name.split() if len(w) > 1]
    queries = [q for q in [str(scrip_code).strip(), clean_name] if q]
    info = {
        "screener_company_name": "", "bse_code": scrip_code or "", "price_str": "-", "price_num": 0.0,
        "market_cap": "-", "market_cap_num": 0.0, "cap_label": "Listed", "is_eligible_stock": False,
        "pe_ratio": "-", "roe": "-", "debt_to_equity": "-", "debt_to_equity_num": 0.0,
        "quarters_text": "", "q_all_labels": [], "q_all_rev": [], "q_all_np": [],
    }
    for q in dict.fromkeys(queries):
        try:
            res = c_requests.get(f"https://www.screener.in/api/company/search/?q={urllib.parse.quote(q)}", impersonate="chrome120", timeout=12)
            if res.status_code != 200 or not isinstance(res.json(), list) or not res.json():
                continue
            first_hit = res.json()[0]
            hit_name = str(first_hit.get("name") or "").strip()
            if q != scrip_code and words and words[0].lower() not in hit_name.lower():
                continue
            raw_url = str(first_hit["url"]).strip()
            base_url = re.sub(r"/consolidated/?$", "/", raw_url)
            c_res = c_requests.get("https://www.screener.in" + base_url.rstrip("/") + "/consolidated/", impersonate="chrome120", timeout=15)
            if c_res.status_code != 200:
                c_res = c_requests.get("https://www.screener.in" + raw_url, impersonate="chrome120", timeout=15)
            if c_res.status_code != 200:
                continue
            if scrip_code and not re.search(rf"\b{re.escape(str(scrip_code))}\b", c_res.text):
                continue
            soup = BeautifulSoup(c_res.content, "html.parser")
            q_ext = _extract_quarters_from_soup(soup)
            if not any(q_ext["q_all_rev"]) and not any(q_ext["q_all_np"]):
                st_res = c_requests.get("https://www.screener.in" + base_url, impersonate="chrome120", timeout=15)
                if st_res.status_code == 200:
                    st_q = _extract_quarters_from_soup(BeautifulSoup(st_res.content, "html.parser"))
                    if any(st_q["q_all_rev"]) or any(st_q["q_all_np"]):
                        q_ext = st_q
            info.update(q_ext)
            info["screener_company_name"] = hit_name
            if not info["bse_code"]:
                m_bse = re.search(r"BSE:\s*(\d{6})", c_res.text, flags=re.I)
                if m_bse:
                    info["bse_code"] = m_bse.group(1)
            top_ratios = soup.find("ul", id="top-ratios")
            if top_ratios:
                for li in top_ratios.find_all("li"):
                    t = " ".join(li.get_text(" ", strip=True).split())
                    nums = [s.get_text(strip=True) for s in li.find_all("span", class_="number") if s.get_text(strip=True)]
                    num_txt = nums[0] if nums else ""
                    if "Current Price" in t and num_txt:
                        info["price_str"], info["price_num"] = f"₹{num_txt}", to_float(num_txt)
                    elif "Market Cap" in t and num_txt:
                        info["market_cap"], info["market_cap_num"] = f"₹{num_txt} Cr", to_float(num_txt)
                        mc = info["market_cap_num"]
                        info["cap_label"] = "Large Cap" if mc >= 20000 else ("Mid Cap" if mc >= 5000 else ("Small Cap" if mc >= 500 else "Micro Cap"))
                    elif ("Stock P/E" in t or t.startswith("P/E")) and num_txt:
                        info["pe_ratio"] = num_txt
                    elif "ROE" in t and num_txt:
                        info["roe"] = f"{num_txt}%"
                    elif ("Debt to equity" in t or t.startswith("Debt to")) and num_txt:
                        info["debt_to_equity"], info["debt_to_equity_num"] = num_txt, float(to_float(num_txt))
            if info["market_cap_num"] >= MIN_MARKET_CAP_CR:
                info["is_eligible_stock"] = True
            break
        except Exception as exc:
            log.warning("Screener warning (%s): %s", q, exc)
    return info


def is_quarter_already_on_screener(period_label, screener_info):
    target_ym = _period_to_ym(period_label)
    if not target_ym or not screener_info:
        return False, ""
    labels = screener_info.get("q_all_labels") or []
    revs = screener_info.get("q_all_rev") or []
    nps = screener_info.get("q_all_np") or []
    max_ym, max_lbl = None, ""
    for idx, lbl in enumerate(labels):
        ym = _period_to_ym(lbl)
        if not ym:
            continue
        has_data = (float(revs[idx]) if idx < len(revs) else 0.0) != 0.0 or (float(nps[idx]) if idx < len(nps) else 0.0) != 0.0
        if has_data and (max_ym is None or ym > max_ym):
            max_ym, max_lbl = ym, str(lbl)
        if ym == target_ym and has_data:
            return True, f"Quarter '{lbl}' already on Screener"
    if max_ym and target_ym < max_ym:
        return True, f"PDF period '{period_label}' older than Screener '{max_lbl}'"
    return False, ""


def has_prior_bse_result_in_45_days(scrip_code):
    sc = re.sub(r"\D", "", str(scrip_code or "")).strip()
    if len(sc) != 6:
        return False, ""
    ist_now = get_ist_now()
    api_url = (
        f"https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
        f"?pageno=1&strCat=Result&strPrevDate={(ist_now - timedelta(days=45)).strftime('%Y%m%d')}"
        f"&strScrip={sc}&strSearch=P&strToDate={(ist_now - timedelta(days=3)).strftime('%Y%m%d')}&strType=C&subcategory=-1"
    )
    try:
        rows = (get_url(api_url).json() or {}).get("Table", [])
        skip = ("investor meet", "earning call", "conference call", "transcript", "prior intimation", "newspaper publication", "trading window", "board meeting intimation")
        hits = ("financial result", "unaudited financial", "audited financial", "quarterly result", "standalone", "consolidated")
        for r in rows:
            blob = f"{r.get('NEWSSUB','')} {r.get('HEADLINE','')} {r.get('MORE','')}".lower()
            if not any(w in blob for w in skip) and any(w in blob for w in hits):
                return True, f"Prior BSE Result on {str(r.get('NEWS_DT') or '')[:10]}"
    except Exception:
        pass
    return False, ""


def fetch_bse_pdf_url_by_scrip(scrip_code):
    if not scrip_code:
        return "", ""
    ist_now = get_ist_now()
    for cat in ("Result", "-1"):
        api_url = (
            f"https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
            f"?pageno=1&strCat={cat}&strPrevDate={(ist_now - timedelta(days=5)).strftime('%Y%m%d')}"
            f"&strScrip={scrip_code}&strSearch=P&strToDate={ist_now.strftime('%Y%m%d')}&strType=C&subcategory=-1"
        )
        try:
            for r in (get_url(api_url).json() or {}).get("Table", []):
                attach = str(r.get("ATTACHMENTNAME") or "").strip()
                if attach.lower().endswith(".pdf"):
                    return f"https://www.bseindia.com/xml-data/corpfiling/AttachLive/{attach}", attach
        except Exception:
            pass
    return "", ""


def fetch_bse_json_results():
    ist_now = get_ist_now()
    today_str = ist_now.strftime("%Y%m%d")
    prev_str = (ist_now - timedelta(days=1)).strftime("%Y%m%d")
    output = []
    for page_no in (1, 2, 3):
        api_url = (
            f"https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
            f"?pageno={page_no}&strCat=Result&strPrevDate={prev_str}&strScrip=&strSearch=P&strToDate={today_str}&strType=C&subcategory=-1"
        )
        try:
            rows = (get_url(api_url).json() or {}).get("Table", [])
            if not rows:
                break
            for r in rows:
                comp = str(r.get("SLONGNAME") or "").strip()
                scrip = str(r.get("SCRIP_CD") or "").strip()
                sub = str(r.get("NEWSSUB") or "").strip()
                attach = str(r.get("ATTACHMENTNAME") or "").strip()
                desc = " | ".join(filter(None, [str(r.get("SUBCATNAME") or "").strip(), str(r.get("HEADLINE") or "").strip(), str(r.get("MORE") or "").strip()]))
                title = f"{comp} ({scrip}) - {sub}" if comp else sub
                if not title or is_mutual_fund_nav_spam(title, desc, scrip):
                    continue
                output.append({
                    "kind": "result", "exchange": "BSE",
                    "title": html.unescape(re.sub(r"<[^>]+>", " ", title)).strip(),
                    "company_raw": comp, "scrip_code": scrip,
                    "description": html.unescape(re.sub(r"<[^>]+>", " ", desc)).strip(),
                    "link": f"https://www.bseindia.com/xml-data/corpfiling/AttachLive/{attach}" if attach else "",
                    "attachment_name": attach,
                    "guid": str(r.get("NEWSID") or attach or title),
                })
                if len(output) >= MAX_ITEMS_PER_FEED:
                    break
        except Exception as exc:
            log.warning("BSE JSON API warning (p%d): %s", page_no, exc)
            break
    log.info("BSE JSON API (Result): %d items fetched", len(output))
    return output


def parse_feed(feed_url, feed_kind):
    root = ET.fromstring(get_url(feed_url).content)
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
        direct = [u for u in links if urlparse(u).path.lower().endswith((".pdf", ".xml", ".xbrl"))]
        link = direct[0] if direct else (links[0] if links else "")
        clean_t = html.unescape(re.sub(r"<[^>]+>", " ", title)).strip()
        output.append({
            "kind": feed_kind, "exchange": exchange, "title": clean_t,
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
    pdf_bytes, extracted_pdf_text = None, ""
    if item.get("description"):
        parts.append("FEED DESCRIPTION:\n" + item["description"])
    url = item.get("link") or ""
    attach_name = item.get("attachment_name") or ""
    if (not url or not urlparse(url).path.lower().endswith(".pdf")) and scrip_code:
        r_url, r_att = fetch_bse_pdf_url_by_scrip(scrip_code)
        if r_url:
            url, attach_name = r_url, r_att
            item["link"], item["attachment_name"] = r_url, r_att
    if url and urlparse(url).path.lower().endswith(".pdf"):
        try:
            try:
                resp = get_url(url)
            except Exception:
                if attach_name and "AttachLive" in url:
                    url = f"https://www.bseindia.com/xml-data/corpfiling/AttachHis/{attach_name}"
                    resp = get_url(url)
                    item["link"] = url
                else:
                    raise
            if resp.content[:4] == b"%PDF" or "pdf" in resp.headers.get("Content-Type", "").lower():
                pdf_bytes = resp.content
                text_parts = []
                with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
                    tmp.write(pdf_bytes)
                    tmp.flush()
                    with open(tmp.name, "rb") as f:
                        for page in _PdfReader(f).pages[:MAX_PDF_PAGES]:
                            text_parts.append(page.extract_text() or "")
                extracted_pdf_text = clean_text("\n".join(text_parts))[:MAX_TEXT_CHARS]
                if extracted_pdf_text:
                    parts.append("EXTRACTED PDF TEXT:\n" + extracted_pdf_text)
        except Exception as exc:
            log.warning("PDF download warning for %s: %s", url, exc)
    return clean_text("\n\n".join(parts))[:MAX_TEXT_CHARS], pdf_bytes, len(extracted_pdf_text)


# ==========================================
# 5. GEMINI CALLER & 100x UNIT GUARD
# ==========================================
def parse_json_safely(raw_text):
    if not raw_text:
        return None
    s = re.sub(r"^```json\s*|\s*```$", "", str(raw_text).strip(), flags=re.I).strip()
    m = re.search(r"\{.*\}", s, flags=re.DOTALL)
    cand = m.group(0) if m else s
    for strict_mode in (True, False):
        try:
            return json.loads(cand, strict=strict_mode)
        except Exception:
            pass
    try:
        return json.loads(re.sub(r",\s*([}\]])", r"\1", cand), strict=False)
    except Exception:
        return None


def call_gemini_parsed_json(prompt_text, pdf_bytes=None, temperature=0.25, max_attempts=3, label="JSON"):
    if not GEMINI_API_KEYS:
        raise ValueError("No GEMINI_API_KEY configured.")
    if not GEMINI_LIMITER.wait_and_record():
        raise DailyGeminiQuotaExhausted(f"Daily Gemini limit ({GEMINI_MAX_PER_DAY}/day) reached.")
    last_err = None
    for attempt in range(1, max_attempts + 1):
        for key in GEMINI_API_KEYS:
            try:
                if genai_new is not None and genai_types is not None:
                    client = genai_new.Client(api_key=key)
                    contents = [prompt_text, genai_types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")] if (pdf_bytes and len(pdf_bytes) < 19 * 1024 * 1024) else prompt_text
                    resp = client.models.generate_content(
                        model=GEMINI_MODEL,
                        contents=contents,
                        config=genai_types.GenerateContentConfig(response_mime_type="application/json", temperature=temperature),
                    )
                elif genai_legacy is not None:
                    genai_legacy.configure(api_key=key)
                    model = genai_legacy.GenerativeModel(GEMINI_MODEL, generation_config={"temperature": temperature, "response_mime_type": "application/json"})
                    resp = model.generate_content([prompt_text, {"mime_type": "application/pdf", "data": pdf_bytes}] if (pdf_bytes and len(pdf_bytes) < 19 * 1024 * 1024) else prompt_text)
                else:
                    raise RuntimeError("No Gemini SDK installed.")
                parsed = parse_json_safely(getattr(resp, "text", ""))
                if isinstance(parsed, dict):
                    return parsed
            except Exception as exc:
                last_err = exc
                time.sleep(1.5)
        log.warning("   ⚠️ [%s] Retry %d/%d...", label, attempt, max_attempts)
    raise RuntimeError(f"[{label}] Gemini JSON failed: {last_err}")


def compute_metric_dict(curr_val, prev_val):
    c, p = float(to_float(curr_val)), float(to_float(prev_val))
    if p == 0:
        g_str = "-"
    elif p < 0 and c > 0:
        g_str = "Turnaround"
    elif p > 0 and c < 0:
        g_str = "Swing to Loss"
    elif p < 0 and c < 0:
        g_str = "Loss Reduced" if c > p else "Loss Widened"
    else:
        pct = ((c - p) / abs(p)) * 100.0
        g_str = "999%+" if pct > 999 else ("-999%+" if pct < -999 else f"{'+' if pct > 0 else ''}{pct:.1f}%")
    return {"curr": fmt_num(c), "prev": fmt_num(p), "curr_num": c, "prev_num": p, "growth": g_str}


def auto_fix_and_verify_units(data, screener_info):
    rev, eb, pat = data.get("revenue") or {}, data.get("ebitda") or {}, data.get("net_profit") or {}
    r_c, r_p = float(to_float(rev.get("curr"))), float(to_float(rev.get("prev")))
    e_c, e_p = float(to_float(eb.get("curr"))), float(to_float(eb.get("prev")))
    n_c, n_p = float(to_float(pat.get("curr"))), float(to_float(pat.get("prev")))

    scr_revs = [float(x) for x in (screener_info.get("q_all_rev") or []) if float(x) > 0]
    mcap_cr = float(screener_info.get("market_cap_num") or 0)
    scale_div = 1.0
    if scr_revs and r_c > 0:
        recent_med = sorted(scr_revs[-4:])[len(scr_revs[-4:]) // 2]
        if recent_med > 0:
            if r_c > recent_med * 15.0 and 0.15 <= (r_c / 100.0) / recent_med <= 5.5:
                scale_div = 100.0
                log.warning("UNIT GUARD: Converted Lakhs -> Crores (÷100): %.2f -> %.2f Cr", r_c, r_c / 100.0)
            elif r_c > recent_med * 6.0 and 0.3 <= (r_c / 10.0) / recent_med <= 3.0 and "million" in str(data.get("pdf_original_unit", "")).lower():
                scale_div = 10.0
    elif mcap_cr > 0 and n_c > mcap_cr * 0.45 and "lakh" in str(data.get("pdf_original_unit", "")).lower():
        scale_div = 100.0

    if scale_div > 1.0:
        r_c, r_p = round(r_c / scale_div, 2), round(r_p / scale_div, 2)
        e_c, e_p = round(e_c / scale_div, 2), round(e_p / scale_div, 2)
        n_c, n_p = round(n_c / scale_div, 2), round(n_p / scale_div, 2)

    data["curr_period_label"] = shorten_period_label(data.get("curr_period_label", "Current"))
    data["prev_period_label"] = shorten_period_label(data.get("prev_period_label", "Prev YoY"))
    data["revenue"] = compute_metric_dict(r_c, r_p)
    data["ebitda"] = compute_metric_dict(e_c, e_p)
    data["net_profit"] = compute_metric_dict(n_c, n_p)
    return data


# ==========================================
# 6. STEP 1: EXTRACT SINGLE RESULT FACTS FROM PDF
# ==========================================
def extract_single_result_facts(company_title, scrip_code, source_text, pdf_bytes, screener_info, exchange="BSE"):
    c_clean = screener_info.get("screener_company_name") or re.sub(r"\(\d+\)", "", company_title).split("-")[0].strip()
    scr_q_ref = screener_info.get("quarters_text") or "No Screener historical quarters available"
    prompt = f"""
You are a strict Indian Chartered Accountant & Financial Desk Editor for Market Munafa.
Read the attached official {exchange} Financial Results PDF for {c_clean} and extract 100% VERIFIED quarterly numbers in ₹ CRORES ONLY.

SCREENER HISTORICAL QUARTERS (IN ₹ CRORES — USE FOR SCALE CHECK):
{scr_q_ref}

CRITICAL UNIT CONVERSION:
- Check the PDF header unit ("Rs. in Lakhs", "Rs. in Millions", "Rs. in Thousands", or "Rs. in Crores").
- Convert STRICTLY to ₹ Crores: Lakhs ÷ 100, Millions ÷ 10, Thousands ÷ 10,000.
- Pick 3-Month Quarter Ended columns: latest quarter vs same quarter last year. Prefer Consolidated over Standalone.
- Set `"skip_stock": true` if the PDF is NOT a quarterly financial result table, or if both Revenue and Net Profit are zero, or if results are weak (negative YoY PAT AND YoY revenue growth < 15%).

Return ONLY valid JSON:
{{
  "pdf_table_verified": true,
  "pdf_original_unit": "Lakhs or Crores or Millions or Thousands",
  "skip_stock": false,
  "company_name": "{c_clean}",
  "short_company_name": "Clean short display name (max 24 chars, never cut a word)",
  "quarter_label": "e.g. Q2 FY27 or Q3 FY27",
  "curr_period_label": "e.g. Sep 2026 or Dec 2026",
  "prev_period_label": "e.g. Sep 2025 or Dec 2025",
  "result_type": "Consolidated or Standalone",
  "revenue": {{"curr": "0", "prev": "0"}},
  "ebitda": {{"curr": "0", "prev": "0"}},
  "net_profit": {{"curr": "0", "prev": "0"}},
  "fact_summary": "Crisp 2-sentence plain-English factual summary of revenue, PAT growth, and margin trend (zero AI fluff, zero buy/sell advice)."
}}

Extracted Filing Text:
{source_text[:12000]}
"""
    parsed = call_gemini_parsed_json(prompt, pdf_bytes=pdf_bytes, temperature=0.1, max_attempts=3, label="EXTRACT-RESULT")
    return clean_human_text(auto_fix_and_verify_units(parsed, screener_info))


# ==========================================
# 7. STEP 2: WRITE 100% HUMAN DAILY RESULTS DIGEST (5 LANGUAGES)
# ==========================================
def validate_results_digest_lang(draft, lang_code, results):
    errs = []
    lname = LANG_UI[lang_code]["name"]
    title = str(draft.get("seo_title") or "").strip()
    meta = str(draft.get("meta_description") or "").strip()
    intro = str(draft.get("intro_paragraph") or "").strip()
    briefs = draft.get("company_briefs") or []
    faqs = draft.get("faqs") or []

    if len(title) < 28 or len(title) > 105:
        errs.append(f"seo_title length ({len(title)}) must be 32-95 chars.")
    if len(meta) < 80 or len(meta) > 160:
        errs.append(f"meta_description length ({len(meta)}) must be 85-155 chars.")
    if len(intro) < 40:
        errs.append("intro_paragraph is too short.")
    if len(briefs) < len(results):
        errs.append(f"company_briefs has {len(briefs)} items, expected {len(results)}.")
    if len(faqs) < 3:
        errs.append("Must include 3 concise factual FAQs.")

    blob = " ".join(
        [title, meta, intro]
        + [f"{b.get('heading','')} {b.get('summary','')}" for b in briefs if isinstance(b, dict)]
        + [f"{f.get('q','')} {f.get('a','')}" for f in faqs if isinstance(f, dict)]
    )
    if ARABIC_URDU_RE.search(blob) or UNSUPPORTED_SCRIPT_RE.search(blob):
        errs.append(f"Foreign/unsupported script detected in {lname}.")
    if lang_code != "en":
        for other_c, rng in SCRIPT_RANGES.items():
            if other_c != lang_code and re.search(f"[{rng}]", blob):
                errs.append(f"Cross-script leak from '{other_c}' in {lname}.")
        if len(re.findall(f"[{SCRIPT_RANGES[lang_code]}]", blob)) < 180:
            errs.append(f"Too few {lname} script characters. Write naturally in pure {lname}.")
    hits = [p for p in BANNED_AI_AND_SEBI_PHRASES if p in blob.lower()]
    if hits:
        errs.append(f"Banned AI/SEBI phrases found: {hits[:5]}")
    return errs


def generate_daily_results_digest_lang(results, lang_code, date_display):
    lname = LANG_UI[lang_code]["name"]
    compact = [
        {
            "id": r["id"],
            "company": r["company_name"],
            "short_name": r["short_company_name"],
            "quarter": r["quarter_label"],
            "period": f"{r['curr_period_label']} vs {r['prev_period_label']}",
            "result_type": r["result_type"],
            "revenue_cr": r["revenue"]["curr"],
            "revenue_yoy": r["revenue"]["growth"],
            "ebitda_cr": r["ebitda"]["curr"],
            "ebitda_yoy": r["ebitda"]["growth"],
            "pat_cr": r["net_profit"]["curr"],
            "pat_yoy": r["net_profit"]["growth"],
            "market_cap": r.get("market_cap", "-"),
            "pe_ratio": r.get("pe_ratio", "-"),
            "debt_to_equity": r.get("debt_to_equity", "-"),
            "fact_summary": r.get("fact_summary", ""),
        }
        for r in results
    ]

    voice_map = {
        "gu": "દિવ્ય ભાસ્કર / ગુજરાત સમાચાર બિઝનેસ ડેસ્ક જેવી એકદમ કુદરતી, સરળ અને ટૂંકી ગુજરાતીમાં લખો. અંગ્રેજીનું શાબ્દિક ભાષાંતર બિલકુલ ન કરવું. દરેક કંપની માટે 2-3 સીધા અને સ્પષ્ટ વાક્યોમાં આવક અને નફાની ટૂંકી હકીકત આપો.",
        "hi": "दैनिक भास्कर / मिंट हिन्दी बिजनेस डेस्क जैसी सहज, बोलचाल की सीधी हिन्दी में लिखें। हर कंपनी के लिए 2-3 छोटे और साफ वाक्यों में आय और मुनाफे का संक्षिप्त तथ्य दें।",
        "ta": "Write in crisp, contemporary Dinamalar/Dinamani Tamil business desk style — 2-3 short factual sentences per company.",
        "te": "Write in crisp, contemporary Eenadu/Sakshi Telugu business desk style — 2-3 short factual sentences per company.",
        "en": "Write in crisp, plain Mint / Economic Times Mumbai morning-desk English — 2-3 sharp factual sentences per company, zero corporate fluff.",
    }

    prompt = f"""
You are Sachin Patel, financial editor of Market Munafa, writing today's consolidated "Daily Quarterly Results — Quick Facts" brief for {date_display} in {lname}.

{HUMAN_RESULT_DIGEST_MANDATE}

LANGUAGE & VOICE INSTRUCTION:
{voice_map[lang_code]}

VERIFIED OFFICIAL BSE/NSE RESULTS FOR TODAY ({len(results)} COMPANIES):
{json.dumps(compact, ensure_ascii=False, indent=2)}

REQUIREMENTS:
1. `seo_title`: Crisp, high-CTR {lname} headline (42-86 chars) naming top 2-3 companies + quarterly results + date ({date_display}).
2. `meta_description`: Complete 105-150 char {lname} summary naming top companies and their verified profit/revenue numbers.
3. `intro_paragraph`: ONE crisp 2-3 sentence human opening paragraph summarizing today's key earnings highlights.
4. `company_briefs`: EXACTLY {len(results)} items in the SAME order, matching each `id`:
   - `id`: exact `id` from input
   - `heading`: Crisp natural {lname} heading with company name & quarter (e.g. "Company — Q2 FY27 Results (PAT +34% YoY)")
   - `summary`: Crisp 2-3 sentence human-written "quick fact" paragraph explaining exact Revenue, Net Profit (PAT), YoY move, and debt/valuation standing.
5. `faqs`: 3 short, factual {lname} FAQs naming TODAY'S SPECIFIC COMPANIES (e.g., "<Company Name> નો ચોખ્ખો નફો અને આવક કેટલી રહી?" — NEVER write generic bot questions like "આ માહિતી ક્યાંથી લેવામાં આવી છે?" or "What is the official filing source?").
6. Keep all numbers in English digits (0-9). Keep company names and BSE/NSE/PAT/EBITDA/YoY/P/E acronyms in English.

Return ONLY valid JSON:
{{
  "seo_title": "...",
  "meta_description": "...",
  "intro_paragraph": "...",
  "company_briefs": [
    {{"id": "res_...", "heading": "...", "summary": "..."}}
  ],
  "faqs": [
    {{"q": "...", "a": "..."}},
    {{"q": "...", "a": "..."}},
    {{"q": "...", "a": "..."}}
  ]
}}
"""
    draft = clean_human_text(call_gemini_parsed_json(prompt, temperature=0.38, max_attempts=3, label=f"RES-DIGEST-{lang_code.upper()}"))
    for rnd in range(1, MAX_FIX_ROUNDS + 1):
        errs = validate_results_digest_lang(draft, lang_code, results)
        if not errs:
            return draft
        log.info("🔧 [%s] Polish round %d/%d: %s", lang_code.upper(), rnd, MAX_FIX_ROUNDS, errs[:2])
        err_lines = "\n- ".join(errs)
        fix_prompt = f"""
Fix EVERY issue below in this {lname} Daily Results Digest JSON while keeping all verified numbers 100% accurate and strictly human-written:
ISSUES:
- {err_lines}

CURRENT JSON:
{json.dumps(draft, ensure_ascii=False)}

Return ONLY the fixed valid JSON.
"""
        draft = clean_human_text(call_gemini_parsed_json(fix_prompt, temperature=0.18, max_attempts=2, label=f"FIX-{lang_code.upper()}"))
    return draft


# ==========================================
# 8. STEP 3: CLEAN, MOBILE-FRIENDLY GRID HTML BUILDER
# ==========================================

# ================= PROTECTED GOOGLE TRANSLATE SWITCHER (EN + HI NATIVE, NUMBERS & COMPANIES LOCKED) =================
MM_GT_QUICK_LANGS = [
    ("gu", "ગુજરાતી"),
    ("mr", "मराठी"),
    ("bn", "বাংলা"),
    ("ta", "தமிழ்"),
    ("te", "తెలుగు"),
    ("kn", "ಕನ್ನಡ"),
    ("ml", "മലയാളം"),
    ("ur", "اردو"),
]

MM_GT_MORE_LANGS = [
    ("pa", "ਪੰਜਾਬੀ (Punjabi)"),
    ("or", "ଓଡ଼ିଆ (Odia)"),
    ("as", "অসমীয়া (Assamese)"),
    ("ne", "नेपाली (Nepali)"),
    ("gom", "कोंकणी (Konkani)"),
    ("mai", "मैथिली (Maithili)"),
    ("doi", "डोगरी (Dogri)"),
    ("sa", "संस्कृतम् (Sanskrit)"),
    ("sd", "सिंधी (Sindhi)"),
    ("bho", "भोजपुरी (Bhojpuri)"),
    ("mni-Mtei", "Manipuri (Meiteilon)"),
    ("lus", "Mizo"),
    ("ar", "العربية (Arabic)"),
    ("es", "Español (Spanish)"),
    ("fr", "Français (French)"),
    ("de", "Deutsch (German)"),
    ("ja", "日本語 (Japanese)"),
    ("zh-CN", "中文 (Chinese)"),
    ("ko", "한국어 (Korean)"),
    ("ru", "Русский (Russian)"),
    ("pt", "Português (Portuguese)"),
    ("id", "Bahasa Indonesia"),
    ("tr", "Türkçe (Turkish)"),
    ("th", "ไทย (Thai)"),
    ("vi", "Tiếng Việt (Vietnamese)"),
    ("sw", "Kiswahili (Swahili)"),
]

MM_GT_ALL_CODES = ",".join([c for c, _ in MM_GT_QUICK_LANGS + MM_GT_MORE_LANGS])

MM_GT_SCRIPT_TEMPLATE = r"""<script>
(function(){
  var SRC_LANG = __MM_SRC_LANG__;
  var ART_ID = __MM_ART_ID__;
  var LOCKED_ENTITIES = __MM_LOCKED_ENTS__;
  var INC_LANGS = __MM_INC_LANGS__;
  window.__MM_LOCKED_ENTITIES__ = (window.__MM_LOCKED_ENTITIES__ || []).concat(LOCKED_ENTITIES || []);
  if(window.__MM_GT_ENGINE_INIT__) return;
  window.__MM_GT_ENGINE_INIT__ = true;

  var protectedDone = false;
  var gtScriptLoaded = false;
  var pendingTarget = "";

  function escRe(s){ return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }

  function mmProtectFinancialData(){
    if(protectedDone) return;
    protectedDone = true;
    var roots = [];
    var art = document.getElementById(ART_ID) || document.querySelector("article.mm-digest-art, article.mm-pulse-art, article.mm-news-art, article.mm-sa-art, article.mm-results-art, article");
    if(art) roots.push(art);
    var h1 = document.querySelector("main h1, .article-h1, .post-title, h1");
    if(h1 && (!art || !art.contains(h1))) roots.push(h1);
    document.querySelectorAll(".ticker, .ticker-bar, .market-ticker, [class*='ticker'], header, .edition-bar, .section-strip, nav, svg, time, code").forEach(function(el){
      el.classList.add("notranslate");
      el.setAttribute("translate", "no");
    });
    if(art){
      art.querySelectorAll(".mm-tbl-link, .mm-num, .mm-co-name, svg, time").forEach(function(el){
        el.classList.add("notranslate");
        el.setAttribute("translate", "no");
      });
      art.querySelectorAll("td, th, .mm-meta-val").forEach(function(el){
        var t = (el.textContent || "").trim();
        if(!t) return;
        if(/^[₹Rs\.INRUSD$€£\d,\.+\-%x\s\/()|CrLakhsBnMnFYQHM:–—-]+$/i.test(t)){
          el.classList.add("notranslate");
          el.setAttribute("translate", "no");
        }
      });
    }

    var entsAll = [];
    var seenEnt = {};
    (window.__MM_LOCKED_ENTITIES__ || LOCKED_ENTITIES || []).forEach(function(e){
      var s = String(e || "").trim();
      var k = s.toLowerCase();
      if(s.length >= 3 && !seenEnt[k]){ seenEnt[k] = 1; entsAll.push(s); }
    });
    entsAll.sort(function(a, b){ return b.length - a.length; });

    var parts = [];
    if(entsAll.length){
      var entAlts = entsAll.map(escRe).filter(Boolean);
      if(entAlts.length) parts.push("(?:" + entAlts.join("|") + ")");
    }
    parts.push("\\b[A-Z][A-Za-z0-9&.\\-]*(?:\\s+[A-Z][A-Za-z0-9&.\\-]*){0,4}\\s+(?:Limited|Ltd\\.?|Private\\s+Limited|Pvt\\.?\\s*Ltd\\.?|Industries|Infra|Infrastructure|Projects|Bank|Motors|Pharma|Pharmaceuticals|Power|Energy|Steel|Technologies|Solutions|Engineering|Holdings|Capital|Finance|Enterprises|Corp\\.?|Corporation|Systems|Logistics|Chemicals|Realty|Securities|Metals|Foods|Healthcare|Buildcon|Defence)\\b");
    parts.push("(?:₹|Rs\\.?|INR|USD|\\$|EUR|€|GBP|£)\\s*[+-]?\\d[\\d,]*(?:\\.\\d+)?(?:\\s*(?:Cr\\.?|Crores?|Lakhs?|Lacs?|Bn|Mn|Billion|Million|K))?");
    parts.push("\\b\\d{1,2}\\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\\s+20\\d{2}\\b");
    parts.push("[+-]?\\d[\\d,]*(?:\\.\\d+)?(?:\\s*(?:%|x\\b|bps\\b|kW\\b|MW\\b|GW\\b|MT\\b|km\\b|Cr\\.?\\b))?");
    parts.push("\\b(?:Market\\s+Munafa|NSE\\s+Emerge|BSE\\s+SME|S&P\\s*500|Dow\\s+Jones|Russell\\s+2000|Nifty\\s*50|Bank\\s+Nifty|GIFT\\s+Nifty|NSE|BSE|SEBI|RBI|NPCI|UPI|IMPS|NEFT|RTGS|IPO|SME|DRHP|UDRHP|RHP|GMP|QIB|NII|sNII|bNII|RII|HNI|FII|FPI|DII|MCap|CMP|LTP|P\\/E|P\\/B|PE|ROE|ROCE|RoNW|EPS|NAV|EBITDA|PAT|PBT|NPA|GNPA|NNPA|PCR|CASA|MCLR|EBLR|RLLR|Repo|CRR|SLR|GDP|CPI|WPI|FOMC|Fed|USTR|WTO|PIB|MoD|DRDO|DAC|FTA|CEPA|GST|Nasdaq|Sensex|VIX|DXY|MCX|COMEX|Brent|WTI|EPC|JV|O&M|LoA|LoI|NoA|PSU|FY\\d{2,4}|Q[1-4]|H[12]|9M|6M|3M|YoY|QoQ|T\\+[1-3]|ASBA|PAN|ISIN|CIN|INR|USD|EUR|IST)\\b");

    var masterRe = new RegExp("(" + parts.join("|") + ")", "g");
    var skipTags = { SCRIPT:1, STYLE:1, SVG:1, SELECT:1, OPTION:1, NAV:1, CODE:1, PRE:1, TEXTAREA:1 };

    roots.forEach(function(root){
      var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
        acceptNode: function(node){
          if(!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_REJECT;
          var p = node.parentElement;
          while(p){
            if(skipTags[p.tagName]) return NodeFilter.FILTER_REJECT;
            if(p.classList && p.classList.contains("notranslate")) return NodeFilter.FILTER_REJECT;
            if(p.getAttribute && p.getAttribute("translate") === "no") return NodeFilter.FILTER_REJECT;
            p = p.parentElement;
          }
          return NodeFilter.FILTER_ACCEPT;
        }
      });
      var nodes = [];
      var cur;
      while((cur = walker.nextNode())) nodes.push(cur);
      nodes.forEach(function(tn){
        var txt = tn.nodeValue;
        masterRe.lastIndex = 0;
        if(!masterRe.test(txt)) return;
        masterRe.lastIndex = 0;
        var frag = document.createDocumentFragment();
        var lastIdx = 0;
        var m;
        while((m = masterRe.exec(txt)) !== null){
          if(m[0].length === 0){ masterRe.lastIndex++; continue; }
          if(m.index > lastIdx) frag.appendChild(document.createTextNode(txt.slice(lastIdx, m.index)));
          var sp = document.createElement("span");
          sp.className = "notranslate";
          sp.setAttribute("translate", "no");
          sp.textContent = m[0];
          frag.appendChild(sp);
          lastIdx = masterRe.lastIndex;
        }
        if(lastIdx < txt.length) frag.appendChild(document.createTextNode(txt.slice(lastIdx)));
        if(tn.parentNode) tn.parentNode.replaceChild(frag, tn);
      });
    });
  }

  function setCookieAll(val){
    var exp = val ? "" : "; expires=Thu, 01 Jan 1970 00:00:00 GMT";
    document.cookie = "googtrans=" + val + exp + "; path=/";
    var h = location.hostname || "";
    if(h && h.indexOf(".") !== -1){
      document.cookie = "googtrans=" + val + exp + "; path=/; domain=" + h;
      var parts = h.split(".");
      if(parts.length >= 2){
        document.cookie = "googtrans=" + val + exp + "; path=/; domain=." + parts.slice(-2).join(".");
      }
    }
  }

  function getGtCookieLang(){
    var m = document.cookie.match(/(?:^|;\s*)googtrans=\/[^\/]+\/([^;\s]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  function updateActiveUi(lang){
    document.querySelectorAll(".mm-langbar .mm-gt-btn").forEach(function(el){
      el.classList.toggle("mm-gt-active", el.getAttribute("data-mm-lang") === lang);
    });
    document.querySelectorAll(".mm-gt-select, #mm-top-gt-select").forEach(function(sel){
      var foundOpt = Array.prototype.some.call(sel.options, function(o){ return o.value === lang; });
      sel.value = foundOpt ? lang : "";
    });
    var st = document.getElementById("mm-gt-status");
    var stTxt = document.getElementById("mm-gt-status-txt");
    if(st && stTxt){
      if(lang && lang !== SRC_LANG){
        stTxt.textContent = "Google Translate (" + lang.toUpperCase() + ") • Numbers & Company Names Locked in English";
        st.style.display = "block";
      } else {
        st.style.display = "none";
      }
    }
  }

  function applyCombo(targetLang, tries){
    var combo = document.querySelector("#mm_gt_host select.goog-te-combo, select.goog-te-combo");
    if(combo){
      combo.value = targetLang;
      combo.dispatchEvent(new Event("change", { bubbles: true }));
      updateActiveUi(targetLang);
      return;
    }
    if(tries > 0){
      setTimeout(function(){ applyCombo(targetLang, tries - 1); }, 250);
    }
  }

  window.mmGtInit = function(){
    if(window.google && google.translate && google.translate.TranslateElement){
      var host = document.getElementById("mm_gt_host");
      if(!host){
        host = document.createElement("div");
        host.id = "mm_gt_host";
        host.className = "notranslate";
        host.setAttribute("translate", "no");
        host.style.cssText = "display:none !important;position:absolute;left:-9999px;";
        document.body.appendChild(host);
      }
      new google.translate.TranslateElement({
        pageLanguage: SRC_LANG,
        includedLanguages: INC_LANGS,
        autoDisplay: false
      }, "mm_gt_host");
      if(pendingTarget){
        var t = pendingTarget;
        pendingTarget = "";
        applyCombo(t, 28);
      }
    }
  };

  function loadGtScript(){
    if(gtScriptLoaded) return;
    gtScriptLoaded = true;
    var s = document.createElement("script");
    s.src = "https://translate.google.com/translate_a/element.js?cb=mmGtInit";
    s.async = true;
    document.head.appendChild(s);
  }

  window.mmClearGtCookie = function(){
    setCookieAll("");
  };

  window.mmResetOriginalLang = function(){
    setCookieAll("");
    updateActiveUi(SRC_LANG);
    var combo = document.querySelector("#mm_gt_host select.goog-te-combo, select.goog-te-combo");
    if(combo){
      combo.value = SRC_LANG;
      combo.dispatchEvent(new Event("change", { bubbles: true }));
    }
    if(document.documentElement.classList.contains("translated-ltr") || document.documentElement.classList.contains("translated-rtl")){
      location.reload();
    }
  };

  window.mmTranslateTo = function(targetLang){
    if(!targetLang || targetLang === SRC_LANG){
      window.mmResetOriginalLang();
      return;
    }
    mmProtectFinancialData();
    setCookieAll("/" + SRC_LANG + "/" + targetLang);
    updateActiveUi(targetLang);
    var combo = document.querySelector("#mm_gt_host select.goog-te-combo, select.goog-te-combo");
    if(combo){
      applyCombo(targetLang, 10);
    } else {
      pendingTarget = targetLang;
      loadGtScript();
    }
  };

  var existingLang = getGtCookieLang();
  if(existingLang && existingLang !== SRC_LANG){
    if(document.readyState === "loading"){
      document.addEventListener("DOMContentLoaded", function(){ window.mmTranslateTo(existingLang); });
    } else {
      window.mmTranslateTo(existingLang);
    }
  }
})();
</script>"""


def build_mm_translator_css_and_bar(
    article_dom_id,
    lang_code,
    active_langs,
    live_langs=None,
    locked_entities=None,
    pending_uid="",
    show_pending_fn="",
):
    """
    Generates:
      1. Clean CSS hiding Google Translate's top banner & tooltips, isolating RTL numbers, and styling dark mode.
      2. `<nav class="mm-langbar notranslate" translate="no">` with:
         - Real Native SEO links for English & हिन्दी
         - 1-Click instant Google Translate pills for ગુજરાતી, मराठी, বাংলা, தமிழ், తెలుగు, ಕನ್ನಡ, മലയാളം, اردو
         - Dropdown for ALL other Indian & global spoken languages
      3. Smart JS Engine (`mmProtectFinancialData` + lazy-loaded Google Translate) that locks ALL numbers,
         ₹ figures, percentages, dates, stock tickers/acronyms, and company names in English BEFORE translating!
    """
    live_set = set(live_langs or active_langs)
    native_btns = []
    for code in active_langs:
        lbl = LANG_UI[code]["btn"]
        if code == lang_code:
            native_btns.append(
                f'<button type="button" class="mm-gt-btn mm-gt-native mm-gt-active" data-mm-lang="{code}" '
                f'aria-current="page" onclick="mmResetOriginalLang()">{html.escape(lbl)}</button>'
            )
        elif code in live_set:
            native_btns.append(
                f'<a class="mm-gt-btn mm-gt-native" data-mm-lang="{code}" href="__MM_URL_{code.upper()}__" '
                f'hreflang="{LANG_UI[code]["in_lang"]}" onclick="mmClearGtCookie()">{html.escape(lbl)}</a>'
            )
        elif show_pending_fn:
            native_btns.append(
                f'<button type="button" class="mm-gt-btn" onclick="{show_pending_fn}(\'{code}\')">{html.escape(lbl)}</button>'
            )

    quick_btns = []
    for code, lbl in MM_GT_QUICK_LANGS:
        if code in active_langs:
            continue
        quick_btns.append(
            f'<button type="button" class="mm-gt-btn mm-gt-pill" data-mm-lang="{code}" '
            f'onclick="mmTranslateTo(\'{code}\')">{html.escape(lbl)}</button>'
        )

    more_opts = ['<option value="">🌐 अन्य भाषा / More Languages ▾</option>']
    for code, lbl in MM_GT_MORE_LANGS:
        if code in active_langs:
            continue
        more_opts.append(f'<option value="{code}">{html.escape(lbl)}</option>')
    more_select = (
        '<select class="mm-gt-select" aria-label="Select Language to Translate" '
        'onchange="if(this.value){mmTranslateTo(this.value);}">'
        + "".join(more_opts)
        + "</select>"
    )

    clean_ents = []
    seen_e = set()
    for ent in (locked_entities or []):
        es = " ".join(str(ent or "").split()).strip()
        if len(es) >= 3 and es.lower() not in seen_e:
            seen_e.add(es.lower())
            clean_ents.append(es)
    clean_ents.sort(key=len, reverse=True)
    ents_json = json.dumps(clean_ents[:60], ensure_ascii=False).replace("</", "<\\/")
    src_lang_js = json.dumps("hi" if lang_code == "hi" else "en")
    art_id_js = json.dumps(str(article_dom_id or ""))
    inc_langs_js = json.dumps(MM_GT_ALL_CODES)

    gt_css = """
  .goog-te-banner-frame, iframe.goog-te-banner-frame, .VIpgJd-ZVi9od-ORHb-OEVmcd, .skiptranslate > iframe { display:none !important; visibility:hidden !important; height:0 !important; }
  body { top:0 !important; position:static !important; }
  #goog-gt-tt, .goog-te-balloon-frame, .VIpgJd-ZVi9od-aZ2wEe-wOHMyf { display:none !important; }
  .goog-text-highlight { background:transparent !important; box-shadow:none !important; }
  span.notranslate { unicode-bidi:isolate; }
  .mm-langbar { display:flex; flex-direction:column; gap:8px; align-items:center; background:#f8fafc; padding:11px 12px; border-radius:10px; border:1px solid #e2e8f0; margin-bottom:18px; }
  .mm-langbar-row { display:flex; flex-wrap:wrap; gap:7px; justify-content:center; align-items:center; width:100%; }
  .mm-gt-btn { padding:7px 13px; border:1.5px solid #cbd5e1; border-radius:7px; background:#ffffff; color:#0f172a; font-weight:700; font-size:13.5px; text-decoration:none; cursor:pointer; line-height:1.25; font-family:inherit; display:inline-flex; align-items:center; transition:all 0.15s ease; }
  .mm-gt-btn:hover { border-color:#0f172a; }
  .mm-gt-btn.mm-gt-active { background:#0f172a !important; border-color:#0f172a !important; color:#ffffff !important; }
  .mm-gt-select { padding:7px 11px; border:1.5px solid #cbd5e1; border-radius:7px; background:#ffffff; color:#0f172a; font-weight:700; font-size:13px; cursor:pointer; max-width:230px; font-family:inherit; }
  .mm-gt-status { display:none; font-size:12px; color:#475569; text-align:center; line-height:1.45; }
  .mm-gt-status button { margin-left:8px; padding:2px 8px; border-radius:5px; border:1px solid #cbd5e1; background:#ffffff; color:#b91c1c; font-weight:700; font-size:11.5px; cursor:pointer; }
  body.dark-mode .mm-langbar { background:#161d28 !important; border-color:#253041 !important; }
  body.dark-mode .mm-gt-btn, body.dark-mode .mm-gt-select { background:#0f141c !important; color:#e2e8f0 !important; border-color:#334155 !important; }
  body.dark-mode .mm-gt-btn.mm-gt-active { background:#ef4444 !important; border-color:#ef4444 !important; color:#ffffff !important; }
  body.dark-mode .mm-gt-status { color:#94a3b8 !important; }
  body.dark-mode .mm-gt-status button { background:#0f141c !important; border-color:#334155 !important; color:#f87171 !important; }
"""

    nav_html = (
        '<nav class="mm-langbar notranslate" translate="no" aria-label="Language & Translator Switcher">'
        '<div class="mm-langbar-row">'
        + "".join(native_btns)
        + "".join(quick_btns)
        + more_select
        + '</div>'
        '<div id="mm-gt-status" class="mm-gt-status notranslate" translate="no">'
        '<span id="mm-gt-status-txt"></span>'
        '<button type="button" onclick="mmResetOriginalLang()">Reset / Original</button>'
        '</div>'
        '</nav>'
        '<div id="mm_gt_host" class="notranslate" translate="no" style="display:none !important;position:absolute;left:-9999px;"></div>'
    )

    gt_script = (
        MM_GT_SCRIPT_TEMPLATE
        .replace("__MM_SRC_LANG__", src_lang_js)
        .replace("__MM_ART_ID__", art_id_js)
        .replace("__MM_LOCKED_ENTS__", ents_json)
        .replace("__MM_INC_LANGS__", inc_langs_js)
    )
    return gt_css, nav_html, gt_script



def build_daily_results_html(lang_code, draft, results, now_ist, related_posts, uid_short):
    ui = LANG_UI[lang_code]
    now_iso = now_ist.isoformat(timespec="seconds")
    ist_disp = now_ist.strftime("%B %d, %Y, %I:%M %p IST")
    title = str(draft["seo_title"]).strip()
    desc = str(draft["meta_description"]).strip()
    intro = str(draft["intro_paragraph"]).strip()
    faqs = draft.get("faqs") or []
    brief_map = {str(b.get("id") or ""): b for b in (draft.get("company_briefs") or []) if isinstance(b, dict)}
    hero_ph = "__MM_THUMB_URL__"

    news_schema = json.dumps({
        "@context": "https://schema.org",
        "@type": "NewsArticle",
        "headline": title[:110],
        "description": desc[:160],
        "articleSection": "Indian Stock Market",
        "inLanguage": ui["in_lang"],
        "isAccessibleForFree": True,
        "mainEntityOfPage": {"@type": "WebPage", "@id": f"__MM_URL_{lang_code.upper()}__"},
        "image": [
            {"@type": "ImageObject", "url": hero_ph, "width": 1280, "height": 720, "representativeOfPage": True},
            hero_ph,
        ],
        "datePublished": now_iso,
        "dateModified": now_iso,
        "author": {"@type": "Person", "name": AUTHOR_NAME, "url": f"{SITE_BASE_URL}/about"},
        "publisher": {"@type": "Organization", "name": "Market Munafa", "url": SITE_BASE_URL, "logo": {"@type": "ImageObject", "url": SITE_LOGO_URL}},
    }, ensure_ascii=False)

    valid_faq_entities = [
        {
            "@type": "Question",
            "name": re.sub(r"^(?:Q|પ્ર|प्र|கே|ప్ర)\s*[:：]\s*", "", str(f.get("q", "")).strip(), flags=re.I),
            "acceptedAnswer": {"@type": "Answer", "text": str(f.get("a", "")).strip()},
        }
        for f in faqs if isinstance(f, dict) and str(f.get("q") or "").strip() and str(f.get("a") or "").strip()
    ]
    faq_schema_tag = (
        f'<script type="application/ld+json">{json.dumps({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": valid_faq_entities}, ensure_ascii=False)}</script>'
        if valid_faq_entities else ""
    )

    _locked_res_ents = []
    for _rr in results:
        for _rk in ("company_name", "short_company_name"):
            _rv = str(_rr.get(_rk) or "").strip()
            if len(_rv) >= 3:
                _locked_res_ents.append(_rv)
    gt_css, langbar_html, gt_script = build_mm_translator_css_and_bar(
        article_dom_id=f"mm-daily-results-{uid_short}-{lang_code}",
        lang_code=lang_code,
        active_langs=ACTIVE_LANGS,
        live_langs=ACTIVE_LANGS,
        locked_entities=_locked_res_ents,
    )

    def _g_col(g_str):
        gs = str(g_str).lower()
        return "#b91c1c" if ("-" in gs or ("loss" in gs and "reduced" not in gs)) else "#15803d"

    table_rows, company_cards = [], []
    for idx, r in enumerate(results, 1):
        b = brief_map.get(r["id"]) or (draft.get("company_briefs")[idx - 1] if idx - 1 < len(draft.get("company_briefs") or []) else {})
        rev, eb, pat = r["revenue"], r["ebitda"], r["net_profit"]
        heading = str(b.get("heading") or f"{r['short_company_name']} — {r['quarter_label']}").strip()
        summary_p = str(b.get("summary") or r.get("fact_summary") or "").strip()

        rev_cls = "mm-neg-chg" if _g_col(rev["growth"]) == "#b91c1c" else "mm-pos-chg"
        pat_cls = "mm-neg-chg" if _g_col(pat["growth"]) == "#b91c1c" else "mm-pos-chg"
        table_rows.append(
            f"<tr>"
            f"<td class='notranslate' translate='no'><strong>{idx}</strong></td>"
            f"<td><a class='mm-tbl-link notranslate' translate='no' href='#{html.escape(r['id'])}' style='color:#0f172a; font-weight:700; text-decoration:none;'>{html.escape(r['short_company_name'])}</a></td>"
            f"<td class='mm-num notranslate' translate='no'><strong>₹{html.escape(str(rev['curr']))} Cr</strong> <span class='{rev_cls}' style='color:{_g_col(rev['growth'])}; font-weight:700;'>({html.escape(str(rev['growth']))})</span></td>"
            f"<td class='mm-num notranslate' translate='no'><strong>₹{html.escape(str(pat['curr']))} Cr</strong> <span class='{pat_cls}' style='color:{_g_col(pat['growth'])}; font-weight:700;'>({html.escape(str(pat['growth']))})</span></td>"
            f"<td class='notranslate' translate='no'>{html.escape(r['quarter_label'])}</td>"
            f"</tr>"
        )

        meta_items = [
            (ui["lbl_rev"], f"₹{rev['curr']} Cr ({rev['growth']})"),
            (ui["lbl_ebitda"], f"₹{eb['curr']} Cr ({eb['growth']})"),
            (ui["lbl_pat"], f"₹{pat['curr']} Cr ({pat['growth']})"),
            (ui["lbl_mcap"], str(r.get("market_cap") or "-")),
            (ui["lbl_pe"], str(r.get("pe_ratio") or "-")),
            (ui["lbl_de"], str(r.get("debt_to_equity") or "-")),
        ]
        meta_grid_cells = "".join(
            f"<div class='mm-meta-cell' style='background:#f8fafc; border:1px solid #e2e8f0; border-radius:7px; padding:8px 10px;'>"
            f"<div class='mm-meta-lbl' style='font-size:11px; font-weight:700; color:#64748b; text-transform:uppercase; letter-spacing:0.3px; margin-bottom:2px;'>{html.escape(lbl)}</div>"
            f"<div class='mm-meta-val notranslate' translate='no' style='font-size:13.5px; font-weight:700; color:#0f172a; line-height:1.35; word-break:break-word;'>{html.escape(val)}</div>"
            f"</div>"
            for lbl, val in meta_items
        )

        filing_btn = ""
        if r.get("filing_url"):
            filing_btn = (
                f"<div style='margin-top:11px; font-size:13px;'>"
                f"<a href='{html.escape(r['filing_url'], quote=True)}' target='_blank' rel='nofollow noopener' style='color:#b91c1c; font-weight:700; text-decoration:none;'>"
                f"{html.escape(ui['lbl_filing'])} &#8599;</a></div>"
            )

        company_cards.append(f"""
  <section id="{html.escape(r['id'])}" class="mm-res-card" style="background:#ffffff; border:1px solid #e2e8f0; border-left:4px solid #b91c1c; border-radius:10px; padding:16px 18px; margin-bottom:16px; box-shadow:0 2px 6px rgba(15,23,42,0.03);">
    <h2 class="mm-card-h" style="margin:0 0 8px 0; padding:0; border:none !important; font-size:18.5px; color:#0f172a; line-height:1.38;">{idx}. {html.escape(heading)}</h2>
    <p class="mm-card-p" style="margin:0 0 12px 0; font-size:15px; color:#1e293b; line-height:1.75;">{html.escape(summary_p)}</p>
    <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(135px, 1fr)); gap:8px;">
      {meta_grid_cells}
    </div>
    {filing_btn}
  </section>""")

    faq_cards_list = []
    for f in faqs:
        if not (isinstance(f, dict) and f.get("q") and f.get("a")):
            continue
        q_clean = re.sub(r"^(?:Q|પ્ર|प्र|கே|ప్ర)\s*[:：]\s*", "", str(f["q"]), flags=re.I).strip()
        faq_cards_list.append(
            f"<div class='mm-faq-card' style='background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:13px 15px; margin-bottom:10px;'>"
            f"<h3 class='mm-faq-q' style='margin:0 0 6px 0; font-size:15.5px; font-weight:700; color:#0f172a;'>{html.escape(ui['q_prefix'])} {html.escape(q_clean)}</h3>"
            f"<p class='mm-faq-a' style='margin:0; color:#334155; font-size:14.5px; line-height:1.7;'>{html.escape(str(f['a']))}</p></div>"
        )
    faq_cards = "".join(faq_cards_list)

    rel_links = []
    for rp in (related_posts or [])[:3]:
        rp_langs = rp.get("langs") if isinstance(rp.get("langs"), dict) else {}
        rp_loc = rp_langs.get(lang_code) if isinstance(rp_langs.get(lang_code), dict) else {}
        rp_u = str(rp_loc.get("url") or rp.get("url") or "").strip()
        rp_t = str(rp_loc.get("title") or rp.get("title") or "").strip()
        if rp_u.startswith("/"):
            rp_u = f"{SITE_BASE_URL}{rp_u}"
        if rp_u and rp_t:
            rel_links.append(f"<li style='margin-bottom:7px;'><a href='{html.escape(rp_u, quote=True)}' style='color:#b91c1c; font-weight:700; text-decoration:none;'>{html.escape(rp_t)}</a></li>")

    esc_title = html.escape(title, quote=True)
    return f"""
<script type="application/ld+json">{news_schema}</script>
{faq_schema_tag}
<style>
{gt_css}
  body.dark-mode .mm-results-art {{ color:#e2e8f0 !important; }}
  body.dark-mode .mm-results-art p, body.dark-mode .mm-results-art li {{ color:#cbd5e1 !important; }}
  body.dark-mode .mm-results-art h2, body.dark-mode .mm-results-art h3, body.dark-mode .mm-results-art .mm-card-h, body.dark-mode .mm-results-art .mm-faq-q {{ color:#f8fafc !important; }}
  body.dark-mode .mm-results-art .mm-langbar {{ background:#161d28 !important; border-color:#253041 !important; }}
  body.dark-mode .mm-results-art .mm-langbar a {{ background:#0f141c !important; color:#e2e8f0 !important; border-color:#334155 !important; }}
  body.dark-mode .mm-results-art .mm-langbar span[aria-current="page"] {{ background:#ef4444 !important; border-color:#ef4444 !important; color:#ffffff !important; }}
  body.dark-mode .mm-results-art .mm-tbl-link, body.dark-mode .mm-results-art table a {{ color:#93c5fd !important; }}
  body.dark-mode .mm-results-art .mm-pos-chg {{ color:#4ade80 !important; }}
  body.dark-mode .mm-results-art .mm-neg-chg {{ color:#f87171 !important; }}
  body.dark-mode .mm-results-art .mm-res-card {{ background:#161d28 !important; border-color:#253041 !important; border-left-color:#ef4444 !important; }}
  body.dark-mode .mm-results-art .mm-res-card .mm-card-p {{ color:#cbd5e1 !important; }}
  body.dark-mode .mm-results-art .mm-meta-cell {{ background:#0f141c !important; border-color:#253041 !important; }}
  body.dark-mode .mm-results-art .mm-meta-lbl {{ color:#94a3b8 !important; }}
  body.dark-mode .mm-results-art .mm-meta-val {{ color:#f8fafc !important; }}
  body.dark-mode .mm-results-art .mm-faq-card, body.dark-mode .mm-results-art .mm-disclaimer {{ background:#161d28 !important; border-color:#253041 !important; color:#cbd5e1 !important; }}
  body.dark-mode .mm-results-art .mm-also-read {{ background:#1b151a !important; border-color:#4c1d24 !important; border-left-color:#ef4444 !important; }}
  body.dark-mode .mm-results-art .mm-also-read div {{ color:#f8fafc !important; }}
  body.dark-mode .mm-results-art .mm-also-read a, body.dark-mode .mm-results-art .mm-res-card a {{ color:#f87171 !important; }}
</style>
<article id="mm-daily-results-{uid_short}-{lang_code}" class="mm-results-art" style="font-family: {ui['font_css']}; line-height: 1.82; color: #1e293b;">
  <figure style="text-align:center; margin:0 0 16px 0;">
    <img src="{hero_ph}" alt="{esc_title}" title="{esc_title}" width="1280" height="720" loading="eager" fetchpriority="high" style="width:100%; max-width:820px; height:auto; border-radius:12px; box-shadow:0 4px 16px rgba(15,23,42,0.10);" />
    <figcaption style="font-size:12.5px; color:#64748b; margin-top:6px;">{esc_title} | Market Munafa</figcaption>
  </figure>
  <p style="font-size:13px; color:#64748b; text-align:center; margin:0 0 14px 0;">
    <strong>{html.escape(ui['kicker'])}</strong> &nbsp;|&nbsp; <time datetime="{now_iso}">{ist_disp}</time>
  </p>
  {langbar_html}
  <p style="font-size:16px; color:#0f172a; line-height:1.8; margin-bottom:20px;">{html.escape(intro)}</p>
  <h2 style="color:#0f172a; font-size:20px; margin:22px 0 10px 0; border-left:4px solid #b91c1c; padding-left:10px;">{html.escape(ui['table_title'])}</h2>
  <div class="mm-table-wrap">
    <table>
      <thead>
        <tr>
          <th>#</th>
          <th>{html.escape(ui['th_company'])}</th>
          <th>{html.escape(ui['th_rev'])}</th>
          <th>{html.escape(ui['th_pat'])}</th>
          <th>{html.escape(ui['th_period'])}</th>
        </tr>
      </thead>
      <tbody>
        {"".join(table_rows)}
      </tbody>
    </table>
  </div>
  <h2 style="color:#0f172a; font-size:20px; margin:26px 0 14px 0; border-left:4px solid #b91c1c; padding-left:10px;">{html.escape(ui['briefs_title'])}</h2>
  {"".join(company_cards)}
  {f'<div style="margin:26px 0 18px 0;"><h2 style="color:#0f172a; font-size:20px; margin:0 0 12px 0; border-left:4px solid #b91c1c; padding-left:10px;">{html.escape(ui["faq_title"])}</h2>{faq_cards}</div>' if faq_cards else ''}
  <div class="mm-also-read" style="margin-top:24px; padding:16px 18px; background:#fffafa; border:1px solid #fecaca; border-left:4px solid #b91c1c; border-radius:8px;">
    <div style="font-size:16px; font-weight:800; color:#0f172a; margin-bottom:10px;">{html.escape(ui['also_read'])}</div>
    <ul style="margin:0; padding-left:20px; line-height:1.75;">
      {"".join(rel_links)}
      <li style="margin-bottom:6px;"><a href="{SITE_BASE_URL}/results" style="color:#b91c1c; font-weight:700; text-decoration:none;">{html.escape(ui['res_dash'])}</a></li>
      <li style="margin-bottom:6px;"><a href="{SITE_BASE_URL}/orders" style="color:#b91c1c; font-weight:700; text-decoration:none;">{html.escape(ui['ord_dash'])}</a></li>
      <li><a href="{SITE_BASE_URL}/live-buying" style="color:#b91c1c; font-weight:700; text-decoration:none;">{html.escape(ui['live_dash'])}</a></li>
    </ul>
  </div>
  <hr style="margin:22px 0; border:0; border-top:1px solid #e2e8f0;" />
  <div class="mm-disclaimer" style="background:#f8fafc; padding:13px 16px; border-radius:8px; border:1px solid #e2e8f0; font-size:13px; color:#475569;">
    <strong>{html.escape(ui['disclaimer_lbl'])}:</strong> {html.escape(ui['disclaimer_txt'])}
  </div>
</article>
{gt_script}
"""


def send_telegram_daily_digest_gujarati(results, date_display, gu_url, en_url):
    if not SEND_TO_TELEGRAM or not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    lines = [f"📊 <b>આજના કંપની રિઝલ્ટ્સ ({html.escape(date_display)}) — ટૂંકી હકીકત</b>\n"]
    for i, r in enumerate(results[:8], 1):
        lines.append(
            f"{i}. <b>{html.escape(r['short_company_name'])}</b> ({html.escape(r['quarter_label'])})\n"
            f"   • આવક: ₹{html.escape(str(r['revenue']['curr']))} Cr ({html.escape(str(r['revenue']['growth']))}) | "
            f"નફો: ₹{html.escape(str(r['net_profit']['curr']))} Cr (<b>{html.escape(str(r['net_profit']['growth']))}</b>)"
        )
    if en_url:
        lines.append(f"\n🌐 <a href=\"{html.escape(en_url, quote=True)}\"><b>Read Full Results (English + Gujarati / Marathi / All Languages)</b></a>")
    if gu_url and gu_url != en_url:
        alt_lbl = "ગુજરાતીમાં આખા દિવસના રિઝલ્ટ વાંચો" if "/gu/" in str(gu_url) else "हिन्दी में आज के सभी नतीजे पढ़ें"
        lines.append(f"🔗 <a href=\"{html.escape(gu_url, quote=True)}\"><b>{alt_lbl}</b></a>")
    lines.append("\n✅ <b>Market Munafa</b> (માત્ર માહિતી હેતુ, રોકાણ સલાહ નથી)")
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            data={"chat_id": TELEGRAM_CHAT_ID, "text": "\n".join(lines), "parse_mode": "HTML", "disable_web_page_preview": False},
            timeout=20,
        )
    except Exception as exc:
        log.warning("Telegram send warning: %s", exc)


# ==========================================
# 9. MAIN RUNNER (SINGLE DAILY RESULTS PAGE IN 5 LANGUAGES)
# ==========================================
def run():
    init_db()
    now_ist = get_ist_now()
    today_str = now_ist.strftime("%Y-%m-%d")
    date_display = now_ist.strftime("%d %b %Y")

    daily_state = load_daily_results_state()
    daily_slug = daily_state["slug"]
    recent_posts = fetch_existing_posts(limit=60)

    log.info("📰 Daily Quarterly Results Digest [%s] | Slug: %s | Already collected today: %d", date_display, daily_slug, len(daily_state["results"]))
    log.info("🌐 Languages: %s | Gemini Quota Left: %d/%d", ", ".join(lc.upper() for lc in ACTIVE_LANGS), GEMINI_LIMITER.remaining_today(), GEMINI_MAX_PER_DAY)

    all_items = fetch_bse_json_results()
    for kind, feed_url in FEEDS:
        try:
            all_items.extend(parse_feed(feed_url, kind))
        except Exception as exc:
            log.warning("Feed fetch skipped (%s): %s", feed_url, exc)

    existing_ids = {str(r.get("id") or "") for r in daily_state["results"]}
    existing_comp_keys = {str(r.get("comp_key") or "") for r in daily_state["results"] if r.get("comp_key")}

    new_results_added = 0
    seen_in_run = set()

    for item in all_items:
        if new_results_added >= MAX_NEW_RESULTS_PER_RUN:
            break
        if not GEMINI_LIMITER.can_call(len(ACTIVE_LANGS) + 2):
            log.warning("🛑 Preserving remaining Gemini quota for digest publishing.")
            break
        if not is_valid_result_item(item):
            continue

        exchange = item.get("exchange", "BSE")
        comp_basis = item.get("company_raw") or item["title"]
        comp_key = normalize_company_key(comp_basis, "result")
        scrip_code = item.get("scrip_code") or extract_scrip_code(item["title"])
        scrip_key = f"result_{scrip_code}" if scrip_code else ""
        file_key = extract_file_key(item["link"])
        item_id = hashlib.sha256((file_key or comp_key or item["guid"] or item["title"]).encode("utf-8")).hexdigest()
        res_id = f"res_{item_id[:10]}"

        run_token = scrip_key or comp_key or item_id
        if run_token in seen_in_run or res_id in existing_ids or (comp_key and comp_key in existing_comp_keys):
            continue
        seen_in_run.add(run_token)

        if was_posted_in_db(item_id, comp_key, scrip_key, file_key):
            continue

        try:
            screener_info = get_screener_fundamentals(item["title"], scrip_code=scrip_code)
            if not screener_info["is_eligible_stock"]:
                continue

            eff_scrip = scrip_code or screener_info.get("bse_code", "")
            eff_scrip_key = f"result_{eff_scrip}" if eff_scrip else scrip_key

            if eff_scrip:
                has_prior, prior_msg = has_prior_bse_result_in_45_days(eff_scrip)
                if has_prior:
                    log.info("⏭️ BSE 45-Day Guard skipped '%s': %s", item["title"], prior_msg)
                    mark_posted(item_id, comp_key, eff_scrip_key, file_key, item["title"], item["link"])
                    continue

            title_period = extract_quarter_period_from_text(f"{item['title']} {item.get('description', '')}")
            if title_period:
                on_scr, scr_msg = is_quarter_already_on_screener(title_period, screener_info)
                if on_scr:
                    log.info("⏭️ Screener Guard skipped '%s': %s", item["title"], scr_msg)
                    mark_posted(item_id, comp_key, eff_scrip_key, file_key, item["title"], item["link"])
                    continue

            source_text, pdf_bytes, _ = get_document_payload(item, scrip_code=eff_scrip)
            file_key = extract_file_key(item["link"]) or file_key
            if not pdf_bytes:
                continue
            if is_revised_or_corrigendum_filing(item, source_text):
                mark_posted(item_id, comp_key, eff_scrip_key, file_key, item["title"], item["link"])
                continue

            pdf_period = extract_quarter_period_from_text(source_text[:2500])
            if pdf_period:
                on_scr_p, scr_msg_p = is_quarter_already_on_screener(pdf_period, screener_info)
                if on_scr_p:
                    log.info("⏭️ PDF-Header Screener Guard skipped '%s': %s", item["title"], scr_msg_p)
                    mark_posted(item_id, comp_key, eff_scrip_key, file_key, item["title"], item["link"])
                    continue

            log.info("🔥 Extracting verified %s PDF result: %s", exchange, item["title"])
            ext = extract_single_result_facts(item["title"], eff_scrip, source_text, pdf_bytes, screener_info, exchange=exchange)
            if not ext or ext.get("pdf_table_verified") is False or ext.get("skip_stock") is True:
                mark_posted(item_id, comp_key, eff_scrip_key, file_key, item["title"], item["link"])
                continue

            curr_p = str(ext.get("curr_period_label") or "")
            if is_stale_result_period(curr_p) or (ext["revenue"]["curr_num"] == 0 and ext["net_profit"]["curr_num"] == 0):
                mark_posted(item_id, comp_key, eff_scrip_key, file_key, item["title"], item["link"])
                continue

            on_scr_fin, _ = is_quarter_already_on_screener(curr_p, screener_info)
            if on_scr_fin:
                mark_posted(item_id, comp_key, eff_scrip_key, file_key, item["title"], item["link"])
                continue

            comp_name = str(ext.get("company_name") or screener_info.get("screener_company_name") or comp_basis).strip()
            short_comp = clean_short_company_name(ext.get("short_company_name") or comp_name)
            final_comp_key = normalize_company_key(comp_name, "result") or comp_key

            record = {
                "id": res_id,
                "comp_key": final_comp_key,
                "company_name": comp_name,
                "short_company_name": short_comp,
                "quarter_label": str(ext.get("quarter_label") or curr_p).strip(),
                "curr_period_label": curr_p,
                "prev_period_label": str(ext.get("prev_period_label") or "Prev YoY").strip(),
                "result_type": str(ext.get("result_type") or "Consolidated").strip(),
                "revenue": ext["revenue"],
                "ebitda": ext["ebitda"],
                "net_profit": ext["net_profit"],
                "fact_summary": str(ext.get("fact_summary") or "").strip(),
                "market_cap": screener_info.get("market_cap", "-"),
                "market_cap_num": screener_info.get("market_cap_num", 0.0),
                "pe_ratio": screener_info.get("pe_ratio", "-"),
                "debt_to_equity": screener_info.get("debt_to_equity", "-"),
                "exchange": exchange,
                "filing_url": item.get("link") or "",
                "iso_date": get_ist_now().isoformat(timespec="seconds"),
                "added_ts": time.time(),
            }

            # Insert at TOP so newest incoming results always appear first (#1) above earlier results
            daily_state["results"].insert(new_results_added, record)
            save_daily_results_state(daily_state)
            mark_posted(item_id, final_comp_key, eff_scrip_key, file_key, item["title"], item.get("link") or "")
            existing_ids.add(res_id)
            existing_comp_keys.add(final_comp_key)
            new_results_added += 1
            log.info("   ✅ Added to Today's Results Digest: %s | Rev ₹%s Cr (%s) | PAT ₹%s Cr (%s)", short_comp, record["revenue"]["curr"], record["revenue"]["growth"], record["net_profit"]["curr"], record["net_profit"]["growth"])

        except DailyGeminiQuotaExhausted as qe:
            log.warning("🛑 %s", qe)
            break
        except Exception as exc:
            log.warning("❌ Error processing '%s': %s", item["title"], exc)

    all_today_results = daily_state["results"]
    if not all_today_results:
        log.info("ℹ️ No verified quarterly results found yet for %s.", date_display)
        return

    old_slug_today = str(daily_state.get("slug") or "").strip()
    daily_slug = build_dynamic_results_digest_slug(all_today_results, now_ist)
    slug_changed = bool(old_slug_today and old_slug_today != daily_slug)
    if slug_changed:
        prev_slugs = list(daily_state.get("prev_slugs") or [])
        if old_slug_today not in prev_slugs:
            prev_slugs.append(old_slug_today)
        daily_state["prev_slugs"] = prev_slugs[-6:]
        daily_state["slug"] = daily_slug
        log.info("🔄 Dynamic Results Slug updated -> /%s (previous: /%s)", daily_slug, old_slug_today)

    needs_publish = (
        new_results_added > 0
        or slug_changed
        or int(daily_state.get("layout_ver") or 1) < RESULTS_LAYOUT_VERSION
        or len(all_today_results) != int(daily_state.get("last_published_count") or 0)
        or not all(lc in (daily_state.get("published_langs") or []) for lc in ACTIVE_LANGS)
    )
    if not needs_publish:
        log.info("✅ Today's Daily Results Digest (%d companies | /%s) is already up-to-date in all 5 languages.", len(all_today_results), daily_slug)
        return

    # Keep newest-arrived quarterly results strictly at the TOP (chronological newest-first order)
    uid_short = hashlib.md5(today_str.encode()).hexdigest()[:8]
    skip_slugs = set([daily_slug, get_daily_results_slug(now_ist)] + list(daily_state.get("prev_slugs") or []))
    related_posts = [
        p for p in recent_posts
        if not any(sk and sk in str(p.get("url") or "") for sk in skip_slugs)
    ][:3]

    log.info("✍️ Building 100%% Human-Written Daily Results Digest for %d companies across %d languages...", len(all_today_results), len(ACTIVE_LANGS))
    lang_payloads = {}
    for lc in ACTIVE_LANGS:
        log.info("   📝 [%s] Writing crisp %s daily results digest...", lc.upper(), LANG_UI[lc]["name"])
        draft = generate_daily_results_digest_lang(all_today_results, lc, date_display)
        art_html = build_daily_results_html(lc, draft, all_today_results, now_ist, related_posts, uid_short)
        lang_payloads[lc] = {
            "title": draft["seo_title"],
            "body_html": art_html,
            "description": draft["meta_description"],
        }
        time.sleep(1.2)

    top_names = ", ".join(r["short_company_name"].split()[0] for r in all_today_results[:3])
    local_thumb = create_editorial_news_thumbnail(
        company_name=f"Today's Results ({date_display})",
        headline=f"{top_names} & {len(all_today_results)} Quarterly Results Today",
        badge_text="DAILY RESULTS | BSE/NSE",
        sub_info=f"{len(all_today_results)} Verified Quarterly Results",
        slug_id=f"daily_res_{uid_short}",
        exchange="BSE/NSE",
    )

    if not POST_TO_WEBSITE:
        log.info("ℹ️ POST_TO_WEBSITE=false; skipping publish.")
        return

    pub_res = publish_multilingual_to_website(
        lang_payloads=lang_payloads,
        labels=["STOCKS RESULT", "MARKET NEWS"],
        thumb_url="",
        local_thumb_path=local_thumb,
        custom_slug=daily_slug,
    )

    all_urls = pub_res.get("urls") or {"en": pub_res.get("url", "")}
    daily_state["slug"] = daily_slug
    daily_state["layout_ver"] = RESULTS_LAYOUT_VERSION
    daily_state["last_published_count"] = len(all_today_results)
    daily_state["published_langs"] = list(ACTIVE_LANGS)
    daily_state["thumb_url"] = pub_res.get("thumbnail") or daily_state.get("thumb_url", "")
    save_daily_results_state(daily_state)

    if new_results_added > 0:
        send_telegram_daily_digest_gujarati(all_today_results, date_display, all_urls.get("gu") or all_urls.get("hi") or all_urls.get("en", ""), all_urls.get("en", ""))

    log.info("🎉 Published SINGLE Daily Results Digest (%d companies) in ALL 5 LANGUAGES:", len(all_today_results))
    for lc, u in all_urls.items():
        log.info("   🔗 [%s] %s", lc.upper(), u)


if __name__ == "__main__":
    run()
