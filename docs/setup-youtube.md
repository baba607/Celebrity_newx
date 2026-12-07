# Setup — YouTube Data API v3 (Google Cloud)

Steps only — no credentials are written here. Use the Google account
**`realmenewtv92@gmail.com`** for every step below, because that is the
account Anil chose for Google Cloud / YouTube. (The Gmail connected to
Muse is a different address, `rhero4000@gmail.com` — do not mix them up.)

## 1. Create the Google Cloud project

1. Go to <https://console.cloud.google.com> and sign in as
   **`realmenewtv92@gmail.com`**.
2. **Select a project → New Project** → name it `Celebrity_newx` → Create.
3. Make sure this new project is the selected project (top bar).

## 2. Enable the YouTube Data API v3

1. **APIs & Services → Library** → search **YouTube Data API v3** → Enable.
2. Wait for it to show as enabled.

## 3. Configure the OAuth consent screen

1. **APIs & Services → OAuth consent screen** → User type **External** →
   Create.
2. App name `Celebrity_newx`, user support email `realmenewtv92@gmail.com`,
   developer contact the same address.
3. **Scopes → Add**: `https://www.googleapis.com/auth/youtube.upload`
   (and `.../auth/youtube` only if you need it — upload scope is enough).
4. **Test users**: add `realmenewtv92@gmail.com` (the YouTube channel owner).
5. Save. While the app is in **Testing** mode, only test users can use it —
   that is fine, it is your own channel. Do not publish the app unless you
   need other people to authorise it.

## 4. Create the OAuth client

1. **APIs & Services → Credentials → Create Credentials → OAuth client ID**.
2. Application type **Desktop app**, name `Celebrity_newx uploader`.
3. Download the JSON — it contains `YT_CLIENT_ID` and `YT_CLIENT_SECRET`.
   Keep that file private (never commit it).

## 5. Get a refresh token (one-time, on your own computer)

Run this once locally (it opens a browser for you to approve as
`realmenewtv92@gmail.com`):

```bash
pip install google-auth-oauthlib
python3 - <<'EOF'
from google_auth_oauthlib.flow import InstalledAppFlow
flow = InstalledAppFlow.from_client_secrets_file(
    "client_secret.json",
    scopes=["https://www.googleapis.com/auth/youtube.upload"])
creds = flow.run_local_server(port=0)
print("REFRESH TOKEN:", creds.refresh_token)
EOF
```

Approve the consent screen as `realmenewtv92@gmail.com`, choose the
`celebrity_newx` YouTube channel when asked, and copy the printed refresh
token. A refresh token does not expire on its own (Google revokes it only
if you revoke access or it is unused for 6 months in a Testing-mode app —
re-run this step if that ever happens).

## 6. Put the values in GitHub Secrets

Repo → **Settings → Secrets and variables → Actions → New repository secret**:
`YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`. See `docs/secrets.md`.

## 7. Verify (dry-run first)

Actions → **Daily news video** → **Run workflow** → the publish step
should say `YouTube: DRY-RUN would upload …`. Only then switch that step
to `--no-dry-run` for a test run and check the video appears on the
`celebrity_newx` channel as a Short.
