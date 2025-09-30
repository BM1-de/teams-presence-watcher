# Teams Presence Watcher for macOS

This repository contains a small Python script to monitor your Microsoft Teams presence using the [Microsoft Graph API](https://learn.microsoft.com/en-us/graph/api/resources/presence) and display native macOS notifications when your status changes to **Busy** (and optionally **Do Not Disturb**).  The script runs in the background, polling the Graph API at a configurable interval and will let you know when your availability switches to one of the configured values.

## Features

- Monitors your own Teams presence status via Microsoft Graph
- Sends a desktop notification on macOS when your availability becomes **Busy**
- Optional notification when you switch to **Do Not Disturb** (configurable)
- Reads configuration from a `config.local.ini` file so you can keep sensitive information out of the code
- Uses the device code authentication flow; no client secret is required
- Supports storing the token securely in the macOS Keychain (via `msal‑extensions`) so you only authenticate once

## Prerequisites

Before you can use the script, you need:

1. **Python 3.8 or higher** installed on macOS.
2. A **Microsoft 365 (Entra ID) account** with access to Teams.
3. An **Azure app registration** configured as a **public client**:
   - In the Azure portal, register a new app (e.g. `TeamsPresenceWatcher`).
   - Under **Authentication**, enable **public client flows** and add a desktop redirect URI (e.g. `http://localhost`).
   - Under **API permissions**, add the **delegated** permission `Presence.Read` (to read your own presence) or `Presence.Read.All` (if your tenant does not expose `Presence.Read`).  Also ensure `User.Read` is present.
   - Grant **admin consent** for the presence permission.
   - Note down your **Application (client) ID** and **Directory (tenant) ID**.

## Installation

```bash
# Clone the repository
git clone https://github.com/YOUR_USERNAME/teams-presence-watcher.git
cd teams-presence-watcher

# Create and activate a virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate

# Install Python dependencies
pip install -r requirements.txt
```

### Configuration

1. Rename `config.ini` to something like `config.local.ini` (or edit the file directly if you prefer).  Do **not** commit your secrets to a public repository.
2. Open the configuration file and enter your `client_id` and `tenant_id` under the `[azure]` section.
3. Adjust the `scopes`, `poll_seconds`, `notify_on` and `also_notify_dnd` values under the `[azure]` and `[watcher]` sections as desired.

### Running the Watcher

Launch the script with Python:

```bash
python3 teams_presence_watcher.py
```

On the first run, you will be prompted to complete a device‑code login flow.  Follow the instructions in the terminal to authenticate with your Microsoft account.  Once authenticated, the script will cache a refresh token in your macOS Keychain and run quietly until you press **Ctrl+C**.

## Autostart on macOS (optional)

If you want the watcher to run automatically when you log in, you can create a `launchd` agent.  First, make sure the script works from the terminal.  Then create a `plist` file under `~/Library/LaunchAgents`, for example:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>de.bm1.teams-presence-watcher</string>
   <key>ProgramArguments</key>
   <array>
      <string>/path/to/teams-presence-watcher/venv/bin/python</string>
      <string>/path/to//teams-presence-watcher/teams_presence_watcher.py</string>
   </array>
   <key>WorkingDirectory</key>
   <string>/path/to/teams-presence-watcher</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/tmp/teams_presence_watcher.out</string>
  <key>StandardErrorPath</key><string>/tmp/teams_presence_watcher.err</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
</dict>
</plist>
```

Replace `/path/to/teams_presence_watcher.py` with the full path to your script.  Load the agent with `launchctl load ~/Library/LaunchAgents/de.bm1.teams-presence-watcher.plist`.

## Additional Recommendations

- **`.gitignore`**: Add a `.gitignore` file to exclude files that should not be committed (such as `.venv/`, `__pycache__/`, `*.log`, and `.teams_presence_token.cache`).
- **License**: Choose and add a license file (e.g. MIT, Apache‑2.0) to clearly define how others may use and contribute to your project.
- **Requirements file**: Include a `requirements.txt` with the Python dependencies (`msal`, `msal-extensions`, `requests`).  This makes installation easier via `pip install -r requirements.txt`.
- **Security**: Do not commit your real `config.ini` with secrets; instead, provide a template and mention in the README how to create a local copy.

## Contributing

Pull requests are welcome!  Feel free to open an issue or submit a PR with improvements, bug fixes or additional features.

---

This project is provided as‑is with no warranty.  Please test thoroughly and adapt it to your own environment and compliance requirements.