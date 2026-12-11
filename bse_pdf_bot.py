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

from web_publisher import fetch_existing_posts, publish_multilingual_to_website

# ==========================================
# 1. CONFIGURATION & CREDENTIALS
# ==========================================
IST_TZ = timezone(timedelta(hours=5, minutes=30))

WEB_REPO = (os.getenv("WEB_REPO") or "sr9429743686/marketmunafa-web").strip('"\' ')
WEB_BRANCH = (os.getenv("WEB_BRANCH") or "main").strip('"\' ')
SITE_BASE_URL = (
    os.getenv("SITE_BASE_URL")
    or "https://marketmunafa.com"
).strip('"\' ').rstrip("/")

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
DRAFT_CACHE_FILE = os.getenv("RESULT_DRAFT_CACHE", ".result_draft_cache.json")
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

ALL_SUPPORTED_LANGS = ("en", "gu", "hi", "ta", "te")
_env_langs = [x.strip().lower() for x in os.getenv("PUBLISH_LANGS", "en,gu,hi,ta,te").split(",") if x.strip()]
ACTIVE_LANGS = tuple(lc for lc in ALL_SUPPORTED_LANGS if lc in _env_langs) or ALL_SUPPORTED_LANGS
if "en" not in ACTIVE_LANGS:
    ACTIVE_LANGS = ("en",) + ACTIVE_LANGS

SCRIPT_RANGES = {
    "gu": r"\u0A80-\u0AFF",
    "hi": r"\u0900-\u097F",
    "ta": r"\u0B80-\u0BFF",
    "te": r"\u0C00-\u0C7F",
}

# ભારતીય ભાષાઓના સ્ક્રિપ્ટ-રેશિયો ચેકમાં સ્ટાન્ડર્ડ નાણાકીય શબ્દોને અંગ્રેજી લીકેજ ન ગણવા માટે
ALLOWED_MARKET_LATIN_RE = re.compile(
    r"\b(bse|nse|sebi|pat|ebitda|ebit|pbt|yoy|qoq|roe|roce|eps|cmp|pe|pb|fv|ttm|bps|opm|npm|"
    r"fy\d{2}|q1|q2|q3|q4|h1|h2|9m|cr|rs|inr|usd|mn|bn|ist|div|yield|book|value|debt|equity|"
    r"large|mid|small|cap|consolidated|standalone|revenue|profit|net|margin|results?|quarterly|"
    r"industry|stock|market|share|price|high|low|52w|faq|faqs|limited|ltd|india|industries|"
    r"infra|infrastructure|enterprises|technologies|solutions|systems|power|energy|bank|"
    r"finance|financial|pharma|chemicals|steel|motors|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b",
    flags=re.I,
)

LANG_UI = {
    "en": {
        "name": "English", "btn": "English", "in_lang": "en-IN",
        "font_css": "'Inter', 'Segoe UI', Roboto, Arial, sans-serif",
        "updated_lbl": "Updated", "by_lbl": "By",
        "summary_lbl": "Quick Take", "highlights_lbl": "Key Numbers to Know",
        "glance_suffix": "at a Glance", "faq_prefix": "Frequently Asked Questions",
        "res_card_title": "{comp} {qtr} Official {ex} Results ({rtype})",
        "price_lbl": "Price", "unit_lbl": "Figures in ₹ Crore",
        "th_res": ("Metric", "YoY %"), "row_rev": "Revenue", "row_ebitda": "EBITDA", "row_pat": "Net Profit",
        "yoy_chart": "{comp} YoY Revenue, PAT & Debt Comparison",
        "qtr_chart": "{comp} Multi-Quarter Earnings Trend",
        "val_title": "{comp} Valuation Ratios & 52-Week Range",
        "val_cells": ("Share Price", "52W High / Low", "52W Position", "From 52W Low", "Market Cap", "ROE", "Stock P/E", "Industry P/E", "EPS (TTM)", "Book Value", "Debt / Equity", "Div Yield / FV"),
        "fund_lbl": "Fundamental Overview",
        "also_read": "Also Read on Market Munafa",
        "res_dash": "Live Quarterly Financial Results Dashboard (YoY, QoQ & Debt-Free)",
        "ord_dash": "Corporate Order Wins Tracker (1M, 3M, 6M & 1Y)",
        "calc_dash": "Fundamental Scorecard, Stock Average, Pivot Point & SIP Calculators",
        "ref_lbl": "Official Reference", "ref_link": "View Official {ex} Exchange Filing PDF",
        "disclaimer_lbl": "Disclaimer",
        "disclaimer_txt": "This equity filing report on Market Munafa is prepared strictly from publicly disclosed {ex} filings and financial ratios for informational and educational purposes only. It is not SEBI-registered investment advice; please consult a SEBI-registered financial advisor before making any investment decision.",
        "q_prefix": "Q:",
    },
    "gu": {
        "name": "Gujarati", "btn": "ગુજરાતી", "in_lang": "gu-IN",
        "font_css": "'Noto Sans Gujarati', 'Inter', 'Segoe UI', Roboto, Arial, sans-serif",
        "updated_lbl": "અપડેટ", "by_lbl": "લેખક",
        "summary_lbl": "ટૂંકમાં", "highlights_lbl": "જાણવા જેવા મુખ્ય આંકડા",
        "glance_suffix": "એક નજરમાં", "faq_prefix": "વારંવાર પૂછાતા પ્રશ્નો (FAQs)",
        "res_card_title": "{comp} {qtr} સત્તાવાર {ex} પરિણામો ({rtype})",
        "price_lbl": "શેર ભાવ", "unit_lbl": "આંકડા ₹ કરોડમાં",
        "th_res": ("વિગત", "YoY %"), "row_rev": "આવક (Revenue)", "row_ebitda": "EBITDA", "row_pat": "ચોખ્ખો નફો (PAT)",
        "yoy_chart": "{comp} વાર્ષિક (YoY) આવક, નફો અને દેવાની તુલના",
        "qtr_chart": "{comp} ક્વાર્ટર-દર-ક્વાર્ટર પરિણામ ટ્રેન્ડ",
        "val_title": "{comp} વેલ્યુએશન રેશિયો અને 52-સપ્તાહની રેન્જ",
        "val_cells": ("શેર ભાવ", "52W હાઈ / લો", "52W સ્થિતિ", "52W લો થી ઉપર", "માર્કેટ કેપ", "ROE", "સ્ટોક P/E", "ઇન્ડસ્ટ્રી P/E", "EPS (TTM)", "બુક વેલ્યુ", "ડેબ્ટ / ઇક્વિટી", "ડિવિડન્ડ / FV"),
        "fund_lbl": "ફંડામેન્ટલ નોંધ",
        "also_read": "Market Munafa પર વધુ વાંચો",
        "res_dash": "લાઈવ ક્વાર્ટરલી રિઝલ્ટ્સ ડેશબોર્ડ (YoY, QoQ અને દેવામુક્ત કંપનીઓ)",
        "ord_dash": "કોર્પોરેટ ઓર્ડર ટ્રેકર (1M, 3M, 6M અને 1Y)",
        "calc_dash": "ફંડામેન્ટલ સ્કોરકાર્ડ, સ્ટોક એવરેજ, પિવોટ પોઈન્ટ અને SIP કેલ્ક્યુલેટર",
        "ref_lbl": "સત્તાવાર સંદર્ભ", "ref_link": "સત્તાવાર {ex} રિઝલ્ટ PDF ફાઇલિંગ જુઓ",
        "disclaimer_lbl": "ડિસ્ક્લેમર",
        "disclaimer_txt": "Market Munafa પરનો આ રિઝલ્ટ અહેવાલ માત્ર માહિતી અને શૈક્ષણિક હેતુ માટે સત્તાવાર {ex} ફાઇલિંગ અને પબ્લિક ડેટા પર આધારિત છે. આ કોઈ SEBI-રજિસ્ટર્ડ રોકાણ સલાહ નથી.",
        "q_prefix": "પ્ર:",
    },
    "hi": {
        "name": "Hindi", "btn": "हिन्दी", "in_lang": "hi-IN",
        "font_css": "'Noto Sans Devanagari', 'Inter', 'Segoe UI', Roboto, Arial, sans-serif",
        "updated_lbl": "अपडेट", "by_lbl": "लेखक",
        "summary_lbl": "संक्षेप में", "highlights_lbl": "जानने लायक मुख्य आंकड़े",
        "glance_suffix": "एक नज़र में", "faq_prefix": "अक्सर पूछे जाने वाले सवाल (FAQs)",
        "res_card_title": "{comp} {qtr} आधिकारिक {ex} नतीजे ({rtype})",
        "price_lbl": "शेयर भाव", "unit_lbl": "आंकड़े ₹ करोड़ में",
        "th_res": ("विवरण", "YoY %"), "row_rev": "आय (Revenue)", "row_ebitda": "EBITDA", "row_pat": "शुद्ध मुनाफा (PAT)",
        "yoy_chart": "{comp} सालाना (YoY) आय, मुनाफा और कर्ज तुलना",
        "qtr_chart": "{comp} तिमाही-दर-तिमाही कमाई का ट्रेंड",
        "val_title": "{comp} वैल्यूएशन रेशियो और 52-सप्ताह की रेंज",
        "val_cells": ("शेयर भाव", "52W हाई / लो", "52W स्थिति", "52W लो से ऊपर", "मार्केट कैप", "ROE", "स्टॉक P/E", "इंडस्ट्री P/E", "EPS (TTM)", "बुक वैल्यू", "डेट / इक्विटी", "डिविडेंड / FV"),
        "fund_lbl": "फंडामेंटल नोट",
        "also_read": "Market Munafa पर यह भी पढ़ें",
        "res_dash": "लाइव तिमाही नतीजे डैशबोर्ड (YoY, QoQ और कर्ज-मुक्त कंपनियां)",
        "ord_dash": "कॉर्पोरेट ऑर्डर ट्रैकर (1M, 3M, 6M और 1Y)",
        "calc_dash": "फंडामेंटल स्कोरकार्ड, स्टॉक एवरेज, पिवट पॉइंट और SIP कैलकुलेटर",
        "ref_lbl": "आधिकारिक संदर्भ", "ref_link": "आधिकारिक {ex} रिजल्ट PDF फाइलिंग देखें",
        "disclaimer_lbl": "डिस्क्लेमर",
        "disclaimer_txt": "Market Munafa पर यह रिपोर्ट केवल जानकारी और शैक्षणिक उद्देश्य के लिए आधिकारिक {ex} फाइलिंग और पब्लिक डेटा पर आधारित है। यह कोई SEBI-रजिस्टर्ड निवेश सलाह नहीं है।",
        "q_prefix": "प्र:",
    },
    "ta": {
        "name": "Tamil", "btn": "தமிழ்", "in_lang": "ta-IN",
        "font_css": "'Noto Sans Tamil', 'Inter', 'Segoe UI', Roboto, Arial, sans-serif",
        "updated_lbl": "புதுப்பிப்பு", "by_lbl": "எழுதியவர்",
        "summary_lbl": "சுருக்கமாக", "highlights_lbl": "தெரிந்துகொள்ள வேண்டிய முக்கிய எண்கள்",
        "glance_suffix": "ஒரு பார்வையில்", "faq_prefix": "அடிக்கடி கேட்கப்படும் கேள்விகள் (FAQs)",
        "res_card_title": "{comp} {qtr} அதிகாரப்பூர்வ {ex} நிதி முடிவுகள் ({rtype})",
        "price_lbl": "பங்கு விலை", "unit_lbl": "மதிப்பு ₹ கோடியில்",
        "th_res": ("விவரம்", "YoY %"), "row_rev": "வருவாய் (Revenue)", "row_ebitda": "EBITDA", "row_pat": "நிகர லாபம் (PAT)",
        "yoy_chart": "{comp} வருடாந்திர (YoY) வருவாய், லாபம் & கடன் ஒப்பீடு",
        "qtr_chart": "{comp} காலாண்டு வருவாய் & லாபப் போக்கு",
        "val_title": "{comp} மதிப்பீட்டு விகிதங்கள் & 52-வார நிலை",
        "val_cells": ("பங்கு விலை", "52W உச்சம் / தாழ்வு", "52W நிலை", "52W தாழ்வு ஒப்பீடு", "சந்தை மதிப்பு", "ROE", "பங்கு P/E", "துறை P/E", "EPS (TTM)", "புத்தக மதிப்பு", "கடன் / பங்கு", "டிவிடெண்ட் / FV"),
        "fund_lbl": "அடிப்படைக் குறிப்பு",
        "also_read": "Market Munafa-வில் மேலும் படிக்க",
        "res_dash": "நேரடி காலாண்டு முடிவுகள் டாஷ்போர்டு (YoY, QoQ & கடன் இல்லாத பங்குகள்)",
        "ord_dash": "கார்ப்பரேட் ஆர்டர் டிராக்கர் (1M, 3M, 6M & 1Y)",
        "calc_dash": "பங்கு சராசரி, பிவோட் பாயிண்ட் & SIP கால்குலேட்டர்கள்",
        "ref_lbl": "அதிகாரப்பூர்வ ஆவணம்", "ref_link": "அதிகாரப்பூர்வ {ex} நிதி முடிவுகள் PDF பார்க்க",
        "disclaimer_lbl": "பொறுப்புத் துறப்பு",
        "disclaimer_txt": "Market Munafa-வின் இந்த அறிக்கை அதிகாரப்பூர்வ {ex} அறிவிப்புகள் மற்றும் பொது நிதித் தரவுகளின் அடிப்படையில் கல்வி நோக்கத்திற்காக மட்டுமே. இது SEBI பதிவு செய்யப்பட்ட முதலீட்டு ஆலோசனை அல்ல.",
        "q_prefix": "கே:",
    },
    "te": {
        "name": "Telugu", "btn": "తెలుగు", "in_lang": "te-IN",
        "font_css": "'Noto Sans Telugu', 'Inter', 'Segoe UI', Roboto, Arial, sans-serif",
        "updated_lbl": "అప్‌డేట్", "by_lbl": "రచయిత",
        "summary_lbl": "సంక్షిప్తంగా", "highlights_lbl": "తెలుసుకోవాల్సిన ముఖ్య అంశాలు",
        "glance_suffix": "ఒక్క చూపులో", "faq_prefix": "తరచుగా అడిగే ప్రశ్నలు (FAQs)",
        "res_card_title": "{comp} {qtr} అధికారిక {ex} ఆర్థిక ఫలితాలు ({rtype})",
        "price_lbl": "షేర్ ధర", "unit_lbl": "విలువ ₹ కోట్లలో",
        "th_res": ("వివరం", "YoY %"), "row_rev": "ఆదాయం (Revenue)", "row_ebitda": "EBITDA", "row_pat": "నికర లాభం (PAT)",
        "yoy_chart": "{comp} వార్షిక (YoY) ఆదాయం, లాభం & రుణ పోలిక",
        "qtr_chart": "{comp} త్రైమాసిక ఆదాయం & లాభాల ట్రెండ్",
        "val_title": "{comp} వాల్యుయేషన్ నిష్పత్తులు & 52-వారాల శ్రేణి",
        "val_cells": ("షేర్ ధర", "52W గరిష్టం / కనిష్టం", "52W స్థితి", "52W కనిష్టం నుండి", "మార్కెట్ క్యాప్", "ROE", "స్టాక్ P/E", "ఇండస్ట్రీ P/E", "EPS (TTM)", "బుక్ వాల్యూ", "డెట్ / ఈక్విటీ", "డివిడెండ్ / FV"),
        "fund_lbl": "ఫండమెంటల్ గమనిక",
        "also_read": "Market Munafa లో మరిన్ని వార్తలు",
        "res_dash": "లైవ్ త్రైమాసిక ఫలితాల డాష్‌బోర్డ్ (YoY, QoQ & రుణ రహిత షేర్లు)",
        "ord_dash": "కార్పొరేట్ ఆర్డర్ ట్రాకర్ (1M, 3M, 6M & 1Y)",
        "calc_dash": "స్టాక్ యావరేజ్, పివోట్ పాయింట్ & SIP కాలిక్యులేటర్లు",
        "ref_lbl": "అధికారిక ఆధారం", "ref_link": "అధికారిక {ex} ఫలితాల PDF పత్రం చూడండి",
        "disclaimer_lbl": "గమనిక (Disclaimer)",
        "disclaimer_txt": "Market Munafa లోని ఈ ఫలితాల నివేదిక అధికారిక {ex} ఫైలింగ్స్ మరియు పబ్లిక్ డేటా ఆధారంగా కేవలం సమాచారం కోసం మాత్రమే. ఇది SEBI-నమోదిత పెట్టుబడి సలహా కాదు.",
        "q_prefix": "ప్ర:",
    },
}

MIN_MARKET_CAP_CR = float(os.getenv("MIN_MARKET_CAP_CR", "500.0"))
MAX_POSTS_PER_RUN = int(os.getenv("MAX_POSTS_PER_RUN", "4"))
REQUIRED_TOTAL_SCORE = 200
MAX_AUDIT_FIX_ROUNDS = 4
MIN_ENGLISH_WORDS = 420

FEEDS = [
    ("result", "https://www.bseindia.com/Data/XML/FinancialResultsFeed.aspx"),
    ("result", "https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml"),
]

DB_PATH = os.getenv("DB_PATH", "marketmunafa_seen.sqlite3")
MAX_ITEMS_PER_FEED = int(os.getenv("MAX_ITEMS_PER_FEED", "100"))
MAX_SITE_POSTS_TO_SCAN = int(os.getenv("MAX_SITE_POSTS_TO_SCAN", "500"))
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", "20"))
MAX_TEXT_CHARS = int(os.getenv("MAX_TEXT_CHARS", "20000"))
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "35"))
POST_TO_WEBSITE = os.getenv("POST_TO_WEBSITE", "true").lower() == "true"
SEND_TO_TELEGRAM = os.getenv("SEND_TO_TELEGRAM", "true").lower() == "true"

PENDING_LANG_MESSAGES = {
    "en": "⏳ Please wait — the English article is currently being written and verified. Please check back in a few minutes.",
    "gu": "⏳ ઉભા રહો — ગુજરાતી આર્ટિકલ હાલ લખાઈ રહ્યો છે. થોડી જ મિનિટોમાં અહીં ઉપલબ્ધ થઈ જશે.",
    "hi": "⏳ कृपया थोड़ा रुकें — हिन्दी आर्टिकल अभी लिखा जा रहा है। कुछ ही मिनटों में यहाँ उपलब्ध हो जाएगा।",
    "ta": "⏳ சற்று காத்திருக்கவும் — தமிழ் கட்டுரை தற்போது எழுதப்பட்டு வருகிறது. சில நிமிடங்களில் இங்கே கிடைக்கும்.",
    "te": "⏳ దయచేసి కొంచెం ఆగండి — తెలుగు ఆర్టికల్ ప్రస్తుతం రాయబడుతోంది. కొద్ది నిమిషాల్లో ఇక్కడ అందుబాటులో ఉంటుంది.",
}

BANNED_TEMPLATE_HEADINGS = [
    "quarterly performance overview", "financial performance overview",
    "financial summary", "executive summary", "key takeaways",
    "conclusion", "looking ahead", "earnings overview", "final thoughts",
    "valuation & balance-sheet standing", "key highlights",
    "નાણાકીય સારાંશ", "બજારનો સારાંશ", "નિષ્કર્ષ", "મુખ્ય અંશો",
    "वित्तीय सारांश", "निष्कर्ष", "मुख्य बिंदु",
    "நிதி சுருக்கம்", "முடிவுரை", "ఆర్థిక సారాంశం", "ముగింపు",
]

BANNED_AI_AND_POLICY_PHRASES = [
    # English AI buzzwords & robotic fillers
    "delve into", "dive into", "let's dive", "tapestry", "in conclusion", "in summary",
    "game-changer", "testament to", "ever-evolving", "rollercoaster", "pivotal moment",
    "pivotal session", "pivotal", "underscores", "underscore", "in a significant development",
    "in a major development", "further cementing", "marks a major milestone",
    "marks a significant milestone", "noteworthy milestone", "serving as a catalyst",
    "catalyst", "as the company moves forward", "looking ahead", "poised to",
    "bolsters", "bolster", "reinforcing its", "reinforces", "steady operational visibility",
    "double-edged sword", "landscape of", "in today's fast-paced", "it is worth noting",
    "it is crucial to note", "it is important to note", "paving the way", "all eyes are on",
    "only time will tell", "market participants", "remains to be seen", "remains crucial",
    "moreover,", "furthermore,", "additionally,", "notably,", "crucially,", "ultimately,",
    "in essence,", "to sum up,", "essentially,", "significantly,", "substantially,",
    "overall,", "in this context", "on the other hand", "key takeaways", "executive summary",
    "vibrant", "synergy", "cutting-edge", "seamless", "unlock the potential", "in the realm of",
    "spearhead", "boasts", "robust", "resilient", "stellar", "remarkable", "noteworthy",
    "cornerstone", "ecosystem", "benchmark", "elevate", "foster", "fostering", "leveraging",
    "navigating", "continues to navigate", "operational efficiency", "cost optimization",
    "growth trajectory", "trajectory of growth", "disciplined capital allocation",
    "meaningful expansion", "healthy momentum", "strategic tailwinds", "headwinds",
    "showcasing", "demonstrating", "highlighting its", "amidst", "cautious optimism",
    "heightened volatility", "awaits fresh triggers", "baseline financial parameters",
    "position the company comfortably", "substantial boost to", "significant addition to",
    "stakeholders will monitor", "liquidity pools", "undue pressure", "necessitating",
    "entails", "supplant", "flight platforms", "nocturnal and diurnal", "inclement weather",
    "investors reacted positively", "investors responded positively", "traders should closely monitor",
    # Fake / unverified attributions (zero hallucination policy)
    "market observers note", "market observers say", "market observers point out",
    "company officials confirmed", "officials confirmed", "company sources said",
    "industry watchers", "industry observers", "analysts say", "analysts note",
    "experts say", "experts believe", "experts point out", "sources say",
    # SEBI unsafe phrases
    "guaranteed return", "guaranteed profit", "sure shot multibagger",
    "strong buy recommendation", "buy now", "sell now", "must buy", "should buy",
    "target price", "price target", "multibagger", "will surge", "will rally",
    "(false)", "(true)", "(ખોટું)", "(સાચું)", "(गलत)", "(सही)",
    # Gujarati AI & unsafe phrases
    "ટાર્ગેટ પ્રાઇસ", "શેર વધશે", "મલ્ટીબેગર", "ખરીદી કરો", "ગેરંટીડ નફો",
    "અંતમાં કહીએ તો", "એ નોંધવું મહત્વપૂર્ણ છે", "ખાસ નોંધનીય છે કે", "નોંધનીય છે કે",
    "વધુમાં જણાવીએ તો", "એકંદરે જોઈએ તો", "સરવાળે કહીએ તો", "ઉલ્લેખનીય છે કે",
    "આ કાઉન્ટર પર નજર રાખતા", "બૌર્સીસ", "formal ઘોષણા", "બજારના નિરીક્ષકો",
    "કંપનીના અધિકારીઓએ પુષ્ટિ કરી", "નિષ્ણાતોનું માનવું છે", "બજારના સહભાગીઓ",
    "એક મહત્વપૂર્ણ સ્તર", "મહત્વની ભૂમિકા ભજવશે", "સકારાત્મક પ્રતિક્રિયા આપી",
    "મજબૂત પુરાવો છે", "એક મહત્વપૂર્ણ સીમાચિહ્ન", "અસરકારક રીતે", "વિકાસની ગતિને વેગ",
    # Hindi AI & unsafe phrases
    "टारगेट प्राइस", "शेयर भागेगा", "मल्टीबैगर", "खरीदारी करें",
    "विकास ऑर्डर", "बाजार आदेश", "तार्किक चुनौती", "यह ध्यान देने योग्य है",
    "निष्कर्ष के तौर पर", "इसके अलावा,", "इसके अतिरिक्त,", "अधिक महत्वपूर्ण बात यह है",
    "संक्षेप में कहें तो", "कुल मिलाकर देखें तो", "उल्लेखनीय है कि", "महत्वपूर्ण रूप से",
    "बाजार के प्रतिभागियों", "महत्वपूर्ण भूमिका निभाएगा", "यह देखना दिलचस्प होगा",
    "इस काउंटर पर नजर रखने वाले", "बाजार पर्यवेक्षकों", "कंपनी के अधिकारियों ने पुष्टि की",
    "विशेषज्ञों का मानना है", "सकारात्मक प्रतिक्रिया दी", "मील का पत्थर", "मजबूत प्रमाण है",
    # Tamil AI & unsafe phrases
    "முடிவாக கூறினால்", "குறிப்பிடத்தக்கது என்னவென்றால்", "குறிப்பிடத்தக்க வகையில்",
    "மேலும் கூறவேண்டுமானால்", "சுருக்கமாகச் சொன்னால்", "முக்கிய மைல்கல்",
    "சந்தை ஆய்வாளர்கள் கூறுகின்றனர்", "இலக்கு விலை", "மல்டிபேக்கர்",
    # Telugu AI & unsafe phrases
    "ముగింపులో", "గమనించదగిన విషయం ఏమిటంటే", "గమనించదగ్గ విషయం",
    "అదనంగా చెప్పాలంటే", "సారాంశంలో", "ముఖ్యమైన మైలురాయి",
    "మార్కెట్ విశ్లేషకులు చెబుతున్నారు", "టార్గెట్ ప్రైస్", "మల్టీబ్యాగర్",
]

