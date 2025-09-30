#!/usr/bin/env python3
import os
import sys
import time
import json
import subprocess
import signal
from datetime import datetime

import msal
import requests
import configparser
from msal_extensions import PersistedTokenCache, KeychainPersistence

# ==== KONFIG ====
# Read configuration from config.local.ini located next to this script.  This file
# should contain your Azure AD app registration values and watcher settings.
config = configparser.ConfigParser()
config_path = os.path.join(os.path.dirname(__file__), 'config.local.ini')
config.read(config_path)

CLIENT_ID = config.get('azure', 'client_id', fallback='')
TENANT_ID = config.get('azure', 'tenant_id', fallback='')
AUTHORITY = f"https://login.microsoftonline.com/{TENANT_ID}"

scopes_str = config.get('azure', 'scopes', fallback='User.Read,Presence.Read.All')
SCOPES = [s.strip() for s in scopes_str.split(',') if s.strip()]

# Polling interval (seconds) for presence checks.
POLL_SECONDS = config.getint('watcher', 'poll_seconds', fallback=30)

# Path to store last known presence state.
LAST_STATE_PATH = os.path.expanduser("~/.teams_presence_laststate.json")

# File path used by KeychainPersistence as signal_location.
# This file does not contain the token data itself but is used for cross-process
# signaling by the MSAL extensions library on macOS. It must be a stable path.
CACHE_FILE = os.path.expanduser("~/.teams_presence_token.cache")

# Status values that should trigger a notification.
notify_on_str = config.get('watcher', 'notify_on', fallback='Busy')
NOTIFY_ON = {s.strip() for s in notify_on_str.split(',') if s.strip()}

# Whether to also notify when user switches to DoNotDisturb.
ALSO_NOTIFY_DND = config.getboolean('watcher', 'also_notify_dnd', fallback=True)


def build_cache() -> PersistedTokenCache:
    """
    Build a persistent token cache backed by the macOS Keychain.  This avoids
    having to re-authenticate on every script run.  The MSAL extensions
    library requires a `signal_location` parameter on macOS.  We provide
    a stable file path (CACHE_FILE) for that purpose.  The tokens are not
    stored in that file; they are securely stored in the Keychain under
    the specified service and account names.
    """
    # KeychainPersistence requires a signal_location on macOS.  Use CACHE_FILE.
    persistence = KeychainPersistence(
        signal_location=CACHE_FILE,
        service_name="com.bm1.teams_presence_watcher",
        account_name="MSALTokenCache",
    )
    return PersistedTokenCache(persistence)


def notify(title: str, message: str) -> None:
    """
    Display a native macOS notification using AppleScript.  Escapes backslashes
    and double quotes to ensure the message is passed correctly.
    """
    esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
    script = (
        f'display notification "{esc(message)}" '
        f'with title "{esc(title)}" sound name "default"'
    )
    subprocess.run(["osascript", "-e", script], check=False)


def save_json(path: str, data: dict) -> None:
    """Persist a JSON-serialisable object to disk, ignoring any errors."""
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


