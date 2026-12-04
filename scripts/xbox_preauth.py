"""Xbox signed device/XSTS/SISU preparation adapted from pinned BedrockOnLinux.

SPDX-License-Identifier: MIT
Copyright 2026 BedrockOnLinux contributors; see licenses/BedrockOnLinux-MIT.txt.
The caller sets DATA to the selected account folder. No credentials are logged.
macOS changes: omit Linux clock advice and never accept service offers/terms.
"""
import json
import os
import re
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

DATA = None
logger = lambda message: None

def info(message):
    logger(message)

ok = warn = info

class _HttpResp:
    """Minimal requests-style response built on urllib, so xbl_preauth can drop
    the third-party `requests` dependency — only cryptography remains."""

    def __init__(self, status_code, raw):
        self.status_code = status_code
        self._raw = raw

    def json(self):
        return json.loads(self._raw)


_XBL_PREAUTH_DIAGNOSTIC = None
_XBL_PREAUTH_DIAGNOSTIC_LOCK = threading.Lock()

_XBL_PREAUTH_MESSAGES = {
    "age": (
        "Xbox Live requires age or family-account verification. Review the "
        "account's birth date, family membership and Xbox privacy settings, "
        "then sign out and sign in again."
    ),
    "account": (
        "Xbox Live rejected this Microsoft account. Sign in on xbox.com, "
        "finish creating or verifying the Xbox profile and accept any "
        "requested terms, then sign out and sign in again."
    ),
    "network": (
        "Xbox Live could not be reached. Check the Internet connection, DNS, "
        "VPN or proxy and firewall, then try again."
    ),
    "local": (
        "Xbox signing support is incomplete in this installation. Install it, "
        "then try again."
    ),
    "session": (
        "The Microsoft account changed while Xbox Live was being prepared. "
        "Start the game again with the current account."
    ),
    "service": (
        "Xbox Live returned an unexpected response. Try again later; if it "
        "continues, enable diagnostics and include the pre-auth stage."
    ),
    "incomplete": (
        "Xbox Live did not provide every token required for multiplayer. "
        "Verify the Xbox profile and account settings, then try again."
    ),
}

_XBL_PREAUTH_DIAGNOSTIC_PRIORITY = {
    "incomplete": 10,
    "service": 20,
    "network": 30,
    "local": 40,
    "session": 40,
    "account": 50,
    "age": 60,
}

# These Xbox service errors have an explicit age/family-account resolution.
# Keep the whitelist numeric: response bodies and their free-form messages can
# contain credentials and must never be retained in launcher state or logs.
_XBL_AGE_ERROR_CODES = {
    2148916236,  # Adult verification is required.
    2148916237,  # Adult verification is unavailable for this account.
    2148916238,  # Child account must be added to a Microsoft family.
}

_XBL_ACCOUNT_ERROR_CODES = {
    2148916233,  # The Microsoft account has no Xbox profile.
    2148916234,
    2148916235,  # Xbox Live is unavailable for the account/region.
}


def _clear_xbl_preauth_diagnostic():
    global _XBL_PREAUTH_DIAGNOSTIC
    with _XBL_PREAUTH_DIAGNOSTIC_LOCK:
        _XBL_PREAUTH_DIAGNOSTIC = None


