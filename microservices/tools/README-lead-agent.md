# TrainerSync PC lead agent

The server on AWS is often blocked by LinkedIn and the public search engines.
This agent runs the same lead search on your Windows PC (home internet) and
sends the raw results to the server. The server checks them and saves the good
ones. The agent only searches. It never sends emails, LinkedIn messages or
connection requests.

## One-time setup

Run these in PowerShell from `microservices\services\intelligence-service`.

1. Create a Python environment and install the packages (Python 3.11 or newer):

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe -m playwright install chromium
   ```

   `run-lead-agent.ps1` uses `.venv` automatically when it exists.

2. Sign in to the dedicated LinkedIn account once (see `LINKEDIN_BOT.md`):

   ```powershell
   $env:LINKEDIN_BOT_PROFILE_PATH = (Join-Path $PWD 'linkedin-bot-profile')
   .\.venv\Scripts\python.exe -m app.linkedin_authenticate --domain "SAP" --mode trainer
   ```

   Sign in in the browser that opens and finish any check LinkedIn asks for.
   Wait for `SESSION_READY`. Without this step the agent still runs, using the
   web engines only.

3. Get the agent token on the EC2 server:

   ```bash
   docker exec ts-intelligence-service python -m app.lead_agent_token
   ```

4. Save the token on your PC, outside the repository:

   ```powershell
   Set-Content -NoNewline -Path "$env:USERPROFILE\.trainersync-lead-agent-token" -Value "<paste token>"
   ```

## Run once

From `microservices`:

```powershell
.\tools\run-lead-agent.ps1 --dry-run --domains "DevOps" --mode trainer   # search only, sends nothing
.\tools\run-lead-agent.ps1                                              # domains from the server
```

Useful options: `--mode trainer|client|both`, `--domains "A,B"`,
`--location "Pune"`, `--target 40`, `--no-account` (web engines only),
`--max-domains-per-run 4`, `--server https://meetclahan.shop`.

## Run in a loop

```powershell
.\tools\run-lead-agent.ps1 --loop --interval-minutes 60
```

The minimum interval is 30 minutes. Press Ctrl+C to stop.

## Schedule with Windows Task Scheduler

1. Open Task Scheduler and choose **Create Task**.
2. General: run only when you are logged on (the LinkedIn browser profile is yours).
3. Triggers: **Daily**, repeat every 1 hour for 1 day.
4. Actions: **Start a program**
   - Program: `powershell.exe`
   - Arguments: `-NoProfile -ExecutionPolicy Bypass -File "C:\Users\sujit\Desktop\mail\microservices\tools\run-lead-agent.ps1"`
5. Settings: **Do not start a new instance** if the task is already running.

Do not use `--loop` in a scheduled task; the schedule does the repeating.

## What the output means

```
[trainer] DevOps: found 42 (account 30, web 12) | sent 42 | saved 35 | skipped 7 | rejected 0
  LinkedIn account: ok, 30 found
  Bing: ok, 8 qualified
  DuckDuckGo: paused until 05:41 UTC
```

- **found**: leads found on this PC (LinkedIn account plus web engines).
- **sent**: rows the server received. **saved**: new leads. **skipped**: already
  saved. **rejected**: failed the server check; the top 3 reasons are shown.
- **paused until**: that engine refused a search earlier. The agent waits until
  that time before using it again (saved in `serp-engine-health.json` in the profile).
- **LinkedIn account: stopped for this run**: LinkedIn asked for sign-in or
  verification, or limited the account. Repeat step 2 of the setup.
- **kept in pending-ingest.json**: the server could not be reached. The rows are
  saved in the profile folder and sent first on the next run.

Exit codes: `0` ok, `1` other problem (for example the server was not reachable),
`2` the token is missing or wrong, `3` the agent is switched off on the server.

## Safety

- The token and the `linkedin-bot-profile` folder are credentials. Do not share
  them, email them or commit them. The profile folder is git-ignored. Keep the
  token file in your user folder, not in the repository.
- Run one agent per LinkedIn account, on one PC. Do not run it at the same
  time as the sign-in helper.
- The agent searches one domain at a time and waits 20 to 60 seconds between
  domains. It never sends emails, messages or connection requests.
