from __future__ import annotations

import argparse
import json
import os
import re
import smtplib
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union
from urllib.parse import urljoin, urlparse

import httpx
from playwright.sync_api import (
    BrowserContext,
    Frame,
    Locator,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

DEFAULT_BASE_URL = "https://lms.iiitkottayam.ac.in"
DEFAULT_JOIN_TEXT = "Join online class"
DEFAULT_AUDIO_MODE = "listen-only"
DEFAULT_STORAGE_STATE_PATH = "backend/.lms_storage_state.json"
DEFAULT_LOGIN_PATH = "/login/index.php"
DEFAULT_ATTENDANCE_KEYWORDS = (
    "attendance",
    "roll call",
    "present",
    "respond",
    "yes mam",
    "yes maam",
    "yes sir",
)
DEFAULT_ATTENDANCE_RESPONSE = "Present sir"
DEFAULT_NOTIFY_SUBJECT_PREFIX = "[LMS Automation]"
DEFAULT_WHISPER_MODEL = "tiny"
DEFAULT_WHISPER_LANGUAGE = "en"
SearchScope = Union[Page, Frame]

USERNAME_SELECTORS = (
    "input[name='username']",
    "input#username",
    "input[type='email']",
    "input[autocomplete='username']",
)

PASSWORD_SELECTORS = (
    "input[name='password']",
    "input#password",
    "input[type='password']",
    "input[autocomplete='current-password']",
    "input[placeholder*='password' i]",
)

CHAT_INPUT_SELECTORS = (
    "textarea[placeholder*='message' i]",
    "textarea[aria-label*='message' i]",
    "textarea[data-test*='chat' i]",
    "div[contenteditable='true'][role='textbox']",
    "div[contenteditable='true'][aria-label*='message' i]",
)


@dataclass
class LMSAutomationConfig:
    base_url: str
    course_name: str = ""
    username: Optional[str] = None
    password: Optional[str] = None
    course_url: Optional[str] = None
    class_url: Optional[str] = None
    join_text: str = DEFAULT_JOIN_TEXT
    audio_mode: str = DEFAULT_AUDIO_MODE
    headless: bool = True
    timeout_ms: int = 30000
    slow_mo_ms: int = 0
    debug_dir: str = "debug_artifacts"
    low_resource_mode: bool = True
    storage_state_path: str = DEFAULT_STORAGE_STATE_PATH
    cookies_file: Optional[str] = None
    force_login: bool = False
    network_check: bool = True
    network_timeout_sec: int = 8
    network_retries: int = 1
    attendance_assist: bool = False
    attendance_keywords: List[str] = field(
        default_factory=lambda: list(DEFAULT_ATTENDANCE_KEYWORDS)
    )
    attendance_auto_respond: bool = True
    attendance_response: str = DEFAULT_ATTENDANCE_RESPONSE
    attendance_watch_minutes: int = 45
    attendance_poll_sec: int = 15
    attendance_cooldown_sec: int = 180
    whisper_assist: bool = False
    whisper_model: str = DEFAULT_WHISPER_MODEL
    whisper_language: str = DEFAULT_WHISPER_LANGUAGE
    whisper_audio_source: str = "loopback"
    whisper_chunk_sec: int = 8
    whisper_sample_rate: int = 16000
    whisper_min_peak: float = 0.003
    whisper_device: str = "auto"
    whisper_compute_type: str = "int8"
    whisper_notify_only: bool = True
    notify_desktop: bool = True
    notify_email_to: Optional[str] = None
    notify_subject_prefix: str = DEFAULT_NOTIFY_SUBJECT_PREFIX
    smtp_host: Optional[str] = None
    smtp_port: int = 587
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from: Optional[str] = None
    smtp_starttls: bool = True
    smtp_ssl: bool = False


def _parse_bool(value: Optional[str], default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _parse_int(value: Optional[str], default: int) -> int:
    if value is None or not value.strip():
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _parse_float(value: Optional[str], default: float) -> float:
    if value is None or not value.strip():
        return default
    try:
        return float(value.strip())
    except ValueError:
        return default


def _parse_csv(value: Optional[str], default: Sequence[str]) -> List[str]:
    if value is None or not value.strip():
        return list(default)
    parts = [item.strip() for item in value.split(",")]
    return [item for item in parts if item]


def _normalize_audio_mode(mode: str) -> str:
    normalized = (mode or DEFAULT_AUDIO_MODE).strip().lower().replace("_", "-")
    alias_map = {
        "listen": "listen-only",
        "listenonly": "listen-only",
        "listen only": "listen-only",
        "mic": "microphone",
        "audio": "microphone",
        "off": "none",
        "skip": "none",
    }
    normalized = alias_map.get(normalized, normalized)
    if normalized not in {"listen-only", "microphone", "none"}:
        return DEFAULT_AUDIO_MODE
    return normalized


def _clean_str(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def config_from_env() -> LMSAutomationConfig:
    return LMSAutomationConfig(
        base_url=os.getenv("LMS_BASE_URL", DEFAULT_BASE_URL).strip(),
        course_name=os.getenv("LMS_COURSE_NAME", "").strip(),
        username=_clean_str(os.getenv("LMS_USERNAME")),
        password=_clean_str(os.getenv("LMS_PASSWORD")),
        course_url=_clean_str(os.getenv("LMS_COURSE_URL")),
        class_url=_clean_str(os.getenv("LMS_CLASS_URL")),
        join_text=os.getenv("LMS_JOIN_TEXT", DEFAULT_JOIN_TEXT).strip() or DEFAULT_JOIN_TEXT,
        audio_mode=_normalize_audio_mode(os.getenv("LMS_AUDIO_MODE", DEFAULT_AUDIO_MODE)),
        headless=_parse_bool(os.getenv("LMS_HEADLESS"), True),
        timeout_ms=_parse_int(os.getenv("LMS_TIMEOUT_MS"), 30000),
        slow_mo_ms=_parse_int(os.getenv("LMS_SLOW_MO_MS"), 0),
        debug_dir=os.getenv("LMS_DEBUG_DIR", "debug_artifacts").strip() or "debug_artifacts",
        low_resource_mode=_parse_bool(os.getenv("LMS_LOW_RESOURCE_MODE"), True),
        storage_state_path=os.getenv("LMS_STORAGE_STATE_PATH", DEFAULT_STORAGE_STATE_PATH).strip()
        or DEFAULT_STORAGE_STATE_PATH,
        cookies_file=_clean_str(os.getenv("LMS_COOKIES_FILE")),
        force_login=_parse_bool(os.getenv("LMS_FORCE_LOGIN"), False),
        network_check=_parse_bool(os.getenv("LMS_NETWORK_CHECK"), True),
        network_timeout_sec=_parse_int(os.getenv("LMS_NETWORK_TIMEOUT_SEC"), 8),
        network_retries=_parse_int(os.getenv("LMS_NETWORK_RETRIES"), 1),
        attendance_assist=_parse_bool(os.getenv("LMS_ATTENDANCE_ASSIST"), False),
        attendance_keywords=_parse_csv(
            os.getenv("LMS_ATTENDANCE_KEYWORDS"), DEFAULT_ATTENDANCE_KEYWORDS
        ),
        attendance_auto_respond=_parse_bool(os.getenv("LMS_ATTENDANCE_AUTO_RESPOND"), True),
        attendance_response=(
            os.getenv("LMS_ATTENDANCE_RESPONSE", DEFAULT_ATTENDANCE_RESPONSE).strip()
            or DEFAULT_ATTENDANCE_RESPONSE
        ),
        attendance_watch_minutes=_parse_int(os.getenv("LMS_ATTENDANCE_WATCH_MIN"), 45),
        attendance_poll_sec=_parse_int(os.getenv("LMS_ATTENDANCE_POLL_SEC"), 15),
        attendance_cooldown_sec=_parse_int(os.getenv("LMS_ATTENDANCE_COOLDOWN_SEC"), 180),
        whisper_assist=_parse_bool(os.getenv("LMS_WHISPER_ASSIST"), False),
        whisper_model=(
            os.getenv("LMS_WHISPER_MODEL", DEFAULT_WHISPER_MODEL).strip()
            or DEFAULT_WHISPER_MODEL
        ),
        whisper_language=(
            os.getenv("LMS_WHISPER_LANGUAGE", DEFAULT_WHISPER_LANGUAGE).strip()
            or DEFAULT_WHISPER_LANGUAGE
        ),
        whisper_audio_source=(
            os.getenv("LMS_WHISPER_AUDIO_SOURCE", "loopback").strip()
            or "loopback"
        ),
        whisper_chunk_sec=_parse_int(os.getenv("LMS_WHISPER_CHUNK_SEC"), 8),
        whisper_sample_rate=_parse_int(os.getenv("LMS_WHISPER_SAMPLE_RATE"), 16000),
        whisper_min_peak=_parse_float(os.getenv("LMS_WHISPER_MIN_PEAK"), 0.003),
        whisper_device=(os.getenv("LMS_WHISPER_DEVICE", "auto").strip() or "auto"),
        whisper_compute_type=(
            os.getenv("LMS_WHISPER_COMPUTE_TYPE", "int8").strip() or "int8"
        ),
        whisper_notify_only=_parse_bool(os.getenv("LMS_WHISPER_NOTIFY_ONLY"), True),
        notify_desktop=_parse_bool(os.getenv("LMS_NOTIFY_DESKTOP"), True),
        notify_email_to=_clean_str(os.getenv("LMS_NOTIFY_EMAIL_TO")),
        notify_subject_prefix=(
            os.getenv("LMS_NOTIFY_SUBJECT_PREFIX", DEFAULT_NOTIFY_SUBJECT_PREFIX).strip()
            or DEFAULT_NOTIFY_SUBJECT_PREFIX
        ),
        smtp_host=_clean_str(os.getenv("LMS_SMTP_HOST")),
        smtp_port=_parse_int(os.getenv("LMS_SMTP_PORT"), 587),
        smtp_username=_clean_str(os.getenv("LMS_SMTP_USERNAME")),
        smtp_password=_clean_str(os.getenv("LMS_SMTP_PASSWORD")),
        smtp_from=_clean_str(os.getenv("LMS_SMTP_FROM")),
        smtp_starttls=_parse_bool(os.getenv("LMS_SMTP_STARTTLS"), True),
        smtp_ssl=_parse_bool(os.getenv("LMS_SMTP_SSL"), False),
    )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_debug_dir(path: str) -> Path:
    directory = Path(path)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _save_screenshot(page: Page, debug_dir: str, label: str) -> str:
    directory = _ensure_debug_dir(debug_dir)
    safe_label = re.sub(r"[^a-zA-Z0-9_-]+", "_", label).strip("_") or "shot"
    filename = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}_{safe_label}.png"
    out_path = directory / filename
    try:
        page.screenshot(path=str(out_path), full_page=True)
        return str(out_path)
    except Exception:
        return ""


def _normalized_url(url: str) -> str:
    return (url or "").strip().rstrip("/")


def _is_visible(locator: Locator, timeout_ms: int = 1200) -> bool:
    try:
        locator.wait_for(state="visible", timeout=timeout_ms)
        return True
    except PlaywrightTimeoutError:
        return False
    except Exception:
        return False


def _first_visible(
    page: Page,
    selectors: Sequence[str],
    timeout_ms: int = 2000,
) -> Optional[Locator]:
    selector_timeout = max(200, min(timeout_ms, 900))
    for selector in selectors:
        locator = page.locator(selector).first
        if _is_visible(locator, timeout_ms=selector_timeout):
            return locator
    return None


def _wait_for_settle(page: Page, timeout_ms: int) -> None:
    try:
        page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
    except PlaywrightTimeoutError:
        pass


def _build_probe_targets(config: LMSAutomationConfig) -> List[str]:
    targets = [config.base_url]
    if config.class_url:
        targets.append(config.class_url)
    elif config.course_url:
        targets.append(config.course_url)
    unique = []
    seen = set()
    for url in targets:
        key = (url or "").strip()
        if key and key not in seen:
            unique.append(key)
            seen.add(key)
    return unique


def _probe_url(url: str, timeout_sec: int, retries: int) -> Dict[str, Any]:
    attempts: List[Dict[str, Any]] = []
    timeout = max(2, timeout_sec)
    retry_count = max(0, retries)
    with httpx.Client(
        follow_redirects=True,
        verify=False,
        timeout=timeout,
    ) as client:
        for _ in range(retry_count + 1):
            started = time.monotonic()
            try:
                response = client.get(url)
                latency_ms = int((time.monotonic() - started) * 1000)
                attempts.append(
                    {
                        "ok": response.status_code < 500,
                        "status_code": response.status_code,
                        "latency_ms": latency_ms,
                        "error": None,
                    }
                )
                if response.status_code < 500:
                    break
            except httpx.ConnectTimeout:
                attempts.append(
                    {
                        "ok": False,
                        "status_code": None,
                        "latency_ms": int((time.monotonic() - started) * 1000),
                        "error": "connect_timeout",
                    }
                )
            except httpx.ReadTimeout:
                attempts.append(
                    {
                        "ok": False,
                        "status_code": None,
                        "latency_ms": int((time.monotonic() - started) * 1000),
                        "error": "read_timeout",
                    }
                )
            except httpx.ConnectError as exc:
                message = str(exc).lower()
                label = "connect_error"
                if "name or service not known" in message or "nodename nor servname provided" in message:
                    label = "dns_error"
                attempts.append(
                    {
                        "ok": False,
                        "status_code": None,
                        "latency_ms": int((time.monotonic() - started) * 1000),
                        "error": label,
                    }
                )
            except Exception as exc:
                attempts.append(
                    {
                        "ok": False,
                        "status_code": None,
                        "latency_ms": int((time.monotonic() - started) * 1000),
                        "error": f"unknown:{type(exc).__name__}",
                    }
                )

    best = attempts[-1] if attempts else {"ok": False, "status_code": None, "latency_ms": None, "error": "no_attempt"}
    return {
        "url": url,
        "ok": best["ok"],
        "status_code": best["status_code"],
        "latency_ms": best["latency_ms"],
        "error": best["error"],
        "attempts": attempts,
    }


def run_network_diagnostics(config: LMSAutomationConfig) -> Dict[str, Any]:
    targets = _build_probe_targets(config)
    checks = [
        _probe_url(url, timeout_sec=config.network_timeout_sec, retries=config.network_retries)
        for url in targets
    ]
    reachable_count = sum(1 for item in checks if item.get("ok"))
    return {
        "enabled": True,
        "targets": targets,
        "reachable_count": reachable_count,
        "checks": checks,
    }


def _network_error_hint(exc: Exception) -> Optional[str]:
    text = str(exc).lower()
    hints = {
        "net::err_internet_disconnected": "No internet connection detected.",
        "net::err_name_not_resolved": "DNS resolution failed. Check network/VPN.",
        "net::err_timed_out": "Network timeout while loading LMS/BBB page.",
        "connecttimeout": "Network connect timeout.",
        "readtimeout": "Network read timeout.",
        "dns_error": "DNS error while reaching LMS URL.",
    }
    for token, hint in hints.items():
        if token in text:
            return hint
    return None

    try:
        page.wait_for_load_state("networkidle", timeout=timeout_ms)
    except PlaywrightTimeoutError:
        pass


def _build_text_matcher(pattern: str) -> re.Pattern[str]:
    normalized = re.escape(pattern.strip())
    normalized = normalized.replace(r"\ ", r"\s+")
    return re.compile(normalized, re.IGNORECASE)


def _click_pattern(scope: SearchScope, pattern: str, timeout_ms: int) -> bool:
    if not pattern or not pattern.strip():
        return False
    matcher = _build_text_matcher(pattern)
    candidates = [
        scope.get_by_role("link", name=matcher).first,
        scope.get_by_role("button", name=matcher).first,
        scope.get_by_text(matcher).first,
    ]

    for locator in candidates:
        if not _is_visible(locator, timeout_ms=450):
            continue
        try:
            locator.click(timeout=timeout_ms)
            return True
        except Exception:
            try:
                locator.click(timeout=min(timeout_ms, 1500), force=True)
                return True
            except Exception:
                continue
    return False


def _click_any_pattern(scope: SearchScope, patterns: Sequence[str], timeout_ms: int) -> Optional[str]:
    for pattern in patterns:
        if not pattern or not pattern.strip():
            continue
        if _click_pattern(scope, pattern, timeout_ms):
            return pattern
    return None


def _click_any_pattern_in_page_and_frames(
    page: Page,
    patterns: Sequence[str],
    timeout_ms: int,
) -> Optional[str]:
    selected = _click_any_pattern(page, patterns, timeout_ms)
    if selected:
        return selected
    for frame in page.frames:
        selected = _click_any_pattern(frame, patterns, timeout_ms)
        if selected:
            return selected
    return None


def _derive_login_url(base_url: str) -> str:
    normalized = base_url.strip()
    if not normalized:
        normalized = DEFAULT_BASE_URL
    return urljoin(normalized.rstrip("/") + "/", DEFAULT_LOGIN_PATH.lstrip("/"))


def _is_login_page(page: Page) -> bool:
    if DEFAULT_LOGIN_PATH in page.url:
        return True
    try:
        has_user = page.locator("input#username, input[name='username']").count() > 0
        has_pass = page.locator("input#password, input[name='password'], input[type='password']").count() > 0
        has_login_btn = page.locator("#loginbtn, form#login button[type='submit'], form#login input[type='submit']").count() > 0
        return (has_user and has_pass) or (has_user and has_login_btn)
    except Exception:
        return False


def _click_login_submit(page: Page, timeout_ms: int) -> bool:
    selectors = (
        "button#loginbtn",
        "input#loginbtn",
        "button[type='submit']",
        "input[type='submit']",
    )
    for selector in selectors:
        locator = page.locator(selector).first
        if not _is_visible(locator, timeout_ms=1200):
            continue
        try:
            locator.click(timeout=timeout_ms)
            return True
        except Exception:
            continue
    return False


def _attempt_login(
    page: Page,
    config: LMSAutomationConfig,
    steps: List[str],
    allow_skip_if_missing_form: bool = True,
) -> None:
    if allow_skip_if_missing_form and not _is_login_page(page):
        steps.append("Login page not detected. Skipping login form scan.")
        return

    username_field = _first_visible(page, USERNAME_SELECTORS, timeout_ms=800)
    password_field = _first_visible(page, PASSWORD_SELECTORS, timeout_ms=800)

    if username_field is None or password_field is None:
        clicked_login_link = _click_any_pattern(page, ("Log in", "Login", "Sign in"), timeout_ms=1500)
        if clicked_login_link:
            steps.append(f"Clicked '{clicked_login_link}' to open login form.")
            _wait_for_settle(page, timeout_ms=config.timeout_ms)
            username_field = _first_visible(page, USERNAME_SELECTORS, timeout_ms=1200)
            password_field = _first_visible(page, PASSWORD_SELECTORS, timeout_ms=1200)

    if username_field is None and password_field is None:
        if allow_skip_if_missing_form:
            steps.append("Login form not detected. Reusing existing LMS session.")
            return
        raise RuntimeError("Login form was expected but not detected.")

    if username_field is None or password_field is None:
        raise RuntimeError("Detected partial login form but could not find both username and password fields.")

    if not config.username or not config.password:
        raise ValueError("Login form is present but LMS_USERNAME/LMS_PASSWORD were not provided.")

    username_field.fill(config.username)
    password_field.fill(config.password)
    steps.append("Filled LMS username and password.")

    if _click_login_submit(page, config.timeout_ms):
        steps.append("Submitted login form via submit button.")
    else:
        submitted_by = _click_any_pattern(page, ("Log in", "Login", "Sign in"), config.timeout_ms)
        if submitted_by:
            steps.append(f"Submitted login form via '{submitted_by}'.")
        else:
            password_field.press("Enter")
            steps.append("Submitted login form via Enter key.")

    _wait_for_settle(page, timeout_ms=config.timeout_ms)


def _open_course_card(page: Page, config: LMSAutomationConfig, steps: List[str]) -> None:
    course_name = config.course_name.strip()
    if not course_name:
        raise ValueError("Missing course target. Provide course_name, course_url, or class_url.")

    if not _click_pattern(page, course_name, config.timeout_ms):
        raise RuntimeError(
            f"Could not find course card/link matching '{course_name}'. Use exact visible text from LMS."
        )
    steps.append(f"Opened course card matching '{course_name}'.")
    _wait_for_settle(page, timeout_ms=config.timeout_ms)


def _open_url_with_login_retry(
    page: Page,
    url: str,
    config: LMSAutomationConfig,
    steps: List[str],
    label: str,
) -> None:
    page.goto(url, timeout=config.timeout_ms, wait_until="domcontentloaded")
    steps.append(f"Opened {label} URL: {url}")
    _wait_for_settle(page, timeout_ms=config.timeout_ms)

    if _is_login_page(page):
        if not (config.username and config.password):
            raise RuntimeError(
                f"Saved LMS session appears expired while opening {label}. "
                "Provide username/password once to refresh cookies."
            )
        steps.append(f"Reached login page while opening {label}. Attempting login.")
        _attempt_login(page, config, steps, allow_skip_if_missing_form=False)
        _wait_for_settle(page, timeout_ms=config.timeout_ms)

        if _is_login_page(page):
            raise RuntimeError(
                "Login failed after credential submission. Verify username/password "
                "or check if LMS requires manual CAPTCHA/2FA."
            )

        page.goto(url, timeout=config.timeout_ms, wait_until="domcontentloaded")
        steps.append(f"Re-opened {label} URL after login.")
        _wait_for_settle(page, timeout_ms=config.timeout_ms)

        if _is_login_page(page):
            raise RuntimeError(
                f"Still redirected to login while opening {label}. "
                "Credentials may be invalid or access is restricted."
            )


def _open_class_activity(page: Page, config: LMSAutomationConfig, steps: List[str]) -> None:
    if config.class_url:
        _open_url_with_login_retry(page, config.class_url, config, steps, "class activity")
        return

    activity_link = page.locator("a[href*='mod/bigbluebuttonbn/view.php']").first
    if _is_visible(activity_link, timeout_ms=1500):
        activity_link.click(timeout=config.timeout_ms)
        steps.append("Opened BigBlueButton activity link from course page.")
        _wait_for_settle(page, timeout_ms=config.timeout_ms)
        return

    used_pattern = _click_any_pattern(
        page,
        (
            config.join_text,
            DEFAULT_JOIN_TEXT,
            "Join online class",
            "Online class",
            "BigBlueButton",
        ),
        config.timeout_ms,
    )
    if not used_pattern:
        raise RuntimeError(
            "Could not find class activity link in the course page. Provide LMS_CLASS_URL directly."
        )

    steps.append(f"Opened class activity using text match '{used_pattern}'.")
    _wait_for_settle(page, timeout_ms=config.timeout_ms)


def _is_bbb_client_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return False

    host = (parsed.netloc or "").lower()
    path = (parsed.path or "").lower()
    full = url.lower()

    if "ocsmtech.iiitkottayam.ac.in" in host:
        return True
    if "/html5client/" in path:
        return True
    if "/mod/bigbluebuttonbn/bbb_view.php" in path:
        return True
    if "/mod/bigbluebuttonbn/" in path:
        return False
    if "sessiontoken=" in full and "html5client" in full:
        return True
    return False


def _page_has_bbb_client(page: Page) -> bool:
    if _is_bbb_client_url(page.url):
        return True
    for frame in page.frames:
        if _is_bbb_client_url(frame.url):
            return True
    for src in _extract_iframe_sources(page):
        if _is_bbb_client_url(src):
            return True
    return False


def _extract_candidate_join_urls(page: Page) -> List[str]:
    patterns = ("html5client", "sessiontoken", "bigbluebutton", "join")
    found: List[str] = []
    seen = set()
    links = page.locator("a[href]")
    try:
        count = min(links.count(), 200)
    except Exception:
        count = 0

    for idx in range(count):
        link = links.nth(idx)
        try:
            href = (link.get_attribute("href") or "").strip()
            if not href or href.lower().startswith("javascript:"):
                continue
            full = urljoin(page.url, href)
            lower = full.lower()
            if any(token in lower for token in patterns) and full not in seen:
                found.append(full)
                seen.add(full)
        except Exception:
            continue
    return found


def _extract_iframe_sources(page: Page) -> List[str]:
    sources: List[str] = []
    iframes = page.locator("iframe[src]")
    try:
        count = min(iframes.count(), 80)
    except Exception:
        return sources

    for idx in range(count):
        try:
            src = (iframes.nth(idx).get_attribute("src") or "").strip()
            if not src:
                continue
            sources.append(urljoin(page.url, src))
        except Exception:
            continue
    return sources


def _click_join_session_form_controls(page: Page, timeout_ms: int) -> bool:
    selectors = (
        "input[value='Join session']",
        "input[value*='Join session' i]",
        "button[name='join']",
        "button[id*='join' i]",
        "input[type='submit'][value*='Join' i]",
        "button[type='submit']",
        "form[action*='bbb_view'] input[type='submit']",
        "form[action*='bigbluebutton'] input[type='submit']",
    )
    for selector in selectors:
        locator = page.locator(selector).first
        if not _is_visible(locator, timeout_ms=450):
            continue
        try:
            locator.click(timeout=timeout_ms)
            return True
        except Exception:
            try:
                locator.click(timeout=min(timeout_ms, 1500), force=True)
                return True
            except Exception:
                continue
    return False


def _find_bbb_page(context: BrowserContext, fallback_page: Page) -> Page:
    for candidate in reversed(context.pages):
        if _is_bbb_client_url(candidate.url):
            return candidate
    return fallback_page


def _join_session(
    page: Page,
    context: BrowserContext,
    config: LMSAutomationConfig,
    steps: List[str],
) -> Page:
    if _click_join_session_form_controls(page, timeout_ms=min(config.timeout_ms, 2200)):
        steps.append("Pre-clicked visible BBB join form control.")

    join_candidates = [
        config.join_text,
        "Join session",
        "Join meeting",
        "Join now",
        "Start session",
        "Join",
        "Open session",
        DEFAULT_JOIN_TEXT,
    ]

    pages_before = len(context.pages)
    used_label = _click_any_pattern_in_page_and_frames(
        page,
        join_candidates,
        timeout_ms=min(config.timeout_ms, 3000),
    )
    clicked_form_control = False
    if not used_label:
        clicked_form_control = _click_join_session_form_controls(
            page,
            timeout_ms=min(config.timeout_ms, 3000),
        )
        if clicked_form_control:
            steps.append("Clicked Join session using form/input control selector.")

    if not used_label:
        used_label = _click_any_pattern(
            page,
            ("Open", "Launch", "Enter", "Start"),
            timeout_ms=min(config.timeout_ms, 2500),
        )
        if used_label:
            steps.append(f"Fallback clicked generic session action '{used_label}'.")
        elif not clicked_form_control:
            raise RuntimeError(
                "Could not find session join button. Set LMS_JOIN_TEXT to exact label on class page."
            )

    if used_label:
        steps.append(f"Clicked join control matching '{used_label}'.")

    join_wait_sec = max(12, min(25, int(config.timeout_ms / 1000) + 4))
    deadline = time.monotonic() + join_wait_sec
    joined_page = page
    secondary_attempted = False
    direct_url_attempted = False
    while time.monotonic() < deadline:
        if len(context.pages) > pages_before:
            joined_page = context.pages[-1]
            break
        joined_page = _find_bbb_page(context, page)
        if _page_has_bbb_client(joined_page):
            break

        elapsed = join_wait_sec - max(0, int(deadline - time.monotonic()))
        if not secondary_attempted and elapsed >= max(3, join_wait_sec // 5):
            secondary = _click_any_pattern_in_page_and_frames(
                page,
                ("Join now", "Start", "Continue", "Launch session", "Launch", "Open"),
                timeout_ms=1800,
            )
            if secondary:
                steps.append(f"Clicked secondary join prompt '{secondary}'.")
            secondary_attempted = True

        if not direct_url_attempted and elapsed >= max(6, join_wait_sec // 3):
            candidate_urls = _extract_candidate_join_urls(page)
            if candidate_urls:
                first_url = candidate_urls[0]
                steps.append(f"Trying direct join URL candidate: {first_url}")
                page.goto(first_url, timeout=config.timeout_ms, wait_until="domcontentloaded")
                _wait_for_settle(page, timeout_ms=min(config.timeout_ms, 6000))
                joined_page = _find_bbb_page(context, page)
            direct_url_attempted = True

        page.wait_for_timeout(500)

    joined_page = _find_bbb_page(context, joined_page)
    joined_page.bring_to_front()
    _wait_for_settle(joined_page, timeout_ms=min(config.timeout_ms, 8000))

    if _page_has_bbb_client(joined_page):
        if joined_page is page:
            steps.append("Join flow stayed in the same tab.")
        else:
            steps.append("Join flow opened in a new tab.")
        return joined_page

    raise RuntimeError(
        "Join click was attempted, but BigBlueButton client did not open. "
        "Try setting LMS_JOIN_TEXT to exact button text or check if class is not active yet."
    )


def _select_audio_mode(page: Page, config: LMSAutomationConfig, steps: List[str]) -> None:
    mode = _normalize_audio_mode(config.audio_mode)
    if mode == "none":
        steps.append("Audio join selection skipped (audio_mode=none).")
        return

    options = (
        ("Microphone", "Join with microphone", "Use microphone")
        if mode == "microphone"
        else ("Listen only", "Listen Only", "Listen")
    )

    deadline = time.monotonic() + 40
    selected = None
    while time.monotonic() < deadline:
        selected = _click_any_pattern_in_page_and_frames(page, options, timeout_ms=1500)
        if selected:
            break
        page.wait_for_timeout(600)

    if not selected:
        steps.append(f"Audio chooser not detected in time. Continuing without explicit '{mode}' selection.")
        return

    steps.append(f"Selected audio mode via '{selected}'.")
    page.wait_for_timeout(1000)

    if mode == "microphone":
        confirm = _click_any_pattern_in_page_and_frames(
            page,
            ("Yes", "I hear myself", "Allow", "Continue"),
            timeout_ms=2000,
        )
        if confirm:
            steps.append(f"Handled microphone prompt with '{confirm}'.")


def _safe_body_text(page: Page) -> str:
    try:
        return page.inner_text("body", timeout=3000).lower()
    except Exception:
        return ""


def _collect_watch_text(page: Page) -> str:
    selectors = (
        "[data-test*='chat' i]",
        "[class*='chat' i]",
        "[role='log']",
        "[aria-live='polite']",
        "[aria-live='assertive']",
    )
    chunks: List[str] = []
    seen = set()
    for selector in selectors:
        locator = page.locator(selector).first
        if not _is_visible(locator, timeout_ms=450):
            continue
        try:
            text = (locator.inner_text(timeout=1200) or "").strip().lower()
        except Exception:
            continue
        if text and text not in seen:
            chunks.append(text)
            seen.add(text)

    if chunks:
        merged = "\n".join(chunks)
        if len(merged) >= 120:
            return merged

    return _safe_body_text(page)


def _pick_audio_input_device(sd_module: Any, desired_source: str) -> Tuple[Optional[int], str]:
    desired = (desired_source or "default").strip().lower()
    if not desired or desired == "default":
        return None, "default"

    devices = sd_module.query_devices()
    input_candidates: List[Tuple[int, dict]] = []
    for idx, meta in enumerate(devices):
        try:
            if int(meta.get("max_input_channels", 0)) > 0:
                input_candidates.append((idx, meta))
        except Exception:
            continue

    numeric_prefix = re.match(r"^\s*(\d+)\s*[:\-].*$", desired_source or "")
    if desired.isdigit() or numeric_prefix:
        device_idx = int(desired) if desired.isdigit() else int(numeric_prefix.group(1))
        for idx, meta in input_candidates:
            if idx == device_idx:
                return idx, str(meta.get("name", f"device-{idx}"))
        raise RuntimeError(f"Audio input device index '{device_idx}' is not valid.")

    if desired in {"loopback", "system", "speaker", "output", "auto-loopback"}:
        terms = [
            "loopback",
            "monitor",
            "stereo mix",
            "what u hear",
            "blackhole",
            "vb-audio",
            "voicemeeter",
        ]
    else:
        terms = [desired]

    for idx, meta in input_candidates:
        name = str(meta.get("name", ""))
        lowered = name.lower()
        if any(term in lowered for term in terms):
            return idx, name

    if desired in {"loopback", "system", "speaker", "output", "auto-loopback"}:
        raise RuntimeError(
            "Could not find a loopback-capable input device. "
            "Use LMS_WHISPER_AUDIO_SOURCE with an explicit device name/index."
        )
    raise RuntimeError(f"Audio input device matching '{desired_source}' was not found.")


def _is_loopback_like_device_name(name: str) -> bool:
    lowered = (name or "").strip().lower()
    if not lowered:
        return False
    tokens = (
        "loopback",
        "monitor",
        "stereo mix",
        "what u hear",
        "blackhole",
        "vb-audio",
        "voicemeeter",
        "cable output",
    )
    return any(token in lowered for token in tokens)


def list_audio_input_devices() -> Dict[str, Any]:
    try:
        import sounddevice as sd  # type: ignore
    except Exception as exc:
        return {
            "ok": False,
            "error": f"sounddevice unavailable ({type(exc).__name__}: {exc})",
            "devices": [],
            "recommended_loopback": None,
        }

    try:
        raw_devices = sd.query_devices()
    except Exception as exc:
        return {
            "ok": False,
            "error": f"failed to query audio devices ({type(exc).__name__}: {exc})",
            "devices": [],
            "recommended_loopback": None,
        }

    default_input_idx = None
    try:
        default_value = sd.default.device
        if isinstance(default_value, (tuple, list)) and len(default_value) >= 1:
            default_input_idx = int(default_value[0])
        elif isinstance(default_value, int):
            default_input_idx = int(default_value)
    except Exception:
        default_input_idx = None

    devices: List[Dict[str, Any]] = []
    recommended_loopback: Optional[Dict[str, Any]] = None
    for idx, meta in enumerate(raw_devices):
        max_input = int(meta.get("max_input_channels", 0))
        if max_input <= 0:
            continue
        name = str(meta.get("name", "")).strip() or f"device-{idx}"
        item = {
            "index": idx,
            "name": name,
            "max_input_channels": max_input,
            "default_samplerate": float(meta.get("default_samplerate", 0.0)),
            "is_default_input": bool(default_input_idx is not None and idx == default_input_idx),
            "likely_loopback": _is_loopback_like_device_name(name),
        }
        if item["likely_loopback"] and recommended_loopback is None:
            recommended_loopback = {"index": idx, "name": name}
        devices.append(item)

    if recommended_loopback is None and default_input_idx is not None:
        for item in devices:
            if item["index"] == default_input_idx:
                recommended_loopback = {"index": item["index"], "name": item["name"]}
                break

    return {
        "ok": True,
        "error": None,
        "devices": devices,
        "recommended_loopback": recommended_loopback,
    }


def test_audio_input_source(
    source: str = "loopback",
    *,
    duration_sec: int = 3,
    sample_rate: int = 16000,
    min_peak: float = 0.003,
) -> Dict[str, Any]:
    try:
        import sounddevice as sd  # type: ignore
        import numpy as np  # type: ignore
    except Exception as exc:
        return {
            "ok": False,
            "error": f"audio dependencies unavailable ({type(exc).__name__}: {exc})",
        }

    safe_duration = max(1, min(20, int(duration_sec)))
    safe_rate = max(8000, min(48000, int(sample_rate)))
    safe_min_peak = max(0.0, min(1.0, float(min_peak)))

    try:
        device_idx, device_name = _pick_audio_input_device(sd, source or "loopback")
    except Exception as exc:
        return {"ok": False, "error": str(exc), "source": source}

    frames = int(safe_duration * safe_rate)
    started = time.monotonic()
    try:
        chunk = sd.rec(
            frames,
            samplerate=safe_rate,
            channels=1,
            dtype="float32",
            device=device_idx,
        )
        sd.wait()
        elapsed_ms = int((time.monotonic() - started) * 1000)
    except Exception as exc:
        return {
            "ok": False,
            "error": f"recording failed ({type(exc).__name__}: {exc})",
            "source": source,
            "device": {"index": device_idx, "name": device_name},
        }

    try:
        waveform = chunk[:, 0]
    except Exception:
        waveform = chunk
    if getattr(waveform, "size", 0) == 0:
        return {
            "ok": False,
            "error": "captured audio buffer was empty",
            "source": source,
            "device": {"index": device_idx, "name": device_name},
            "duration_sec": safe_duration,
            "sample_rate": safe_rate,
        }

    peak = float(np.max(np.abs(waveform)))
    rms = float(np.sqrt(float(np.mean(np.square(waveform)))))
    signal_detected = peak >= safe_min_peak

    return {
        "ok": True,
        "error": None,
        "source": source,
        "device": {"index": device_idx, "name": device_name},
        "duration_sec": safe_duration,
        "sample_rate": safe_rate,
        "elapsed_ms": elapsed_ms,
        "peak": peak,
        "rms": rms,
        "min_peak_threshold": safe_min_peak,
        "signal_detected": signal_detected,
    }


def calibrate_audio_source_threshold(
    source: str = "loopback",
    *,
    duration_sec: int = 6,
    sample_rate: int = 16000,
) -> Dict[str, Any]:
    probe = test_audio_input_source(
        source,
        duration_sec=duration_sec,
        sample_rate=sample_rate,
        min_peak=0.0005,
    )
    if not probe.get("ok", False):
        return {
            "ok": False,
            "error": probe.get("error") or "Calibration capture failed",
            "recommended_min_peak": 0.003,
            "probe": probe,
        }

    peak = float(probe.get("peak", 0.0) or 0.0)
    rms = float(probe.get("rms", 0.0) or 0.0)

    # Heuristic calibrated to keep false triggers low but still detect human speech.
    recommended = max(0.001, min(0.08, max(rms * 2.2, peak * 0.22, 0.0015)))
    signal_detected = bool(probe.get("signal_detected", False))
    confidence = "high" if signal_detected and peak >= 0.01 else "medium" if signal_detected else "low"

    note = (
        "Signal detected. Apply this threshold for Whisper attendance cues."
        if signal_detected
        else "No strong signal detected during calibration. Play class/system audio and retry."
    )

    return {
        "ok": True,
        "error": None,
        "source": source,
        "recommended_min_peak": round(recommended, 6),
        "confidence": confidence,
        "note": note,
        "probe": probe,
    }


def _init_whisper_runtime(
    config: LMSAutomationConfig,
    steps: List[str],
    warnings: Set[str],
) -> Optional[Dict[str, Any]]:
    try:
        import sounddevice as sd  # type: ignore
    except Exception as exc:
        if "whisper_sd_missing" not in warnings:
            steps.append(
                "Whisper assist disabled: missing audio capture dependency "
                f"`sounddevice` ({type(exc).__name__})."
            )
            warnings.add("whisper_sd_missing")
        return None

    try:
        import numpy as np  # type: ignore
    except Exception as exc:
        if "whisper_np_missing" not in warnings:
            steps.append(
                "Whisper assist disabled: missing dependency `numpy` "
                f"({type(exc).__name__})."
            )
            warnings.add("whisper_np_missing")
        return None

    try:
        from faster_whisper import WhisperModel  # type: ignore
    except Exception as exc:
        if "whisper_model_missing" not in warnings:
            steps.append(
                "Whisper assist disabled: missing dependency `faster-whisper` "
                f"({type(exc).__name__})."
            )
            warnings.add("whisper_model_missing")
        return None

    compute_type = (config.whisper_compute_type or "int8").strip() or "int8"
    whisper_device = (config.whisper_device or "auto").strip().lower() or "auto"
    if whisper_device not in {"auto", "cpu", "cuda"}:
        whisper_device = "auto"

    try:
        model = WhisperModel(
            config.whisper_model or DEFAULT_WHISPER_MODEL,
            device=whisper_device,
            compute_type=compute_type,
        )
    except Exception as exc:
        if "whisper_model_load" not in warnings:
            steps.append(
                "Whisper assist disabled: model failed to load "
                f"('{config.whisper_model}', device={whisper_device}, compute={compute_type}) "
                f"({type(exc).__name__}: {exc})."
            )
            warnings.add("whisper_model_load")
        return None

    try:
        device_idx, device_name = _pick_audio_input_device(sd, config.whisper_audio_source)
    except Exception as exc:
        if "whisper_device_pick" not in warnings:
            steps.append(f"Whisper assist disabled: {exc}")
            warnings.add("whisper_device_pick")
        return None

    steps.append(
        "Whisper assist enabled. "
        f"Model='{config.whisper_model}', language='{config.whisper_language}', "
        f"input='{device_name}', chunk={max(3, config.whisper_chunk_sec)}s."
    )
    if config.whisper_notify_only:
        steps.append("Whisper detections are notify-only (no auto chat message).")

    return {
        "sd": sd,
        "np": np,
        "model": model,
        "device_idx": device_idx,
        "device_name": device_name,
    }


def _transcribe_audio_chunk_with_whisper(
    whisper_runtime: Dict[str, Any],
    config: LMSAutomationConfig,
    steps: List[str],
    warnings: Set[str],
) -> str:
    sd = whisper_runtime["sd"]
    np = whisper_runtime["np"]
    model = whisper_runtime["model"]
    device_idx = whisper_runtime["device_idx"]

    sample_rate = max(8000, config.whisper_sample_rate)
    if sample_rate != 16000:
        if "whisper_sr_forced" not in warnings:
            steps.append("Whisper audio uses 16kHz internally; forcing capture sample rate to 16000.")
            warnings.add("whisper_sr_forced")
        sample_rate = 16000
    duration_sec = max(3, min(20, config.whisper_chunk_sec))
    frames = int(sample_rate * duration_sec)

    try:
        chunk = sd.rec(
            frames,
            samplerate=sample_rate,
            channels=1,
            dtype="float32",
            device=device_idx,
        )
        sd.wait()
    except Exception as exc:
        if "whisper_recording_error" not in warnings:
            steps.append(f"Whisper recording error ({type(exc).__name__}: {exc}).")
            warnings.add("whisper_recording_error")
        return ""

    try:
        waveform = chunk[:, 0]
    except Exception:
        return ""
    if getattr(waveform, "size", 0) == 0:
        return ""

    peak = float(np.max(np.abs(waveform)))
    if peak < max(0.0, config.whisper_min_peak):
        return ""

    try:
        segments, _info = model.transcribe(
            waveform,
            language=(config.whisper_language or DEFAULT_WHISPER_LANGUAGE),
            beam_size=1,
            vad_filter=True,
            condition_on_previous_text=False,
        )
    except Exception as exc:
        if "whisper_transcribe_error" not in warnings:
            steps.append(f"Whisper transcription error ({type(exc).__name__}: {exc}).")
            warnings.add("whisper_transcribe_error")
        return ""

    parts: List[str] = []
    for segment in segments:
        text = str(getattr(segment, "text", "")).strip().lower()
        if text:
            parts.append(text)
    return " ".join(parts).strip()


def _find_keyword_in_text(text: str, keywords: Sequence[str]) -> Optional[str]:
    lowered = (text or "").lower()
    if not lowered:
        return None
    for keyword in keywords:
        token = keyword.strip().lower()
        if token and token in lowered:
            return token
    return None


def _send_desktop_notification(title: str, message: str) -> tuple[bool, Optional[str]]:
    try:
        from plyer import notification
    except Exception as exc:
        return False, f"desktop notifier unavailable ({type(exc).__name__})"

    try:
        notification.notify(
            title=title[:96],
            message=message[:240],
            app_name="LMS Automation",
            timeout=8,
        )
        return True, None
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _send_email_notification(
    config: LMSAutomationConfig,
    title: str,
    message: str,
) -> tuple[bool, Optional[str]]:
    if not config.notify_email_to:
        return False, "notify_email_to is not configured"
    if not config.smtp_host or not config.smtp_from:
        return False, "smtp_host/smtp_from not configured"

    recipients = [item.strip() for item in config.notify_email_to.split(",") if item.strip()]
    if not recipients:
        return False, "notify_email_to has no valid recipient"

    prefix = config.notify_subject_prefix.strip()
    subject = f"{prefix} {title}".strip() if prefix else title

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = config.smtp_from
    msg["To"] = ", ".join(recipients)
    msg.set_content(message)

    try:
        if config.smtp_ssl:
            with smtplib.SMTP_SSL(config.smtp_host, int(config.smtp_port), timeout=20) as server:
                if config.smtp_username:
                    server.login(config.smtp_username, config.smtp_password or "")
                server.send_message(msg)
        else:
            with smtplib.SMTP(config.smtp_host, int(config.smtp_port), timeout=20) as server:
                server.ehlo()
                if config.smtp_starttls:
                    server.starttls()
                    server.ehlo()
                if config.smtp_username:
                    server.login(config.smtp_username, config.smtp_password or "")
                server.send_message(msg)
        return True, None
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _dispatch_notifications(
    config: LMSAutomationConfig,
    title: str,
    message: str,
    steps: List[str],
    warnings: Set[str],
) -> int:
    sent = 0

    if config.notify_desktop:
        ok, err = _send_desktop_notification(title, message)
        if ok:
            sent += 1
        elif "desktop" not in warnings:
            steps.append(
                f"Desktop notifications unavailable ({err}). Install/enable 'plyer' if you want popup alerts."
            )
            warnings.add("desktop")

    if config.notify_email_to:
        ok, err = _send_email_notification(config, title, message)
        if ok:
            sent += 1
        elif "email" not in warnings:
            steps.append(f"Email notification failed ({err}).")
            warnings.add("email")

    return sent


def _ensure_chat_input(page: Page) -> Optional[Locator]:
    input_box = _first_visible(page, CHAT_INPUT_SELECTORS, timeout_ms=1000)
    if input_box is not None:
        return input_box

    _click_any_pattern(
        page,
        ("Chat", "Public chat", "Public Chat", "Open chat", "Toggle chat"),
        timeout_ms=1200,
    )
    page.wait_for_timeout(600)
    return _first_visible(page, CHAT_INPUT_SELECTORS, timeout_ms=1000)


def _send_chat_message(page: Page, message: str) -> bool:
    input_box = _ensure_chat_input(page)
    if input_box is None:
        return False

    try:
        input_box.click(timeout=1500)
        input_box.fill(message, timeout=2000)
        input_box.press("Enter")
        return True
    except Exception:
        return False


def _run_attendance_assist(
    page: Page,
    config: LMSAutomationConfig,
    steps: List[str],
    notification_warnings: Set[str],
) -> Dict[str, Any]:
    if not config.attendance_assist and not config.whisper_assist:
        return {
            "auto_responses_sent": 0,
            "notifications_sent": 0,
            "detected_keywords": [],
            "whisper_detected_keywords": [],
            "whisper_active": False,
        }

    poll_sec = max(5, config.attendance_poll_sec)
    cooldown_sec = max(30, config.attendance_cooldown_sec)
    watch_sec = max(60, config.attendance_watch_minutes * 60)
    keywords = [kw.lower() for kw in config.attendance_keywords if kw.strip()]
    response = config.attendance_response.strip() or DEFAULT_ATTENDANCE_RESPONSE

    steps.append(
        "Attendance watcher enabled. "
        f"Keywords={keywords}, watch={config.attendance_watch_minutes}min, "
        f"text={'on' if config.attendance_assist else 'off'}, "
        f"whisper={'on' if config.whisper_assist else 'off'}, "
        f"auto-respond={'on' if config.attendance_auto_respond else 'off'}."
    )

    deadline = time.monotonic() + watch_sec
    previous_text = _collect_watch_text(page) if config.attendance_assist else ""
    last_action_at = 0.0
    responses_sent = 0
    notifications_sent = 0
    detected_keywords: List[str] = []
    whisper_detected_keywords: List[str] = []

    whisper_runtime = None
    whisper_active = False
    next_audio_probe_at = 0.0
    if config.whisper_assist:
        whisper_runtime = _init_whisper_runtime(config, steps, notification_warnings)
        whisper_active = whisper_runtime is not None
        next_audio_probe_at = time.monotonic()

    while time.monotonic() < deadline:
        if page.is_closed():
            steps.append("Meeting tab closed while attendance assistant was running.")
            break

        if config.attendance_assist:
            current_text = _collect_watch_text(page)
            if current_text and current_text != previous_text:
                matched_keyword = None
                for keyword in keywords:
                    if current_text.count(keyword) > previous_text.count(keyword):
                        matched_keyword = keyword
                        break

                previous_text = current_text
                if matched_keyword and (time.monotonic() - last_action_at) >= cooldown_sec:
                    detected_keywords.append(matched_keyword)
                    notifications_sent += _dispatch_notifications(
                        config,
                        "Attendance cue detected (text)",
                        f"Detected keyword '{matched_keyword}' in class activity text.",
                        steps,
                        notification_warnings,
                    )

                    if config.attendance_auto_respond:
                        if _send_chat_message(page, response):
                            responses_sent += 1
                            last_action_at = time.monotonic()
                            steps.append(
                                f"Auto-response sent ('{response}') after text keyword '{matched_keyword}'."
                            )
                        else:
                            last_action_at = time.monotonic()
                            steps.append(
                                f"Detected text keyword '{matched_keyword}' but could not locate chat input."
                            )
                    else:
                        last_action_at = time.monotonic()
                        steps.append(
                            f"Detected text keyword '{matched_keyword}'. Auto-response disabled; notification only."
                        )

        if whisper_active and whisper_runtime and time.monotonic() >= next_audio_probe_at:
            transcript = _transcribe_audio_chunk_with_whisper(
                whisper_runtime,
                config,
                steps,
                notification_warnings,
            )
            next_audio_probe_at = time.monotonic() + max(3, config.whisper_chunk_sec)
            matched_audio_keyword = _find_keyword_in_text(transcript, keywords)
            if (
                matched_audio_keyword
                and (time.monotonic() - last_action_at) >= cooldown_sec
            ):
                whisper_detected_keywords.append(matched_audio_keyword)
                detected_keywords.append(f"audio:{matched_audio_keyword}")
                snippet = transcript[:180].replace("\n", " ").strip()
                notifications_sent += _dispatch_notifications(
                    config,
                    "Attendance cue detected (audio)",
                    f"Keyword '{matched_audio_keyword}' from audio transcript: {snippet}",
                    steps,
                    notification_warnings,
                )
                last_action_at = time.monotonic()

                if not config.whisper_notify_only and config.attendance_auto_respond:
                    if _send_chat_message(page, response):
                        responses_sent += 1
                        steps.append(
                            f"Auto-response sent ('{response}') after audio keyword '{matched_audio_keyword}'."
                        )
                    else:
                        steps.append(
                            f"Detected audio keyword '{matched_audio_keyword}' but could not locate chat input."
                        )
                else:
                    steps.append(
                        f"Detected audio keyword '{matched_audio_keyword}'. Notification sent (notify-only mode)."
                    )

        page.wait_for_timeout(poll_sec * 1000)

    steps.append(
        "Attendance watcher finished. "
        f"Auto-responses={responses_sent}, notifications={notifications_sent}, "
        f"audio-keywords={len(whisper_detected_keywords)}."
    )
    return {
        "auto_responses_sent": responses_sent,
        "notifications_sent": notifications_sent,
        "detected_keywords": detected_keywords,
        "whisper_detected_keywords": whisper_detected_keywords,
        "whisper_active": whisper_active,
    }


def _load_storage_state_path(config: LMSAutomationConfig) -> Optional[str]:
    path = config.storage_state_path.strip()
    if not path:
        return None
    state_file = Path(path)
    if state_file.exists():
        return str(state_file)
    return None


def _load_cookie_editor_cookies(cookies_file: str) -> List[dict]:
    source = Path(cookies_file)
    if not source.exists():
        raise RuntimeError(f"Cookies file not found: {source}")

    raw = json.loads(source.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("cookies"), list):
        records = raw["cookies"]
    elif isinstance(raw, list):
        records = raw
    else:
        raise RuntimeError("Unsupported cookies file format. Expected Cookie-Editor JSON array/object.")

    normalized: List[dict] = []
    for item in records:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        value = str(item.get("value", ""))
        if not name:
            continue

        cookie: dict = {"name": name, "value": value}
        domain = str(item.get("domain", "")).strip()
        path = str(item.get("path", "/")).strip() or "/"
        url = str(item.get("url", "")).strip()

        if url:
            cookie["url"] = url
        elif domain:
            cookie["domain"] = domain
            cookie["path"] = path
        else:
            continue

        if "expires" in item:
            try:
                cookie["expires"] = float(item["expires"])
            except Exception:
                pass
        elif "expirationDate" in item:
            try:
                cookie["expires"] = float(item["expirationDate"])
            except Exception:
                pass

        if "httpOnly" in item:
            cookie["httpOnly"] = bool(item["httpOnly"])
        if "secure" in item:
            cookie["secure"] = bool(item["secure"])

        same_site_raw = str(item.get("sameSite", "")).strip().lower()
        same_site_map = {"strict": "Strict", "lax": "Lax", "none": "None"}
        if same_site_raw in same_site_map:
            cookie["sameSite"] = same_site_map[same_site_raw]

        normalized.append(cookie)

    if not normalized:
        raise RuntimeError("No usable cookies found in cookies file.")
    return normalized


def _import_cookies_if_provided(context: BrowserContext, config: LMSAutomationConfig, steps: List[str]) -> None:
    if not config.cookies_file:
        return
    cookies = _load_cookie_editor_cookies(config.cookies_file)
    context.add_cookies(cookies)
    steps.append(f"Imported {len(cookies)} cookies from '{config.cookies_file}'.")


def _save_storage_state(context: BrowserContext, config: LMSAutomationConfig, steps: List[str]) -> None:
    path = config.storage_state_path.strip()
    if not path:
        return
    out_file = Path(path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    context.storage_state(path=str(out_file))
    steps.append(f"Saved browser storage state to '{out_file}'.")


def _build_launch_args(config: LMSAutomationConfig) -> List[str]:
    if not config.low_resource_mode:
        return []
    return [
        "--disable-background-networking",
        "--disable-breakpad",
        "--disable-component-update",
        "--disable-dev-shm-usage",
        "--disable-renderer-backgrounding",
        "--disable-sync",
        "--no-default-browser-check",
        "--no-first-run",
    ]


def join_online_class(config: LMSAutomationConfig) -> dict:
    steps: List[str] = []
    screenshots: List[str] = []
    network_diagnostics: Dict[str, Any] = {"enabled": False, "checks": []}
    notification_warnings: Set[str] = set()
    notifications_sent_total = 0

    if config.network_check:
        network_diagnostics = run_network_diagnostics(config)
        reachable = network_diagnostics.get("reachable_count", 0)
        target_count = len(network_diagnostics.get("targets", []))
        steps.append(f"Network preflight: {reachable}/{target_count} target(s) reachable.")
        if reachable == 0:
            notifications_sent_total += _dispatch_notifications(
                config,
                "LMS network issue",
                "All network preflight checks failed. Check internet/VPN/firewall.",
                steps,
                notification_warnings,
            )
            raise RuntimeError(
                "Network preflight failed for all targets. "
                "Check internet/VPN/firewall before retrying."
            )
    else:
        steps.append("Network preflight disabled by configuration.")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=config.headless,
            slow_mo=config.slow_mo_ms,
            args=_build_launch_args(config),
        )
        permissions = ["microphone"] if _normalize_audio_mode(config.audio_mode) == "microphone" else []
        context_kwargs = {
            "ignore_https_errors": True,
            "permissions": permissions,
            "viewport": {"width": 1366, "height": 768},
        }
        storage_state = None if config.force_login else _load_storage_state_path(config)
        if storage_state:
            context_kwargs["storage_state"] = storage_state

        context = browser.new_context(**context_kwargs)
        page = context.new_page()

        try:
            _import_cookies_if_provided(context, config, steps)
            if config.class_url:
                entry_url = config.class_url
            elif config.course_url:
                entry_url = config.course_url
            else:
                entry_url = config.base_url
            if not storage_state and (config.username and config.password) and not config.class_url and not config.course_url:
                entry_url = _derive_login_url(config.base_url)
            page.goto(entry_url, timeout=config.timeout_ms, wait_until="domcontentloaded")
            steps.append(f"Opened LMS entry URL: {entry_url}")
            if storage_state:
                steps.append(f"Loaded saved LMS session from '{storage_state}'.")
            shot = _save_screenshot(page, config.debug_dir, "landing")
            if shot:
                screenshots.append(shot)

            _attempt_login(
                page,
                config,
                steps,
                allow_skip_if_missing_form=True,
            )

            if _is_login_page(page):
                if config.username and config.password:
                    steps.append("Currently on login page. Retrying login with provided credentials.")
                    _attempt_login(page, config, steps, allow_skip_if_missing_form=False)
                else:
                    if storage_state:
                        raise RuntimeError(
                            "Saved LMS cookies/session expired. "
                            "Run once with username/password to refresh stored login state."
                        )
                    raise RuntimeError(
                        "Login is required but credentials were not provided. "
                        "Set LMS_USERNAME and LMS_PASSWORD (or pass --username/--password)."
                    )

            if _is_login_page(page):
                raise RuntimeError(
                    "Still on LMS login page after submission. "
                    "Check credentials or manual verification prompts."
                )

            shot = _save_screenshot(page, config.debug_dir, "after_login")
            if shot:
                screenshots.append(shot)

            if config.class_url:
                if _normalized_url(page.url) != _normalized_url(config.class_url):
                    _open_class_activity(page, config, steps)
                else:
                    steps.append("Already on class activity URL; skipping duplicate open.")
            else:
                if config.course_url:
                    _open_url_with_login_retry(page, config.course_url, config, steps, "course")
                else:
                    _open_course_card(page, config, steps)
                _open_class_activity(page, config, steps)

            shot = _save_screenshot(page, config.debug_dir, "class_activity")
            if shot:
                screenshots.append(shot)

            joined_page = _join_session(page, context, config, steps)
            shot = _save_screenshot(joined_page, config.debug_dir, "joined_session")
            if shot:
                screenshots.append(shot)

            _select_audio_mode(joined_page, config, steps)
            shot = _save_screenshot(joined_page, config.debug_dir, "after_audio_selection")
            if shot:
                screenshots.append(shot)

            if config.headless:
                notifications_sent_total += _dispatch_notifications(
                    config,
                    "Class joined",
                    f"Joined class successfully: {joined_page.url}",
                    steps,
                    notification_warnings,
                )

            attendance_summary = _run_attendance_assist(
                joined_page,
                config,
                steps,
                notification_warnings,
            )
            notifications_sent_total += int(attendance_summary.get("notifications_sent", 0))

            _save_storage_state(context, config, steps)

            return {
                "status": "success",
                "timestamp_utc": _utc_now_iso(),
                "base_url": config.base_url,
                "course_name": config.course_name,
                "course_url": config.course_url,
                "class_url": config.class_url,
                "audio_mode": _normalize_audio_mode(config.audio_mode),
                "attendance_assist": config.attendance_assist,
                "attendance_auto_respond": config.attendance_auto_respond,
                "attendance_auto_responses_sent": int(attendance_summary.get("auto_responses_sent", 0)),
                "attendance_notifications_sent": int(attendance_summary.get("notifications_sent", 0)),
                "attendance_detected_keywords": attendance_summary.get("detected_keywords", []),
                "whisper_assist": config.whisper_assist,
                "whisper_active": bool(attendance_summary.get("whisper_active", False)),
                "whisper_detected_keywords": attendance_summary.get("whisper_detected_keywords", []),
                "notifications_sent_total": notifications_sent_total,
                "bbb_client_detected": _page_has_bbb_client(joined_page),
                "used_saved_session": bool(storage_state),
                "final_url": joined_page.url,
                "network_diagnostics": network_diagnostics,
                "steps": steps,
                "screenshots": screenshots,
            }
        except Exception as exc:
            shot = _save_screenshot(page, config.debug_dir, "error")
            if shot:
                screenshots.append(shot)
            hint = _network_error_hint(exc)
            hint_text = f" Hint: {hint}" if hint else ""
            notifications_sent_total += _dispatch_notifications(
                config,
                "LMS automation failed",
                f"{exc}{hint_text}",
                steps,
                notification_warnings,
            )
            raise RuntimeError(
                f"{exc}{hint_text} | Saved debug screenshots: {screenshots if screenshots else 'none'}"
            ) from exc
        finally:
            context.close()
            browser.close()


def _args_to_config() -> LMSAutomationConfig:
    env_config = config_from_env()

    parser = argparse.ArgumentParser(
        description="Automate IIIT Kottayam LMS and BigBlueButton class join."
    )
    parser.add_argument("--base-url", help=f"Default: {DEFAULT_BASE_URL}")
    parser.add_argument("--course-name", help="Course card name shown on dashboard.")
    parser.add_argument("--course-url", help="Direct course URL (e.g. /course/view.php?id=494).")
    parser.add_argument(
        "--class-url",
        help="Direct class activity URL (e.g. /mod/bigbluebuttonbn/view.php?id=14908).",
    )
    parser.add_argument("--username", help="LMS username.")
    parser.add_argument("--password", help="LMS password.")
    parser.add_argument("--join-text", help=f"Default activity label: {DEFAULT_JOIN_TEXT}")
    parser.add_argument(
        "--audio-mode",
        choices=["listen-only", "microphone", "none"],
        help="Select BBB audio mode.",
    )
    parser.add_argument("--timeout-ms", type=int, help="Default: 30000")
    parser.add_argument("--slow-mo-ms", type=int, help="Default: 0")
    parser.add_argument("--debug-dir", help="Directory for debug screenshots.")
    parser.add_argument("--storage-state-path", help=f"Default: {DEFAULT_STORAGE_STATE_PATH}")
    parser.add_argument("--cookies-file", help="Cookie-Editor JSON file path for LMS cookies import.")
    parser.add_argument("--force-login", action="store_true", help="Ignore saved session and force fresh login.")
    parser.add_argument("--network-timeout-sec", type=int, help="Default: 8")
    parser.add_argument("--network-retries", type=int, help="Default: 1")

    resource_group = parser.add_mutually_exclusive_group()
    resource_group.add_argument("--low-resource", action="store_true")
    resource_group.add_argument("--no-low-resource", action="store_true")

    network_group = parser.add_mutually_exclusive_group()
    network_group.add_argument("--network-check", action="store_true")
    network_group.add_argument("--no-network-check", action="store_true")

    display_group = parser.add_mutually_exclusive_group()
    display_group.add_argument("--headless", action="store_true", help="Run headless.")
    display_group.add_argument("--headful", action="store_true", help="Run with browser UI.")

    parser.add_argument("--attendance-assist", action="store_true")
    parser.add_argument(
        "--attendance-keywords",
        help="Comma-separated keywords. Example: attendance,present,respond",
    )
    attendance_reply_group = parser.add_mutually_exclusive_group()
    attendance_reply_group.add_argument("--attendance-auto-respond", action="store_true")
    attendance_reply_group.add_argument("--no-attendance-auto-respond", action="store_true")
    parser.add_argument("--attendance-response", help=f"Default: {DEFAULT_ATTENDANCE_RESPONSE}")
    parser.add_argument("--attendance-watch-minutes", type=int, help="Default: 45")
    parser.add_argument("--attendance-poll-sec", type=int, help="Default: 15")
    parser.add_argument("--attendance-cooldown-sec", type=int, help="Default: 180")
    parser.add_argument(
        "--whisper-assist",
        action="store_true",
        help="Enable live audio keyword detection using Whisper (requires faster-whisper + sounddevice).",
    )
    parser.add_argument("--whisper-model", help=f"Default: {DEFAULT_WHISPER_MODEL}")
    parser.add_argument("--whisper-language", help=f"Default: {DEFAULT_WHISPER_LANGUAGE}")
    parser.add_argument(
        "--whisper-audio-source",
        help="Input audio device index/name. Use 'loopback' for system output loopback device.",
    )
    parser.add_argument("--whisper-chunk-sec", type=int, help="Default: 8")
    parser.add_argument("--whisper-sample-rate", type=int, help="Default: 16000")
    parser.add_argument("--whisper-min-peak", type=float, help="Default: 0.003")
    parser.add_argument("--whisper-device", help="Whisper runtime device: auto|cpu|cuda (default: auto).")
    parser.add_argument("--whisper-compute-type", help="Whisper compute type (default: int8).")
    whisper_reply_group = parser.add_mutually_exclusive_group()
    whisper_reply_group.add_argument("--whisper-notify-only", action="store_true")
    whisper_reply_group.add_argument("--whisper-allow-auto-respond", action="store_true")
    desktop_notify_group = parser.add_mutually_exclusive_group()
    desktop_notify_group.add_argument("--notify-desktop", action="store_true")
    desktop_notify_group.add_argument("--no-notify-desktop", action="store_true")
    parser.add_argument("--notify-email-to", help="Email recipients (comma-separated).")
    parser.add_argument(
        "--notify-subject-prefix",
        help=f"Email subject prefix. Default: {DEFAULT_NOTIFY_SUBJECT_PREFIX}",
    )
    parser.add_argument("--smtp-host", help="SMTP host for email notifications.")
    parser.add_argument("--smtp-port", type=int, help="SMTP port. Default: 587")
    parser.add_argument("--smtp-username", help="SMTP username.")
    parser.add_argument("--smtp-password", help="SMTP password/app password.")
    parser.add_argument("--smtp-from", help="From address for email notifications.")
    smtp_tls_group = parser.add_mutually_exclusive_group()
    smtp_tls_group.add_argument("--smtp-starttls", action="store_true")
    smtp_tls_group.add_argument("--no-smtp-starttls", action="store_true")
    smtp_ssl_group = parser.add_mutually_exclusive_group()
    smtp_ssl_group.add_argument("--smtp-ssl", action="store_true")
    smtp_ssl_group.add_argument("--no-smtp-ssl", action="store_true")

    args = parser.parse_args()

    headless = env_config.headless
    if args.headless:
        headless = True
    if args.headful:
        headless = False

    low_resource_mode = env_config.low_resource_mode
    if args.low_resource:
        low_resource_mode = True
    if args.no_low_resource:
        low_resource_mode = False

    network_check = env_config.network_check
    if args.network_check:
        network_check = True
    if args.no_network_check:
        network_check = False

    attendance_keywords = (
        _parse_csv(args.attendance_keywords, env_config.attendance_keywords)
        if args.attendance_keywords is not None
        else env_config.attendance_keywords
    )
    attendance_auto_respond = env_config.attendance_auto_respond
    if args.attendance_auto_respond:
        attendance_auto_respond = True
    if args.no_attendance_auto_respond:
        attendance_auto_respond = False

    whisper_notify_only = env_config.whisper_notify_only
    if args.whisper_notify_only:
        whisper_notify_only = True
    if args.whisper_allow_auto_respond:
        whisper_notify_only = False

    notify_desktop = env_config.notify_desktop
    if args.notify_desktop:
        notify_desktop = True
    if args.no_notify_desktop:
        notify_desktop = False

    smtp_starttls = env_config.smtp_starttls
    if args.smtp_starttls:
        smtp_starttls = True
    if args.no_smtp_starttls:
        smtp_starttls = False

    smtp_ssl = env_config.smtp_ssl
    if args.smtp_ssl:
        smtp_ssl = True
    if args.no_smtp_ssl:
        smtp_ssl = False

    return replace(
        env_config,
        base_url=(args.base_url or env_config.base_url).strip(),
        course_name=(args.course_name or env_config.course_name).strip(),
        course_url=_clean_str(args.course_url) or env_config.course_url,
        class_url=_clean_str(args.class_url) or env_config.class_url,
        username=args.username or env_config.username,
        password=args.password or env_config.password,
        join_text=(args.join_text or env_config.join_text).strip(),
        audio_mode=_normalize_audio_mode(args.audio_mode or env_config.audio_mode),
        timeout_ms=args.timeout_ms if args.timeout_ms is not None else env_config.timeout_ms,
        slow_mo_ms=args.slow_mo_ms if args.slow_mo_ms is not None else env_config.slow_mo_ms,
        debug_dir=(args.debug_dir or env_config.debug_dir).strip(),
        storage_state_path=(
            args.storage_state_path or env_config.storage_state_path
        ).strip(),
        cookies_file=_clean_str(args.cookies_file) or env_config.cookies_file,
        force_login=args.force_login or env_config.force_login,
        network_check=network_check,
        network_timeout_sec=(
            args.network_timeout_sec
            if args.network_timeout_sec is not None
            else env_config.network_timeout_sec
        ),
        network_retries=(
            args.network_retries
            if args.network_retries is not None
            else env_config.network_retries
        ),
        headless=headless,
        low_resource_mode=low_resource_mode,
        attendance_assist=args.attendance_assist or env_config.attendance_assist,
        attendance_keywords=attendance_keywords,
        attendance_auto_respond=attendance_auto_respond,
        attendance_response=(
            args.attendance_response or env_config.attendance_response
        ).strip(),
        attendance_watch_minutes=(
            args.attendance_watch_minutes
            if args.attendance_watch_minutes is not None
            else env_config.attendance_watch_minutes
        ),
        attendance_poll_sec=(
            args.attendance_poll_sec
            if args.attendance_poll_sec is not None
            else env_config.attendance_poll_sec
        ),
        attendance_cooldown_sec=(
            args.attendance_cooldown_sec
            if args.attendance_cooldown_sec is not None
            else env_config.attendance_cooldown_sec
        ),
        whisper_assist=args.whisper_assist or env_config.whisper_assist,
        whisper_model=(args.whisper_model or env_config.whisper_model).strip(),
        whisper_language=(args.whisper_language or env_config.whisper_language).strip(),
        whisper_audio_source=(
            args.whisper_audio_source or env_config.whisper_audio_source
        ).strip(),
        whisper_chunk_sec=(
            args.whisper_chunk_sec
            if args.whisper_chunk_sec is not None
            else env_config.whisper_chunk_sec
        ),
        whisper_sample_rate=(
            args.whisper_sample_rate
            if args.whisper_sample_rate is not None
            else env_config.whisper_sample_rate
        ),
        whisper_min_peak=(
            args.whisper_min_peak
            if args.whisper_min_peak is not None
            else env_config.whisper_min_peak
        ),
        whisper_device=(args.whisper_device or env_config.whisper_device).strip(),
        whisper_compute_type=(
            args.whisper_compute_type or env_config.whisper_compute_type
        ).strip(),
        whisper_notify_only=whisper_notify_only,
        notify_desktop=notify_desktop,
        notify_email_to=_clean_str(args.notify_email_to) or env_config.notify_email_to,
        notify_subject_prefix=(
            args.notify_subject_prefix or env_config.notify_subject_prefix
        ).strip(),
        smtp_host=_clean_str(args.smtp_host) or env_config.smtp_host,
        smtp_port=args.smtp_port if args.smtp_port is not None else env_config.smtp_port,
        smtp_username=args.smtp_username or env_config.smtp_username,
        smtp_password=args.smtp_password or env_config.smtp_password,
        smtp_from=_clean_str(args.smtp_from) or env_config.smtp_from,
        smtp_starttls=smtp_starttls,
        smtp_ssl=smtp_ssl,
    )


if __name__ == "__main__":
    final_config = _args_to_config()
    if not any([final_config.class_url, final_config.course_url, final_config.course_name]):
        raise SystemExit("Provide at least one target: --class-url, --course-url, or --course-name.")
    result = join_online_class(final_config)
    print(json.dumps(result, indent=2))