DANGLING_META_ENDINGS = {
    "for", "of", "the", "a", "an", "to", "in", "on", "at", "by", "from", "with",
    "and", "or", "worth", "under", "as", "into", "over", "across", "via", "about",
    "advanced", "modern", "new", "major", "indian", "domestic", "international",
    "various", "key", "total", "fresh", "upgraded", "latest", "official", "specific",
    "enhanced", "extended", "critical", "important", "significant", "technical",
    "operational", "financial", "strategic", "comprehensive", "multiple", "several",
    "certain", "additional", "specialized", "indigenous", "robust", "strong",
}

AUTO_REPLACE_CLICHES = [
    # English cleanup
    (r"\btestament to\b", "sign of"),
    (r"\bpaving the way for\b", "making room for"),
    (r"\bgame-changer\b", "big shift"),
    (r"\bdelve into\b", "look at"),
    (r"\bdive into\b", "check"),
    (r"\bin a significant development,?\s*", ""),
    (r"\bin a major development,?\s*", ""),
    (r"\bit is worth noting that\b", ""),
    (r"\bit is crucial to note that\b", ""),
    (r"\bit is important to note that\b", ""),
    (r"\bin conclusion,?\s*", ""),
    (r"\bin summary,?\s*", ""),
    (r"\blooking ahead,?\s*", ""),
    (r"\ball eyes are on\b", "investors will watch"),
    (r"\bonly time will tell\b", "next few quarters will show"),
    (r"\blandscape of\b", "space of"),
    (r"\bunderscores the importance of\b", "shows"),
    (r"\bunderscores\b", "shows"),
    (r"\bbolsters\b", "supports"),
    (r"\breinforces\b", "backs"),
    (r"\brobust balance[- ]sheet footing\b", "a healthy balance sheet"),
    (r"\bsteady operational visibility\b", "clearer earnings visibility"),
    (r"\brobust\b", "strong"),
    (r"\bresilient\b", "steady"),
    (r"\bstellar\b", "strong"),
    (r"\bremarkable\b", "sharp"),
    (r"\bnoteworthy\b", "key"),
    (r"\bmoreover,\s*", "Also, "),
    (r"\bfurthermore,\s*", "Besides that, "),
    (r"\badditionally,\s*", "Also, "),
    (r"\bnotably,\s*", ""),
    (r"\bcrucially,\s*", ""),
    (r"\bultimately,\s*", ""),
    (r"\bessentially,\s*", ""),
    (r"\bamidst\b", "amid"),
    (r"\bshowcasing\b", "showing"),
    (r"\bdemonstrating\b", "showing"),
    (r"\boperational efficiency\b", "better cost control"),
    (r"\bgrowth trajectory\b", "growth pace"),
    (r"\bnecessitating\b", "requiring"),
    (r"\bentails\b", "covers"),
    (r"\bsupplant\b", "replace"),
    (r"\bundue pressure\b", "strain"),
    (r"\s—\s", " - "),
    # Gujarati cleanup
    (r"વધુમાં જણાવીએ તો,?\s*", ""),
    (r"ખાસ નોંધનીય છે કે\s*", ""),
    (r"નોંધનીય છે કે\s*", ""),
    (r"ઉલ્લેખનીય છે કે\s*", ""),
    (r"અંતમાં કહીએ તો,?\s*", ""),
    (r"એકંદરે જોઈએ તો,?\s*", ""),
    (r"સરવાળે કહીએ તો,?\s*", ""),
    # Hindi cleanup
    (r"इसके अलावा,\s*", ""),
    (r"इसके अतिरिक्त,\s*", ""),
    (r"यह ध्यान देने योग्य है कि\s*", ""),
    (r"उल्लेखनीय है कि\s*", ""),
    (r"निष्कर्ष के तौर पर,?\s*", ""),
    (r"कुल मिलाकर देखें तो,?\s*", ""),
    # Tamil & Telugu cleanup
    (r"குறிப்பிடத்தக்கது என்னவென்றால்,?\s*", ""),
    (r"முடிவாக கூறினால்,?\s*", ""),
    (r"గమనించదగిన విషయం ఏమిటంటే,?\s*", ""),
    (r"ముగింపులో,?\s*", ""),
]

# 5 અલગ-અલગ પોસ્ટ ફોર્મેટ્સ (દરેક ભાષા, HTML લેઆઉટ અને Google Discover થમ્બનેલ માટે)
POST_STYLE_PROFILES = {
    0: {
        "name": "Breaking Wire (Numbers First)",
        "accent": "#0f766e",
        "lead_style": "boxed",
        "en_prompt": "STYLE 1 (CRISP NEWSROOM WIRE): Start sentence 1 straight with the exact Net Profit (PAT) and YoY % change. Short, punchy sentences like a Mint or Business Standard market flash. Use factual direct headings.",
        "native_prompt": {
            "gu": "સ્ટાઇલ ૧ (બ્રેકિંગ ન્યૂઝ સ્ટાઇલ): પહેલા જ વાક્યમાં સીધો ચોખ્ખો નફો (PAT) અને YoY ટકાવારી લખો. ટૂંકા, સીધા અને સમાચારપત્ર જેવા વાક્યો રાખો.",
            "hi": "स्टाइल 1 (ब्रेकिंग न्यूज़ वायर): पहले ही वाक्य में सीधे शुद्ध मुनाफा (PAT) और YoY प्रतिशत लिखें। छोटे, सीधी खबर जैसे वाक्य रखें।",
            "ta": "பாணி 1 (நேரடி செய்தி): முதல் வரியிலேயே நிகர லாபம் (PAT) மற்றும் YoY மாற்றத்தை நேரடியாக எழுதுங்கள். சுருக்கமான செய்தி நடை பயன்படுத்துங்கள்.",
            "te": "శైలి 1 (బ్రేకింగ్ న్యూస్): మొదటి వాక్యంలోనే నేరుగా నికర లాభం (PAT) మరియు YoY శాతం రాయండి. చిన్న, స్పష్టమైన వార్తా వాక్యాలు వాడండి.",
        },
        "layout": ["lead", "result_card", "sec0", "yoy_chart", "highlights", "sec1", "fundamentals", "outlook", "sec2", "qtr_chart", "faqs"],
    },
    1: {
        "name": "Narrative Story Deep-Dive",
        "accent": "#1d4ed8",
        "lead_style": "editorial_plain",
        "en_prompt": "STYLE 2 (HUMAN STORYTELLING): Open by explaining what actually happened in the business this quarter (sales momentum vs profit margin) in calm conversational English. Write like a human editor walking a friend through the numbers. Use story-like headings.",
        "native_prompt": {
            "gu": "સ્ટાઇલ ૨ (સરળ સ્ટોરી-ટેલિંગ): જાણે તમે કોઈ મિત્રને કંપનીના પરિણામ સમજાવી રહ્યા હોવ તેમ સરળ વાતચીતની ભાષામાં શરૂઆત કરો. આવક અને નફા પાછળની વાત સ્પષ્ટ રીતે સમજાવો.",
            "hi": "स्टाइल 2 (आसान स्टोरी-टेलिंग): ऐसे लिखें जैसे कोई अनुभवी पाठक दूसरे निवेशक को सरल बोलचाल की भाषा में तिमाही नतीजों की कहानी समझा रहा हो।",
            "ta": "பாணி 2 (எளிய விளக்க நடை): ஒரு நண்பருக்கு காலாண்டு முடிவுகளை எளிமையாக விளக்குவது போல இயல்பான தமிழ் நடையில் தொடங்கி எழுதுங்கள்.",
            "te": "శైలి 2 (సరళమైన కథన శైలి): ఒక స్నేహితుడికి త్రైమాసిక ఫలితాలను సులభంగా వివరించే విధంగా సహజమైన తెలుగులో రాయండి.",
        },
        "layout": ["lead", "sec0", "result_card", "qtr_chart", "sec1", "outlook", "fundamentals", "sec2", "yoy_chart", "highlights", "faqs"],
    },
    2: {
        "name": "Question-Led Investor Explainer",
        "accent": "#b45309",
        "lead_style": "left_bar",
        "en_prompt": "STYLE 3 (QUESTION-LED EXPLAINER): Every section heading MUST be a real question a retail investor asks (e.g., 'Did Profit Grow Faster Than Sales?', 'Is the Debt Level Comfortable?', 'What Should You Watch Next Quarter?'). Answer each question straight in sentence 1 of that section.",
        "native_prompt": {
            "gu": "સ્ટાઇલ ૩ (સવાલ-જવાબ એક્સપ્લેનર): દરેક સેક્શનનું હેડિંગ રિટેલ રોકાણકારના મનમાં આવતા સાચા પ્રશ્ન રૂપે રાખો (જેમ કે 'શું આવક કરતા નફો વધુ ઝડપથી વધ્યો?', 'કંપની પર દેવાનું દબાણ કેટલું છે?') અને પહેલા જ વાક્યમાં સીધો જવાબ આપો.",
            "hi": "स्टाइल 3 (सवाल-जवाब एक्सप्लेनर): हर सेक्शन की हेडिंग एक असली निवेशक के सवाल जैसी रखें (जैसे 'क्या कमाई के मुकाबले मुनाफा तेज बढ़ा?', 'कर्ज की स्थिति कैसी है?') और पहली ही लाइन में सीधा जवाब दें।",
            "ta": "பாணி 3 (கேள்வி-பதில் விளக்கம்): ஒவ்வொரு பகுதியின் தலைப்பும் முதலீட்டாளர் கேட்கும் நேரடி கேள்வியாக இருக்கட்டும்; முதல் வரியிலேயே நேரடி பதில் எழுதுங்கள்.",
            "te": "శైలి 3 (ప్రశ్న-జవాబు శైలి): ప్రతి సెక్షన్ హెడ్డింగ్ రిటైల్ ఇన్వెస్టర్ అడిగే నిజమైన ప్రశ్నలా ఉండాలి; మొదటి వాక్యంలోనే సూటిగా సమాధానం ఇవ్వండి.",
        },
        "layout": ["lead", "highlights", "sec0", "result_card", "sec1", "fundamentals", "yoy_chart", "sec2", "outlook", "qtr_chart", "faqs"],
    },
    3: {
        "name": "Valuation & Balance-Sheet First",
        "accent": "#4338ca",
        "lead_style": "soft_tint",
        "en_prompt": "STYLE 4 (VALUATION & DEBT LENS): Open by connecting the stock's current P/E, ROE, Debt-to-Equity, and 52-week range with the fresh quarterly profit. Put valuation and balance-sheet comfort at the center of section 1, then unpack revenue and margins in section 2.",
        "native_prompt": {
            "gu": "સ્ટાઇલ ૪ (વેલ્યુએશન અને દેવા પર ફોકસ): શરૂઆતમાં શેરના હાલના P/E, ROE, દેવાની સ્થિતિ અને 52-વીક ભાવને નવા રિઝલ્ટ સાથે જોડીને વાત મૂકો. પહેલા સેક્શનમાં બેલેન્સ શીટ અને વેલ્યુએશનની વાત કરો.",
            "hi": "स्टाइल 4 (वैल्यूएशन और बैलेंस शीट फोकस): शुरुआत में शेयर के P/E, ROE, कर्ज और 52-सप्ताह के भाव को नए नतीजों से जोड़कर रखें। पहले सेक्शन में वैल्यूएशन और कर्ज की तस्वीर साफ करें।",
            "ta": "பாணி 4 (மதிப்பீடு & கடன் பார்வை): பங்கின் P/E, ROE, கடன் நிலை மற்றும் 52-வார விலையை புதிய லாப எண்களுடன் இணைத்து தொடங்குங்கள்.",
            "te": "శైలి 4 (వాల్యుయేషన్ & బ్యాలెన్స్ షీట్): షేర్ P/E, ROE, రుణ స్థితి మరియు 52-వారాల ధరను కొత్త త్రైమాసిక లాభంతో కలిపి వివరించండి.",
        },
        "layout": ["lead", "fundamentals", "sec0", "result_card", "yoy_chart", "sec1", "outlook", "sec2", "qtr_chart", "highlights", "faqs"],
    },
    4: {
        "name": "Busy-Investor Margin Brief",
        "accent": "#0369a1",
        "lead_style": "minimal_top",
        "en_prompt": "STYLE 5 (CRISP MARGIN BRIEF): Write for a busy reader who wants facts fast. Open with EBITDA margin movement and PAT growth in plain words. Keep every paragraph strictly 2 crisp sentences. Focus tightly on costs, margins, and concrete numbers.",
        "native_prompt": {
            "gu": "સ્ટાઇલ ૫ (શોર્ટ બ્રીફ અને માર્જિન ફોકસ): વ્યસ્ત વાચક માટે ટૂંકું અને સચોટ લખો. EBITDA માર્જિન અને ચોખ્ખા નફાના ફેરફારથી શરૂઆત કરો. દરેક પેરેગ્રાફ ૨ જ ટૂંકા વાક્યોનો રાખો.",
            "hi": "स्टाइल 5 (शॉर्ट ब्रीफ और मार्जिन फोकस): व्यस्त पाठकों के लिए संक्षिप्त और सटीक लिखें। EBITDA मार्जिन और मुनाफे के बदलाव से शुरुआत करें। हर पैराग्राफ सिर्फ 2 छोटे वाक्यों का रखें।",
            "ta": "பாணி 5 (சுருக்கமான மார்ஜின் பார்வை): பிஸியான வாசகர்களுக்கு எளிதில் புரியும் வகையில் EBITDA மார்ஜின் மற்றும் நிகர லாப மாற்றத்துடன் தொடங்கி, ஒவ்வொரு பத்தியையும் 2 சிறிய வரிகளில் எழுதுங்கள்.",
            "te": "శైలి 5 (షార్ట్ బ్రీఫ్ & మార్జిన్ ఫోకస్): బిజీ పాఠకుల కోసం EBITDA మార్జిన్ మరియు నికర లాభం మార్పుతో మొదలుపెట్టి, ప్రతి పేరాను 2 చిన్న వాక్యాలలో స్పష్టంగా రాయండి.",
        },
        "layout": ["highlights", "lead", "result_card", "outlook", "sec0", "qtr_chart", "sec1", "fundamentals", "sec2", "yoy_chart", "faqs"],
    },
}


def get_post_style_id(item_id):
    if not item_id:
        return 0
    return int(hashlib.md5(str(item_id).encode("utf-8")).hexdigest()[:4], 16) % 5

ARABIC_URDU_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
UNSUPPORTED_SCRIPT_RE = re.compile(r"[\u0980-\u0A7F\u0B00-\u0B7F\u0C80-\u0D7F\u0400-\u04FF\u4E00-\u9FFF]")

