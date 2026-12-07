# Setup — Meta Graph API (Facebook + Instagram)

Steps only — no credentials are written here. You (Anil) must do the
login/consent steps; an agent cannot create a Meta app or approve access
on your behalf.

## 0. Before you start

- Facebook Page **`Celebrity.newx`** must exist (it does).
- Instagram account **`celebrity_newx`** must exist (it does).
- Both must be under the same Meta account / login you use below.

## 1. Link Instagram to the Facebook Page

This is required — without it the Graph API cannot post reels to Instagram.

1. Open the **Instagram app** → profile `celebrity_newx` → menu →
   **Accounts Centre** → **Profiles** → make sure the Instagram profile is
   in the same Accounts Centre as the Facebook profile that owns the Page.
2. On Facebook, open the **`Celebrity.newx`** Page → **Settings** →
   **Linked accounts** → **Instagram** → **Connect account** → log in as
   `celebrity_newx` and allow the link.
3. Check it worked: Page Settings → Linked accounts should show
   `celebrity_newx` as connected.

If Instagram does not appear in Accounts Centre, the Instagram account is
logged in under a different Meta login. Log out and log back in with the
account that owns the Page, then retry.

## 2. Create a Meta developer app

1. Go to <https://developers.facebook.com> and log in with the Facebook
   account that owns the Page.
2. **My Apps → Create App** → choose **Other** → **Business** → name it
   `Celebrity_newx` → create.
3. In the app dashboard, add products:
   - **Facebook Login** (needed for the login flow)
   - **Instagram Graph API** / **Instagram API with Instagram Login**
     (whichever the dashboard offers for your app type)
4. App → **Settings → Basic**: note the **App ID** and **App Secret**
   (keep the secret private — it is not a GitHub Secret, it is only used
   in step 3).

## 3. Get a long-lived Page access token

1. Open **Graph API Explorer** (<https://developers.facebook.com/tools/explorer>).
2. Select your `Celebrity_newx` app, click **Generate Access Token**,
   and add these permissions:
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`,
   `instagram_basic`, `instagram_content_publish`, `business_management`.
3. Log in and approve as the Page owner. Copy the short-lived user token.
4. Exchange it for a long-lived user token (Graph API Explorer → **Extend
   Access Token**, or the `GET /oauth/access_token?grant_type=fb_exchange_token`
   call with your App ID + App Secret).
5. Get the Page token: `GET /me/accounts` with the long-lived user token —
   find the `Celebrity.newx` Page entry and copy its `access_token`.
   A Page token issued this way does not have a short expiry; keep it in
   GitHub Secrets as `FB_PAGE_ACCESS_TOKEN` and record the Page id as
   `FB_PAGE_ID` (the `id` next to it in the same response).
6. Get the Instagram id: `GET /{page-id}?fields=instagram_business_account`
   — save that id as `IG_USER_ID`.

## 4. Put the values in GitHub Secrets

Repo → **Settings → Secrets and variables → Actions → New repository secret**,
one by one: `FB_PAGE_ID`, `FB_PAGE_ACCESS_TOKEN`, `IG_USER_ID`.
See `docs/secrets.md`. Never paste them into a file.

## 5. Verify (dry-run first)

Actions → **Daily news video** → **Run workflow** → check the log: the
publish step should say what it would post. Only then uncomment the live
Facebook step in the workflow (it is marked in the file) — and check the
first live post by hand on the Page.
