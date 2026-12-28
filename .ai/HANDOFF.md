# Handoff: Google sign-in on mendelmd.org

Written 2026-12-28 by Claude (claude@rockbio). Status: **blocked on Rao** (create the Google OAuth client).
Ledger: no BR id yet; the earlier fixes are under BR-061 and BR-065 in `raonyguimaraes/brain`.

## The problem
- The "Sign in with Google" button has been on the site since 2018, but Google sign-in was **never configured**:
  the database has 0 `socialaccount_socialapp` rows and 0 `socialaccount_socialaccount` rows.
- Without a SocialApp, allauth raises on `/accounts/google/login/`, so every click returned **HTTP 500**.
  Found 2026-12-23 during the BR-061 review: about 33 hits from real users, not crawlers.
- nginx logs 14-28 Dec: **130 requests to `/accounts/google/login/`, 127 answered 500** (3 were 499), and only
  12 came from bots. Six were on 2026-12-28, the latest at 13:04 CET on mendelmd.org.

## What is already done
- **PR #87 (2026-12-28):** the button only renders when a Google provider is configured:
  `{% get_providers %}` loop in `templates/navbar.html` and `templates/account/login.html`. On mendelmd.org the
  button is gone now (0 matches for `google_login` on `/accounts/login/`).
- Site 1 was `example.com` and is now `mendelmd.org` / "Mendel,MD" (migration `settings/0002_site_mendelmd`).
  The OAuth callback and allauth emails use this domain.
- Code-side config is in place in `mendelmd/settings.py`:
  - `allauth.socialaccount.providers.google` is in INSTALLED_APPS;
  - `SOCIALACCOUNT_AUTO_SIGNUP=True` and `SOCIALACCOUNT_QUERY_EMAIL=True`;
  - `SOCIALACCOUNT_ADAPTER` follows `SIGNUP_OPEN`, which is True in production, so new Google users can sign up.

## What is still broken
1. **The URL itself still returns 500.** Hiding the button doesn't stop bookmarks, cached pages or crawlers
   from requesting `/accounts/google/login/` directly.
   Fix options:
   - (a) configure Google (below), which fixes it for real;
   - (b) until then, return 404 for `/accounts/google/` while no SocialApp exists. Small view or middleware,
     plus a test.
2. **dev.mendelmd.org** (separate instance, own checkout and database) still shows the button and also returns 500.
   It needs PR #87's template change, or its own SocialApp.

## To finish (in order)
1. **Rao** creates the OAuth client: console.cloud.google.com → APIs & Services → Credentials →
   Create credentials → OAuth client ID → Web application.
   - Authorized redirect URI: `https://mendelmd.org/accounts/google/login/callback/`.
     Add `https://www.mendelmd.org/...` too if www is used.
   - The OAuth consent screen needs the app name, a support email, and scopes `email` + `profile`. Publish it
     ("In production"); in "Testing" only listed test users can sign in.
   - **Credentials go in a file on rockbio** (for example `~/mendelmd-google-oauth.txt`, mode 600). Never in
     chat, the brain or git.
2. **Agent** creates the SocialApp from that file, without printing the secret. Take the rockbio-prod lock and run:
   `docker exec -e USE_DOCKER=yes mendelmd-web-1 python3 manage.py shell`. Create
   `SocialApp(provider="google", name="Google", client_id=..., secret=...)` and add Site 1 to `app.sites`.
   - Alternative: set `SOCIALACCOUNT_PROVIDERS["google"]["APP"]` from env vars in `.env.secrets`. That keeps the
     secret out of the database dump, but it needs a code change and a container recreate.
3. **Verify:**
   - the button is back on `/accounts/login/`;
   - `/accounts/google/login/` returns 302 to accounts.google.com, not 500;
   - a real sign-in by Rao lands on the dashboard;
   - `socialaccount_socialaccount` gains 1 row;
   - the count of 500s for `/accounts/google/` in nginx logs drops to 0.
4. Delete the credentials file (`trash`), record the evidence on the ledger, and update the memory note
   `mendelmd-variant-load-integrity.md`.

## Gotchas
- Every `manage.py` call in the container needs `-e USE_DOCKER=yes`. Without it Django uses a stray SQLite file.
- Never branch in the prod checkout `~/dev/mendelmd`; use a worktree.
- Existing users who sign in with Google using the same email: allauth won't link the accounts automatically
  unless `SOCIALACCOUNT_EMAIL_AUTHENTICATION` / `..._AUTO_CONNECT` is set. Decide this with Rao before turning
  it on. Auto-linking trusts Google's email verification.
- The login page has two forms, navbar and page. Scripted checks must take only the first
  `csrfmiddlewaretoken`.

## Update 2026-12-28 (Claude, laptop)

- Creating the OAuth client is blocked: Google Cloud requires 2-Step Verification on the owning account, it is off,
  and Rao chose not to enable it for now. Nothing was created in Google Cloud; production is unchanged.
- Branch `agent/claude/google-404`: `/accounts/google/` returns 404 while no OAuth client is configured (option (b)
  above), and works again by itself once one is added. `manage.py test`: 112 OK (Python 3.11, pinned requirements).
- Not deployed. dev.mendelmd.org is unchanged.
