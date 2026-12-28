import os
from dotenv import load_dotenv

# Load variables from .env file
load_dotenv()

# SQLite. The default resolves correctly both on the host and inside the
# container: docker-compose mounts src/ at /app and ../data at /data, so
# dirname(dirname(config.py)) is the right parent in either place.
DEFAULT_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "app.db"
)
DB_PATH = os.getenv("DB_PATH", DEFAULT_DB_PATH)

# Security
key = os.getenv("ENCRYPTION_KEY")
if not key:
    raise ValueError("No ENCRYPTION_KEY set in .env file")
ENCRYPTION_KEY = key.encode() # Convert string back to bytes

# Signing key for the magic links, and the HMAC key for users.email_lookup.
# Separate from ENCRYPTION_KEY on purpose: rotating the signing key should
# invalidate outstanding links without making stored addresses unreadable.
# Rotating THIS key does invalidate every outstanding link and every
# email_lookup value, so it is not a routine operation.
secret = os.getenv("SECRET_KEY")
if not secret:
    raise ValueError("No SECRET_KEY set in .env file")
SECRET_KEY = secret

# Email
SMTP_HOST = os.getenv("SMTP_SERVER", "smtp-relay.brevo.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", 2525))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASS = os.getenv("SMTP_PASSWORD")

# Brevo REST API, used only to read the transactional blocklist
# (suppression.py). Not the SMTP key. Brevo also checks the calling IP
# against Settings > Security > Authorised IPs.
BREVO_API_KEY = os.getenv("BREVO_API_KEY")
BREVO_API_URL = os.getenv("BREVO_API_URL", "https://api.brevo.com/v3")
FROM_EMAIL = os.getenv("EMAIL_SENDER")
# Shown as the sender's name in the inbox: "dailyLitBits <pages@...>".
FROM_NAME = os.getenv("EMAIL_SENDER_NAME", "dailyLitBits")

# "Email me my dashboard link": per address, and per requesting IP.
LOGIN_LINKS_PER_ADDRESS_PER_HOUR = int(os.getenv("LOGIN_LINKS_PER_ADDRESS_PER_HOUR", 3))
LOGIN_LINKS_PER_IP_PER_HOUR = int(os.getenv("LOGIN_LINKS_PER_IP_PER_HOUR", 10))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# Gemini model id, in one place because Google retires these. gemini-2.0-flash
# was withdrawn and every AI feature here failed with a 404 until this moved.
# flash-lite is the cheap end, which matters when recap generation is one call
# per chunk; swap to gemini-3.5-flash for better prose. Check what the key can
# actually see with: docker exec dailylitbits python tools/model_list.py
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

# Who writes recaps, blurbs and recommendations: "gemini" (default) or
# "anthropic". Changing it does not touch recaps already stored; the chain
# simply continues on the new provider.
AI_PROVIDER = os.getenv("AI_PROVIDER", "gemini").strip().lower()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
# Set this explicitly in .env: the default is the most capable model, and the
# price gap between Haiku and Opus is 40x on a one-call-per-chunk workload.
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-6")
ANTHROPIC_EFFORT = os.getenv("ANTHROPIC_EFFORT", "low")

# Jev (TypeSafe AI). Judges library acquisition candidates the deterministic
# filter cannot settle - see adjudicator.py. Unset is a supported state: the
# acquisition job then refuses to take any book rather than taking them all.
#
# The model id is pinned because this is a judgment layer. A silent upgrade
# would change what the library admits without anything appearing to break,
# and the conviction scale in particular is model- and question-specific.
JEV_API_KEY = os.getenv("JEV_API_KEY")
JEV_MODEL = os.getenv("JEV_MODEL", "jev-1.13.0")
# A bound on a bug, not a budget: a run costs fractions of a cent, so anything
# approaching this cap means something is looping.
JEV_DAILY_USD_CAP = float(os.getenv("JEV_DAILY_USD_CAP", "0.25"))

# --- Containment, 2026-11-24 ---
# From 2026-11-19 the open signup form took ~1,000 registrations (all for the
# default book) that look like addresses submitted by someone else: complaints,
# hard bounces and Gmail spam-filing followed. Until double opt-in and bot
# protection exist:
#   SIGNUPS_OPEN=1          re-opens the signup form (default: closed)
#   DELIVERY_HOLD_SINCE=... holds every delivery to users created on/after this
#                           UTC timestamp prefix; set it empty to lift the hold.
# Nothing is deleted; held subscriptions keep their place.
SIGNUPS_OPEN = os.getenv("SIGNUPS_OPEN", "0") == "1"
# While signups are closed, these addresses (comma-separated, plus-aliases
# included) may still sign up, so the flow can be tested end to end. Set it in
# .env only: this repository is public.
SIGNUP_TEST_ADDRESSES = {a.strip().lower() for a in
                         os.getenv("SIGNUP_TEST_ADDRESSES", "").split(",") if a.strip()}
DELIVERY_HOLD_SINCE = os.getenv("DELIVERY_HOLD_SINCE", "2026-11-19")

# --- Double opt-in ---
# A confirmation link works for this long.
CONFIRM_TOKEN_MAX_AGE = int(os.getenv("CONFIRM_TOKEN_MAX_AGE", str(48 * 3600)))
# Ceiling on confirmation emails the whole site sends per hour. Normal demand
# is a handful a day; this bounds what an abusive burst can make us send.
CONFIRM_SENDS_PER_HOUR = int(os.getenv("CONFIRM_SENDS_PER_HOUR", "20"))
# Unconfirmed requests are forgotten after this many days.
PENDING_RETENTION_DAYS = int(os.getenv("PENDING_RETENTION_DAYS", "7"))

# --- Bot protection on /signup ---
# Cloudflare Turnstile. Both keys come from the Cloudflare dashboard; the secret
# lives in .env only. With no secret configured every signup is refused (fails
# closed), so the form cannot run unprotected by accident.
TURNSTILE_SITE_KEY = os.getenv("TURNSTILE_SITE_KEY", "")
TURNSTILE_SECRET_KEY = os.getenv("TURNSTILE_SECRET_KEY", "")
# A token minted for another site is refused.
TURNSTILE_HOSTNAMES = {h.strip().lower() for h in os.getenv(
    "TURNSTILE_HOSTNAMES", "dailylitbits.com,www.dailylitbits.com").split(",") if h.strip()}
# Signup requests accepted from one client address. Kept low: real readers sign
# up once, and an office or household sharing an address is still well inside.
SIGNUPS_PER_IP_PER_HOUR = int(os.getenv("SIGNUPS_PER_IP_PER_HOUR", "3"))
SIGNUPS_PER_IP_PER_DAY = int(os.getenv("SIGNUPS_PER_IP_PER_DAY", "10"))