def _record_xbl_preauth_diagnostic(
        stage, category, http_status=None, error_code=None):
    """Retain only whitelisted, non-secret details about a pre-auth failure."""

    global _XBL_PREAUTH_DIAGNOSTIC
    if (not isinstance(stage, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", stage)):
        stage = "unknown"
    if category not in _XBL_PREAUTH_MESSAGES:
        category = "service"

    diagnostic = {
        "stage": stage,
        "category": category,
        "message": _XBL_PREAUTH_MESSAGES[category],
    }
    if (isinstance(http_status, int) and not isinstance(http_status, bool)
            and 100 <= http_status <= 599):
        diagnostic["http_status"] = http_status
    if (isinstance(error_code, int) and not isinstance(error_code, bool)
            and 0 <= error_code <= 0xffffffff):
        diagnostic["error_code"] = error_code

    with _XBL_PREAUTH_DIAGNOSTIC_LOCK:
        previous = _XBL_PREAUTH_DIAGNOSTIC
        if (previous is None
                or _XBL_PREAUTH_DIAGNOSTIC_PRIORITY[category]
                > _XBL_PREAUTH_DIAGNOSTIC_PRIORITY[
                    previous.get("category", "service")]):
            _XBL_PREAUTH_DIAGNOSTIC = diagnostic


def xbl_preauth_diagnostic():
    """Return a copy of the last sanitized pre-auth failure, if any."""

    with _XBL_PREAUTH_DIAGNOSTIC_LOCK:
        if _XBL_PREAUTH_DIAGNOSTIC is None:
            return None
        return dict(_XBL_PREAUTH_DIAGNOSTIC)


# A drifted host clock puts the signed XSTS request outside its validity
# window, and Xbox Live answers exactly like a genuinely unusable account. The
# generic advice then sends people to xbox.com to fix a profile that is fine.
def xbl_preauth_error_message():
    diagnostic = xbl_preauth_diagnostic()
    return diagnostic["message"] if diagnostic else None


def _xbl_response_error(response):
    """Classify an HTTP failure without preserving its response body."""

    status = getattr(response, "status_code", None)
    error_code = None
    try:
        payload = response.json()
    except (TypeError, ValueError, AttributeError):
        payload = None
    if isinstance(payload, dict):
        lowered = {str(key).casefold(): value
                   for key, value in payload.items()}
        value = lowered.get("xerr")
        if value is None:
            value = lowered.get("xerrcode")
        if isinstance(value, int) and not isinstance(value, bool):
            error_code = value
        elif isinstance(value, str) and re.fullmatch(
                r"(?:[0-9]{1,10}|0x[0-9a-fA-F]{1,8})", value):
            error_code = int(value, 16 if value.startswith("0x") else 10)
        if error_code is not None and not 0 <= error_code <= 0xffffffff:
            error_code = None

    if error_code in _XBL_AGE_ERROR_CODES:
        category = "age"
    elif (error_code in _XBL_ACCOUNT_ERROR_CODES
          or status in (400, 401)
          or (status == 403 and error_code is not None)):
        # A real Xbox Live rejection always names an XErr. A bare 403 is an
        # edge or policy refusal instead (#149 got one from every SISU call
        # while XSTS kept issuing tokens for the same account), and sending
        # people to xbox.com to repair a healthy profile only wastes their
        # time.
        category = "account"
    elif status in (408, 425, 429) or (
            isinstance(status, int) and status >= 500):
        category = "network"
    else:
        category = "service"
    return category, status, error_code


_ONLINE_PREAUTH_REQUIREMENTS = {
    "device_token": "device_token_expiry",
    "user_token": "user_token_expiry",
    "xbl_token": "xbl_token_expiry",
    "sisu_token": "sisu_expiry",
    "sisu_rp": None,
    "sisu_uhs": None,
    "mp_token": "mp_expiry",
    "mp_rp": None,
    "mp_uhs": None,
    "realms_token": "realms_expiry",
    "realms_rp": None,
    "realms_uhs": None,
    "xbl_xuid": None,
}


# How much validity a cached online payload has to have left before a launch
# reuses it instead of re-running the whole device/user/XSTS/SISU chain. Wide
# enough to cover a play session so PLAY doesn't sign off mid-game; far
# short of the hours-long lifetime Xbox actually issues these tokens with.
_PREAUTH_REUSE_MARGIN = 1800


_WINEGDK_EXPIRY_EPOCH_FIELDS = {
    "user_token_expiry": "user_token_expiry_epoch",
    "xbl_token_expiry": "xbl_token_expiry_epoch",
    "achievements_expiry": "achievements_expiry_epoch",
    "sisu_expiry": "sisu_expiry_epoch",
    "mp_expiry": "mp_expiry_epoch",
    "realms_expiry": "realms_expiry_epoch",
    "lic_expiry": "lic_expiry_epoch",
}


_XBOX_SUBMICROSECOND_FRACTION = re.compile(
    r"(\.\d{6})\d+(?=(?:Z|[+-]\d{2}:\d{2})?$)"
)

_ACHIEVEMENTS_FIELDS = (
    "achievements_token",
    "achievements_uhs",
    "achievements_expiry",
)

_EVENT_TICKET_KINDS = ("device", "user")
_EVENT_TICKET_FIELDS = tuple(
    f"event_{kind}_{field}"
    for kind in _EVENT_TICKET_KINDS
    for field in ("token", "uhs", "xuid", "expiry")
)
WINDOWS_TITLE_APP_ID = "0000000040159362"
ANDROID_APP_ID = "0000000048183522"
_ACHIEVEMENTS_CACHE_FIELDS = (
    *_ACHIEVEMENTS_FIELDS,
    "achievements_expiry_epoch",
)


def _normalize_xbox_expiry(raw):
    """Convert Xbox's ISO timestamp to Python 3.9's accepted grammar."""
    normalized = _XBOX_SUBMICROSECOND_FRACTION.sub(r"\1", raw.strip())
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    return normalized


def _parse_xbox_expiry(raw):
    """Parse an Xbox ``NotAfter`` timestamp on every supported Python.

    Xbox currently returns seven fractional-second digits (100 ns precision),
    while :meth:`datetime.datetime.fromisoformat` on Python 3.9 accepts only
    three or six.  Discarding precision below one microsecond is harmless for
    expiry checks and keeps the portable zipapp compatible with Python 3.9.
    """
    from datetime import datetime

    return datetime.fromisoformat(_normalize_xbox_expiry(raw))


def _normalize_xbl_privileges(raw):
    """Return an optional, canonical Xbox privilege claim.

    Xbox currently exposes ``DisplayClaims.xui[0].prv`` as a space-separated
    string.  Accept a sequence as well so the launcher remains tolerant of a
    service-side representation change, but only retain unsigned decimal IDs.
    Keeping this as a canonical string makes it straightforward for WineGDK's
    small JSON reader to consume without trusting the original claim shape.
    """
    if isinstance(raw, str):
        values = re.split(r"[\s,]+", raw.strip()) if raw.strip() else []
    elif isinstance(raw, (list, tuple)):
        values = raw
    else:
        return None

    privileges = set()
    for value in values:
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            privilege = value
        elif isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
            # Xbox privilege values are 32-bit enum IDs.  Bound both the text
            # length and parsed value so a malformed claim cannot grow an
            # arbitrarily large Python integer.
            if len(value) > 10:
                continue
            privilege = int(value, 10)
        else:
            continue
        if 0 <= privilege <= 0xffffffff:
            privileges.add(privilege)
    if not privileges:
        return None
    return " ".join(str(privilege) for privilege in sorted(privileges))


def _xbl_privilege_claim(claims):
    """Return ``(present, canonical_value)`` for an XBL ``prv`` claim.

    Presence is intentionally separate from the value: a legacy cache has no
    privilege information and needs WineGDK's compatibility fallback, whereas
    an explicit empty or malformed service claim means that no privileges were
    granted and must fail closed.
    """
    if not isinstance(claims, dict) or "prv" not in claims:
        return False, None
    return True, _normalize_xbl_privileges(claims.get("prv")) or ""


def _xbl_gamertag_claims(claims):
    """Return optional modern gamertag claims under launcher cache keys."""
    if not isinstance(claims, dict):
        return {}
    result = {}
    for claim, field in (
        ("mgt", "xbl_modern_gamertag"),
        ("mgs", "xbl_modern_gamertag_suffix"),
        ("umg", "xbl_unique_modern_gamertag"),
    ):
        value = claims.get(claim)
        if isinstance(value, str):
            result[field] = value
    return result


def _validated_achievements_fields(payload, now=None, min_ttl=60):
    """Return a complete, canonical optional Achievements credential block."""
    from datetime import timezone

    if not isinstance(payload, dict):
        return {}
    token = payload.get("achievements_token")
    uhs = payload.get("achievements_uhs")
    expiry = payload.get("achievements_expiry")
    if not isinstance(token, str) or not token.strip():
        return {}
    if (not isinstance(uhs, str)
            or not re.fullmatch(r"[0-9]+", uhs, re.ASCII)
            or len(uhs) > 20):
        return {}
    uhs_value = int(uhs, 10)
    if not 1 <= uhs_value <= 0xffffffffffffffff:
        return {}
    if not isinstance(expiry, str) or not expiry.strip():
        return {}
    try:
        stamp = _parse_xbox_expiry(expiry)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        current = time.time() if now is None else now
        if stamp.timestamp() <= current + min_ttl:
            return {}
    except (ValueError, OverflowError, OSError):
        return {}
    return {
        "achievements_token": token,
        "achievements_uhs": str(uhs_value),
        "achievements_expiry": expiry,
    }


def _sanitize_optional_achievements(payload, now=None, min_ttl=60):
    """Remove partial or stale Achievements credentials from a payload."""
    if not isinstance(payload, dict):
        return payload
    sanitized = {
        key: value for key, value in payload.items()
        if key not in _ACHIEVEMENTS_CACHE_FIELDS
    }
    sanitized.update(_validated_achievements_fields(
        payload, now=now, min_ttl=min_ttl))
    return sanitized


def _validated_event_ticket_fields(payload, now=None, min_ttl=60,
                                  expected_xuid=None):
    """Return both event tickets only when they belong to the expected Xbox account."""
    from datetime import timezone

    if not isinstance(payload, dict):
        return {}
    xuid = expected_xuid or payload.get("xbl_xuid")
    if (not isinstance(xuid, str)
            or not re.fullmatch(r"[0-9]{1,20}", xuid, re.ASCII)):
        return {}
    current = time.time() if now is None else now
    result = {}
    for kind in _EVENT_TICKET_KINDS:
        token = payload.get(f"event_{kind}_token")
        uhs = payload.get(f"event_{kind}_uhs")
        ticket_xuid = payload.get(f"event_{kind}_xuid")
        expiry = payload.get(f"event_{kind}_expiry")
        if (not isinstance(token, str) or not token.strip()
                or len(token) > 65536 or "\0" in token):
            return {}
        if (not isinstance(uhs, str) or not uhs
                or len(uhs) > 256
                or any(ord(char) < 33 or ord(char) > 126 for char in uhs)):
            return {}
        if ticket_xuid != xuid:
            return {}
        if not isinstance(expiry, str) or not expiry.strip():
            return {}
        try:
            stamp = _parse_xbox_expiry(expiry)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if stamp.timestamp() <= current + min_ttl:
                return {}
        except (ValueError, OverflowError, OSError):
            return {}
        result.update({
            f"event_{kind}_token": token,
            f"event_{kind}_uhs": uhs,
            f"event_{kind}_xuid": ticket_xuid,
            f"event_{kind}_expiry": expiry,
        })
    return result


def _sanitize_optional_event_tickets(payload, now=None, min_ttl=60):
    """Strip partial, stale, or cross-account event credentials."""
    if not isinstance(payload, dict):
        return payload
    sanitized = {
        key: value for key, value in payload.items()
        if key not in _EVENT_TICKET_FIELDS
    }
    sanitized.update(_validated_event_ticket_fields(
        payload, now=now, min_ttl=min_ttl))
    return sanitized


def _with_winegdk_expiry_epochs(payload):
    """Return a copy with WineGDK's decimal epoch expiry fields.

    The ISO ``NotAfter`` values remain the source of truth for launcher-side
    validation.  WineGDK cannot parse those timestamps directly, so its
    pre-auth loader consumes these derived string fields instead.
    """
    from datetime import timezone

    if not isinstance(payload, dict):
        return payload
    enriched = _sanitize_optional_event_tickets(
        _sanitize_optional_achievements(payload))
    for iso_field, epoch_field in _WINEGDK_EXPIRY_EPOCH_FIELDS.items():
        raw = enriched.get(iso_field)
        try:
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError
            stamp = _parse_xbox_expiry(raw)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            enriched[epoch_field] = str(int(stamp.timestamp()))
        except (ValueError, OverflowError, OSError):
            # Never preserve an epoch that disagrees with a missing or invalid
            # ISO source value. Required ISO fields are still rejected by
            # _online_preauth_problems below.
            enriched.pop(epoch_field, None)
    return enriched


def _online_preauth_problems(payload, now=None, min_ttl=60):
    """Describe missing or expired fields in an online pre-auth payload."""
    from datetime import timezone

    if not isinstance(payload, dict):
        return ["invalid JSON object"]
    now = time.time() if now is None else now
    problems = []
    for field, expiry_field in _ONLINE_PREAUTH_REQUIREMENTS.items():
        if not payload.get(field):
            problems.append(f"missing {field}")
            continue
        if not expiry_field:
            continue
        raw = payload.get(expiry_field)
        if not isinstance(raw, str) or not raw.strip():
            problems.append(f"missing {expiry_field}")
            continue
        try:
            stamp = _parse_xbox_expiry(raw)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if stamp.timestamp() <= now + min_ttl:
                problems.append(f"expired {field}")
        except (ValueError, OverflowError):
            problems.append(f"invalid {expiry_field}")
    return problems


def _load_online_preauth(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError, TypeError):
        return {}


@contextmanager
def _account_cache_lock(cache):
    """Serialize account-token stores and logout purges."""
    import fcntl

    cache.mkdir(parents=True, exist_ok=True)
    lock_path = cache / ".account-cache.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        os.chmod(lock_path, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _account_cache_epoch(cache):
    """Return the logout generation; legacy installs have no marker yet."""
    marker = cache / ".account-epoch"
    try:
        value = marker.read_text().strip()
    except FileNotFoundError:
        return "legacy"
    except OSError:
        return None
    if re.fullmatch(r"[0-9a-f]{32}", value):
        return value
    return None


def _cached_account_matches(payload, epoch):
    if (epoch is None or not isinstance(payload, dict)
            or (epoch != "legacy"
                and not re.fullmatch(r"[0-9a-f]{32}", epoch))):
        return False
    return payload.get("_account_epoch", "legacy") == epoch


def _purge_account_preauth(msa_token_path=None):
    """Invalidate and remove account-bound XSTS data, preserving device keys."""
    cache = DATA / "winegdk-preauth"
    cache.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(cache, 0o700)
    except OSError:
        pass
    with _account_cache_lock(cache):
        # Rotate first. If power is lost before unlink, any old device.json is
        # still rejected on the next run because its generation no longer
        # matches. device-key.pem and device-id.txt deliberately survive.
        fd, tmp = tempfile.mkstemp(prefix=".account-epoch-", suffix=".tmp",
                                   dir=cache)
        staged = tmp
        try:
            with os.fdopen(fd, "w") as stream:
                stream.write(os.urandom(16).hex() + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(staged, 0o600)
            os.replace(staged, cache / ".account-epoch")
            staged = None
        finally:
            if staged is not None:
                try:
                    os.unlink(staged)
                except OSError:
                    pass

        (cache / "device.json").unlink(missing_ok=True)
        # A hard power-off may leave a pre-rename file containing the same
        # account tokens. It is never loaded, but remove it on logout as well.
        for stale in cache.glob(".device-*.tmp"):
            stale.unlink(missing_ok=True)
        if msa_token_path is not None:
            Path(msa_token_path).unlink(missing_ok=True)
        try:
            dir_fd = os.open(cache, os.O_RDONLY
                             | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass


def _store_online_preauth(path, payload, expected_epoch=None):
    """Atomically persist a complete online payload; never store a partial."""
    payload = _with_winegdk_expiry_epochs(payload)
    if _online_preauth_problems(payload):
        return False
    with _account_cache_lock(path.parent):
        current_epoch = _account_cache_epoch(path.parent)
        if current_epoch is None:
            return False
        if (expected_epoch is not None
                and current_epoch != expected_epoch):
            return False
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".device-",
                                   suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(json.dumps(payload, indent=2))
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return True


def xbl_preauth(msa_access_token, expected_account_epoch=None,
                refresh_unreachable=False, require_event_tickets=False):
    """Run the whole Xbox Live auth chain (device + user + SISU tokens) from
    the host's OpenSSL stack and persist it as winegdk-preauth/device.json,
    where xgameruntime.dll short-circuits its own HTTP calls.

    Needed because Azure TCP-RSTs every *.auth.xboxlive.com / sisu call made
    through Wine's GnuTLS (fingerprinted as non-Schannel) — the same requests
    from the host succeed. Returns True only when a complete, unexpired online
    payload (including the multiplayer and Realms XSTS tokens) is available.
    A failed refresh never overwrites a previously valid payload with
    device-only data.

    ``refresh_unreachable`` tells the caller's Microsoft token refresh failed
    on transport rather than being rejected, so a missing access token is
    reported as an unreachable service instead of a bad account.
    """
    import base64, uuid as _uuid
    _clear_xbl_preauth_diagnostic()
    cache = DATA / "winegdk-preauth"
    cache.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(cache, 0o700)
    except OSError:
        pass
    out_path = cache / "device.json"
    current_epoch = _account_cache_epoch(cache)
    account_epoch = (current_epoch if expected_account_epoch is None
                     else expected_account_epoch)
    if account_epoch is None:
        _record_xbl_preauth_diagnostic("account-cache", "account")
        warn("Xbox Live pre-auth: account-cache generation is invalid or "
             "unreadable; refusing cached credentials. Sign out and sign in "
             "again to rebuild it safely.")
        return False
    if current_epoch != account_epoch:
        _record_xbl_preauth_diagnostic("account-cache", "session")
        warn("xbl_preauth: the Microsoft account changed before Xbox "
             "pre-auth started; refusing stale credentials.")
        return False
    cached = _load_online_preauth(out_path)
    # A comfortable margin, not just the floor that keeps a cache usable at
    # all: a launch that reuses it should not sign off mid-session.
    cached_ready = (_cached_account_matches(cached, account_epoch)
                    and not _online_preauth_problems(
                        cached, min_ttl=_PREAUTH_REUSE_MARGIN)
                    and (not require_event_tickets
                         or _validated_event_ticket_fields(
                             cached, min_ttl=_PREAUTH_REUSE_MARGIN)))

    def _keep_cache(log=info):
        """Store WineGDK's epoch fields onto ``cached`` if missing, then use it."""
        upgraded = _with_winegdk_expiry_epochs(cached)
        if upgraded != cached:
            if not _store_online_preauth(
                    out_path, upgraded, expected_epoch=account_epoch):
                warn("Xbox Live pre-auth: account changed while upgrading "
                     "the cached WineGDK credentials; refusing the old "
                     "online payload.")
                return False
            cached.clear()
            cached.update(upgraded)
            info("Xbox Live pre-auth: upgraded cached token expirations "
                 "for WineGDK.")
        log("Xbox Live pre-auth: keeping the complete unexpired cached "
            "online tokens.")
        _clear_xbl_preauth_diagnostic()
        return True

    # A fresh cache is worth more than a fresh network round trip: the GUI
    # already warms this chain in the background while the player is still
    # looking at the account row (see _warm_xbox_preauth), so PLAY redoing
    # eight sequential HTTP calls it just finished is pure latency.
    if cached_ready and _keep_cache(log=ok):
        return True

    def _fallback(message, stage=None, category=None, response=None):
        if response is not None:
            category, status, error_code = _xbl_response_error(response)
            _record_xbl_preauth_diagnostic(
                stage or "unknown", category, status, error_code)
        elif category is not None:
            _record_xbl_preauth_diagnostic(
                stage or "unknown", category)
        warn(message)
        current_epoch = _account_cache_epoch(cache)
        current_ready = (
            current_epoch == account_epoch
            and _cached_account_matches(cached, account_epoch)
            and not _online_preauth_problems(cached)
        )
        if current_ready:
            return _keep_cache()
        if cached_ready and current_epoch == account_epoch:
            warn("Xbox Live pre-auth: cached online tokens expired while the "
                 "refresh was in progress; refusing stale credentials.")
        return False

    if not msa_access_token:
        return _fallback("xbl_preauth: no fresh Microsoft access token; cannot "
                         "refresh the Xbox multiplayer chain.",
                         "microsoft-token",
                         "network" if refresh_unreachable else "account")
    try:
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import hashes, serialization
    except ImportError:
        return _fallback("xbl_preauth: a required Python dependency is "
                         "missing; cannot refresh online tokens.",
                         "local-dependency", "local")
    key_path = cache / "device-key.pem"
    # Xbox Live expects a stable device identity across launches.
    if key_path.exists() and (cache / "device-id.txt").exists():
        try:
            with open(key_path, "rb") as f:
                priv = serialization.load_pem_private_key(f.read(), password=None)
            device_id = (cache / "device-id.txt").read_text().strip()
        except Exception:
            priv = None; device_id = None
    else:
        priv = None; device_id = None
    if priv is None:
        priv = ec.generate_private_key(ec.SECP256R1())
        device_id = "{" + str(_uuid.uuid4()) + "}"
        with open(key_path, "wb") as f:
            f.write(priv.private_bytes(serialization.Encoding.PEM,
                                       serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
        (cache / "device-id.txt").write_text(device_id)
    try:
        os.chmod(key_path, 0o600)
    except OSError:
        pass
    pub_numbers = priv.public_key().public_numbers()
    x_b64 = base64.b64encode(pub_numbers.x.to_bytes(32, "big")).decode()
    y_b64 = base64.b64encode(pub_numbers.y.to_bytes(32, "big")).decode()
    proof_key = {"alg": "ES256", "crv": "P-256", "kty": "EC",
                 "use": "sig", "x": x_b64, "y": y_b64}
    # Build the Xbox Live signature blob — wire format is ver(4) + ts(8) +
    # raw ECDSA-P-256 r||s (64), 76 bytes total. The bytes SIGNED are a
    # hash input that puts 0x00 separators between every field:
    #   ver(4) || \0 || ts(8) || \0 || method || \0 || path || \0 || auth || \0 || body || \0
    # SHA-256 of this is what gets signed (matches Wine-side
    # DeviceAuth_SignRequest in dlls/xgameruntime/.../DeviceAuth.c).
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    def _sign_header(method, path, body_bytes):
        now_ft = int((time.time() + 11644473600) * 1e7)
        ver = (1).to_bytes(4, "big")
        ts = now_ft.to_bytes(8, "big")
        hash_input = (ver + b"\0" + ts + b"\0"
                      + method.encode() + b"\0"
                      + path.encode() + b"\0"
                      + b"" + b"\0"
                      + body_bytes + b"\0")
        sig_der = priv.sign(hash_input, ec.ECDSA(hashes.SHA256()))
        r2, s2 = decode_dss_signature(sig_der)
        sig_raw = r2.to_bytes(32, "big") + s2.to_bytes(32, "big")
        return base64.b64encode(ver + ts + sig_raw).decode()
    def _xbl_post(url, body_dict):
        import urllib.error
        import urllib.request
        from urllib.parse import urlparse
        body_bytes = json.dumps(body_dict, separators=(",", ":")).encode()
        path = urlparse(url).path
        req = urllib.request.Request(url, data=body_bytes, method="POST",
            headers={
                "User-Agent": "XAL Xbox Live Game (Windows; SDK; 1.0.0.0)",
                "Content-Type": "application/json",
                "x-xbl-contract-version": "1",
                "Signature": _sign_header("POST", path, body_bytes),
            })
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return _HttpResp(resp.status, resp.read())
        except urllib.error.HTTPError as e:
            return _HttpResp(e.code, e.read())

    try:
        r = _xbl_post("https://device.auth.xboxlive.com/device/authenticate", {
            "RelyingParty": "http://auth.xboxlive.com",
            "TokenType": "JWT",
            "Properties": {
                "AuthMethod": "ProofOfPossession",
                "Id": device_id,
                "DeviceType": "Win32",
                "Version": "10.0.22631",
                "ProofKey": proof_key,
            },
        })
    except Exception:
        return _fallback("xbl_preauth: device.auth POST failed "
                         "(network error).", "device-auth", "network")
    if r.status_code != 200:
        return _fallback(f"xbl_preauth: device.auth HTTP {r.status_code}",
                         "device-auth", response=r)
    try:
        j = r.json()
        device_token = j["Token"]
        if not isinstance(device_token, str) or not device_token:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return _fallback("xbl_preauth: device.auth returned an invalid "
                         "response.", "device-auth", "service")

    user_token = None
    user_token_expiry = None
    if msa_access_token:
        try:
            ru = _xbl_post("https://user.auth.xboxlive.com/user/authenticate", {
                "RelyingParty": "http://auth.xboxlive.com",
                "TokenType": "JWT",
                "Properties": {
                    "AuthMethod": "RPS",
                    "SiteName": "user.auth.xboxlive.com",
                    "RpsTicket": "t=" + msa_access_token,
                },
            })
        except Exception:
            _record_xbl_preauth_diagnostic("user-auth", "network")
            warn("xbl_preauth: user.auth POST failed (network error).")
        else:
            if ru.status_code != 200:
                category, status, error_code = _xbl_response_error(ru)
                _record_xbl_preauth_diagnostic(
                    "user-auth", category, status, error_code)
                warn(f"xbl_preauth: user.auth HTTP {ru.status_code}")
            else:
                try:
                    uj = ru.json()
                    user_token = uj["Token"]
                    user_token_expiry = uj.get("NotAfter", "")
                    if not isinstance(user_token, str) or not user_token:
                        raise ValueError
                except (KeyError, TypeError, ValueError):
                    user_token = None
                    user_token_expiry = None
                    _record_xbl_preauth_diagnostic(
                        "user-auth", "service")
                    warn("xbl_preauth: user.auth returned an invalid "
                         "response.")

    def _xsts_user(rp, stage, device_bound=False, record=True):
        if not user_token:
            return None
        properties = {"SandboxId": "RETAIL", "UserTokens": [user_token]}
        if device_bound:
            # Bind the token to the same device identity SISU would have used,
            # so the audience sees what a real GDK title presents.
            properties["DeviceToken"] = device_token
            properties["ProofKey"] = proof_key
        try:
            r = _xbl_post("https://xsts.auth.xboxlive.com/xsts/authorize", {
                "RelyingParty": rp,
                "TokenType": "JWT",
                "Properties": properties,
            })
        except Exception:
            if record:
                _record_xbl_preauth_diagnostic(stage, "network")
            warn(f"xbl_preauth: {stage} failed (network error).")
            return None
        if r.status_code != 200:
            category, status, error_code = _xbl_response_error(r)
            if record:
                _record_xbl_preauth_diagnostic(
                    stage, category, status, error_code)
            warn(f"xbl_preauth: {stage} HTTP {r.status_code}")
            return None
        try:
            payload = r.json()
            if not isinstance(payload, dict):
                raise ValueError
            return payload
        except (TypeError, ValueError):
            if record:
                _record_xbl_preauth_diagnostic(stage, "service")
            warn(f"xbl_preauth: {stage} returned an invalid response.")
            return None

    def _sisu(rp, stage, record=True, app_id=ANDROID_APP_ID):
        if not msa_access_token: return None
        try:
            r = _xbl_post("https://sisu.xboxlive.com/authorize", {
                "AccessToken": "t=" + msa_access_token,
                "AppId": app_id,
                "deviceToken": device_token,
                "Sandbox": "RETAIL",
                "UseModernGamertag": True,
                "SiteName": "user.auth.xboxlive.com",
                "RelyingParty": rp,
                "OfferTermsAcceptance": False,
                "AcceptOffers": False,
                "ProofKey": proof_key,
            })
        except Exception:
            if record:
                _record_xbl_preauth_diagnostic(stage, "network")
            warn(f"xbl_preauth: {stage} failed (network error).")
            return None
        if r.status_code != 200:
            category, status, error_code = _xbl_response_error(r)
            if record:
                _record_xbl_preauth_diagnostic(
                    stage, category, status, error_code)
            warn(f"xbl_preauth: {stage} HTTP {r.status_code}")
            return None
        try:
            payload = r.json()
            if not isinstance(payload, dict):
                raise ValueError
            return payload
        except (TypeError, ValueError):
            if record:
                _record_xbl_preauth_diagnostic(stage, "service")
            warn(f"xbl_preauth: {stage} returned an invalid response.")
            return None

    achievements_auth = _xsts_user(
        "http://xboxlive.com", "xsts-achievements") or {}
    achievements_uhs = None
    try:
        achievements_uhs = (
            achievements_auth["DisplayClaims"]["xui"][0].get("uhs"))
    except (KeyError, IndexError, TypeError):
        pass
    achievements_fields = _validated_achievements_fields({
        "achievements_token": achievements_auth.get("Token"),
        "achievements_uhs": achievements_uhs,
        "achievements_expiry": achievements_auth.get("NotAfter", ""),
    })

    # The achievements call above already asked XSTS for a token with this
    # user token, so its outcome says whether the fallback below is worth any
    # request at all: offline or a rejected user token means it is not.
    xsts_usable = bool(achievements_auth.get("Token"))
    minted_via = {}

    def _authorize(rp, name):
        """Mint one relying-party token, SISU first and XSTS as the fallback.

        SISU is the path a real GDK title takes and the only one returning the
        modern-gamertag claims, so it stays first. It can also refuse a request
        that Xbox Live is otherwise perfectly happy to serve: #149 had every
        SISU call answered with HTTP 403 while XSTS kept issuing tokens for the
        very same audiences and the very same account. Falling back to XSTS
        completes the chain instead of failing the whole sign-in.
        """
        fallback = xsts_usable
        sisu = _sisu(rp, "sisu-" + name, record=not fallback) or {}
        claims = sisu.get("AuthorizationToken")
        if isinstance(claims, dict) and claims.get("Token"):
            minted_via[name] = "SISU"
            return claims
        if not fallback:
            return {}
        for device_bound in (True, False):
            claims = _xsts_user(rp, "xsts-" + name, device_bound=device_bound,
                                record=not device_bound)
            if isinstance(claims, dict) and claims.get("Token"):
                minted_via[name] = "XSTS"
                return claims
        return {}

    xbl_auth = _authorize("http://xboxlive.com", "profile")
    xbl_token = xbl_auth.get("Token")
    xbl_expiry = xbl_auth.get("NotAfter", "") if xbl_auth else ""
    xbl_claims = {}
    try:
        xbl_claims = xbl_auth["DisplayClaims"]["xui"][0]
    except (KeyError, IndexError, TypeError):
        pass
    xbl_privileges_present, xbl_privileges = _xbl_privilege_claim(xbl_claims)

    event_ticket_fields = {}
    account_xuid = xbl_claims.get("xid")
    if require_event_tickets and isinstance(account_xuid, str):
        candidate = {"xbl_xuid": account_xuid}
        for kind, rp in (
                ("device", "http://vortex.microsoft.com"),
                ("user", "http://events.xboxlive.com")):
            response = _sisu(
                rp, "sisu-event-" + kind, record=False,
                app_id=WINDOWS_TITLE_APP_ID) or {}
            auth = response.get("AuthorizationToken")
            claims = {}
            try:
                claims = auth["DisplayClaims"]["xui"][0]
            except (KeyError, IndexError, TypeError):
                pass
            if isinstance(auth, dict):
                candidate.update({
                    f"event_{kind}_token": auth.get("Token"),
                    f"event_{kind}_uhs": claims.get("uhs"),
                    f"event_{kind}_xuid": claims.get("xid"),
                    f"event_{kind}_expiry": auth.get("NotAfter", ""),
                })
        event_ticket_fields = _validated_event_ticket_fields(
            candidate, expected_xuid=account_xuid)

    pf_auth = _authorize(
        "https://b980a380.minecraft.playfabapi.com/", "playfab")
    sisu_rp = "https://b980a380.minecraft.playfabapi.com/" if pf_auth.get("Token") else None
    sisu_token = pf_auth.get("Token")
    sisu_expiry = pf_auth.get("NotAfter", "")
    sisu_uhs = None
    try:
        sisu_uhs = pf_auth["DisplayClaims"]["xui"][0].get("uhs")
    except (KeyError, IndexError, TypeError):
        pass

    # Joining requires this audience even when server pings already work.
    mp_auth = _authorize(
        "https://multiplayer.minecraft.net/", "multiplayer")
    mp_rp = "https://multiplayer.minecraft.net/" if mp_auth.get("Token") else None
    mp_token = mp_auth.get("Token")
    mp_expiry = mp_auth.get("NotAfter", "")
    mp_uhs = None
    try:
        mp_uhs = mp_auth["DisplayClaims"]["xui"][0].get("uhs")
    except (KeyError, IndexError, TypeError):
        pass

    # Realms still validates the canonical legacy Bedrock audience.
    realms_relying_party = "https://pocket.realms.minecraft.net/"
    realms_auth = _authorize(realms_relying_party, "realms")
    realms_rp = realms_relying_party if realms_auth.get("Token") else None
    realms_token = realms_auth.get("Token")
    realms_expiry = realms_auth.get("NotAfter", "")
    realms_uhs = None
    try:
        realms_uhs = realms_auth["DisplayClaims"]["xui"][0].get("uhs")
    except (KeyError, IndexError, TypeError):
        pass

    # Marketplace catalog and entitlement endpoints require this audience.
    lic_auth = _authorize("http://licensing.xboxlive.com", "licensing")
    lic_rp = "http://licensing.xboxlive.com" if lic_auth.get("Token") else None
    lic_token = lic_auth.get("Token")
    lic_expiry = lic_auth.get("NotAfter", "")
    lic_uhs = None
    try:
        lic_uhs = lic_auth["DisplayClaims"]["xui"][0].get("uhs")
    except (KeyError, IndexError, TypeError):
        pass

    # Export the EC P-256 key as BCRYPT_ECCPRIVATE_BLOB so xgameruntime.dll
    # can BCryptImportKeyPair() it byte-for-byte. Layout (104 bytes):
    #   dwMagic (LE u32 = BCRYPT_ECDSA_PRIVATE_P256_MAGIC 0x32534345)
    #   cbKey   (LE u32 = 32)
    #   X       (32 big-endian)
    #   Y       (32 big-endian)
    #   d       (32 big-endian, the private scalar)
    priv_d = priv.private_numbers().private_value
    ecc_blob = (
        (0x32534345).to_bytes(4, "little") + (32).to_bytes(4, "little")
        + pub_numbers.x.to_bytes(32, "big")
        + pub_numbers.y.to_bytes(32, "big")
        + priv_d.to_bytes(32, "big")
    )
    out = {
        # Logout rotates this non-secret generation before deleting the file.
        # It prevents an in-flight request or a crash-left cache from crossing
        # into the next Microsoft account.
        "_account_epoch": account_epoch,
        "device_id": device_id,
        "ecc_private_blob_b64": base64.b64encode(ecc_blob).decode(),
        "device_token": device_token,
        "device_token_expiry": j.get("NotAfter", ""),
        "user_token": user_token,
        "user_token_expiry": user_token_expiry,
        "xbl_token": xbl_token,
        "xbl_token_expiry": xbl_expiry,
        "xbl_xuid": xbl_claims.get("xid"),
        "xbl_gamertag": xbl_claims.get("gtg"),
        "xbl_age_group": xbl_claims.get("agg"),
        "xbl_uhs": xbl_claims.get("uhs"),
        "sisu_rp": sisu_rp,
        "sisu_token": sisu_token,
        "sisu_uhs": sisu_uhs,
        "sisu_expiry": sisu_expiry,
        "mp_rp": mp_rp,
        "mp_token": mp_token,
        "mp_uhs": mp_uhs,
        "mp_expiry": mp_expiry,
        "realms_rp": realms_rp,
        "realms_token": realms_token,
        "realms_uhs": realms_uhs,
        "realms_expiry": realms_expiry,
        "lic_rp": lic_rp,
        "lic_token": lic_token,
        "lic_uhs": lic_uhs,
        "lic_expiry": lic_expiry,
        "obtained": int(time.time()),
    }
    out.update(achievements_fields)
    out.update(event_ticket_fields)
    # Modern gamertag components are optional SISU claims.  Keep them
    # separate because GDK callers provide component-specific buffer sizes;
    # returning the classic tag for ModernSuffix can fail XblContext setup.
    out.update(_xbl_gamertag_claims(xbl_claims))
    # Optional for backwards compatibility: old, otherwise complete caches do
    # not carry this claim and remain valid.  New caches expose it to WineGDK
    # without storing or logging the full DisplayClaims object.
    if xbl_privileges_present:
        out["xbl_privileges"] = xbl_privileges
    problems = _online_preauth_problems(out)
    if problems:
        return _fallback("xbl_preauth: incomplete online chain ("
                         + ", ".join(problems) + "); refusing to replace "
                         "device.json with a partial payload.",
                         "online-chain", "incomplete")
    if not _store_online_preauth(out_path, out,
                                 expected_epoch=account_epoch):
        return _fallback("xbl_preauth: account changed while refreshing; "
                         "refusing to store or reuse the old online payload.",
                         "account-cache", "session")
    recovered = sorted(name for name, path in minted_via.items()
                       if path == "XSTS")
    if recovered:
        # Otherwise the log reads as five failures followed by a success.
        info("Xbox Live pre-auth: SISU refused " + ", ".join(recovered)
             + "; minted the same audiences through XSTS instead.")
    bits = ["device"]
    if user_token: bits.append("user")
    if xbl_token: bits.append("XBL")
    if achievements_fields: bits.append("XSTS-achievements")
    if sisu_token: bits.append(minted_via.get("playfab", "SISU") + "-pf")
    if mp_token: bits.append(minted_via.get("multiplayer", "SISU") + "-mp")
    if realms_token: bits.append(minted_via.get("realms", "SISU") + "-realms")
    if lic_token: bits.append(minted_via.get("licensing", "SISU") + "-lic")
    if event_ticket_fields: bits.append("Windows-title-event-tickets")
    ok(f"Xbox Live pre-auth: {', '.join(bits)}")
    _clear_xbl_preauth_diagnostic()
    return True


