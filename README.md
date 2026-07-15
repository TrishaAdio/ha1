# Telethon Photo Cloner Userbot

A Telethon **userbot** that copies every photo (and its caption) from a source
channel to a destination channel, then posts an index of links.

## What it does

1. On startup it logs you in and **lists your channels** so you can pick the
   **source** and the **destination**.
2. It scans the source (oldest -> newest) and downloads **all photos** with their
   captions.
3. It reposts each one to the destination, preserving:
   - **text formatting** and **custom/premium emoji** (via message entities)
   - **albums** (grouped photos stay grouped as one post)
   - the **spoiler** flag on photos
4. After everything is posted, it sends one **index message**: one clickable line
   per post, where the line text is the **first line of that post's caption** and
   it links to the post. Example:

   ```
   real chocolate      -> links to that post
   real dustbin        -> links to that post
   brush for sell      -> links to that post
   nft selling         -> links to that post
   ```

## Setup

```bash
pip install -r requirements.txt
```

Get an `API ID` and `API HASH` from https://my.telegram.org -> *API development tools*.

You can provide them via environment variables (recommended) or type them in when asked:

```bash
export API_ID=1234567
export API_HASH=abcdef0123456789abcdef0123456789
python userbot.py
```

Optional environment variables:

| Variable          | Default    | Meaning                                        |
|-------------------|------------|------------------------------------------------|
| `TG_SESSION`      | `userbot`  | Session file name                              |
| `TG_POST_DELAY`   | `3`        | Seconds to wait between posts (flood safety)   |

On first run you'll be prompted for your phone number + login code to create the
session file. Subsequent runs reuse it.

## Notes / caveats

- **Custom (premium) emoji** are only rendered if the userbot account has
  **Telegram Premium**. Without it, Telegram falls back to the standard emoji.
- This is a **userbot** (it logs in as your own account). Copying large channels
  quickly can trigger flood limits; the script sleeps between posts and auto-waits
  on `FloodWaitError`. Increase `TG_POST_DELAY` for very large channels.
- Only **photos** are copied (videos/documents are skipped by design).
- Make sure you have permission to post in the destination channel (admin, or it's
  your own channel).


## Code size

The entire userbot is **342 lines of Python** in a single file (`userbot.py`),
plus a one-line `requirements.txt`. So the actual code written for this project
is **342 lines** (343 including dependencies).
