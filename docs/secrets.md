# GitHub Secrets — exact names (Rahasya §4, adapted to Celebrity_newx)

> ⚠️ **Never put a token, password or credential in a file, a commit, or a
> chat message.** This repo is **public** — anything committed here is visible
> to everyone. Add secrets only in:
> **GitHub → your repo → Settings → Secrets and variables → Actions →
> New repository secret.**

## Required — publishing

| Secret name | What it is | Where it comes from |
|---|---|---|
| `FB_PAGE_ID` | Facebook Page id of `Celebrity.newx` | Meta Graph API setup (`docs/setup-graph-api.md`) |
| `FB_PAGE_ACCESS_TOKEN` | **Never-expiring Page token.** Graph Explorer → user token with `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_content_publish` → exchange for long-lived user token → `me/accounts` → Page `access_token`. Verify in token debugger: Type = Page, Expires = Never. Must be generated from the FB account with **full control** of the Page. | Meta Graph API setup |
| `IG_USER_ID` | Instagram Graph API ID of `celebrity_newx` linked to the Page (`{page-id}?fields=instagram_business_account`) | Meta Graph API setup |
| `YT_CLIENT_ID` | Google OAuth client id | Google Cloud setup (`docs/setup-youtube.md`, account `realmenewtv92@gmail.com`) |
| `YT_CLIENT_SECRET` | Google OAuth client secret | Google Cloud setup |
| `YT_REFRESH_TOKEN` | YouTube OAuth refresh token (bound to its client — if regenerated, replace client id/secret from the SAME client) | Google Cloud setup |

## Script / voice / visuals (free tiers)

| Secret name | What it is |
|---|---|
| `GOOGLE_TTS_API_KEY` | Google Cloud Text-to-Speech API key (restrict to TTS API only) — TTS fallback #1, voice `hi-IN-Neural2-B` |
| `OPENROUTER_API_KEY` | openrouter.ai free key — script chain #1 |
| `NVIDIA_API_KEY` | build.nvidia.com free key — script chain #2 |
| `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` | Cloudflare Workers AI — script chain #3 |
| `GROQ_API_KEY` | groq.com free key — script chain #4 + metadata fallback |
| `AGNES_API_KEY` | platform.agnes-ai.com free key — AI images #1 (key shown only once at creation — save it immediately) |
| `PIXABAY_API_KEY` | pixabay.com free key — stock clips |
| `PEXELS_API_KEY` | pexels.com free key — stock clips (optional second source) |
| `GEMINI_API_KEY` | Optional legacy (metadata first choice); system works fully without it |

## Optional extras

| Secret name | What it is |
|---|---|
| `THREADS_USER_ID` + `THREADS_ACCESS_TOKEN` | Threads API user id and token (token lasts ~60 days — renewal reminder ~5 days before expiry) |
| `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` | Bot + channel/group id for the Telegram auto-post |

Kokoro-82M (primary TTS, voice `hm_omega`) needs **no key** — its model
files are downloaded once into the Actions cache. `KOKORO_TTS_VOICE` is a
repository **variable** (not a secret), default `hm_omega`.

## How the workflows use them

- Workflows read them as `${{ secrets.NAME }}` and pass them only as
  environment variables. They are never printed in logs.
- If a required secret is missing, the publish step logs `skipped` in
  dry-run, or **fails loudly (exit 1) and records it in `state.json`**
  in a live run — never green-wash.
- Threads/Telegram failure never fails the video.

## Rotating a token

1. Generate the new token (see the setup docs).
2. In repo Settings → Secrets, click the secret → **Update secret**.
3. Re-run the workflow manually and check the dry-run log first.

## If a token ever leaks

Revoke it immediately at the source (Meta developers dashboard / Google
Cloud credentials), generate a new one, and update the secret. Revoking
the old token is the only fix — deleting the file does not un-leak it.