def load_json(path: str, default=None):
    """Load JSON from disk, returning a default value on failure."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def human_availability(avail: str) -> str:
    """
    Translate presence availability codes into German descriptions for the
    notification.  Returns the original code if it is unknown.
    """
    mapping = {
        "Available": "Verfügbar",
        "Away": "Abwesend",
        "Busy": "Beschäftigt",
        "DoNotDisturb": "Bitte nicht stören",
        "BeRightBack": "Bin gleich zurück",
        "Offline": "Offline",
        "PresenceUnknown": "Unbekannt",
    }
    return mapping.get(avail, avail or "Unbekannt")


def acquire_token(app: msal.PublicClientApplication) -> dict:
    """
    Acquire a token either silently from the cache or via the device-code flow.
    Raises SystemExit if authentication ultimately fails.
    """
    accounts = app.get_accounts()
    result = app.acquire_token_silent(SCOPES, account=accounts[0] if accounts else None)
    if result and "access_token" in result:
        return result

    # Device-code flow; prompts user via terminal to authenticate.
    flow = app.initiate_device_flow(scopes=SCOPES)
    if "user_code" not in flow:
        raise RuntimeError("Konnte keinen Device-Code-Flow starten.")
    print("\n=== Microsoft Login erforderlich ===")
    print(f"Öffne die angegebene URL und gib diesen Code ein: {flow['user_code']}")
    print(flow["message"])
    sys.stdout.flush()

    result = app.acquire_token_by_device_flow(flow)
    return result


def fetch_presence(access_token: str):
    """
    Call Microsoft Graph to fetch the current presence of the authenticated user.
    Handles throttling (HTTP 429) and token expiration (HTTP 401).
    Returns either a presence dict, "TOKEN_EXPIRED", or None if throttled.
    """
    url = "https://graph.microsoft.com/v1.0/me/presence"
    headers = {"Authorization": f"Bearer {access_token}"}
    try:
        response = requests.get(url, headers=headers, timeout=15)
    except requests.RequestException:
        return None
    if response.status_code == 429:
        # Honour the Retry-After header when throttled
        retry_after = int(response.headers.get("Retry-After", "60"))
        time.sleep(max(retry_after, POLL_SECONDS))
        return None
    if response.status_code == 401:
        return "TOKEN_EXPIRED"
    response.raise_for_status()
    return response.json()


def run_watcher():
    """Main loop: acquire token, check presence and notify on status changes."""
    cache = build_cache()
    app = msal.PublicClientApplication(
        client_id=CLIENT_ID, authority=AUTHORITY, token_cache=cache
    )

    result = acquire_token(app)
    if "access_token" not in result:
        print("Fehler beim Login:", result.get("error_description") or result)
        sys.exit(1)

    # Persist updated token cache if it changed.
    # Persist the cache to the keychain if there were changes.  msal-extensions
    # uses `persist()` rather than `save()` for PersistedTokenCache instances.
    if cache.has_state_changed:
        cache.persist()

    last_state = load_json(
        LAST_STATE_PATH, default={"availability": None, "activity": None}
    )
    last_avail = last_state.get("availability")
    last_activity = last_state.get("activity")

    print("Teams Presence Watcher läuft. Drücke Strg+C zum Beenden.")
    while True:
        presence = fetch_presence(result["access_token"])
        if presence == "TOKEN_EXPIRED" or (
            isinstance(presence, dict) and presence.get("error")
        ):
            # Re-acquire token silently or via device code when expired.
            result = acquire_token(app)
            if "access_token" not in result:
                notify(
                    "Teams-Status",
                    "Anmeldung erforderlich. Bitte Skript im Terminal neu starten.",
                )
                time.sleep(POLL_SECONDS)
                continue
            if cache.has_state_changed:
                cache.persist()
            presence = fetch_presence(result["access_token"])

        if isinstance(presence, dict) and presence.get("availability"):
            availability = presence.get("availability")
            activity = presence.get("activity")
            changed = (availability != last_avail) or (activity != last_activity)
            if changed:
                # Notify on configured statuses
                if availability in NOTIFY_ON or (
                    ALSO_NOTIFY_DND and availability == "DoNotDisturb"
                ):
                    now = datetime.now().strftime("%H:%M:%S")
                    msg = (
                        f"{human_availability(availability)} • "
                        f"Aktivität: {activity or '—'} • {now}"
                    )
                    notify("Teams-Status", msg)
                last_avail, last_activity = availability, activity
                save_json(
                    LAST_STATE_PATH,
                    {"availability": last_avail, "activity": last_activity},
                )

        time.sleep(POLL_SECONDS)


def handle_sigterm(signum, frame):
    """Handle system termination signals gracefully."""
    sys.exit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, handle_sigterm)
    try:
        run_watcher()
    except KeyboardInterrupt:
        pass