INDIC_DIGIT_TRANS = str.maketrans({
    chr(base + d): str(d)
    for base in [0x0966, 0x0AE6, 0x0BE6, 0x0C66]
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
# 2. RATE LIMITER & KEY ROTATOR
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
                log.info("Gemini rate limit (%d/min) reached. Sleeping %.1fs...", self.max_per_minute, sleep_for)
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
# 3. CHECKPOINT DRAFT CACHE, DEDUP & CLEANUP HELPERS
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


def load_result_published_state():
    """
    માત્ર આજના ખરેખર વેબસાઈટ પર પબ્લિશ થઈ ગયેલા રિઝલ્ટ ભાષા-પેજનો સ્ટેટ લોડ કરે છે.
    જૂના અન-પબ્લિશ્ડ ડ્રાફ્ટ ક્યારેય સાચવવામાં કે રીયુઝ કરવામાં આવતા નથી — બાકી ભાષા હંમેશા તાજા લાઈવ ડેટાથી જ બને છે.
    """
    today = get_ist_now().strftime("%Y-%m-%d")
    fresh = {"date": today, "items": {}}
    if not os.path.exists(DRAFT_CACHE_FILE):
        return fresh
    try:
        with open(DRAFT_CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("date") == today and isinstance(data.get("items"), dict):
            cleaned = {}
            for k, v in data["items"].items():
                if isinstance(v, dict) and isinstance(v.get("published_langs"), list) and v.get("published_langs"):
                    cleaned[k] = v
            return {"date": today, "items": cleaned}
    except Exception as exc:
        log.warning("Result published state read warning: %s", exc)
    return fresh


def save_result_published_state(state_obj):
    try:
        items = state_obj.get("items") or {}
        if len(items) > 25:
            keys = list(items.keys())[-25:]
            state_obj["items"] = {k: items[k] for k in keys}
        with open(DRAFT_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(state_obj, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        log.warning("Result published state save warning: %s", exc)


def remove_item_from_published_state(item_id):
    state_obj = load_result_published_state()
    if item_id in (state_obj.get("items") or {}):
        state_obj["items"].pop(item_id, None)
        save_result_published_state(state_obj)


def strip_html(html_str):
    txt = re.sub(r"<[^>]+>", " ", str(html_str or ""))
    return " ".join(txt.split())


def enforce_english_digits(obj):
    if isinstance(obj, str):
        return obj.translate(INDIC_DIGIT_TRANS)
    if isinstance(obj, list):
        return [enforce_english_digits(x) for x in obj]
    if isinstance(obj, dict):
        return {k: enforce_english_digits(v) for k, v in obj.items()}
    return obj


def clean_meta_description(text, max_len=155, lang_code="en"):
    s = " ".join(str(text or "").split()).strip()
    end_punct = "।" if lang_code == "hi" else "."
    if len(s) <= max_len:
        if s and s[-1] not in ".!?।":
            s += end_punct
        return s
    sentence_cut = re.split(r"(?<=[.!?।])\s+", s)
    if sentence_cut and 90 <= len(sentence_cut[0]) <= max_len:
        return sentence_cut[0].strip()
    cut = s[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-–—")
    if lang_code == "en":
        parts = cut.split()
        while parts and re.sub(r"[^a-z]", "", parts[-1].lower()) in DANGLING_META_ENDINGS:
            parts.pop()
        cut = " ".join(parts).rstrip(" ,;:-–—")
    if not cut:
        cut = s[:max_len].strip().rstrip(" ,;:-–—")
    if cut and cut[-1] not in ".!?।":
        cut += end_punct
    return cut


def clean_grammar_typos(obj, lang_hint=""):
    if isinstance(obj, str):
        s = obj
        s = re.sub(r"\ban\s+(Rs\.?|₹)", r"a \1", s)
        s = re.sub(r"\bAn\s+(Rs\.?|₹)", r"A \1", s)
        for pat, rep in AUTO_REPLACE_CLICHES:
            s = re.sub(pat, rep, s, flags=re.IGNORECASE)

        if lang_hint == "hi" or re.search(r"[\u0900-\u097F]", s):
            s = s.replace("त्रैमासिक", "तिमाही")
            s = s.replace("बाजार आदेश", "नया ऑर्डर")
            s = s.replace("तार्किक चुनौती", "लॉजिस्टिक्स से जुड़ी चुनौती")
            s = s.replace("यह ध्यान देने योग्य है कि", "खास बात यह है कि")
            s = s.replace("निष्कर्ष के तौर पर", "संक्षेप में")
            s = re.sub(r"(\d[\d,\.]*)\s+crores?\b", r"\1 करोड़", s, flags=re.IGNORECASE)
            s = re.sub(r"(\d[\d,\.]*)\s+lakhs?\b", r"\1 लाख", s, flags=re.IGNORECASE)

        if lang_hint == "gu" or re.search(r"[\u0A80-\u0AFF]", s):
            s = s.replace("બૌર્સીસ પર", "શેરબજારમાં")
            s = s.replace("બૌર્સીસ", "શેરબજાર")
            s = s.replace("formal ઘોષણા", "સત્તાવાર જાહેરાત")
            s = s.replace("અંતમાં કહીએ તો", "ટૂંકમાં")
            s = s.replace("એ નોંધવું મહત્વપૂર્ણ છે કે", "ખાસ વાત એ છે કે")
            s = re.sub(r"(\d[\d,\.]*)\s+crores?\b", r"\1 કરોડ", s, flags=re.IGNORECASE)
            s = re.sub(r"(\d[\d,\.]*)\s+lakhs?\b", r"\1 લાખ", s, flags=re.IGNORECASE)

        if lang_hint == "ta" or re.search(r"[\u0B80-\u0BFF]", s):
            s = re.sub(r"(\d[\d,\.]*)\s+crores?\b", r"\1 கோடி", s, flags=re.IGNORECASE)
            s = re.sub(r"(\d[\d,\.]*)\s+lakhs?\b", r"\1 லட்சம்", s, flags=re.IGNORECASE)

        if lang_hint == "te" or re.search(r"[\u0C00-\u0C7F]", s):
            s = re.sub(r"(\d[\d,\.]*)\s+crores?\b", r"\1 కోట్లు", s, flags=re.IGNORECASE)
            s = re.sub(r"(\d[\d,\.]*)\s+lakhs?\b", r"\1 లక్షలు", s, flags=re.IGNORECASE)

        return s
    if isinstance(obj, list):
        return [clean_grammar_typos(x, lang_hint=lang_hint) for x in obj]
    if isinstance(obj, dict):
        return {k: clean_grammar_typos(v, lang_hint=lang_hint) for k, v in obj.items()}
    return obj


def is_stale_result_period(period_label):
    s = str(period_label or "").strip()
    m = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(20\d{2})\b", s, flags=re.I)
    if not m:
        return False
    month_map = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
    mon = month_map.get(m.group(1).lower()[:3], 1)
    yr = int(m.group(2))
    try:
        period_dt = datetime(yr, mon, 28, tzinfo=IST_TZ)
        return (get_ist_now() - period_dt).days > 170
    except Exception:
        return False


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
    # 1. Day Month Year or Month Day, Year with explicit 4-digit year FIRST (avoids "September 30, 2026" -> "Sep 2030")
    m_dmy4 = re.search(
        r"\b(?:\d{1,2}(?:st|nd|rd|th)?[\s,./-]+)?(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s,./-]+(?:\d{1,2}(?:st|nd|rd|th)?[\s,./-]+)?(20\d{2})\b",
        s,
        flags=re.I,
    )
    if m_dmy4:
        return f"{m_dmy4.group(1).capitalize()[:3]} {m_dmy4.group(2)}"

    # 2. Numeric DD-MM-YYYY / DD.MM.YY
    m_date = re.search(r"\b(?:30|31|28|29)[\s./-]+(0?3|0?6|0?9|12)[\s./-]+(20\d{2}|\d{2})\b", s)
    if m_date:
        mm = int(m_date.group(1))
        yy = m_date.group(2)
        if len(yy) == 2:
            yy = "20" + yy
        month_map = {3: "Mar", 6: "Jun", 9: "Sep", 12: "Dec"}
        return f"{month_map.get(mm, 'Sep')} {yy}"

    # 3. Short "Sep 26" or "Sep-26"
    m_word2 = re.search(
        r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s,/-]+(\d{2})\b",
        s,
        flags=re.I,
    )
    if m_word2:
        yy_int = int(m_word2.group(2))
        if 20 <= yy_int <= 29:
            return f"{m_word2.group(1).capitalize()[:3]} 20{m_word2.group(2)}"

    return s[:12]


# ==========================================
# 4. CUSTOM AUTO-THUMBNAIL GENERATOR (SAFE LEFT MARGIN)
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
    words, lines, cur = text.split(), [], ""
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

    rng, pts, base_y = random.Random(seed_str), [], 560
    for i in range(18):
        cx = 45 + i * 44
        base_y = max(210, min(585, base_y + rng.randint(-36, 20)))
        body_h = rng.randint(24, 68)
        col = (34, 197, 94, 46) if rng.random() > 0.32 else (239, 68, 68, 38)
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

def create_local_thumbnail(
    comp_short, thumb_headline, badge_text, cap_label, price_disp,
    slug_id, theme_index=0, exchange="BSE", style_id=0
):
    """
    Google Discover-Optimized 1280x720 Thumbnail (5 અલગ ક્લીન એડિટોરિયલ લેઆઉટ).
    ઓછું લખાણ, મોટા ફોન્ટ અને ક્લીન વિઝ્યુઅલ — Discover CTR અને એપ્રુવલ માટે બેસ્ટ.
    """
    W, H = 1280, 720
    st = int(style_id) % 5
    th = THUMB_THEMES[(theme_index + st) % len(THUMB_THEMES)]

    is_light_left = (st == 1)
    canvas = Image.new("RGBA", (W, H), (*th["bg1"], 255))
    draw = ImageDraw.Draw(canvas)

    if is_light_left:
        # Style 1: Clean Financial Newspaper Split (Light Cream Left + Deep Accent Right)
        draw.rectangle([0, 0, 790, H], fill=(248, 250, 252, 255))
        for y in range(H):
            t = y / H
            r = int(th["bg1"][0] + (th["bg2"][0] - th["bg1"][0]) * t)
            g = int(th["bg1"][1] + (th["bg2"][1] - th["bg1"][1]) * t)
            b = int(th["bg1"][2] + (th["bg2"][2] - th["bg1"][2]) * t)
            draw.line([(790, y), (W, y)], fill=(r, g, b, 255))
        draw.rectangle([786, 0, 794, H], fill=(*th["accent"], 255))
    else:
        for y in range(H):
            t = y / H
            r = int(th["bg1"][0] + (th["bg2"][0] - th["bg1"][0]) * t)
            g = int(th["bg1"][1] + (th["bg2"][1] - th["bg1"][1]) * t)
            b = int(th["bg1"][2] + (th["bg2"][2] - th["bg1"][2]) * t)
            draw.line([(0, y), (W, y)], fill=(r, g, b, 255))
        canvas = draw_subtle_market_bg(canvas, th, f"{slug_id}_{st}")
        lights = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ldraw = ImageDraw.Draw(lights)
        if st == 2:
            ldraw.ellipse([260, 40, 1020, 680], fill=(*th["glow"], 65))
        else:
            ldraw.ellipse([760, 40, 1300, 660], fill=(*th["glow"], 85))
            ldraw.ellipse([-100, -60, 760, 740], fill=(6, 12, 24, 155))
        canvas = Image.alpha_composite(canvas, lights.filter(ImageFilter.GaussianBlur(radius=48)))

    # Style 2 & 4માં ફોટો વગર ક્લીન ડેટા/મેગેઝિન કાર્ડ, બાકીમાં ક્લીન ઓથર ફોટો
    author = load_author_photo() if st in (0, 1, 3) else None
    if author is not None:
        try:
            w_a, h_a = author.size
            corners = [author.getpixel((2, 2)), author.getpixel((w_a - 3, 2)), author.getpixel((2, h_a - 3)), author.getpixel((w_a - 3, h_a - 3))]
            if sum(1 for r, g, b, a in corners if a > 220 and r > 230 and g > 230 and b > 230) >= 2:
                author = remove_white_bg_numpy(author)
            bbox = author.getbbox()
            if bbox:
                author = author.crop(bbox)
            rgb_p = ImageEnhance.Sharpness(ImageEnhance.Contrast(author.convert("RGB")).enhance(1.06)).enhance(1.14)
            author_enh = rgb_p.convert("RGBA")
            author_enh.putalpha(author.getchannel("A"))
            author = author_enh
            target_h = 610
            target_w = int(author.width * (target_h / author.height))
            if target_w > 465:
                target_h = int(target_h * (465 / target_w))
                target_w = 465
            author = author.resize((target_w, target_h), Image.Resampling.LANCZOS)
            paste_x, paste_y = W - target_w - 32, H - target_h
            rim_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            rim_fill = Image.new("RGBA", author.size, (*th["accent"], 160))
            rim_fill.putalpha(author.getchannel("A"))
            rim_layer.paste(rim_fill, (paste_x - 5, paste_y - 3))
            canvas = Image.alpha_composite(canvas, rim_layer.filter(ImageFilter.GaussianBlur(radius=16)))
            canvas.paste(author, (paste_x, paste_y), author)
        except Exception as exc:
            log.warning("Thumbnail author photo warning: %s", exc)

    draw = ImageDraw.Draw(canvas)
    clean_badge = re.sub(r"[^A-Za-z0-9\s\-]", "", str(badge_text)).strip().upper()[:18] or "QUARTERLY RESULTS"
    clean_comp = " ".join(re.sub(r"[^\x20-\x7E&]", "", str(comp_short)).split()).upper()[:22]
    hl_words = " ".join(re.sub(r"[^\x20-\x7E₹%+.-]", "", str(thumb_headline)).split()).split()[:6]
    clean_hl = " ".join(hl_words).upper()

    txt_primary = (15, 23, 42, 255) if is_light_left else (255, 255, 255, 255)
    txt_muted = (71, 85, 105, 255) if is_light_left else (203, 213, 225, 255)

    if st == 2:
        # Style 2: Clean Center Magazine Card
        draw.rounded_rectangle([90, 82, W - 90, H - 82], radius=24, fill=(10, 18, 34, 215), outline=(*th["accent"], 220), width=4)
        f_b = load_thumb_font(24, bold=True)
        bb = draw.textbbox((0, 0), clean_badge, font=f_b)
        bw = (bb[2] - bb[0]) + 46
        bx = (W - bw) // 2
        draw.rounded_rectangle([bx, 130, bx + bw, 178], radius=24, fill=(*th["accent"], 255))
        draw.text((bx + 23, 140), clean_badge, font=f_b, fill=(15, 23, 42, 255))

        f_comp, comp_lines = fit_text_box(draw, clean_comp, 960, start_sz=68, min_sz=40, max_lines=2)
        yc = 215
        for line in comp_lines:
            lb = draw.textbbox((0, 0), line, font=f_comp)
            draw.text(((W - (lb[2] - lb[0])) // 2, yc), line, font=f_comp, fill=(255, 255, 255, 255))
            yc += (lb[3] - lb[1]) + 22

        f_hl, hl_lines = fit_text_box(draw, clean_hl, 940, start_sz=46, min_sz=30, max_lines=2)
        yc += 18
        for line in hl_lines:
            lb = draw.textbbox((0, 0), line, font=f_hl)
            draw.text(((W - (lb[2] - lb[0])) // 2, yc), line, font=f_hl, fill=(*th["accent"], 255))
            yc += (lb[3] - lb[1]) + 18

        foot = f"MARKET MUNAFA  •  {exchange} FILING"
        f_ft = load_thumb_font(22, bold=True)
        fb = draw.textbbox((0, 0), foot, font=f_ft)
        draw.text(((W - (fb[2] - fb[0])) // 2, H - 135), foot, font=f_ft, fill=(148, 163, 184, 255))

    elif st == 4:
        # Style 4: Clean Visual Data Card
        draw.rectangle([0, 0, W, 10], fill=(*th["accent"], 255))
        TEXT_X, MAX_W = 86, 680
        f_b = load_thumb_font(23, bold=True)
        draw.text((TEXT_X, 96), f"{clean_badge}  |  {exchange}", font=f_b, fill=(*th["accent"], 255))

        f_comp, comp_lines = fit_text_box(draw, clean_comp, MAX_W, start_sz=62, min_sz=38, max_lines=2)
        yc = 152
        for line in comp_lines:
            lb = draw.textbbox((0, 0), line, font=f_comp)
            draw.text((TEXT_X, yc), line, font=f_comp, fill=(255, 255, 255, 255))
            yc += (lb[3] - lb[1]) + 20

        draw.rectangle([TEXT_X, yc + 8, TEXT_X + 120, yc + 15], fill=(*th["accent"], 255))
        yc += 36
        f_hl, hl_lines = fit_text_box(draw, clean_hl, MAX_W, start_sz=44, min_sz=28, max_lines=2)
        for line in hl_lines:
            lb = draw.textbbox((0, 0), line, font=f_hl)
            draw.text((TEXT_X, yc), line, font=f_hl, fill=(226, 232, 240, 255))
            yc += (lb[3] - lb[1]) + 16

        card_x1, card_y1, card_x2, card_y2 = 825, 130, 1195, 575
        draw.rounded_rectangle([card_x1, card_y1, card_x2, card_y2], radius=22, fill=(15, 23, 42, 210), outline=(*th["glow"], 150), width=2)
        bar_heights = [110, 155, 205, 285]
        for idx, bh in enumerate(bar_heights):
            bx1 = card_x1 + 48 + idx * 72
            by1 = card_y2 - 75 - bh
            col = (*th["accent"], 255) if idx == 3 else (*th["chart"], 180)
            draw.rounded_rectangle([bx1, by1, bx1 + 46, card_y2 - 75], radius=8, fill=col)
        draw.text((card_x1 + 46, card_y1 + 32), "EARNINGS TREND", font=load_thumb_font(22, bold=True), fill=(203, 213, 225, 255))
        draw.text((TEXT_X, H - 82), "MARKET MUNAFA", font=load_thumb_font(24, bold=True), fill=(*th["accent"], 255))

    else:
        # Styles 0, 1, 3: Clean Editorial Discover Hero
        if not is_light_left:
            draw.rectangle([0, 0, W, 9], fill=(*th["accent"], 255))
        TEXT_X, MAX_W = 86, 650

        f_b = load_thumb_font(22, bold=True)
        bb = draw.textbbox((0, 0), clean_badge, font=f_b)
        bw = min(MAX_W, (bb[2] - bb[0]) + 42)
        pill_bg = (15, 23, 42, 255) if is_light_left else (*th["badge"], 255)
        draw.rounded_rectangle([TEXT_X, 95, TEXT_X + bw, 142], radius=10, fill=pill_bg)
        draw.text((TEXT_X + 21, 105), clean_badge, font=f_b, fill=(255, 255, 255, 255))

        f_comp, comp_lines = fit_text_box(draw, clean_comp, MAX_W, start_sz=60, min_sz=36, max_lines=2)
        yc = 178
        for idx, line in enumerate(comp_lines):
            lb = draw.textbbox((0, 0), line, font=f_comp)
            lw, lh = lb[2] - lb[0], lb[3] - lb[1]
            if st == 3 and idx == 0:
                draw.rounded_rectangle([TEXT_X - 6, yc - 8, TEXT_X + lw + 20, yc + lh + 16], radius=10, fill=(*th["accent"], 255))
                draw.text((TEXT_X + 8, yc), line, font=f_comp, fill=(15, 23, 42, 255))
                yc += lh + 32
            else:
                draw.text((TEXT_X, yc), line, font=f_comp, fill=txt_primary)
                yc += lh + 20

        yc += 14
        f_hl, hl_lines = fit_text_box(draw, clean_hl, MAX_W, start_sz=44, min_sz=28, max_lines=2)
        hl_col = (15, 118, 110, 255) if is_light_left else (*th["accent"], 255)
        for line in hl_lines:
            lb = draw.textbbox((0, 0), line, font=f_hl)
            draw.text((TEXT_X, yc), line, font=f_hl, fill=hl_col)
            yc += (lb[3] - lb[1]) + 18

        draw.text((TEXT_X, H - 78), f"MARKET MUNAFA  •  {exchange} RESULTS", font=load_thumb_font(22, bold=True), fill=txt_muted)

    out_path = os.path.join(THUMBNAIL_DIR, f"thumb_res_{slug_id}.jpg")
    canvas.convert("RGB").save(out_path, "JPEG", quality=92, optimize=True)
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
        "high_52w": "-", "high_52w_num": 0.0, "low_52w": "-", "low_52w_num": 0.0,
        "dist_from_high": "-", "dist_from_low": "-",
        "market_cap": "-", "market_cap_num": 0.0, "cap_label": "Small Cap", "is_eligible_stock": False,
        "pe_ratio": "-", "pe_num": 0.0, "pb_ratio": "-",
        "industry_pe": "-", "ind_pe_num": 0.0, "roe": "-", "roce": "-",
        "eps": "-", "div_yield": "-", "book_value": "-",
        "total_debt": "₹0 Cr", "curr_debt_num": 0, "prev_debt_num": 0,
        "debt_to_equity": "0.00", "debt_to_equity_num": 0.0, "face_value": "-",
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

                if q != scrip_code and words and words[0].lower() not in hit_name.lower():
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

                if info["debt_to_equity"] in ("N/A", "-", "0.00") and borrowings is not None and equity and equity > 0:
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
    ist_now = get_ist_now()
    today_str = ist_now.strftime("%Y%m%d")
    prev_str = (ist_now - timedelta(days=2)).strftime("%Y%m%d")
    output, count = [], 0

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
            url, attach_name = resolved_url, resolved_attach
            item["link"], item["attachment_name"] = resolved_url, resolved_attach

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


REVISED_RESULT_PATTERN = re.compile(
    r"\b(revised|corrigendum|rectification|errata|addendum|re-?submission|resubmission|re-?filed|refiled|clarification\s+on\s+(?:financial\s+)?results?)\b",
    flags=re.I,
)


def is_revised_or_corrigendum_filing(item, source_text=""):
    """રિવાઈઝ્ડ, કોરિજેન્ડમ કે ફરીથી અપલોડ થયેલા રિઝલ્ટ ફાઈલિંગને તરત પકડે છે."""
    head_blob = f"{item.get('title', '')} {item.get('description', '')}"
    if REVISED_RESULT_PATTERN.search(head_blob):
        return True
    if source_text:
        top_text = str(source_text)[:1800]
        if re.search(
            r"\b(revised\s+(?:unaudited|audited|standalone|consolidated|financial)\s+results?"
            r"|corrigendum\s+to\s+(?:the\s+)?financial\s+results?"
            r"|rectification\s+of\s+financial\s+results?)\b",
            top_text,
            flags=re.I,
        ):
            return True
    return False


def _period_to_ym(period_label):
    """'Sep 2026' / '30.09.2026' / 'Q2 FY27' ને (year, month) ટપલમાં ફેરવે છે."""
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
        q_num = int(mq.group(1))
        fy_raw = int(mq.group(2))
        fy_year = (2000 + fy_raw) if fy_raw < 100 else fy_raw
        q_map = {1: (fy_year - 1, 6), 2: (fy_year - 1, 9), 3: (fy_year - 1, 12), 4: (fy_year, 3)}
        return q_map[q_num]
    return None


def extract_quarter_period_from_text(text):
    """ટાઇટલ/ડિસ્ક્રિપ્શન/PDF માંથી ક્વાર્ટર એન્ડેડ પીરિયડ ('Sep 2026' વગેરે) શોધે છે."""
    s = str(text or "")
    # A. "Ended 30Th September, 2026" / "Ended September 30, 2026" / "Ended 30-09-2026"
    m_end = re.search(
        r"(?:ended|ending)\s*(?:on\s*)?"
        r"((?:\d{1,2}(?:st|nd|rd|th)?[\s,./-]+)?(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s,./-]+(?:\d{1,2}(?:st|nd|rd|th)?[\s,./-]+)?(?:20\d{2})"
        r"|(?:30|31|28|29)[\s./-]+(?:0?3|0?6|0?9|12)[\s./-]+(?:20\d{2}|\d{2}))",
        s,
        flags=re.I,
    )
    if m_end:
        parsed = shorten_period_label(m_end.group(1))
        if _period_to_ym(parsed):
            return parsed

    # B. Explicit "Q2 FY27" style
    mq = re.search(r"\b(Q[1-4]\s*FY\s*\d{2,4})\b", s, flags=re.I)
    if mq:
        ym = _period_to_ym(mq.group(1))
        if ym:
            mon_rev = {3: "Mar", 6: "Jun", 9: "Sep", 12: "Dec"}
            return f"{mon_rev.get(ym[1], 'Sep')} {ym[0]}"

    # C. Standalone quarter-end month+year ("30th September, 2026", "September 30, 2026")
    m_any = re.search(
        r"\b(?:\d{1,2}(?:st|nd|rd|th)?[\s,./-]+)?(Mar|Jun|Sep|Dec)[a-z]*[\s,./-]+(?:\d{1,2}(?:st|nd|rd|th)?[\s,./-]+)?(20\d{2})\b",
        s,
        flags=re.I,
    )
    if m_any:
        return f"{m_any.group(1).capitalize()[:3]} {m_any.group(2)}"
    return ""


def has_prior_bse_result_in_45_days(scrip_code):
    """
    BSE ના સત્તાવાર API પર ચેક કરે છે કે આ કંપની (scrip_code) નું નાણાકીય રિઝલ્ટ
    3 થી 45 દિવસ પહેલાં પહેલેથી જ BSE પર આવી ગયું હતું કે નહીં (દા.ત. 13 Nov નું રિઝલ્ટ 9 Dec પર ફરી આવે તો).
    """
    sc = re.sub(r"\D", "", str(scrip_code or "")).strip()
    if len(sc) != 6:
        return False, ""
    ist_now = get_ist_now()
    to_dt_str = (ist_now - timedelta(days=3)).strftime("%Y%m%d")
    from_dt_str = (ist_now - timedelta(days=45)).strftime("%Y%m%d")
    api_url = (
        f"https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
        f"?pageno=1&strCat=Result&strPrevDate={from_dt_str}&strScrip={sc}&strSearch=P&strToDate={to_dt_str}&strType=C&subcategory=-1"
    )
    try:
        res = get_url(api_url)
        rows = res.json().get("Table", []) if isinstance(res.json(), dict) else []
        skip_words = (
            "investor meet", "earning call", "earnings call", "conference call",
            "audio recording", "transcript", "prior intimation", "newspaper publication",
            "trading window", "board meeting intimation", "intimation of board meeting",
        )
        result_hits = (
            "financial result", "unaudited financial", "audited financial",
            "quarterly result", "half year", "standalone", "consolidated",
        )
        for r in rows:
            sub = str(r.get("NEWSSUB") or "").strip()
            head = str(r.get("HEADLINE") or "").strip()
            more = str(r.get("MORE") or "").strip()
            dt_str = str(r.get("NEWS_DT") or r.get("DT_TM") or "").strip()[:10]
            blob = f"{sub} {head} {more}".lower()
            if any(w in blob for w in skip_words):
                continue
            if any(w in blob for w in result_hits):
                return True, f"Prior BSE Result already disseminated on {dt_str or 'earlier date'}: {sub[:80]}"
    except Exception as exc:
        log.warning("BSE 45-day prior result check warning (%s): %s", sc, exc)
    return False, ""


def is_quarter_already_on_screener(period_label, screener_info):
    """
    Screener.in ના Quarterly Results ટેબલમાં તપાસે છે કે આ ક્વાર્ટરનું રિઝલ્ટ
    પહેલેથી જ અપલોડ/પબ્લિશ થઈ ગયું છે કે નહીં:
    1) જો Screener પર એ જ ક્વાર્ટર (દા.ત. Sep 2026) પહેલેથી નોન-ઝીરો Revenue/PAT સાથે હાજર હોય -> True (SKIP)
    2) જો Screener પર આ PDF કરતાં પણ નવું ક્વાર્ટર પહેલેથી હાજર હોય -> True (SKIP)
    """
    target_ym = _period_to_ym(period_label)
    if not target_ym or not screener_info:
        return False, ""

    scr_labels = screener_info.get("q_all_labels") or screener_info.get("q_labels") or []
    scr_revs = screener_info.get("q_all_rev") or screener_info.get("q_rev") or []
    scr_nps = screener_info.get("q_all_np") or screener_info.get("q_np") or []
    if not scr_labels:
        return False, ""

    max_scr_ym = None
    max_scr_lbl = ""
    for idx, lbl in enumerate(scr_labels):
        ym = _period_to_ym(lbl)
        if not ym:
            continue
        rev_v = float(scr_revs[idx]) if idx < len(scr_revs) else 0.0
        np_v = float(scr_nps[idx]) if idx < len(scr_nps) else 0.0
        has_data = (rev_v != 0.0 or np_v != 0.0)
        if has_data and (max_scr_ym is None or ym > max_scr_ym):
            max_scr_ym = ym
            max_scr_lbl = str(lbl)
        if ym == target_ym and has_data:
            return True, f"Quarter '{lbl}' already published on Screener (Rev: ₹{fmt_num(rev_v)} Cr, PAT: ₹{fmt_num(np_v)} Cr)"

    if max_scr_ym and target_ym < max_scr_ym:
        return True, f"PDF period '{period_label}' is older than Screener's latest quarter '{max_scr_lbl}'"

    return False, ""


def fetch_live_result_trending_queries(company_name: str, short_name: str = "", quarter_label: str = "") -> list[str]:
    """
    Google Trends India RSS + Google Suggest (gl=in) પરથી આ શેરના રિઝલ્ટ વિશે
    લોકો અત્યારે સૌથી વધુ શું સર્ચ કરી રહ્યા છે તે SEBI અને Google પોલિસી-સેફ કીવર્ડ્સ લાવે છે.
    """
    base = re.sub(r"\b(limited|ltd|india|industries|private|pvt|corp|corporation)\b", "", str(short_name or company_name or ""), flags=re.I)
    base = " ".join(base.split()).strip()
    if len(base) < 2:
        return []

    raw_queries = []
    seen_low = set()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

    def _add_q(q_txt):
        q_clean = " ".join(str(q_txt or "").split()).strip()
        if not q_clean or len(q_clean) < 4:
            return
        low = q_clean.lower()
        if low not in seen_low:
            seen_low.add(low)
            raw_queries.append(q_clean)

    # 1. Google Trends India Daily Trending RSS ચેક
    try:
        r = requests.get("https://trends.google.com/trending/rss?geo=IN", headers=headers, timeout=6)
        if r.status_code == 200 and r.content:
            root = ET.fromstring(r.content)
            base_tokens = [w for w in re.findall(r"[a-z0-9]+", base.lower()) if len(w) >= 3]
            for item in root.findall(".//item"):
                t_el = item.find("title")
                if t_el is not None and t_el.text:
                    t_txt = t_el.text.strip()
                    t_low = t_txt.lower()
                    if base.lower() in t_low or (base_tokens and all(w in t_low for w in base_tokens[:2])):
                        _add_q(t_txt)
    except Exception:
        pass

    # 2. Google Suggest (India) પરથી રિયલ-ટાઈમ સર્ચ ક્વેરીઝ
    q_tag = re.sub(r"[^A-Za-z0-9\s]", "", str(quarter_label or "")).strip()
    seeds = [
        f"{base} results",
        f"{base} {q_tag} results".strip() if q_tag else f"{base} quarterly results",
        f"{base} net profit",
        f"{base} share news",
        f"{base} revenue",
    ]
    for seed in seeds:
        try:
            ac_url = (
                "https://suggestqueries.google.com/complete/search"
                f"?client=firefox&gl=in&hl=en&q={urllib.parse.quote(seed)}"
            )
            resp = requests.get(ac_url, headers=headers, timeout=5)
            if resp.status_code == 200:
                payload = resp.json()
                suggestions = payload[1] if isinstance(payload, list) and len(payload) > 1 else []
                for s in suggestions[:4]:
                    _add_q(s)
        except Exception:
            continue

    # 3. Google News & SEBI પોલિસી-સેફ ફિલ્ટર (target/buy/sell/prediction બ્લોક)
    unsafe_terms = (
        "target", "buy", "sell", "prediction", "multibagger", "forecast",
        "tomorrow", "2027 target", "2028 target", "2030", "future price", "upper circuit",
    )
    safe_queries = [q for q in raw_queries if not any(u in q.lower() for u in unsafe_terms)]
    return safe_queries[:6]


def is_valid_result_item(item):
    td = (item["title"] + " " + item["description"]).lower()
    if is_revised_or_corrigendum_filing(item):
        log.info("Skipping revised/corrigendum result filing: %s", item.get("title", ""))
        return False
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
    c, p = float(to_float(curr_val)), float(to_float(prev_val))
    diff = round(c - p, 2)
    diff_str = f"{'+' if diff > 0 else ''}{fmt_num(diff)} Cr"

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
        if pct > 999.0:
            g_str = "999%+ (Low Base)"
        elif pct < -999.0:
            g_str = "-999%+"
        else:
            g_str = f"{'+' if pct > 0 else ''}{pct:.1f}%"

    return {"curr": fmt_num(c), "prev": fmt_num(p), "difference": diff_str, "growth": g_str}


def auto_fix_and_verify_units(ai_data, screener_info):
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
                log.warning("UNIT GUARD: Auto-converted PDF Lakhs -> Crores (÷100): %.2f -> %.2f Cr", r_c, r_c / 100.0)
            elif r_c > recent_med * 6.0 and 0.3 <= ratio_10 <= 3.0 and "million" in str(ai_data.get("pdf_original_unit", "")).lower():
                scale_div = 10.0
                log.warning("UNIT GUARD: Auto-converted PDF Millions -> Crores (÷10): %.2f -> %.2f Cr", r_c, r_c / 10.0)
    elif mcap_cr > 0 and n_c > mcap_cr * 0.45 and "lakh" in str(ai_data.get("pdf_original_unit", "")).lower():
        scale_div = 100.0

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
            q_rev[-1], q_gp[-1], q_np[-1] = r_c, g_c, n_c

    ai_data["quarter_chart_labels"] = q_labels[-6:] if q_labels else [prev_lbl, curr_lbl]
    ai_data["quarter_chart_revenue"] = q_rev[-6:] if q_rev else [r_p, r_c]
    ai_data["quarter_chart_gross_profit"] = q_gp[-6:] if q_gp else [g_p, g_c]
    ai_data["quarter_chart_net_profit"] = q_np[-6:] if q_np else [n_p, n_c]
    ai_data["_unit_corrected"] = (scale_div > 1.0)
    return ai_data


# ==========================================
# 7. SEBI-SAFE FORWARD DATA OUTLOOK CALCULATOR (5 LANGUAGES)
# ==========================================
def compute_sebi_safe_result_analytics(ai_data, screener_info):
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

    de_num = float(screener_info.get("debt_to_equity_num") or 0.0)
    if de_num <= 0.0:
        debt_badges = {
            "en": "Debt-Free", "gu": "દેવામુક્ત (Debt-Free)",
            "hi": "कर्ज-मुक्त (Debt-Free)", "ta": "கடன் இல்லாதது (Debt-Free)", "te": "రుణ రహితం (Debt-Free)",
        }
        debt_col = "#059669"
    elif de_num <= 0.15:
        debt_badges = {
            "en": "Nearly Debt-Free", "gu": "લગભગ દેવામુક્ત (Nearly Debt-Free)",
            "hi": "लगभग कर्ज-मुक्त (Nearly Debt-Free)", "ta": "குறைந்த கடன் (Nearly Debt-Free)", "te": "దాదాపు రుణ రహితం (Nearly Debt-Free)",
        }
        debt_col = "#059669"
    elif de_num <= 0.50:
        debt_badges = {
            "en": "Low Leverage (Healthy)", "gu": "ઓછું દેવું (મજબૂત બેલેન્સ શીટ)",
            "hi": "कम कर्ज (मजबूत बैलेंस शीट)", "ta": "குறைந்த கடன் சுமை (வலுவானது)", "te": "తక్కువ రుణం (బలమైన బ్యాలెన్స్ షీట్)",
        }
        debt_col = "#0284c7"
    elif de_num <= 1.00:
        debt_badges = {
            "en": "Moderate Debt", "gu": "મધ્યમ દેવું", "hi": "मध्यम कर्ज",
            "ta": "மிதமான கடன்", "te": "మధ్యస్థ రుణం",
        }
        debt_col = "#d97706"
    else:
        debt_badges = {
            "en": "High Leverage (Watch Debt)", "gu": "વધુ દેવું (સાવચેતી જરૂરી)",
            "hi": "उच्च कर्ज (सावधानी आवश्यक)", "ta": "அதிக கடன் (கவனம் தேவை)", "te": "అధిక రుణం (జాగ్రత్త అవసరం)",
        }
        debt_col = "#dc2626"

    pe_n = float(screener_info.get("pe_num") or 0.0)
    ind_n = float(screener_info.get("ind_pe_num") or 0.0)
    if pe_n > 0 and ind_n > 0:
        if pe_n < ind_n * 0.9:
            val_texts = {
                "en": f"Stock P/E ({pe_n:.1f}x) trades below Industry P/E ({ind_n:.1f}x)",
                "gu": f"Stock P/E ({pe_n:.1f}x) હાલ Industry P/E ({ind_n:.1f}x) કરતા નીચો છે",
                "hi": f"Stock P/E ({pe_n:.1f}x) वर्तमान में Industry P/E ({ind_n:.1f}x) से कम है",
                "ta": f"பங்கு P/E ({pe_n:.1f}x) துறை சராசரி P/E ({ind_n:.1f}x)-ஐ விடக் குறைவாக உள்ளது",
                "te": f"స్టాక్ P/E ({pe_n:.1f}x) ఇండస్ట్రీ P/E ({ind_n:.1f}x) కంటే తక్కువగా ఉంది",
            }
        elif pe_n > ind_n * 1.15:
            val_texts = {
                "en": f"Stock P/E ({pe_n:.1f}x) trades at a premium to Industry P/E ({ind_n:.1f}x)",
                "gu": f"Stock P/E ({pe_n:.1f}x) હાલ Industry P/E ({ind_n:.1f}x) કરતા પ્રીમિયમ પર છે",
                "hi": f"Stock P/E ({pe_n:.1f}x) वर्तमान में Industry P/E ({ind_n:.1f}x) से प्रीमियम पर है",
                "ta": f"பங்கு P/E ({pe_n:.1f}x) துறை சராசரி P/E ({ind_n:.1f}x)-ஐ விட அதிகமாக உள்ளது",
                "te": f"స్టాక్ P/E ({pe_n:.1f}x) ఇండస్ట్రీ P/E ({ind_n:.1f}x) కంటే ప్రీమియంలో ఉంది",
            }
        else:
            val_texts = {
                "en": f"Stock P/E ({pe_n:.1f}x) is broadly in line with Industry P/E ({ind_n:.1f}x)",
                "gu": f"Stock P/E ({pe_n:.1f}x) લગભગ Industry P/E ({ind_n:.1f}x) ની આસપાસ છે",
                "hi": f"Stock P/E ({pe_n:.1f}x) लगभग Industry P/E ({ind_n:.1f}x) के आसपास है",
                "ta": f"பங்கு P/E ({pe_n:.1f}x) துறை சராசரி P/E ({ind_n:.1f}x) அளவிலேயே உள்ளது",
                "te": f"స్టాక్ P/E ({pe_n:.1f}x) దాదాపు ఇండస్ట్రీ P/E ({ind_n:.1f}x) స్థాయిలోనే ఉంది",
            }
    else:
        base_v = f"Stock P/E: {screener_info.get('pe_ratio', 'N/A')} | ROE: {screener_info.get('roe', 'N/A')}"
        val_texts = {lc: base_v for lc in ALL_SUPPORTED_LANGS}

    cmp_v = float(screener_info.get("price_num") or 0)
    h52 = float(screener_info.get("high_52w_num") or 0)
    l52 = float(screener_info.get("low_52w_num") or 0)
    from_h = round(((h52 - cmp_v) / h52) * 100.0, 1) if (cmp_v > 0 and h52 > 0) else None
    from_l = round(((cmp_v - l52) / l52) * 100.0, 1) if (cmp_v > 0 and l52 > 0) else None

    return {
        "ebitda_m_c": ebitda_m_c, "ebitda_bps": ebitda_bps, "pat_m_c": pat_m_c, "pat_m_p": pat_m_p,
        "de_num": de_num, "debt_badges": debt_badges, "debt_col": debt_col,
        "val_texts": val_texts,
        "cmp": cmp_v, "h52": h52, "l52": l52, "from_h": from_h, "from_l": from_l,
    }


# ==========================================
# 8. AI API CALLER & RESUMABLE 5-LANGUAGE 200/200 GATE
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
        for _ in range(len(OPENROUTER_ROTATOR.keys)):
            or_idx, or_key = OPENROUTER_ROTATOR.acquire_key(estimated_tokens=est_tokens)
            if or_key is None:
                break
            for or_model in ["google/gemini-2.5-flash", "google/gemma-3-27b-it:free"]:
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
    """strict=False અને trailing-comma ક્લીનઅપ સાથે સુરક્ષિત JSON પાર્સર."""
    if not raw_text:
        return None
    s = re.sub(r"^```json\s*|\s*```$", "", str(raw_text).strip(), flags=re.I).strip()
    m = re.search(r"\{.*\}", s, flags=re.DOTALL)
    candidate = m.group(0) if m else s
    for strict_mode in (True, False):
        try:
            return json.loads(candidate, strict=strict_mode)
        except Exception:
            pass
    try:
        cleaned = re.sub(r",\s*([}\]])", r"\1", candidate)
        return json.loads(cleaned, strict=False)
    except Exception:
        return None


def call_ai_parsed_json(prompt_text, pdf_bytes=None, require_pdf_vision=False, temperature=0.25, max_attempts=3, label="JSON"):
    for attempt in range(1, max_attempts + 1):
        resp = call_ai_api(prompt_text, pdf_bytes=pdf_bytes, require_pdf_vision=require_pdf_vision, temperature=temperature)
        parsed = parse_json_safely(getattr(resp, "text", ""))
        if isinstance(parsed, dict):
            return parsed
        log.warning("   ⚠️ [%s] JSON parse attempt %d/%d failed; retrying...", label, attempt, max_attempts)
        time.sleep(1.8)
    return None


def script_stats(text, unicode_range, allowed_entity_words=None, ignore_market_terms=True):
    """ભારતીય ભાષાના અક્ષરો ગણે છે; કંપની નામ અને PAT/EBITDA/NSE/BSE જેવા શબ્દોને ખોટી ભૂલ નથી ગણતું."""
    plain = strip_html(text)
    target_chars = len(re.findall(f"[{unicode_range}]", plain))
    latin_src = ALLOWED_MARKET_LATIN_RE.sub(" ", plain) if ignore_market_terms else plain
    if allowed_entity_words:
        latin_tokens = [
            w for w in re.findall(r"[A-Za-z]+", latin_src)
            if w.lower() not in allowed_entity_words
        ]
        latin_chars = sum(len(w) for w in latin_tokens)
    else:
        latin_chars = len(re.findall(r"[A-Za-z]", latin_src))
    total = target_chars + latin_chars
    return target_chars, (target_chars / total if total > 0 else 0.0)


def check_cross_script_contamination(text, lang_code):
    plain = strip_html(text)
    lname = LANG_UI[lang_code]["name"]
    errs = []
    if ARABIC_URDU_RE.search(plain):
        bad_ar = re.findall(r"\S*[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]+\S*", plain)[:5]
        errs.append(f"{lname} text contains Arabic/Urdu characters in: {bad_ar}. Replace strictly with pure {lname} script.")
    if UNSUPPORTED_SCRIPT_RE.search(plain):
        bad_unsup = re.findall(r"\S*[\u0980-\u0A7F\u0B00-\u0B7F\u0C80-\u0D7F\u0400-\u04FF\u4E00-\u9FFF]+\S*", plain)[:5]
        errs.append(f"{lname} text contains unsupported foreign script characters in: {bad_unsup}. Replace strictly with pure {lname} script.")
    if lang_code == "en":
        for other_c, rng in SCRIPT_RANGES.items():
            hits = re.findall(f"[{rng}]+", plain)
            if hits:
                errs.append(f"English text contains non-English ({other_c}) characters: {hits[:4]}.")
    else:
        for other_c, rng in SCRIPT_RANGES.items():
            if other_c == lang_code:
                continue
            hits = re.findall(f"[{rng}]+", plain)
            if hits:
                errs.append(f"{lname} text leaked {LANG_UI[other_c]['name']} script words: {hits[:5]}.")
    return errs


def find_copyright_overlaps(source_text, draft_text, ngram_size=14):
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
    parts = [str(pack.get("seo_title", "")), str(pack.get("meta_description", "")), str(pack.get("lead", ""))]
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


def verify_result_numbers_en(en_bundle, source_text, screener_info):
    """અંગ્રેજી રિઝલ્ટ ડ્રાફ્ટમાં 0% આંકડાકીય ભૂલ માટે કડક Python વેરિફિકેશન."""
    errs = []
    en_pack = en_bundle.get("en_pack") or {}
    seo_t = str(en_bundle.get("seo_title", "")).strip()
    meta_d = str(en_bundle.get("meta_description", "")).strip()
    en_flat = flatten_lang_pack({**en_pack, "seo_title": seo_t, "meta_description": meta_d})
    en_nc = en_flat.replace(",", "")

    rev = en_bundle.get("revenue") or {}
    gp = en_bundle.get("gross_profit") or {}
    np_d = en_bundle.get("net_profit") or {}

    r_c = float(to_float(rev.get("curr")))
    n_c = float(to_float(np_d.get("curr")))
    mcap_cr = float(screener_info.get("market_cap_num") or 0)

    if r_c == 0 and n_c == 0:
        errs.append("Result figures (Revenue and PAT) cannot both be zero.")
    if mcap_cr > 0 and n_c > mcap_cr * 0.45:
        errs.append(f"CRITICAL UNIT ERROR: Single-quarter PAT (₹{n_c} Cr) exceeds 45% of Market Cap (₹{mcap_cr} Cr). Fix unit conversion (Lakhs ÷ 100 = Crores)!")
    if r_c > 0 and n_c > r_c * 1.5 and n_c > 50:
        errs.append(f"NUMERIC ANOMALY: PAT (₹{n_c} Cr) is abnormally higher than Revenue (₹{r_c} Cr). Re-verify PDF table columns and units.")

    rev_str = str(rev.get("curr", "")).replace(",", "")
    pat_str = str(np_d.get("curr", "")).replace(",", "")
    if r_c > 0 and rev_str.split(".")[0] not in en_nc:
        errs.append(f"NUMERIC PARITY: Verified Revenue (₹{rev.get('curr')} Cr) is missing or mismatched in English prose/lead/FAQs.")
    if n_c != 0 and pat_str.lstrip("-").split(".")[0] not in en_nc:
        errs.append(f"NUMERIC PARITY: Verified Net Profit (₹{np_d.get('curr')} Cr) is missing or mismatched in English prose/lead/FAQs.")

    if en_bundle.get("_unit_corrected") and r_c > 0:
        unscaled_rev_int = str(int(round(r_c * 100)))
        if len(unscaled_rev_int) >= 4 and unscaled_rev_int in en_nc:
            errs.append(f"CRITICAL UNIT LEAK: Unconverted Lakh number ({unscaled_rev_int}) still appears in English text. Use ONLY ₹{rev.get('curr')} Cr!")

    de_num = float(screener_info.get("debt_to_equity_num") or 0.0)
    if de_num > 0.01 and re.search(r"\b(zero[- ]debt|completely\s+debt[- ]free)\b", en_flat, flags=re.I):
        errs.append(f"NUMERIC ACCURACY: Debt-to-Equity is {de_num:.2f} (not 0.00). Write 'low debt' or 'nearly debt-free', NOT 'zero debt'.")

    if source_text and len(source_text) > 250 and r_c >= 1:
        doc_nc = str(source_text).replace(",", "")
        cands = {
            f"{r_c:.2f}".rstrip("0").rstrip("."),
            f"{r_c:.1f}".rstrip("0").rstrip("."),
            str(int(round(r_c))),
            str(int(round(r_c * 100))),
            str(int(round(r_c * 10))),
        }
        if not any(c in doc_nc for c in cands if len(c) >= 2):
            errs.append(f"SOURCE VERIFICATION: Extracted Revenue (₹{rev.get('curr')} Cr) could not be matched in the extracted filing text. Re-check exact PDF figures.")

    # દરેક ₹ X crore આંકડો વેરિફાઇડ પરિણામ / Screener / PDF ડેટામાં હોવો જ જોઈએ (0% કાલ્પનિક આંકડા)
    allowed_cr_vals = []
    for dct in (rev, gp, np_d):
        for kk in ("curr", "prev"):
            fv = abs(float(to_float(dct.get(kk))))
            if fv > 0:
                allowed_cr_vals.append(fv)
    for extra_k in ("market_cap_num", "curr_debt_num", "prev_debt_num"):
        fv = abs(float(to_float(screener_info.get(extra_k))))
        if fv > 0:
            allowed_cr_vals.append(fv)
    for arr_k in ("quarter_chart_revenue", "quarter_chart_gross_profit", "quarter_chart_net_profit"):
        for v in (en_bundle.get(arr_k) or []):
            fv = abs(float(to_float(v)))
            if fv > 0:
                allowed_cr_vals.append(fv)

    src_nc = str(source_text or "").replace(",", "")
    for m in re.finditer(r"(?:₹|rs\.?|inr)\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(?:cr|crore|crores)\b", en_flat, flags=re.I):
        raw_c = m.group(1).replace(",", "")
        try:
            cf = float(raw_c)
        except Exception:
            continue
        if any(abs(cf - av) <= max(0.5, av * 0.025) for av in allowed_cr_vals):
            continue
        if src_nc and (raw_c in src_nc or raw_c.split(".")[0] in src_nc or str(int(round(cf * 100))) in src_nc):
            continue
        errs.append(f"UNVERIFIED FIGURE (English): Mentions '₹{m.group(1)} Cr' which does not match verified PDF/Screener numbers. Remove or correct it.")
        break

    return errs

def run_hard_python_gate_en(en_bundle, source_text, screener_info):
    failures = []
    en_pack = en_bundle.get("en_pack") or {}
    if en_bundle.get("meta_description") and len(str(en_bundle["meta_description"]).strip()) > 155:
        en_bundle["meta_description"] = clean_meta_description(en_bundle["meta_description"], max_len=152, lang_code="en")
    seo_t = str(en_bundle.get("seo_title", "")).strip()
    meta_d = " ".join(str(en_bundle.get("meta_description") or "").split()).strip()
    if len(seo_t) < 40 or len(seo_t) > 78:
        failures.append(f"seo_title length ({len(seo_t)}) must be 42-76 chars for Google Discover/News CTR.")
    if "|" in seo_t and seo_t.count("|") > 1:
        failures.append("seo_title looks robotic with multiple '|' pipes. Write a natural Discover headline.")
    if len(meta_d) < 105 or len(meta_d) > 155 or meta_d[-1] not in ".!?":
        failures.append(f"meta_description ({len(meta_d)} chars) must be a complete 110-148 char sentence ending with a period.")
    else:
        last_word = re.sub(r"[^a-z]", "", meta_d.split()[-1].lower())
        if last_word in DANGLING_META_ENDINGS:
            failures.append(f"meta_description ends abruptly on an incomplete word ('...{meta_d[-30:]}').")
    th_hl = str(en_bundle.get("thumb_headline", "")).strip()
    if not th_hl or len(th_hl.split()) > 6:
        failures.append("thumb_headline must be a crisp 3-5 word factual Discover headline.")
    en_flat = flatten_lang_pack({**en_pack, "seo_title": seo_t, "meta_description": meta_d})
    en_words = len(re.findall(r"[A-Za-z0-9]+", en_flat))
    if en_words < MIN_ENGLISH_WORDS:
        failures.append(f"English article too short ({en_words} words; minimum {MIN_ENGLISH_WORDS} required).")
    if len(en_pack.get("sections") or []) < 3:
        failures.append("English pack must have 3 complete analysis sections.")
    if len(en_pack.get("faqs") or []) < 3:
        failures.append("English pack must have 3 FAQs.")
    if len(en_pack.get("outlook_triggers") or []) < 2 or len(en_pack.get("outlook_risks") or []) < 2:
        failures.append("English outlook_triggers and outlook_risks must each have 2 factual points.")
    failures.extend(check_cross_script_contamination(en_flat, "en"))
    if "**" in en_flat or "##" in en_flat:
        failures.append("Raw markdown (** or ##) found in English report.")
    if en_flat.count("—") > 2:
        failures.append("Too many em-dashes (—) detected — classic AI giveaway. Use commas or simple periods instead.")
    banned = [p for p in BANNED_AI_AND_POLICY_PHRASES if p in en_flat.lower()]
    if banned:
        failures.append(f"ZERO AI WORD POLICY VIOLATION in English: {banned[:6]}. Rewrite naturally like a human.")
    overlaps = find_copyright_overlaps(source_text, en_flat, ngram_size=14)
    if overlaps:
        failures.append(f"Copyright overlap (14+ words matched source): {overlaps[:3]}.")
    for idx_s, sec in enumerate(en_pack.get("sections") or [], 1):
        h_low = str(sec.get("heading") or "").strip().lower()
        if any(bh in h_low for bh in BANNED_TEMPLATE_HEADINGS):
            failures.append(f"English section #{idx_s} uses a generic heading ('{sec.get('heading')}'). Write a human heading.")
        paras = [p.strip() for p in re.split(r"\n\s*\n", str(sec.get("body") or "").strip()) if p.strip()]
        if any(len(p.split()) > 85 for p in paras):
            failures.append(f"English section #{idx_s} has a long paragraph (>85 words). Split into crisp 2-3 sentence paragraphs.")
    failures.extend(verify_result_numbers_en(en_bundle, source_text, screener_info))
    return (100 if not failures else max(0, 100 - len(failures) * 15)), failures


def run_hard_python_gate_native(lang_pack, lang_code, en_bundle, screener_info):
    failures = []
    rng = SCRIPT_RANGES[lang_code]
    lname = LANG_UI[lang_code]["name"]
    if lang_pack.get("meta_description") and len(str(lang_pack["meta_description"]).strip()) > 155:
        lang_pack["meta_description"] = clean_meta_description(lang_pack["meta_description"], max_len=152, lang_code=lang_code)
    entity_blob = " ".join([
        str(en_bundle.get("company_short_name", "")),
        str(screener_info.get("screener_company_name", "")),
    ])
    allowed_entity_words = {w.lower() for w in re.findall(r"[A-Za-z]{2,}", entity_blob)}
    seo_t = str(lang_pack.get("seo_title") or "").strip()
    meta_d = str(lang_pack.get("meta_description") or "").strip()
    t_c, t_r = script_stats(seo_t, rng, allowed_entity_words=allowed_entity_words)
    if len(seo_t) < 25 or len(seo_t) > 105 or t_c < 8 or t_r < 0.30:
        failures.append(f"{lname} seo_title ('{seo_t[:45]}') must be 30-95 chars in natural {lname} script.")
    m_c, m_r = script_stats(meta_d, rng, allowed_entity_words=allowed_entity_words)
    if len(meta_d) < 70 or len(meta_d) > 160 or m_c < 20 or m_r < 0.40:
        failures.append(f"{lname} meta_description ({len(meta_d)} chars) must be a complete sentence in {lname} script.")
    lead_c, lead_r = script_stats(lang_pack.get("lead", ""), rng, allowed_entity_words=allowed_entity_words)
    if lead_c < 25 or lead_r < 0.35:
        failures.append(f"{lname} lead must be written naturally in {lname} script.")
    for idx, item in enumerate((lang_pack.get("highlights") or [])[:4], 1):
        c, r = script_stats(item, rng, allowed_entity_words=allowed_entity_words)
        if c < 10 or r < 0.30:
            failures.append(f"{lname} highlight #{idx} leaked into English.")
    secs = lang_pack.get("sections") or []
    if len(secs) < 3:
        failures.append(f"{lname} pack must have 3 complete sections.")
    for idx, sec in enumerate(secs, 1):
        hc, hr = script_stats(sec.get("heading", ""), rng, allowed_entity_words=allowed_entity_words)
        if hc < 5 or hr < 0.30:
            failures.append(f"{lname} section #{idx} heading must be in {lname} script.")
        bc, br = script_stats(sec.get("body", ""), rng, allowed_entity_words=allowed_entity_words)
        if bc < 90 or br < 0.40:
            failures.append(f"{lname} section #{idx} body too short or leaked into English.")
    faqs = lang_pack.get("faqs") or []
    if len(faqs) < 3:
        failures.append(f"{lname} pack must have 3 FAQs.")
    for idx, fq in enumerate(faqs, 1):
        fc, fr = script_stats(f"{fq.get('q', '')} {fq.get('a', '')}", rng, allowed_entity_words=allowed_entity_words)
        if fc < 16 or fr < 0.35:
            failures.append(f"{lname} FAQ #{idx} must be fully in {lname} script.")
    if len(lang_pack.get("outlook_triggers") or []) < 2 or len(lang_pack.get("outlook_risks") or []) < 2:
        failures.append(f"{lname} outlook_triggers and outlook_risks must each have 2 factual points.")
    flat = flatten_lang_pack(lang_pack)
    all_c, all_r = script_stats(flat, rng, allowed_entity_words=allowed_entity_words)
    if all_c < 750 or all_r < 0.45:
        failures.append(f"{lname} full report too short or too much English.")
    failures.extend(check_cross_script_contamination(flat, lang_code))
    if "**" in flat or "##" in flat:
        failures.append(f"Raw markdown (** or ##) found in {lname} report.")
    if flat.count("—") > 2:
        failures.append(f"Too many em-dashes (—) in {lname} report — remove AI formatting.")
    banned = [p for p in BANNED_AI_AND_POLICY_PHRASES if p in flat.lower()]
    if banned:
        failures.append(f"ZERO AI WORD POLICY VIOLATION in {lname}: {banned[:6]}. Rewrite naturally.")
    rev_c = str((en_bundle.get("revenue") or {}).get("curr", "")).replace(",", "")
    eb_c = str((en_bundle.get("gross_profit") or {}).get("curr", "")).replace(",", "")
    pat_c = str((en_bundle.get("net_profit") or {}).get("curr", "")).replace(",", "")
    flat_nc = flat.replace(",", "")
    if rev_c and rev_c != "0" and rev_c.split(".")[0] not in flat_nc:
        failures.append(f"Verified Revenue (₹{rev_c} Cr) missing in {lname} report.")
    if eb_c and eb_c != "0" and eb_c.lstrip("-").split(".")[0] not in flat_nc:
        failures.append(f"Verified EBITDA (₹{eb_c} Cr) missing in {lname} report.")
    if pat_c and pat_c != "0" and pat_c.lstrip("-").split(".")[0] not in flat_nc:
        failures.append(f"Verified PAT (₹{pat_c} Cr) missing in {lname} report.")
    for idx_s, sec in enumerate(secs, 1):
        h_low = str(sec.get("heading") or "").strip().lower()
        if any(bh in h_low for bh in BANNED_TEMPLATE_HEADINGS):
            failures.append(f"{lname} section #{idx_s} uses a generic heading ('{sec.get('heading')}').")
    allowed_cr_vals = []
    for k_d in ("revenue", "gross_profit", "net_profit"):
        dct = en_bundle.get(k_d) or {}
        for kk in ("curr", "prev"):
            fv = abs(float(to_float(dct.get(kk))))
            if fv > 0:
                allowed_cr_vals.append(fv)
    for extra_k in ("market_cap_num", "curr_debt_num", "prev_debt_num"):
        fv = abs(float(to_float(screener_info.get(extra_k))))
        if fv > 0:
            allowed_cr_vals.append(fv)
    for arr_k in ("quarter_chart_revenue", "quarter_chart_gross_profit", "quarter_chart_net_profit"):
        for v in (en_bundle.get(arr_k) or []):
            fv = abs(float(to_float(v)))
            if fv > 0:
                allowed_cr_vals.append(fv)
    en_ref_nc = flatten_lang_pack(en_bundle.get("en_pack") or {}).replace(",", "")
    for m in re.finditer(r"(?:₹|Rs\.?)\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(?:cr|crore|crores|કરોડ|करोड़|கோடி|కోట్లు|కోట్ల)", flat, flags=re.I):
        raw_c = m.group(1).replace(",", "")
        try:
            cf = float(raw_c)
        except Exception:
            continue
        if any(abs(cf - av) <= max(0.5, av * 0.025) for av in allowed_cr_vals):
            continue
        if raw_c in en_ref_nc or raw_c.split(".")[0] in en_ref_nc:
            continue
        failures.append(f"UNVERIFIED FIGURE ({lname}): '₹{m.group(1)} Cr' does not match verified PDF/Screener numbers.")
        break
    return (100 if not failures else max(0, 100 - len(failures) * 15)), failures


def step1_draft_organic_english(
    company_title, scrip_code, source_text, pdf_bytes, screener_info, pdf_text_len,
    item_id="", exchange="BSE", trending_queries=None, style_id=0
):
    c_clean = screener_info.get("screener_company_name") or re.sub(r"\(\d+\)", "", company_title).split("-")[0].strip()
    ist_today = get_ist_now().strftime("%B %d, %Y")
    scr_q_ref = screener_info.get("quarters_text") or "No Screener historical quarters available"
    trends_line = ", ".join(trending_queries or []) or f"{c_clean} quarterly results, {c_clean} net profit, {c_clean} revenue"
    style_cfg = POST_STYLE_PROFILES[int(style_id) % 5]

    prompt = f"""
You are Sachin Patel, an Indian equity writer explaining quarterly results directly to everyday retail investors.
Write 100% LIKE A REAL HUMAN — as if you personally opened the {exchange} PDF, checked Screener ratios, and are explaining what actually matters in plain, simple words.

ASSIGNED EDITORIAL FORMAT FOR THIS ARTICLE:
{style_cfg['en_prompt']}

GOOGLE DISCOVER HEADLINE & THUMBNAIL RULES:
- `seo_title` (45-74 chars): Natural, high-CTR Google Discover news headline starting with '{c_clean}' and one concrete number (e.g., "{c_clean} Q2 Profit Jumps 38% to ₹42 Cr as Margins Expand"). NO robotic `|` pipes, NO clickbait, NO all-caps.
- `thumb_headline` (3-5 words ONLY): Ultra-clean Discover thumbnail callout (e.g., "PAT UP 38% TO ₹42 Cr" or "PROFIT JUMPS 42% YoY"). Keep it short so the thumbnail stays clean!

CRITICAL UNIT CONVERSION RULE (ZERO 100x ERRORS):
- Check the PDF table unit ("Rs. in Lakhs", "Rs. in Millions", "Rs. in Thousands", or "Rs. in Crores") and cross-check against Screener's historical quarters below:
  {scr_q_ref}
- Convert STRICTLY to ₹ Crores (Lakhs ÷ 100, Millions ÷ 10, Thousands ÷ 10,000).
- Use 3-Month Quarter Ended columns: latest quarter (`curr_period_label`) vs same quarter last year (`prev_period_label`). Prefer Consolidated over Standalone.

STRICT ZERO-AI-WORD RULE (100% HUMAN VOICE):
- NEVER use ANY AI words or corporate fluff: NO "robust", "resilient", "stellar", "remarkable", "pivotal", "bolsters", "reinforces", "underscores", "delve", "dive into", "tapestry", "catalyst", "landscape", "ecosystem", "trajectory", "tailwinds", "headwinds", "showcasing", "demonstrating", "moreover", "furthermore", "additionally", "notably", "crucially", "ultimately", "in essence", "in conclusion", "in summary", "looking ahead", "poised to", "worth noting", "remains to be seen", "all eyes are on", "operational efficiency", "cost optimization", "market participants", "cautious optimism".
- DO NOT use em-dashes (—). Use plain commas, full stops, or short sentences.
- Vary sentence length naturally: mix short 7-11 word lines with 16-20 word explanations. Starting a sentence with "And", "But", or "Still" sounds human and is encouraged.
- Keep paragraphs short (2-3 sentences separated by `\\n\\n`). Zero repeated facts across paragraphs.
- ZERO fake quotes or attributions ("analysts say", "experts note", "officials confirmed").
- Answer real investor search queries naturally inside sections and FAQs: {trends_line}
- STRICT SEBI NEUTRALITY: ZERO price targets, ZERO Buy/Sell/Hold advice, ZERO multibagger claims, ZERO markdown (`**`, `##`).
- QUALITY FILTER: Set `"skip_stock": false` ONLY IF the PDF shows positive YoY PAT growth >= 5%, turnaround to profit, or revenue growth >= 15%. Otherwise set `"skip_stock": true`.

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
  "seo_title": "Natural 46-74 char Discover-friendly headline starting with '{c_clean}' with exact ₹ Cr result",
  "meta_description": "Complete 115-146 char English sentence with exact ₹ Cr result, YoY move, and debt ratio ending cleanly with a period.",
  "company_short_name": "Clean short brand name <= 20 chars",
  "thumb_headline": "3-5 word clean callout (e.g., 'PAT UP 42% YoY')",
  "thumb_badge": "2-word badge e.g. 'Q2 RESULTS'",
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
  "fundamental_impact_note": "1-2 plain factual sentences on balance sheet and earnings without investment advice.",
  "market_position_note": "1-2 plain sentences noting share price vs 52W High ({screener_info['high_52w']}) and Low ({screener_info['low_52w']}).",
  "en_pack": {{
    "lead": "50-70 word human opening following the assigned editorial style, with exact ₹ Cr PDF numbers and key ratios.",
    "highlights": [
      "Exact verified Revenue & PAT YoY figures (in ₹ Cr).",
      "EBITDA and margin movement vs same quarter last year.",
      "Balance sheet: Total Debt ({screener_info['total_debt']}) and Debt-to-Equity ({screener_info['debt_to_equity']}).",
      "Valuation: Stock P/E ({screener_info['pe_ratio']}) vs Industry P/E ({screener_info['industry_pe']}) and ROE ({screener_info['roe']})."
    ],
    "outlook_triggers": [
      "Plain-language business or margin positive 1 to watch next quarter.",
      "Balance-sheet or demand strength 2."
    ],
    "outlook_risks": [
      "Practical cost, margin, or debt risk 1 to watch.",
      "Valuation or earnings sustainability check 2."
    ],
    "sections": [
      {{"heading": "Style-Matched Human Heading 1", "body": "145-180 words in crisp 2-3 sentence paragraphs (use \\n\\n) with ZERO AI words."}},
      {{"heading": "Style-Matched Human Heading 2", "body": "145-180 words in crisp 2-3 sentence paragraphs (use \\n\\n) covering valuation, ROE, and debt naturally."}},
      {{"heading": "Style-Matched Human Heading 3", "body": "125-155 words on next-quarter checkpoints neutrally (use \\n\\n)."}}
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
    parsed = call_ai_parsed_json(prompt, pdf_bytes=pdf_bytes, require_pdf_vision=require_vision, temperature=0.52, max_attempts=3, label="EN-DRAFT")
    if not parsed:
        return None
    return clean_grammar_typos(enforce_english_digits(auto_fix_and_verify_units(parsed, screener_info)), lang_hint="en")


def audit_and_fix_english_result(en_bundle, source_text, screener_info, py_failures, exchange="BSE", style_id=0):
    style_cfg = POST_STYLE_PROFILES[int(style_id) % 5]
    alerts = (
        "CRITICAL HARD ERRORS FROM PYTHON GATE (MUST FIX 100%):\n- " + "\n- ".join(py_failures)
        if py_failures else
        "Automated Python Gate passed 100/100! Perform a ruthless Chief Editor & Human-Voice audit — kill any robotic AI word, keep the assigned human editorial style intact, verify every ₹ Crore number against the filing, and confirm SEBI neutrality."
    )
    unit_note = ""
    if en_bundle.get("_unit_corrected"):
        unit_note = (
            f"\nIMPORTANT: Python Unit Guard corrected PDF Lakhs figures into ₹ Crores: "
            f"Revenue=₹{en_bundle['revenue']['curr']} Cr (prev ₹{en_bundle['revenue']['prev']} Cr), "
            f"EBITDA=₹{en_bundle['gross_profit']['curr']} Cr, PAT=₹{en_bundle['net_profit']['curr']} Cr. "
            f"ENSURE seo_title, thumb_headline, meta_description, and ALL prose/FAQs use ONLY these exact ₹ Crore numbers!\n"
        )

    prompt = f"""
You are the Ruthless Chief Editor & Chartered Accountant for 'Market Munafa'.
Audit and polish this English quarterly results JSON against the Official {exchange} Filing Text and Verified Screener Ratios.

ASSIGNED STYLE TO PRESERVE: {style_cfg['name']} — {style_cfg['en_prompt']}
{alerts}
{unit_note}

CHECKLIST:
1. 0% NUMERIC ERROR AUDIT (₹ CRORES ONLY): Cross-check Revenue (₹{en_bundle['revenue']['curr']} Cr vs prev ₹{en_bundle['revenue']['prev']} Cr, YoY {en_bundle['revenue']['growth']}), EBITDA (₹{en_bundle['gross_profit']['curr']} Cr), PAT (₹{en_bundle['net_profit']['curr']} Cr vs prev ₹{en_bundle['net_profit']['prev']} Cr, YoY {en_bundle['net_profit']['growth']}), Price ({screener_info['price_str']}), P/E ({screener_info['pe_ratio']}), ROE ({screener_info['roe']}), D/E ({screener_info['debt_to_equity']}) everywhere.
2. ZERO AI WORDS & ZERO EM-DASHES: Delete EVERY AI word ("robust", "resilient", "stellar", "pivotal", "bolsters", "reinforces", "underscores", "moreover", "furthermore", "additionally", "notably", "crucially", "trajectory", "tailwinds", "showcasing", "demonstrating", "looking ahead", "testament to", "delve") and remove em-dashes (—). Zero fake attributions ("analysts say", "experts note"). Keep crisp 2-3 sentence paragraphs (`\\n\\n`).
3. GOOGLE DISCOVER CHECK: Confirm `seo_title` (45-75 chars) reads naturally with no robotic `|` pipes, `thumb_headline` is 3-5 words max, `meta_description` is a complete 115-146 char sentence, and ZERO buy/sell advice or price targets exist.
4. HONEST SCORING: Give `"editor_score": 100` AND `"issues_found": []` ONLY when ZERO numeric errors and ZERO AI-sounding lines remain.

OFFICIAL {exchange} FILING EXCERPT:
{source_text[:6500]}

CURRENT ENGLISH JSON:
{json.dumps({k: v for k, v in en_bundle.items() if not k.startswith('_')}, ensure_ascii=False)}

Return ONLY valid JSON containing ALL original keys PLUS `"editor_score"` (int 0-100) and `"issues_found"` (list).
"""
    parsed = call_ai_parsed_json(prompt, pdf_bytes=None, require_pdf_vision=False, temperature=0.14, max_attempts=3, label="EN-AUDIT")
    if not parsed:
        return None
    return clean_grammar_typos(enforce_english_digits(auto_fix_and_verify_units(parsed, screener_info)), lang_hint="en")

def _get_native_result_rules(lang_code):
    if lang_code == "gu":
        return (
            "Divya Bhaskar Business / Gujarat Samachar Business (natural everyday Gujarati)",
            "- PURE GUJARATI SCRIPT ONLY: ZERO Hindi (`कि`), Urdu/Arabic, Tamil, or Telugu characters.\n"
            "- Write the way a knowledgeable Gujarati investor explains results to another reader in simple, clear Gujarati — NEVER translate English sentences word-for-word.\n"
            "- Use natural, human headings like `નફો અને આવકમાં કેટલો વધારો થયો?`, `દેવું અને વેલ્યુએશનની સ્થિતિ`, `આગળના ક્વાર્ટરમાં શું જોવું?`.\n"
            "- Use everyday market Gujarati: `શેરબજારમાં` (NOT `બૌર્સીસ`), `આવક`, `ચોખ્ખો નફો`, `કરોડ`, `લાખ`. Avoid robotic connectors like `વધુમાં જણાવીએ તો`, `ખાસ નોંધનીય છે કે`, `અંતમાં કહીએ તો`."
        )
    if lang_code == "hi":
        return (
            "Economic Times Hindi / Mint Hindi (natural everyday Hindi)",
            "- PURE HINDI DEVANAGARI SCRIPT ONLY: ZERO Gujarati, Urdu/Arabic, Tamil, or Telugu characters.\n"
            "- Write fluent, conversational business Hindi like a real market writer — NEVER translate word-for-word from English.\n"
            "- Use natural, direct headings like `कमाई और मुनाफे में कितना बदलाव हुआ?`, `कर्ज और वैल्यूएशन की स्थिति`, `आगे किन बातों पर नजर रखें?`.\n"
            "- Use `तिमाही` (NOT `त्रैमासिक`), `आय`, `शुद्ध मुनाफा`, `करोड़`, `लाख`. Avoid stiff fillers like `इसके अलावा,`, `यह ध्यान देने योग्य है कि`, `निष्कर्ष के तौर पर`."
        )
    if lang_code == "ta":
        return (
            "Dinamalar Business / Dinamani / Vikatan Business (contemporary spoken-journalism Tamil)",
            "- PURE TAMIL SCRIPT ONLY: ZERO Hindi, Gujarati, Telugu, or Urdu/Arabic characters.\n"
            "- Write natural, clear modern Tamil used by Tamil equity readers today — avoid archaic bookish Tamil or literal word-for-word translation.\n"
            "- Use crisp human headings and everyday terms: `வருவாய்`, `நிகர லாபம்`, `கோடி`, `லட்சம்`, `பங்குச்சந்தை`, `காலாண்டு முடிவுகள்`."
        )
    return (
        "Eenadu Business / Sakshi Business (contemporary Telugu financial journalism)",
        "- PURE TELUGU SCRIPT ONLY: ZERO Hindi, Gujarati, Tamil, or Urdu/Arabic characters.\n"
        "- Write crisp, natural modern Telugu the way Telugu market reporters write today — avoid stiff literal translation or bookish phrasing.\n"
        "- Use clear human headings and everyday terms: `ఆదాయం`, `నికర లాభం`, `కోట్లు`, `లక్షలు`, `స్టాక్ మార్కెట్`, `త్రైమాసిక ఫలితాలు`."
    )

def write_native_result_pack(verified_en, comp_name, lang_code, style_id=0):
    lname = LANG_UI[lang_code]["name"]
    style_desc, rules = _get_native_result_rules(lang_code)
    st_cfg = POST_STYLE_PROFILES[int(style_id) % 5]
    native_style_hint = st_cfg["native_prompt"].get(lang_code, st_cfg["en_prompt"])
    extra_keys = (
        ',\n  "gujarati_summary": "3 natural neutral Gujarati sentences for Telegram alert summarizing exact ₹ Cr figures",\n  "gujarati_balance_view": "2 natural neutral Gujarati sentences on Debt-to-Equity, P/E, and ROE factually without investment advice"'
        if lang_code == "gu" else ""
    )
    prompt = f"""
You are a veteran native {lname} market journalist writing in the everyday human newspaper voice of {style_desc}.
Rewrite the verified English report below into 100% original, natural, human-written {lname} — NEVER a word-for-word translation.

ASSIGNED EDITORIAL STYLE FOR THIS POST (MUST FOLLOW IN {lname.upper()}):
{native_style_hint}

ZERO-AI & DISCOVER RULES:
1. WRITE EVERY SINGLE FIELD (`seo_title`, `meta_description`, `lead`, `highlights`, `outlook_triggers`, `outlook_risks`, EVERY section `heading` & `body`, `fundamental_overview`, and EVERY FAQ `q` & `a`) IN PURE {lname.upper()} SCRIPT.
2. SOUND 100% HUMAN & CONVERSATIONAL: Use everyday spoken-journalism {lname}. ZERO robotic connectors, ZERO textbook words, ZERO translated AI idioms, ZERO em-dashes (—). Keep paragraphs crisp (2-3 sentences separated by `\\n\\n`).
{rules}
3. GOOGLE DISCOVER HEADLINE: Write `seo_title` (35-85 chars) like a real {lname} newspaper Discover headline — crisp, factual, starting with {comp_name} and exact ₹ Cr profit/revenue move.
4. 0% NUMERIC ERROR: Keep ALL digits in English (`0-9`) and exact ₹ Cr values & YoY % matching English (`Revenue: ₹{verified_en['revenue']['curr']} Cr ({verified_en['revenue']['growth']})`, `EBITDA: ₹{verified_en['gross_profit']['curr']} Cr`, `PAT: ₹{verified_en['net_profit']['curr']} Cr ({verified_en['net_profit']['growth']})`).
5. Keep official company name and market acronyms in English (`{comp_name}`, `BSE`, `NSE`, `SEBI`, `PAT`, `EBITDA`, `ROE`, `ROCE`, `P/E`, `EPS`, `YoY`).
6. STRICT SEBI NEUTRALITY: Zero price targets, zero buy/sell tips, zero markdown (`**`, `##`).

VERIFIED ENGLISH MASTER REPORT:
{json.dumps({
    "seo_title": verified_en["seo_title"],
    "meta_description": verified_en["meta_description"],
    "market_position_note": verified_en.get("market_position_note", ""),
    "fundamental_impact_note": verified_en.get("fundamental_impact_note", ""),
    "en_pack": verified_en["en_pack"],
}, ensure_ascii=False)}

Return ONLY valid JSON:
{{
  "pack": {{
    "seo_title": "Crisp high-CTR {lname} Google Discover headline (35-85 chars) starting with {comp_name}",
    "meta_description": "Complete 95-148 char {lname} meta summary sentence",
    "lead": "Natural {lname} opening matching the assigned style",
    "fundamental_overview": "2 calm factual {lname} sentences summarizing 52W standing & balance sheet",
    "highlights": ["H1", "H2", "H3", "H4"],
    "outlook_triggers": ["Natural {lname} growth driver 1", "Driver 2"],
    "outlook_risks": ["Natural {lname} risk checkpoint 1", "Risk 2"],
    "sections": [
      {{"heading": "Style-Matched Human {lname} Heading 1", "body": "Crisp human paragraphs (use \\n\\n)"}},
      {{"heading": "Style-Matched Human {lname} Heading 2", "body": "Crisp human paragraphs (use \\n\\n)"}},
      {{"heading": "Style-Matched Human {lname} Heading 3", "body": "Crisp human paragraphs (use \\n\\n)"}}
    ],
    "faqs": [
      {{"q": "Natural {lname} Q1?", "a": "A1"}},
      {{"q": "Natural {lname} Q2?", "a": "A2"}},
      {{"q": "Natural {lname} Q3?", "a": "A3"}}
    ]
  }}{extra_keys}
}}
"""
    parsed = call_ai_parsed_json(prompt, pdf_bytes=None, require_pdf_vision=False, temperature=0.52, max_attempts=3, label=f"{lang_code.upper()}-DRAFT")
    return clean_grammar_typos(enforce_english_digits(parsed), lang_hint=lang_code) if parsed else None


def audit_and_fix_native_result(pack_obj, lang_code, verified_en, py_failures, style_id=0):
    lname = LANG_UI[lang_code]["name"]
    style, rules = _get_native_result_rules(lang_code)
    st_cfg = POST_STYLE_PROFILES[int(style_id) % 5]
    native_style_hint = st_cfg["native_prompt"].get(lang_code, st_cfg["en_prompt"])
    alerts = (
        "CRITICAL ERRORS TO FIX 100%:\n- " + "\n- ".join(py_failures)
        if py_failures else
        f"Python Gate passed 100/100! Now perform a ruthless native {lname} Chief Editor check ({style}) — kill ANY AI-sounding words, literal translations, em-dashes, typos, or mixed scripts."
    )
    prompt = f"""
You are the Ruthless Native {lname} Chief Editor of 'Market Munafa'.
Audit and polish this {lname} quarterly result JSON so it reads 100% HUMAN-WRITTEN with ZERO AI phrasing and matches every exact ₹ Cr figure in the Verified English Master.

ASSIGNED EDITORIAL STYLE TO KEEP:
{native_style_hint}

{alerts}
{rules}
Give `"editor_score": 100` AND `"issues_found": []` ONLY when ZERO errors and ZERO AI/robotic sentences remain.

VERIFIED ₹ CRORE FIGURES:
Revenue: ₹{verified_en['revenue']['curr']} Cr (Prev: ₹{verified_en['revenue']['prev']} Cr, YoY: {verified_en['revenue']['growth']})
EBITDA: ₹{verified_en['gross_profit']['curr']} Cr (Prev: ₹{verified_en['gross_profit']['prev']} Cr, YoY: {verified_en['gross_profit']['growth']})
Net Profit (PAT): ₹{verified_en['net_profit']['curr']} Cr (Prev: ₹{verified_en['net_profit']['prev']} Cr, YoY: {verified_en['net_profit']['growth']})

CURRENT {lname.upper()} PACK:
{json.dumps(pack_obj, ensure_ascii=False)}

Return ONLY valid JSON containing all keys of `pack` PLUS `"editor_score"` (int 0-100) and `"issues_found"` (list).
"""
    parsed = call_ai_parsed_json(prompt, pdf_bytes=None, require_pdf_vision=False, temperature=0.14, max_attempts=3, label=f"{lang_code.upper()}-AUDIT")
    return clean_grammar_typos(enforce_english_digits(parsed), lang_hint=lang_code) if parsed else None


def generate_and_verify_english_result_200(
    item_id, company_title, scrip_code, source_text, pdf_bytes, screener_info, pdf_text_len,
    exchange="BSE", style_id=0
):
    c_for_trends = screener_info.get("screener_company_name") or company_title
    prelim_qtr = extract_quarter_period_from_text(f"{company_title} {source_text[:1500]}")
    trending_queries = fetch_live_result_trending_queries(c_for_trends, company_title.split("-")[0].strip(), prelim_qtr)
    if trending_queries:
        log.info("📈 Google Trends / Search Queries recovered (%d): %s", len(trending_queries), ", ".join(trending_queries[:4]))
    log.info("✍️ [EN | Style #%d] Reading official %s PDF & drafting human English report for %s...", style_id + 1, exchange, company_title)
    en_bundle = step1_draft_organic_english(
        company_title, scrip_code, source_text, pdf_bytes, screener_info, pdf_text_len,
        item_id=item_id, exchange=exchange, trending_queries=trending_queries, style_id=style_id
    )
    if not en_bundle or en_bundle.get("pdf_table_verified") is False or en_bundle.get("skip_stock") is True:
        log.info("Skipping stock (weak result / unverified PDF table): %s", company_title)
        return "skip_stock", None
    r_curr = to_float((en_bundle.get("revenue") or {}).get("curr"))
    np_curr = to_float((en_bundle.get("net_profit") or {}).get("curr"))
    curr_p = str(en_bundle.get("curr_period_label", ""))
    if (r_curr == 0 and np_curr == 0) or is_stale_result_period(curr_p):
        log.warning("Skipping result due to stale period (%s) or zero figures: %s", curr_p, company_title)
        return "skip_stock", None
    already_scr, scr_reason = is_quarter_already_on_screener(curr_p, screener_info)
    if already_scr:
        log.info("⏭️ Skipping '%s' — Screener Quarter Guard: %s", company_title, scr_reason)
        return "skip_stock", None
    time.sleep(1.5)
    for rnd in range(1, MAX_AUDIT_FIX_ROUNDS + 1):
        _, pre_fails = run_hard_python_gate_en(en_bundle, source_text, screener_info)
        audited = audit_and_fix_english_result(en_bundle, source_text, screener_info, pre_fails, exchange=exchange, style_id=style_id)
        if not audited:
            time.sleep(2)
            continue
        ed_score = int(audited.get("editor_score", 0))
        ed_issues = [str(x).strip() for x in (audited.get("issues_found") or []) if str(x).strip()]
        post_py, post_fails = run_hard_python_gate_en(audited, source_text, screener_info)
        log.info("📊 [EN] Round %d/%d -> Py: %d/100 + Ed: %d/100 = %d/200", rnd, MAX_AUDIT_FIX_ROUNDS, post_py, ed_score, post_py + ed_score)
        if post_fails:
            log.info("   ❌ [EN] Py Errors: %s", post_fails[:3])
        if ed_issues:
            log.info("   📝 [EN] Ed Notes: %s", ed_issues[:3])
        if (post_py + ed_score) >= REQUIRED_TOTAL_SCORE and post_py == 100 and ed_score == 100 and not post_fails and not ed_issues:
            verified_en = {k: v for k, v in audited.items() if k not in ("editor_score", "issues_found")}
            return "ok", verified_en
        en_bundle = {k: v for k, v in audited.items() if k not in ("editor_score", "issues_found")}
        time.sleep(1.8)
    log.warning("❌ [EN] Rejected '%s': did not pass 200/200 gate.", company_title)
    return "failed", None


def generate_and_verify_native_result_200(verified_en, comp_name, lc, screener_info, style_id=0):
    log.info("✍️ [%s | Style #%d] Writing native %s results report for %s...", lc.upper(), style_id + 1, LANG_UI[lc]["name"], comp_name)
    res = write_native_result_pack(verified_en, comp_name, lc, style_id=style_id)
    if not res or not res.get("pack"):
        log.warning("❌ [%s] Native draft failed for %s.", lc.upper(), comp_name)
        return None, "", ""
    gu_summary = str(res.get("gujarati_summary") or "").strip() if lc == "gu" else ""
    gu_balance = str(res.get("gujarati_balance_view") or "").strip() if lc == "gu" else ""
    cur_pack = res["pack"]
    time.sleep(1.2)
    for rnd in range(1, MAX_AUDIT_FIX_ROUNDS + 1):
        _, pre_fails = run_hard_python_gate_native(cur_pack, lc, verified_en, screener_info)
        audited = audit_and_fix_native_result(cur_pack, lc, verified_en, pre_fails, style_id=style_id)
        if not audited:
            time.sleep(2)
            continue
        ed_score = int(audited.get("editor_score", 0))
        ed_issues = [str(x).strip() for x in (audited.get("issues_found") or []) if str(x).strip()]
        post_py, post_fails = run_hard_python_gate_native(audited, lc, verified_en, screener_info)
        log.info("📊 [%s] Round %d/%d -> Py: %d/100 + Ed: %d/100 = %d/200", lc.upper(), rnd, MAX_AUDIT_FIX_ROUNDS, post_py, ed_score, post_py + ed_score)
        if post_fails:
            log.info("   ❌ [%s] Py Errors: %s", lc.upper(), post_fails[:3])
        if ed_issues:
            log.info("   📝 [%s] Ed Notes: %s", lc.upper(), ed_issues[:3])
        if (post_py + ed_score) >= REQUIRED_TOTAL_SCORE and post_py == 100 and ed_score == 100 and not post_fails and not ed_issues:
            verified_native = {k: v for k, v in audited.items() if k not in ("editor_score", "issues_found")}
            return verified_native, gu_summary, gu_balance
        cur_pack = {k: v for k, v in audited.items() if k not in ("editor_score", "issues_found")}
        time.sleep(1.5)
    log.warning("❌ [%s] Rejected '%s': did not pass 200/200 gate — continuing to next language!", lc.upper(), comp_name)
    return None, "", ""

# ==========================================
# 9. CHARTS & STANDALONE 5-LANGUAGE HTML BUILDER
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
    triggers = [str(x).strip() for x in (pack.get("outlook_triggers") or []) if str(x).strip()]
    risks = [str(x).strip() for x in (pack.get("outlook_risks") or []) if str(x).strip()]

    eb_str = f"{analytics['ebitda_m_c']:.1f}%" if analytics["ebitda_m_c"] is not None else "-"
    if analytics["ebitda_bps"] is not None:
        sign = "+" if analytics["ebitda_bps"] > 0 else ""
        eb_str += f" ({sign}{analytics['ebitda_bps']} bps YoY)"
    pat_str = f"{analytics['pat_m_c']:.1f}%" if analytics["pat_m_c"] is not None else "-"

    val_txt = analytics["val_texts"].get(lang_code, analytics["val_texts"]["en"])
    debt_badge = analytics["debt_badges"].get(lang_code, analytics["debt_badges"]["en"])

    if lang_code == "gu":
        box_title = f"Market Munafa ડેટા આઉટલુક: {comp_name_raw} માટે આગળ શું જોવું?"
        m_lbl, v_lbl, d_lbl, z_lbl = "પ્રોફિટેબિલિટી અને માર્જિન (EBITDA / PAT)", "વેલ્યુએશન તુલના (P/E vs Industry)", "બેલેન્સ શીટ અને દેવાની સ્થિતિ", "52-સપ્તાહ પ્રાઈસ ઝોન"
        t_lbl, r_lbl = "આગળના પોઝિટિવ ગ્રોથ ટ્રિગર્સ", "ધ્યાનમાં રાખવાના મુખ્ય જોખમો"
        note_txt = "નોંધ: આ સત્તાવાર ફાઈલિંગ અને પબ્લિક રેશિયો પર આધારિત શૈક્ષણિક વિશ્લેષણ છે — કોઈ શેર પ્રાઈસ ટાર્ગેટ કે ખરીદ-વેચાણની સલાહ નથી."
        zone_txt = f"CMP ₹{analytics['cmp']:,.2f} — 52W હાઈ (₹{analytics['h52']:,.2f}) થી {analytics['from_h']:.1f}% નીચે | 52W લો (₹{analytics['l52']:,.2f}) થી {analytics['from_l']:.1f}% ઉપર" if analytics["from_h"] is not None else ""
    elif lang_code == "hi":
        box_title = f"Market Munafa डेटा आउटलुक: {comp_name_raw} में आगे क्या देखें?"
        m_lbl, v_lbl, d_lbl, z_lbl = "प्रॉफिटेबिलिटी और मार्जिन (EBITDA / PAT)", "वैल्यूएशन तुलना (P/E vs Industry)", "बैलेंस शीट और कर्ज की स्थिति", "52-सप्ताह प्राइस ज़ोन"
        t_lbl, r_lbl = "आगे के पॉजिटिव ग्रोथ ट्रिगर्स", "ध्यान रखने योग्य मुख्य जोखिम"
        note_txt = "नोट: यह आधिकारिक फाइलिंग और पब्लिक रेशियो पर आधारित शैक्षणिक विश्लेषण है — यह कोई प्राइस टारगेट या खरीद-बिक्री की सलाह नहीं है।"
        zone_txt = f"CMP ₹{analytics['cmp']:,.2f} — 52W हाई (₹{analytics['h52']:,.2f}) से {analytics['from_h']:.1f}% नीचे | 52W लो (₹{analytics['l52']:,.2f}) से {analytics['from_l']:.1f}% ऊपर" if analytics["from_h"] is not None else ""
    elif lang_code == "ta":
        box_title = f"Market Munafa தரவு பார்வை: {comp_name_raw} முக்கிய அம்சங்கள்"
        m_lbl, v_lbl, d_lbl, z_lbl = "லாப வரம்புகள் (EBITDA / PAT)", "மதிப்பீட்டு ஒப்பீடு (P/E vs Industry)", "கடன் மற்றும் நிதி நிலை", "52-வார விலை நிலை"
        t_lbl, r_lbl = "நேர்மறை வளர்ச்சி அம்சங்கள்", "கவனிக்க வேண்டிய அபாயங்கள்"
        note_txt = "குறிப்பு: இது அதிகாரப்பூர்வ அறிவிப்புகள் மற்றும் பொதுத் தரவுகளின் அடிப்படையிலான கல்விப் பகுப்பாய்வு மட்டுமே — முதலீட்டு ஆலோசனை அல்ல."
        zone_txt = f"CMP ₹{analytics['cmp']:,.2f} — 52W உச்சம் (₹{analytics['h52']:,.2f}) விட {analytics['from_h']:.1f}% குறைவு | 52W தாழ்வு (₹{analytics['l52']:,.2f}) விட {analytics['from_l']:.1f}% அதிகம்" if analytics["from_h"] is not None else ""
    elif lang_code == "te":
        box_title = f"Market Munafa డేటా అవుట్‌లుక్: {comp_name_raw} లో గమనించాల్సిన అంశాలు"
        m_lbl, v_lbl, d_lbl, z_lbl = "లాభదాయకత & మార్జిన్లు (EBITDA / PAT)", "వాల్యుయేషన్ పోలిక (P/E vs Industry)", "బ్యాలెన్స్ షీట్ & రుణ స్థితి", "52-వారాల ధర స్థితి"
        t_lbl, r_lbl = "సానుకూల వృద్ధి అంశాలు", "గమనించాల్సిన ముఖ్య రిస్కులు"
        note_txt = "గమనిక: ఇది అధికారిక ఫైలింగ్స్ మరియు పబ్లిక్ డేటా ఆధారంగా చేసిన విద్యాపరమైన విశ్లేషణ మాత్రమే — పెట్టుబడి సలహా కాదు."
        zone_txt = f"CMP ₹{analytics['cmp']:,.2f} — 52W గరిష్టం (₹{analytics['h52']:,.2f}) కంటే {analytics['from_h']:.1f}% తక్కువ | 52W కనిష్టం (₹{analytics['l52']:,.2f}) కంటే {analytics['from_l']:.1f}% ఎక్కువ" if analytics["from_h"] is not None else ""
    else:
        box_title = f"Market Munafa Data Outlook: Key Checkpoints for {comp_name_raw}"
        m_lbl, v_lbl, d_lbl, z_lbl = "Profitability & Margins (EBITDA / PAT)", "Valuation Check (P/E vs Industry)", "Balance Sheet & Debt Health", "52-Week Price Zone Position"
        t_lbl, r_lbl = "Positive Growth Drivers (What to Track)", "Key Risks to Watch (Checkpoints)"
        note_txt = "Note: Purely data-backed educational analysis based on official exchange filings and public ratios. Not a price target or buy/sell recommendation."
        zone_txt = f"CMP ₹{analytics['cmp']:,.2f} — Trading {analytics['from_h']:.1f}% below 52W High (₹{analytics['h52']:,.2f}) and {analytics['from_l']:.1f}% above 52W Low (₹{analytics['l52']:,.2f})" if analytics["from_h"] is not None else ""

    trig_li = "".join(f"<li style='margin-bottom:6px;'>{html.escape(t)}</li>" for t in triggers[:2])
    risk_li = "".join(f"<li style='margin-bottom:6px;'>{html.escape(r)}</li>" for r in risks[:2])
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
    """ if (trig_li or risk_li) else ""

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


def _paragraphs_html(body_text):
    chunks = [p.strip() for p in re.split(r"\n\s*\n", str(body_text or "").strip()) if p.strip()]
    return "".join(
        f"<p style='color:#1e293b; font-size:15.5px; line-height:1.85; margin-bottom:14px;'>{html.escape(ch)}</p>"
        for ch in chunks
    )

def build_single_lang_result_html(
    lang_code, data, pack, screener_info, analytics, source_url, related_posts,
    yoy_chart_url, quarter_chart_url, ist_now, comp_key="", scrip_key="", file_key="",
    scrip_code="", exchange="BSE", available_langs=None, style_id=0
):
    ui = LANG_UI[lang_code]
    st_cfg = POST_STYLE_PROFILES[int(style_id) % 5]
    accent_col = st_cfg["accent"]

    comp_name_raw = html.unescape(str(data.get("company_short_name", "Company"))).strip()
    comp_name = html.escape(comp_name_raw)
    res_date = html.escape(str(data.get("result_date", ist_now.strftime("%B %d, %Y"))))
    ist_time_str = ist_now.strftime("%B %d, %Y, %I:%M %p IST")
    iso_time = ist_now.isoformat(timespec="seconds")
    price_disp = html.escape(str(data.get("price_display", screener_info["price_str"])))
    curr_lbl = html.escape(shorten_period_label(data.get("curr_period_label", "Sep 2026")))
    prev_lbl = html.escape(shorten_period_label(data.get("prev_period_label", "Sep 2025")))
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
    high_52w = html.escape(str(screener_info.get("high_52w", "-")))
    low_52w = html.escape(str(screener_info.get("low_52w", "-")))
    dist_high = html.escape(str(screener_info.get("dist_from_high", "-")))
    dist_low = html.escape(str(screener_info.get("dist_from_low", "-")))
    fund_overview = html.escape(str(pack.get("fundamental_overview") or f"{data.get('market_position_note', '')} {data.get('fundamental_impact_note', '')}".strip()))
    uid = hashlib.md5(f"{comp_name_raw}|{res_date}|{scrip_code}|{lang_code}".encode("utf-8")).hexdigest()[:8]
    hero_placeholder = "__MM_THUMB_URL__"

    rev = data.get("revenue", {"curr": "0", "prev": "0", "growth": "N/A"})
    gp = data.get("gross_profit", {"curr": "0", "prev": "0", "growth": "N/A"})
    np_d = data.get("net_profit", {"curr": "0", "prev": "0", "growth": "N/A"})

    def growth_color(growth_str):
        gs = str(growth_str).lower()
        return "#b91c1c" if ("-" in gs or ("loss" in gs and "reduced" not in gs)) else "#0f766e"

    live_set = set(available_langs or ACTIVE_LANGS)
    pending_codes = [c for c in ACTIVE_LANGS if c not in live_set]
    lang_links = []
    for code in ACTIVE_LANGS:
        lbl = LANG_UI[code]["btn"]
        if code == lang_code:
            lang_links.append(
                f'<span aria-current="page" style="padding:9px 18px; border:1.5px solid #0f172a; border-radius:8px; background:#0f172a; color:#ffffff; font-weight:700; font-size:14.5px;">{html.escape(lbl)}</span>'
            )
        elif code in live_set:
            lang_links.append(
                f'<a href="__MM_URL_{code.upper()}__" hreflang="{LANG_UI[code]["in_lang"]}" style="padding:9px 18px; border:1.5px solid #cbd5e1; border-radius:8px; background:#ffffff; color:#0f172a; font-weight:700; font-size:14.5px; text-decoration:none;">{html.escape(lbl)}</a>'
            )
        else:
            lang_links.append(
                f'<button type="button" onclick="mmShowPending_{uid}(\'{code}\')" style="padding:9px 18px; border:1.5px solid #cbd5e1; border-radius:8px; background:#ffffff; color:#334155; font-weight:700; font-size:14.5px; font-family:inherit; cursor:pointer;">{html.escape(lbl)}</button>'
            )

    pending_notice_html = ""
    if pending_codes:
        pending_map_json = json.dumps(
            {c: PENDING_LANG_MESSAGES.get(c, PENDING_LANG_MESSAGES["en"]) for c in pending_codes},
            ensure_ascii=False,
        )
        pending_notice_html = f"""
      <div id="mm-pending-{uid}" role="status" aria-live="polite" style="display:none; background:#fffbeb; border:1.5px solid #f59e0b; border-left:4px solid #d97706; color:#92400e; border-radius:8px; padding:12px 16px; margin:-8px 0 18px 0; font-size:14.5px; font-weight:700; text-align:center; line-height:1.6;"></div>
      <script>
        (function(){{
          var m = {pending_map_json};
          window["mmShowPending_{uid}"] = function(lc){{
            var box = document.getElementById("mm-pending-{uid}");
            if (!box) return;
            box.textContent = m[lc] || "";
            box.style.display = "block";
          }};
        }})();
      </script>"""

    lead_txt = html.escape(str(pack.get("lead", "")))
    if st_cfg["lead_style"] == "editorial_plain":
        lead_html = f'<p style="font-size:17px; line-height:1.9; color:#0f172a; font-weight:500; margin:0 0 20px 0;">{lead_txt}</p>'
    elif st_cfg["lead_style"] == "left_bar":
        lead_html = f'<blockquote style="margin:0 0 20px 0; padding:12px 16px; border-left:4px solid {accent_col}; background:#fffbeb; color:#0f172a; font-size:16px; line-height:1.85; border-radius:0 8px 8px 0;">{lead_txt}</blockquote>'
    elif st_cfg["lead_style"] == "soft_tint":
        lead_html = f'<div style="background:#eef2ff; border:1px solid #c7d2fe; border-radius:10px; padding:15px 18px; margin-bottom:20px; font-size:16px; line-height:1.85; color:#0f172a;"><strong>{html.escape(ui["summary_lbl"])}:</strong> {lead_txt}</div>'
    elif st_cfg["lead_style"] == "minimal_top":
        lead_html = f'<p style="font-size:16px; line-height:1.85; color:#1e293b; border-top:2px solid {accent_col}; border-bottom:1px solid #e2e8f0; padding:14px 2px; margin:0 0 20px 0;">{lead_txt}</p>'
    else:
        lead_html = f'<p style="font-size:16px; line-height:1.85; color:#0f172a; background:#f8fafc; padding:15px 18px; border-radius:8px; border:1px solid #e2e8f0; border-left:4px solid {accent_col}; margin-bottom:18px;"><strong>{html.escape(ui["summary_lbl"])}:</strong> {lead_txt}</p>'

    high_li = "".join(f"<li style='margin-bottom:8px; color:#1e293b; line-height:1.7;'>{html.escape(str(k))}</li>" for k in (pack.get("highlights") or []) if k)
    highlights_html = f"""
    <div style="background:#ffffff; border:1px solid #e2e8f0; border-top:3px solid {accent_col}; border-radius:8px; padding:15px 18px; margin-bottom:22px;">
      <h2 style="margin:0 0 10px 0; font-size:17.5px; font-weight:800; color:#0f172a;">{html.escape(ui['highlights_lbl'])}</h2>
      <ul style="margin:0; padding-left:20px; font-size:15px;">{high_li}</ul>
    </div>
    """

    res_title = ui["res_card_title"].format(comp=comp_name_raw, qtr=str(data.get("quarter_label", "Quarterly")), ex=exchange, rtype=str(data.get("result_type", "Consolidated")))
    result_card = f"""
    <div style="background:#ffffff; border:1px solid #cbd5e1; border-radius:10px; padding:14px; margin-bottom:22px; box-sizing:border-box;">
      <h2 style="margin:0 0 8px 0; font-size:18px; color:#0f172a; border-left:4px solid {accent_col}; padding-left:10px;">{html.escape(res_title)}</h2>
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; color:#64748b; font-size:12.5px; margin-bottom:10px;">
        <span>{res_date} | {html.escape(ui['price_lbl'])}: <strong style="color:#0f172a;">{price_disp}</strong></span>
        <span>{html.escape(ui['unit_lbl'])}</span>
      </div>
      <table style="width:100%; table-layout:fixed; border-collapse:collapse; font-size:12.5px; text-align:right;">
        <thead>
          <tr style="border-top:1px solid #cbd5e1; border-bottom:1px solid #cbd5e1; color:#0f172a; font-weight:700; background:#f8fafc;">
            <th style="text-align:left; padding:8px 4px; width:28%;">{html.escape(ui['th_res'][0])}</th>
            <th style="padding:8px 4px; width:24%;">{curr_lbl}</th>
            <th style="padding:8px 4px; width:24%;">{prev_lbl}</th>
            <th style="padding:8px 4px; width:24%;">{html.escape(ui['th_res'][1])}</th>
          </tr>
        </thead>
        <tbody>
          <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="text-align:left; padding:9px 4px; color:#1e293b; font-weight:700;">{html.escape(ui['row_rev'])}</td>
            <td style="padding:9px 4px; font-weight:700; color:#0f172a;">₹{html.escape(str(rev.get('curr', '0')))}</td>
            <td style="padding:9px 4px; color:#64748b;">₹{html.escape(str(rev.get('prev', '0')))}</td>
            <td style="padding:9px 4px; font-weight:700; color:{growth_color(rev.get('growth', ''))};">{html.escape(str(rev.get('growth', 'N/A')))}</td>
          </tr>
          <tr style="border-bottom:1px solid #e2e8f0; background:#f8fafc;">
            <td style="text-align:left; padding:9px 4px; color:#1e293b; font-weight:700;">{html.escape(ui['row_ebitda'])}</td>
            <td style="padding:9px 4px; font-weight:700; color:#0f172a;">₹{html.escape(str(gp.get('curr', '0')))}</td>
            <td style="padding:9px 4px; color:#64748b;">₹{html.escape(str(gp.get('prev', '0')))}</td>
            <td style="padding:9px 4px; font-weight:700; color:{growth_color(gp.get('growth', ''))};">{html.escape(str(gp.get('growth', 'N/A')))}</td>
          </tr>
          <tr>
            <td style="text-align:left; padding:9px 4px; color:#1e293b; font-weight:700;">{html.escape(ui['row_pat'])}</td>
            <td style="padding:9px 4px; font-weight:700; color:#0f172a;">₹{html.escape(str(np_d.get('curr', '0')))}</td>
            <td style="padding:9px 4px; color:#64748b;">₹{html.escape(str(np_d.get('prev', '0')))}</td>
            <td style="padding:9px 4px; font-weight:700; color:{growth_color(np_d.get('growth', ''))};">{html.escape(str(np_d.get('growth', 'N/A')))}</td>
          </tr>
        </tbody>
      </table>
    </div>
    """

    yoy_chart_html = f"""
    <div style="background:#ffffff; border:1px solid #e2e8f0; border-radius:10px; padding:16px; margin-bottom:22px; text-align:center;">
      <h3 style="margin:0 0 12px 0; font-size:16.5px; color:#0f172a;">{html.escape(ui['yoy_chart'].format(comp=comp_name_raw))}</h3>
      <img src="{yoy_chart_url}" alt="{comp_name} Quarterly Results YoY Chart" width="750" height="420" loading="lazy" style="max-width:100%; height:auto; border-radius:8px;" />
    </div>
    """

    qtr_chart_html = f"""
    <div style="background:#ffffff; border:1px solid #e2e8f0; border-radius:10px; padding:16px; margin-bottom:22px; text-align:center;">
      <h3 style="margin:0 0 12px 0; font-size:16.5px; color:#0f172a;">{html.escape(ui['qtr_chart'].format(comp=comp_name_raw))}</h3>
      <img src="{quarter_chart_url}" alt="{comp_name} Multi-Quarter Profit Trend" width="750" height="420" loading="lazy" style="max-width:100%; height:auto; border-radius:8px;" />
    </div>
    """

    vc = ui["val_cells"]
    fundamentals_card = f"""
    <div style="background:#ffffff; border:1px solid #cbd5e1; border-radius:10px; padding:16px; margin-bottom:22px; box-sizing:border-box;">
      <h2 style="margin:0 0 12px 0; font-size:18px; color:#0f172a; border-left:4px solid {accent_col}; padding-left:10px;">{html.escape(ui['val_title'].format(comp=comp_name_raw))}</h2>
      <table style="width:100%; border-collapse:collapse; font-size:13px;">
        <tbody>
          <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="padding:8px 5px; color:#64748b;">{html.escape(vc[0])}</td><td style="padding:8px 5px; text-align:right; font-weight:700; color:#0f172a;">{price_disp}</td>
            <td style="padding:8px 5px; color:#64748b; border-left:1px solid #e2e8f0;">{html.escape(vc[1])}</td><td style="padding:8px 5px; text-align:right; font-weight:600; color:#0f172a;">{high_52w} / {low_52w}</td>
          </tr>
          <tr style="border-bottom:1px solid #e2e8f0; background:#f8fafc;">
            <td style="padding:8px 5px; color:#64748b;">{html.escape(vc[2])}</td><td style="padding:8px 5px; text-align:right; font-weight:600; color:#0f172a;">{dist_high}</td>
            <td style="padding:8px 5px; color:#64748b; border-left:1px solid #e2e8f0;">{html.escape(vc[3])}</td><td style="padding:8px 5px; text-align:right; font-weight:600; color:#0f766e;">{dist_low}</td>
          </tr>
          <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="padding:8px 5px; color:#64748b;">{html.escape(vc[4])}</td><td style="padding:8px 5px; text-align:right; font-weight:600; color:#0f172a;">{mkt_cap} ({cap_label})</td>
            <td style="padding:8px 5px; color:#64748b; border-left:1px solid #e2e8f0;">{html.escape(vc[5])}</td><td style="padding:8px 5px; text-align:right; font-weight:600; color:#0f172a;">{roe}</td>
          </tr>
          <tr style="border-bottom:1px solid #e2e8f0; background:#f8fafc;">
            <td style="padding:8px 5px; color:#64748b;">{html.escape(vc[6])}</td><td style="padding:8px 5px; text-align:right; font-weight:600; color:#0f172a;">{pe_ratio}</td>
            <td style="padding:8px 5px; color:#64748b; border-left:1px solid #e2e8f0;">{html.escape(vc[7])}</td><td style="padding:8px 5px; text-align:right; font-weight:600; color:#0f172a;">{ind_pe}</td>
          </tr>
          <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="padding:8px 5px; color:#64748b;">{html.escape(vc[8])}</td><td style="padding:8px 5px; text-align:right; font-weight:600; color:#0f172a;">{eps}</td>
            <td style="padding:8px 5px; color:#64748b; border-left:1px solid #e2e8f0;">{html.escape(vc[9])}</td><td style="padding:8px 5px; text-align:right; font-weight:600; color:#0f172a;">{book_value} ({pb_ratio}x)</td>
          </tr>
          <tr style="background:#f8fafc;">
            <td style="padding:8px 5px; color:#64748b;">{html.escape(vc[10])}</td><td style="padding:8px 5px; text-align:right; font-weight:600; color:#0f172a;">{de_ratio} ({total_debt})</td>
            <td style="padding:8px 5px; color:#64748b; border-left:1px solid #e2e8f0;">{html.escape(vc[11])}</td><td style="padding:8px 5px; text-align:right; font-weight:600; color:#0f172a;">{div_yield} (₹{face_val})</td>
          </tr>
        </tbody>
      </table>
      <p style="margin:11px 0 0 0; font-size:14px; color:#334155; line-height:1.65;"><strong>{html.escape(ui['fund_lbl'])}:</strong> {fund_overview}</p>
    </div>
    """

    secs_raw = [s for s in (pack.get("sections") or []) if s.get("body")]
    def _render_sec(s):
        return (
            f"<section style='margin:22px 0;'>"
            f"<h2 style='font-size:19px; font-weight:800; color:#0f172a; margin:0 0 10px 0; border-left:4px solid {accent_col}; padding-left:10px; line-height:1.4;'>{html.escape(str(s.get('heading', '')))}</h2>"
            f"{_paragraphs_html(s.get('body', ''))}"
            f"</section>"
        )
    sec0_html = _render_sec(secs_raw[0]) if len(secs_raw) > 0 else ""
    sec1_html = _render_sec(secs_raw[1]) if len(secs_raw) > 1 else ""
    sec2_html = "".join(_render_sec(s) for s in secs_raw[2:]) if len(secs_raw) > 2 else ""

    faq_cards, faq_schema_entities = "", []
    for f_item in (pack.get("faqs") or []):
        q_raw, a_raw = str(f_item.get("q", "")).strip(), str(f_item.get("a", "")).strip()
        if q_raw and a_raw:
            q_clean = re.sub(r"^(?:Q|પ્ર|प्र|கே|ప్ర)\s*[:：]\s*", "", q_raw, flags=re.I)
            faq_cards += (
                f"<div style='background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:13px 15px; margin-bottom:11px;'>"
                f"<h3 style='margin:0 0 6px 0; font-size:15.5px; font-weight:700; color:#0f172a;'>{ui['q_prefix']} {html.escape(q_clean)}</h3>"
                f"<p style='margin:0; color:#334155; font-size:14.5px; line-height:1.7;'>{html.escape(a_raw)}</p>"
                f"</div>"
            )
            faq_schema_entities.append({
                "@type": "Question",
                "name": html.unescape(q_clean),
                "acceptedAnswer": {"@type": "Answer", "text": html.unescape(a_raw)},
            })
    faqs_html = f"""
    <div style="margin:24px 0;">
      <h2 style="font-size:19px; font-weight:800; color:#0f172a; margin-bottom:12px; border-left:4px solid {accent_col}; padding-left:10px;">{html.escape(ui['faq_prefix'])} ({comp_name})</h2>
      {faq_cards}
    </div>
    """

    outlook_html = render_sebi_safe_result_outlook_box(analytics, pack, lang_code, comp_name_raw)

    blocks_map = {
        "lead": lead_html,
        "highlights": highlights_html,
        "result_card": result_card,
        "yoy_chart": yoy_chart_html,
        "qtr_chart": qtr_chart_html,
        "fundamentals": fundamentals_card,
        "outlook": outlook_html,
        "sec0": sec0_html,
        "sec1": sec1_html,
        "sec2": sec2_html,
        "faqs": faqs_html,
    }
    ordered_content_html = "\n".join(blocks_map[k] for k in st_cfg["layout"] if blocks_map.get(k))

    related_li = ""
    for rp in (related_posts or [])[:3]:
        rp_langs = rp.get("langs") if isinstance(rp.get("langs"), dict) else {}
        rp_loc = rp_langs.get(lang_code) if isinstance(rp_langs.get(lang_code), dict) else {}
        rp_url = rp_loc.get("url") or rp.get("url", "")
        rp_ttl = rp_loc.get("title") or rp.get("title", "")
        if rp_url.startswith("/"):
            rp_url = f"{SITE_BASE_URL}{rp_url}"
        if rp_url and rp_ttl:
            related_li += f"<li style='margin-bottom:7px;'><a href='{html.escape(rp_url, quote=True)}' style='color:#1d4ed8; font-weight:600; text-decoration:none;'>{html.escape(rp_ttl)}</a></li>"

    internal_links_html = f"""
    <div style="background:#f8fafc; border:1px solid #cbd5e1; border-radius:8px; padding:15px 18px; margin:22px 0; font-size:14.5px; color:#0f172a;">
      <strong>{html.escape(ui['also_read'])}</strong>
      <ul style="margin:8px 0 0 0; padding-left:20px; line-height:1.75;">
        {related_li}
        <li style="margin-bottom:6px;"><a href="{SITE_BASE_URL}/results" style="color:#0f766e; font-weight:700; text-decoration:none;">{html.escape(ui['res_dash'])}</a></li>
        <li style="margin-bottom:6px;"><a href="{SITE_BASE_URL}/orders" style="color:#1d4ed8; font-weight:700; text-decoration:none;">{html.escape(ui['ord_dash'])}</a></li>
        <li><a href="{SITE_BASE_URL}/tools" style="color:#1d4ed8; font-weight:600; text-decoration:none;">{html.escape(ui['calc_dash'])}</a></li>
      </ul>
    </div>
    """

    source_link_html = (
        f'<p style="margin-top:14px; font-size:14px;"><strong>{html.escape(ui["ref_lbl"])}:</strong> <a href="{html.escape(source_url, quote=True)}" target="_blank" rel="nofollow noopener" style="color:#1d4ed8; font-weight:600; text-decoration:none;">{html.escape(ui["ref_link"].format(ex=exchange))}</a></p>'
        if source_url else ""
    )

    headline_clean = html.unescape(str(pack.get("seo_title") or data.get("seo_title") or f"{comp_name_raw} Quarterly Results")).strip()[:110]
    meta_desc_clean = clean_meta_description(pack.get("meta_description") or pack.get("lead") or headline_clean, max_len=155, lang_code=lang_code)

    schema_bundle = [
        {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "mainEntityOfPage": {"@type": "WebPage", "@id": f"__MM_URL_{lang_code.upper()}__"},
            "headline": headline_clean,
            "description": meta_desc_clean,
            "articleSection": "Indian Stock Market",
            "inLanguage": ui["in_lang"],
            "isAccessibleForFree": True,
            "datePublished": iso_time,
            "dateModified": iso_time,
            "image": [{
                "@type": "ImageObject",
                "url": hero_placeholder,
                "width": 1280,
                "height": 720,
            }],
            "author": {
                "@type": "Person",
                "name": AUTHOR_NAME,
                "url": f"{SITE_BASE_URL}/about",
                "jobTitle": "Founder & Financial Editor, Market Munafa",
            },
            "publisher": {
                "@type": "Organization",
                "name": "Market Munafa",
                "url": SITE_BASE_URL,
                "logo": {"@type": "ImageObject", "url": SITE_LOGO_URL},
            },
        }
    ]
    if faq_schema_entities:
        schema_bundle.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": faq_schema_entities})

    ex_code = f"{exchange}: {html.escape(str(scrip_code))}" if scrip_code else f"{exchange} Listed"
    esc_hl_attr = html.escape(headline_clean, quote=True)
    meta_comment = f"<!-- MM_META:type=result|lang={lang_code}|style={int(style_id)%5}|comp_key={comp_key}|scrip={scrip_key}|file={file_key}|comp_name={comp_name} -->"

    html_body = f"""
    {meta_comment}
    <script type="application/ld+json">{json.dumps(schema_bundle, ensure_ascii=False)}</script>
    <article id="mm-post-{uid}" style="font-family:{ui['font_css']}; max-width:820px; margin:0 auto; color:#1e293b; line-height:1.85; box-sizing:border-box;">
      <figure style="margin:0 0 18px 0; text-align:center;">
        <img src="{hero_placeholder}" alt="{esc_hl_attr}" title="{esc_hl_attr}" width="1280" height="720" loading="eager" fetchpriority="high" style="width:100%; height:auto; border-radius:12px; box-shadow:0 4px 16px rgba(15,23,42,0.12);" />
        <figcaption style="font-size:12.5px; color:#64748b; margin-top:6px;">{comp_name} ({ex_code}) | {cap_label} | Market Munafa</figcaption>
      </figure>
      <div style="font-size:13px; color:#64748b; text-align:center; margin-bottom:14px;">
        {html.escape(ui['updated_lbl'])}: <time datetime="{iso_time}">{ist_time_str}</time> &nbsp;|&nbsp; {html.escape(ui['by_lbl'])} {html.escape(AUTHOR_NAME)} (Market Munafa Desk)
      </div>
      <nav class="mm-langbar" aria-label="Language Switcher" style="display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:center; background:#f8fafc; padding:12px 14px; border-radius:10px; border:1px solid #e2e8f0; margin-bottom:18px;">
        {"".join(lang_links)}
      </nav>{pending_notice_html}
      {ordered_content_html}
      {internal_links_html}
      {source_link_html}
      <hr style="border:none; border-top:1px solid #e2e8f0; margin:22px 0;" />
      <p style="font-size:12.5px; color:#64748b; line-height:1.6;">
        <strong>{html.escape(ui['disclaimer_lbl'])}:</strong> {html.escape(ui['disclaimer_txt'].format(ex=exchange))}
      </p>
    </article>
    """
    return html_body, meta_desc_clean

def run_final_pre_publish_html_gate(lang_payloads):
    errors = []
    for lc, item in lang_payloads.items():
        body = str(item.get("body_html") or "")
        if ARABIC_URDU_RE.search(body):
            errors.append(f"[{lc}] Arabic/Urdu characters leaked into final HTML.")
        if lc != "en":
            no_bar = re.sub(r'<nav\s+class="mm-langbar".*?</nav>', " ", body, flags=re.I | re.S)
            no_ld = re.sub(r'<script[^>]*>.*?</script>', " ", no_bar, flags=re.I | re.S)
            for other_c, rng in SCRIPT_RANGES.items():
                if other_c != lc and re.search(f"[{rng}]", strip_html(no_ld)):
                    errors.append(f"[{lc}] Cross-script leak from '{other_c}' detected in final HTML.")
        ld_blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', body, flags=re.S)
        if not ld_blocks:
            errors.append(f"[{lc}] Missing JSON-LD schema.")
        for idx, blk in enumerate(ld_blocks, 1):
            try:
                json.loads(blk)
            except Exception as je:
                errors.append(f"[{lc}] Invalid JSON-LD #{idx}: {je}")
    if errors:
        raise ValueError("FINAL PRE-PUBLISH HTML GATE BLOCKED POST -> " + " | ".join(errors))


# ==========================================
# 10. TELEGRAM & WEBSITE PUBLISHER
# ==========================================
def send_telegram_gujarati(data, screener_info, all_urls, source_url, local_thumb_path, chart_url, exchange="BSE"):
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
    high_52w = html.escape(str(screener_info.get("high_52w", "-")))
    low_52w = html.escape(str(screener_info.get("low_52w", "-")))
    guj_summary = html.escape(str(data.get("gujarati_summary", "")))
    guj_view = html.escape(str(data.get("gujarati_balance_view", "")))

    rev = data.get("revenue", {"curr": "0", "prev": "0", "growth": "N/A"})
    gp = data.get("gross_profit", {"curr": "0", "prev": "0", "growth": "N/A"})
    np_d = data.get("net_profit", {"curr": "0", "prev": "0", "growth": "N/A"})

    en_url = (all_urls or {}).get("en", "")
    gu_url = (all_urls or {}).get("gu") or en_url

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

    if gu_url:
        msg_html += f"\n🌐 <a href=\"{html.escape(gu_url, quote=True)}\"><b>ગુજરાતીમાં પૂરો રિપોર્ટ વાંચો</b></a>"
    if en_url and en_url != gu_url:
        msg_html += f" | <a href=\"{html.escape(en_url, quote=True)}\"><b>English / हिन्दी / தமிழ் / తెలుగు</b></a>"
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
                    "langs": post.get("langs") if isinstance(post.get("langs"), dict) else {},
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


def _make_result_post_slug(comp_short, curr_period_label, item_id):
    """એક જ કંપનીના રિઝલ્ટ માટે બધી 5 ભાષાઓ માટે એક જ ફિક્સ URL Slug — ક્યારેય નવી/ડુપ્લિકેટ પોસ્ટ નહીં બને."""
    base = re.sub(r"[^a-z0-9]+", "-", f"{comp_short} {curr_period_label} results".lower()).strip("-")
    base = re.sub(r"-{2,}", "-", base)[:60].strip("-")
    if not base:
        base = "quarterly-results"
    return f"{base}-{str(item_id)[:6]}"

def publish_result_language_progressively(
    item,
    state_obj,
    item_state,
    newly_passed_lc,
    verified_en,
    new_pack,
    screener_info,
    site_state,
    item_id,
    comp_key,
    scrip_key,
    file_key,
    scrip_code,
    theme_index,
):
    """
    જેમ જેમ કોઈ ભાષા 200/200 પાસ થાય તેમ તેમ તરત જ એ જ એક પોસ્ટ (એક જ custom_slug) માં
    પબ્લિશ થાય છે. અગાઉ પબ્લિશ થયેલી ભાષાઓ અકબંધ રહે છે અને સ્વિચર ઓટોમેટિક અપડેટ થાય છે.
    """
    style_id = get_post_style_id(item_id)
    source_url = item["link"]
    exchange = item.get("exchange", "BSE")
    c_short = verified_en.get("company_short_name") or screener_info.get("screener_company_name") or item["title"]
    en_title = re.sub(r"[\r\n\t]+", " ", re.sub(r"<[^>]+>", "", html.unescape(str(verified_en.get("seo_title") or f"{c_short} Quarterly Results")))).strip()[:120]
    labels = select_approved_labels(screener_info)
    related_posts = pick_related_posts(site_state.get("recent_posts", []), labels, max_links=3)
    analytics = compute_sebi_safe_result_analytics(verified_en, screener_info)

    ist_now = get_ist_now()
    published_packs = dict(item_state.get("published_packs") or {})
    published_times = dict(item_state.get("published_times") or {})
    published_packs[newly_passed_lc] = new_pack
    published_times[newly_passed_lc] = ist_now.isoformat(timespec="seconds")

    if "en" not in published_packs:
        log.warning("⚠️ EN primary page not yet live for '%s'; skipping native publish.", c_short)
        return False

    ready_langs = [lc for lc in ACTIVE_LANGS if lc in published_packs]
    custom_slug = item_state.get("slug") or _make_result_post_slug(c_short, verified_en.get("curr_period_label", "qtr"), item_id)

    existing_thumb_url = str(item_state.get("thumb_url") or "").strip()
    local_thumb_path = None
    if not existing_thumb_url:
        slug_id = hashlib.md5(f"{c_short}|{scrip_code}|{item_id}".encode("utf-8")).hexdigest()[:10]
        thumb_badge = verified_en.get("thumb_badge") or "Q2 RESULTS"
        thumb_hl = verified_en.get("thumb_headline") or en_title[:45]
        local_thumb_path = create_local_thumbnail(
            comp_short=c_short,
            thumb_headline=thumb_hl,
            badge_text=thumb_badge,
            cap_label=screener_info.get("cap_label", "Listed"),
            price_disp=verified_en.get("price_display", screener_info["price_str"]),
            slug_id=slug_id,
            theme_index=theme_index,
            exchange=exchange,
            style_id=style_id,
        )

    curr_lbl = shorten_period_label(verified_en.get("curr_period_label", "Sep 2026"))
    prev_lbl = shorten_period_label(verified_en.get("prev_period_label", "Sep 2025"))
    rev = verified_en.get("revenue", {"curr": "0", "prev": "0"})
    gp = verified_en.get("gross_profit", {"curr": "0", "prev": "0"})
    np_d = verified_en.get("net_profit", {"curr": "0", "prev": "0"})
    debt_comp = verified_en.get("debt_comparison") or {"curr": screener_info["curr_debt_num"], "prev": screener_info["prev_debt_num"]}

    q_labels = verified_en.get("quarter_chart_labels") or [prev_lbl, curr_lbl]
    q_rev = verified_en.get("quarter_chart_revenue") or [to_float(rev.get("prev")), to_float(rev.get("curr"))]
    q_gp = verified_en.get("quarter_chart_gross_profit") or [to_float(gp.get("prev")), to_float(gp.get("curr"))]
    q_np = verified_en.get("quarter_chart_net_profit") or [to_float(np_d.get("prev")), to_float(np_d.get("curr"))]

    quarter_chart_url = build_quarterly_column_chart_url(c_short, q_labels, q_rev, q_gp, q_np)
    yoy_chart_url = build_yoy_comparison_chart_url(c_short, prev_lbl, curr_lbl, rev, gp, np_d, debt_comp)

    lang_payloads = {}
    for lc in ready_langs:
        pack = published_packs[lc]
        pg_dt = ist_now
        if published_times.get(lc):
            try:
                pg_dt = datetime.fromisoformat(published_times[lc])
            except Exception:
                pg_dt = ist_now
        body_html, meta_desc = build_single_lang_result_html(
            lang_code=lc,
            data=verified_en,
            pack=pack,
            screener_info=screener_info,
            analytics=analytics,
            source_url=source_url,
            related_posts=related_posts,
            yoy_chart_url=yoy_chart_url,
            quarter_chart_url=quarter_chart_url,
            ist_now=pg_dt,
            comp_key=comp_key,
            scrip_key=scrip_key,
            file_key=file_key,
            scrip_code=scrip_code,
            exchange=exchange,
            available_langs=ready_langs,
            style_id=style_id,
        )
        l_title = re.sub(r"[\r\n\t]+", " ", re.sub(r"<[^>]+>", "", html.unescape(str(pack.get("seo_title") or en_title)))).strip()[:120]
        lang_payloads[lc] = {
            "title": l_title,
            "body_html": body_html,
            "description": meta_desc,
        }

    run_final_pre_publish_html_gate(lang_payloads)

    if not POST_TO_WEBSITE:
        log.info("ℹ️ POST_TO_WEBSITE=false; skipping publish.")
        return False

    pub_res = publish_multilingual_to_website(
        lang_payloads=lang_payloads,
        labels=labels,
        thumb_url=existing_thumb_url,
        local_thumb_path=local_thumb_path,
        custom_slug=custom_slug,
    )
    live_url = pub_res.get("url", "")
    all_urls = pub_res.get("urls", {"en": live_url})
    final_thumb = pub_res.get("thumbnail") or existing_thumb_url
    if not live_url:
        return False

    item_state["slug"] = custom_slug
    item_state["thumb_url"] = final_thumb
    item_state["verified_en"] = verified_en
    item_state["published_langs"] = ready_langs
    item_state["published_packs"] = published_packs
    item_state["published_times"] = published_times
    item_state["live_url"] = live_url
    state_obj["items"][item_id] = item_state
    save_result_published_state(state_obj)

    langs_meta = {lc: {"title": lang_payloads[lc]["title"], "url": all_urls.get(lc, live_url)} for lc in lang_payloads}
    site_state["recent_posts"] = [rp for rp in site_state.get("recent_posts", []) if rp.get("url") != live_url]
    site_state["recent_posts"].insert(0, {"title": en_title, "slug": custom_slug, "url": live_url, "labels": labels, "langs": langs_meta})

    log.info(
        "✅ Published [%s] immediately into single RESULT post! Live [%s] (%s) | Labels: %s",
        newly_passed_lc.upper(),
        "/".join(x.upper() for x in ready_langs),
        exchange,
        labels,
    )
    for lc, u in all_urls.items():
        log.info("   🔗 [%s] %s", lc.upper(), u)

    # Telegram અલર્ટ માત્ર ૧ જ વાર (GU લાઈવ થતાં, અથવા જો GU ACTIVE_LANGS માં ન હોય તો EN પર)
    should_send_tg = (
        not item_state.get("telegram_sent")
        and (("gu" in ready_langs) or ("gu" not in ACTIVE_LANGS and "en" in ready_langs))
    )
    if should_send_tg:
        tg_data = dict(verified_en)
        tg_data["gujarati_summary"] = item_state.get("gujarati_summary", "")
        tg_data["gujarati_balance_view"] = item_state.get("gujarati_balance_view", "")
        send_telegram_gujarati(tg_data, screener_info, all_urls, source_url, local_thumb_path or "", yoy_chart_url, exchange=exchange)
        item_state["telegram_sent"] = True
        save_result_published_state(state_obj)

    return True

# ==========================================
# 11. MAIN RUNNER (BSE + NSE FINANCIAL RESULTS ONLY)
# ==========================================
def run():
    init_db()
    pub_state_obj = load_result_published_state()
    partial_ids = set((pub_state_obj.get("items") or {}).keys())

    log.info("🌐 Active Result Languages: %s | Partial Published Results to Complete Today: %d", ", ".join(lc.upper() for lc in ACTIVE_LANGS), len(partial_ids))
    log.info(
        "⏱️ Gemini Quota Remaining Today: %d/%d (Cap: %d/min)",
        GEMINI_LIMITER.remaining_today(),
        GEMINI_MAX_PER_DAY,
        GEMINI_MAX_PER_MINUTE,
    )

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

    # જે રિઝલ્ટમાં અમુક ભાષાઓ પહેલેથી લાઈવ થઈ ચૂકી હોય અને બાકી હોય તેને સૌથી પહેલી પ્રાથમિકતા આપો
    def _is_partial_item(it):
        cb = it.get("company_raw") or it["title"]
        ck = normalize_company_key(cb, "result")
        fk = extract_file_key(it["link"])
        return make_item_id(ck, fk, it) in partial_ids

    all_items.sort(key=_is_partial_item, reverse=True)

    published_count = 0
    seen_in_run = set()

    for item in all_items:
        if published_count >= MAX_POSTS_PER_RUN:
            log.info("Reached MAX_POSTS_PER_RUN (%d). Stopping cleanly.", MAX_POSTS_PER_RUN)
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
        style_id = get_post_style_id(item_id)

        run_dedup_token = scrip_key or comp_key or item_id
        if run_dedup_token in seen_in_run:
            continue
        seen_in_run.add(run_dedup_token)

        pub_state_obj = load_result_published_state()
        item_state = dict((pub_state_obj.get("items") or {}).get(item_id) or {})
        already_pub_langs = [lc for lc in ACTIVE_LANGS if lc in (item_state.get("published_langs") or [])]
        is_partial_resume = bool(already_pub_langs and item_state.get("verified_en"))
        pending_langs = [lc for lc in ACTIVE_LANGS if lc not in already_pub_langs]

        if not pending_langs:
            remove_item_from_published_state(item_id)
            continue

        if not is_partial_resume:
            is_dup, _ = is_already_on_site_or_db(item_id, comp_key, scrip_key, file_key, site_state)
            if is_dup:
                continue

        if not GEMINI_LIMITER.can_call(2):
            log.warning("🛑 Daily Gemini quota (%d left) insufficient to generate even 1 language. Stopping cleanly.", GEMINI_LIMITER.remaining_today())
            break

        try:
            # હંમેશા તાજો લાઈવ Screener ડેટા લાવો
            screener_info = get_screener_fundamentals(item["title"], scrip_code=scrip_code)

            if not is_partial_resume and not screener_info["is_eligible_stock"]:
                log.info("Skipping Micro-Cap/Unlisted/Mismatched Stock (Mkt Cap: %s): %s", screener_info["market_cap"], item["title"])
                continue

            effective_scrip = scrip_code or screener_info.get("bse_code", "")
            effective_scrip_key = f"result_{effective_scrip}" if effective_scrip else scrip_key

            if not is_partial_resume:
                if effective_scrip_key and effective_scrip_key in site_state["scrip_keys"]:
                    continue

                if screener_info.get("screener_company_name"):
                    scr_comp_key = normalize_company_key(screener_info["screener_company_name"], "result")
                    if scr_comp_key and scr_comp_key in site_state["comp_keys"]:
                        continue

                # 1) BSE 45-Day Prior Result Guard
                if effective_scrip:
                    has_prior_bse, prior_bse_reason = has_prior_bse_result_in_45_days(effective_scrip)
                    if has_prior_bse:
                        log.info("⏭️ BSE 45-Day Prior Result Guard skipped '%s': %s", item["title"], prior_bse_reason)
                        mark_posted(item_id, comp_key, effective_scrip_key, file_key, item["title"], item["link"])
                        continue

                # 2) Pre-Gemini Screener Quarter Guard
                title_period = extract_quarter_period_from_text(f"{item['title']} {item.get('description', '')}")
                if title_period:
                    already_scr_pre, scr_reason_pre = is_quarter_already_on_screener(title_period, screener_info)
                    if already_scr_pre:
                        log.info("⏭️ Pre-Gemini Screener Guard skipped '%s': %s", item["title"], scr_reason_pre)
                        mark_posted(item_id, comp_key, effective_scrip_key, file_key, item["title"], item["link"])
                        continue

            any_published_for_item = False

            # 1. અંગ્રેજી માસ્ટર (જો પહેલેથી પબ્લિશ થઈ ચૂક્યું હોય તો સ્કિપ, નહીંતર તાજી PDF + Google Trends થી બનાવી તરત પબ્લિશ કરો!)
            if "en" in already_pub_langs and item_state.get("verified_en"):
                verified_en = item_state["verified_en"]
                log.info("⏭️ [EN] Already published for '%s' — skipping (0 API calls)!", item["title"])
            else:
                source_text, pdf_bytes, pdf_text_len = get_document_payload(item, scrip_code=effective_scrip)
                file_key = extract_file_key(item["link"]) or file_key
                if not pdf_bytes:
                    log.warning("Skipping %s because official %s PDF could not be downloaded.", item["title"], exchange)
                    continue
                if is_revised_or_corrigendum_filing(item, source_text):
                    log.info("⏭️ Skipping revised/corrigendum PDF filing: %s", item["title"])
                    mark_posted(item_id, comp_key, effective_scrip_key, file_key, item["title"], item["link"])
                    continue
                pdf_period = extract_quarter_period_from_text(source_text[:2500])
                if pdf_period:
                    already_scr_pdf, scr_reason_pdf = is_quarter_already_on_screener(pdf_period, screener_info)
                    if already_scr_pdf:
                        log.info("⏭️ PDF-Header Screener Guard skipped '%s': %s", item["title"], scr_reason_pdf)
                        mark_posted(item_id, comp_key, effective_scrip_key, file_key, item["title"], item["link"])
                        continue

                status_en, verified_en = generate_and_verify_english_result_200(
                    item_id, item["title"], effective_scrip, source_text, pdf_bytes, screener_info, pdf_text_len, exchange=exchange, style_id=style_id
                )
                if status_en != "ok" or not verified_en:
                    continue

                ai_comp_name = str(verified_en.get("company_short_name") or "").strip()
                ai_comp_key = normalize_company_key(ai_comp_name, "result") if ai_comp_name else ""
                if ai_comp_key and ai_comp_key in site_state["comp_keys"]:
                    continue

                final_curr_p = str(verified_en.get("curr_period_label") or "")
                already_scr_fin, scr_reason_fin = is_quarter_already_on_screener(final_curr_p, screener_info)
                if already_scr_fin:
                    log.info("⏭️ Final Pre-Publish Screener Guard blocked '%s': %s", item["title"], scr_reason_fin)
                    mark_posted(item_id, comp_key, effective_scrip_key, file_key, item["title"], item["link"])
                    continue

                en_pack_full = {
                    "seo_title": verified_en["seo_title"],
                    "meta_description": verified_en["meta_description"],
                    "fundamental_overview": f"{verified_en.get('market_position_note', '')} {verified_en.get('fundamental_impact_note', '')}".strip(),
                    **verified_en["en_pack"],
                }
                final_comp_key = ai_comp_key or comp_key
                ok_en = publish_result_language_progressively(
                    item=item,
                    state_obj=pub_state_obj,
                    item_state=item_state,
                    newly_passed_lc="en",
                    verified_en=verified_en,
                    new_pack=en_pack_full,
                    screener_info=screener_info,
                    site_state=site_state,
                    item_id=item_id,
                    comp_key=final_comp_key,
                    scrip_key=effective_scrip_key,
                    file_key=file_key,
                    scrip_code=effective_scrip,
                    theme_index=published_count,
                )
                if not ok_en:
                    continue
                any_published_for_item = True
                already_pub_langs = list(item_state.get("published_langs") or [])

            comp_name = str(verified_en.get("company_short_name") or screener_info.get("screener_company_name") or item["title"]).strip()
            ai_comp_key = normalize_company_key(comp_name, "result") if comp_name else ""
            final_comp_key = ai_comp_key or comp_key

            # 2. ગુજરાતી, હિન્દી, તમિલ, તેલુગુ — જે પાસ થાય તે તરત જ એ જ એક પોસ્ટમાં સ્વિચર સાથે પબ્લિશ થાય!
            for lc in ACTIVE_LANGS:
                if lc == "en":
                    continue
                if lc in already_pub_langs:
                    log.info("⏭️ [%s] Already published for '%s' — skipping (0 API calls)!", lc.upper(), comp_name)
                    continue
                if not GEMINI_LIMITER.can_call(2):
                    log.warning("🛑 Daily Gemini quota (%d left) low for [%s]. Remaining languages will finish on next run.", GEMINI_LIMITER.remaining_today(), lc.upper())
                    break

                try:
                    nat_pack, gu_sum, gu_bal = generate_and_verify_native_result_200(verified_en, comp_name, lc, screener_info, style_id=style_id)
                except DailyGeminiQuotaExhausted:
                    raise
                except Exception as nat_exc:
                    log.warning("⚠️ [%s] Error for '%s' (%s) — switcher shows pending message; continuing!", lc.upper(), comp_name, nat_exc)
                    continue

                if not nat_pack:
                    log.warning("⚠️ [%s] Did not pass 200/200 for '%s' — switcher shows pending message; continuing!", lc.upper(), comp_name)
                    continue

                if lc == "gu":
                    if gu_sum:
                        item_state["gujarati_summary"] = gu_sum
                    if gu_bal:
                        item_state["gujarati_balance_view"] = gu_bal

                ok_nat = publish_result_language_progressively(
                    item=item,
                    state_obj=pub_state_obj,
                    item_state=item_state,
                    newly_passed_lc=lc,
                    verified_en=verified_en,
                    new_pack=nat_pack,
                    screener_info=screener_info,
                    site_state=site_state,
                    item_id=item_id,
                    comp_key=final_comp_key,
                    scrip_key=effective_scrip_key,
                    file_key=file_key,
                    scrip_code=effective_scrip,
                    theme_index=published_count,
                )
                if ok_nat:
                    any_published_for_item = True
                    already_pub_langs = list(item_state.get("published_langs") or [])

            # જ્યારે બધી 5 ભાષાઓ પૂર્ણ થઈ જાય ત્યારે જ SQLite માં કાયમી mark_posted કરો અને સ્ટેટ સાફ કરો
            if all(lc in already_pub_langs for lc in ACTIVE_LANGS):
                mark_posted(item_id, final_comp_key, effective_scrip_key, file_key, item["title"], item["link"])
                remove_item_from_published_state(item_id)
                if comp_key:
                    site_state["comp_keys"].add(comp_key)
                if ai_comp_key:
                    site_state["comp_keys"].add(ai_comp_key)
                if effective_scrip_key:
                    site_state["scrip_keys"].add(effective_scrip_key)
                if file_key:
                    site_state["file_keys"].add(file_key)
                log.info("🎉 ALL %d LANGUAGES LIVE FOR '%s' — marked complete in SQLite!", len(ACTIVE_LANGS), comp_name)
            elif any_published_for_item:
                rem = [lc.upper() for lc in ACTIVE_LANGS if lc not in already_pub_langs]
                log.info("⏳ Partial result post live for '%s' — remaining %s will complete on next run.", comp_name, rem)

            if any_published_for_item:
                published_count += 1
                time.sleep(5)

        except DailyGeminiQuotaExhausted as qe:
            log.warning("🛑 %s", qe)
            break
        except Exception:
            log.exception("Item processing failed (already-published languages remain live): %s", item["title"])

    log.info("Run finished cleanly. Total RESULT posts updated/published in this run: %d", published_count)


if __name__ == "__main__":
    run()
