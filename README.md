# Behind the Price: new-part email alerts

Once a day (9:17am Boston time), GitHub checks the series pages on
[behindtheprice.media](https://behindtheprice.media). When a part's section
gets a video for the first time, it emails your Buttondown list once about
that part.

You don't need to do anything when you publish. Upload the new part to the
site the way you already do, and the email goes out at the next daily check.

## One-time setup

1. In Buttondown, go to **Settings → API**, create a **new** API key, and
   delete any key you've pasted into a chat.
2. In this repo on GitHub, go to **Settings → Secrets and variables →
   Actions → New repository secret**.
   - Name: `BUTTONDOWN_API_KEY`
   - Secret: the new key
3. Go to **Actions** → **New part alert** → **Run workflow**, choose
   `draft`, and run it. This saves a preview email for your latest part in
   Buttondown as a draft (it does **not** send). If the draft looks right in
   Buttondown, delete it there. Setup is done.

## What it will and won't do

- Parts 1–4 are already marked as sent, so they never get emailed.
- At most one email per day. If two parts go live together, the second one
  goes out the next day.
- A part with no video yet ("coming soon") doesn't count.
- If the site is down, or 3+ new parts appear at once (which looks like a
  redesign, not a release), it sends nothing and the run fails. GitHub
  emails you when a run fails.

## Common tasks

- **See how many subscribers you have:** Actions → Run workflow → `stats` (counts only, no addresses).
- **Check what would be sent right now:** Actions → Run workflow → `dry`.
- **Send right now instead of waiting for tomorrow:** Run workflow → `check`.
- **After a site redesign (reset):** edit `state.json` on GitHub so `seen`
  lists every part that's already live, in the form `series-slug#part-N`.
- **Change the email wording:** edit `build_email` in `mailer.py`.
- **Turn it off:** Actions → New part alert → `…` → Disable workflow.

The welcome email for new subscribers is set in Buttondown itself
(Settings → Subscribing → Welcome), not here.
