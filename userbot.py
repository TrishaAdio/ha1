#!/usr/bin/env python3
"""
Telethon userbot: clone all photos (with captions) from a source channel to a
destination channel, preserving:
  - text formatting (bold/italic/links/etc.) via message entities
  - custom (premium) emoji  (requires the userbot account to be Telegram Premium)
  - albums / grouped photos (posted back as a single album)
  - spoiler flag on photos

After copying everything it posts an "index" message in the destination channel:
one clickable line per post, where the line text is the FIRST line of that post's
caption and it links to the post itself.

Usage:
    python userbot.py

On first run you'll be asked for your API credentials (get them from
https://my.telegram.org -> API development tools) and to log in. Then it lists
your channels so you can pick the SOURCE and the DESTINATION.
"""

import asyncio
import os
import sys
import tempfile
import shutil

from telethon import TelegramClient
from telethon.errors import FloodWaitError
from telethon.helpers import generate_random_long
from telethon.tl.types import (
    InputMediaUploadedPhoto,
    InputMediaPhoto,
    InputPhoto,
    InputSingleMedia,
    MessageEntityTextUrl,
    UpdateNewChannelMessage,
    UpdateNewMessage,
    Channel,
    Chat,
)
from telethon.tl.functions.messages import (
    SendMediaRequest,
    SendMultiMediaRequest,
    UploadMediaRequest,
)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SESSION_NAME = os.environ.get("TG_SESSION", "userbot")
# Small pause between posts to stay friendly with Telegram's flood limits.
DELAY_BETWEEN_POSTS = float(os.environ.get("TG_POST_DELAY", "3"))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def u16len(text: str) -> int:
    """Length of a string in UTF-16 code units (what Telegram uses for entity offsets)."""
    return len(text.encode("utf-16-le")) // 2


async def ask(prompt: str) -> str:
    """Non-blocking input() so we don't stall the event loop."""
    loop = asyncio.get_event_loop()
    return (await loop.run_in_executor(None, input, prompt)).strip()


def first_line(text: str) -> str:
    """First non-empty line of a caption, trimmed."""
    if not text:
        return ""
    for line in text.splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def message_link(entity, msg_id: int) -> str:
    """Build a t.me link to a message inside a channel/supergroup."""
    username = getattr(entity, "username", None)
    if username:
        return f"https://t.me/{username}/{msg_id}"
    # Private channel/supergroup: use the internal id (without the -100 prefix).
    return f"https://t.me/c/{entity.id}/{msg_id}"


def extract_first_message(result):
    """Pull the first (lowest-id) sent Message out of an Updates result."""
    msgs = []
    for upd in getattr(result, "updates", []) or []:
        if isinstance(upd, (UpdateNewChannelMessage, UpdateNewMessage)):
            msgs.append(upd.message)
    if not msgs:
        return None
    msgs.sort(key=lambda m: m.id)
    return msgs[0]


# ---------------------------------------------------------------------------
# Channel picker
# ---------------------------------------------------------------------------
async def choose_dialog(client, role: str):
    print(f"\nLoading your chats to pick the {role} channel...")
    dialogs = []
    async for dialog in client.iter_dialogs():
        ent = dialog.entity
        # Only channels / supergroups / groups make sense here.
        if isinstance(ent, (Channel, Chat)):
            dialogs.append(dialog)

    if not dialogs:
        print("No channels or groups found on this account.")
        sys.exit(1)

    print(f"\n=== Choose the {role.upper()} channel ===")
    for i, d in enumerate(dialogs):
        kind = "channel" if getattr(d.entity, "broadcast", False) else "group"
        print(f"  [{i:>3}] {d.name}  ({kind}, id={d.entity.id})")

    while True:
        raw = await ask(f"\nEnter the number of the {role} channel: ")
        try:
            idx = int(raw)
            if 0 <= idx < len(dialogs):
                chosen = dialogs[idx]
                print(f"  -> {role} = {chosen.name}")
                return chosen.entity
        except ValueError:
            pass
        print("  Invalid choice, try again.")


# ---------------------------------------------------------------------------
# Collect photo batches from the source
# ---------------------------------------------------------------------------
async def collect_batches(client, source):
    """
    Walk the source from oldest to newest and group consecutive photos that
    belong to the same album (same grouped_id). Returns a list of batches;
    each batch is a list of Telethon Message objects (all photos).
    """
    batches = []
    last_gid = None
    last_was_grouped = False

    async for msg in client.iter_messages(source, reverse=True):
        if not msg.photo:  # photos only
            continue
        gid = msg.grouped_id
        if gid is not None and last_was_grouped and gid == last_gid:
            batches[-1].append(msg)
        else:
            batches.append([msg])
        last_gid = gid
        last_was_grouped = gid is not None

    return batches


def batch_caption(batch):
    """Find the caption (text + entities) inside a batch. Album captions live on
    exactly one message of the group."""
    for msg in batch:
        if msg.message:
            return msg.message, (msg.entities or [])
    return "", []


def photo_is_spoiler(msg) -> bool:
    media = msg.media
    return bool(getattr(media, "spoiler", False))


# ---------------------------------------------------------------------------
# Posting
# ---------------------------------------------------------------------------
async def post_batch(client, dest, files_with_spoiler, caption, entities):
    """
    files_with_spoiler: list of (local_path, spoiler_bool)
    Sends a single photo or an album, preserving spoiler flag + caption entities.
    Returns the first sent Message (the one carrying the caption).
    """
    if len(files_with_spoiler) == 1:
        path, spoiler = files_with_spoiler[0]
        uploaded = await client.upload_file(path)
        result = await client(
            SendMediaRequest(
                peer=dest,
                media=InputMediaUploadedPhoto(file=uploaded, spoiler=spoiler),
                message=caption or "",
                entities=entities or [],
                random_id=generate_random_long(),
            )
        )
        return extract_first_message(result)

    # Album: upload each, register it, then send them together.
    multi = []
    for i, (path, spoiler) in enumerate(files_with_spoiler):
        uploaded = await client.upload_file(path)
        media = await client(
            UploadMediaRequest(
                peer=dest,
                media=InputMediaUploadedPhoto(file=uploaded, spoiler=spoiler),
            )
        )
        photo = media.photo
        input_media = InputMediaPhoto(
            id=InputPhoto(
                id=photo.id,
                access_hash=photo.access_hash,
                file_reference=photo.file_reference,
            ),
            spoiler=spoiler,
        )
        multi.append(
            InputSingleMedia(
                media=input_media,
                random_id=generate_random_long(),
                message=(caption or "") if i == 0 else "",
                entities=(entities or []) if i == 0 else [],
            )
        )

    result = await client(SendMultiMediaRequest(peer=dest, multi_media=multi))
    return extract_first_message(result)


async def post_index(client, dest, index_items):
    """
    index_items: list of (first_line_text, post_url)
    Sends one message with a clickable line per post (first caption line -> post link).
    Built with explicit entities so no markdown escaping issues can break links.
    """
    if not index_items:
        print("No captions collected, skipping index message.")
        return

    parts = []
    entities = []
    offset = 0
    for text, url in index_items:
        text = text or "(no caption)"
        length = u16len(text)
        entities.append(MessageEntityTextUrl(offset=offset, length=length, url=url))
        parts.append(text)
        offset += length + 1  # +1 for the newline that join() inserts

    body = "\n".join(parts)
    await client.send_message(
        dest,
        body,
        formatting_entities=entities,
        link_preview=False,
    )
    print(f"Posted index with {len(index_items)} entries.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
async def run():
    api_id = os.environ.get("API_ID")
    api_hash = os.environ.get("API_HASH")
    if not api_id or not api_hash:
        print("Enter your Telegram API credentials (from https://my.telegram.org):")
        api_id = api_id or await ask("  API ID: ")
        api_hash = api_hash or await ask("  API HASH: ")
    api_id = int(api_id)

    client = TelegramClient(SESSION_NAME, api_id, api_hash)
    await client.start()
    me = await client.get_me()
    print(f"\nLogged in as {me.first_name} (@{me.username})")

    source = await choose_dialog(client, "source")
    dest = await choose_dialog(client, "destination")

    print("\nScanning source for photos...")
    batches = await collect_batches(client, source)
    print(f"Found {len(batches)} photo post(s) to copy.")
    if not batches:
        await client.disconnect()
        return

    tmpdir = tempfile.mkdtemp(prefix="ub_photos_")
    index_items = []  # (first_line, post_url)
    try:
        for n, batch in enumerate(batches, start=1):
            caption, entities = batch_caption(batch)
            print(f"\n[{n}/{len(batches)}] downloading {len(batch)} photo(s)...")

            files_with_spoiler = []
            for j, msg in enumerate(batch):
                path = os.path.join(tmpdir, f"b{n}_{j}.jpg")
                await client.download_media(msg, file=path)
                files_with_spoiler.append((path, photo_is_spoiler(msg)))

            while True:
                try:
                    sent = await post_batch(
                        client, dest, files_with_spoiler, caption, entities
                    )
                    break
                except FloodWaitError as e:
                    print(f"  Flood wait: sleeping {e.seconds}s...")
                    await asyncio.sleep(e.seconds + 1)

            if sent is not None:
                url = message_link(dest, sent.id)
                fl = first_line(caption)
                index_items.append((fl, url))
                print(f"  posted -> {url}")
            else:
                print("  posted (could not resolve message id for index)")

            # tidy up downloaded files for this batch
            for path, _ in files_with_spoiler:
                try:
                    os.remove(path)
                except OSError:
                    pass

            await asyncio.sleep(DELAY_BETWEEN_POSTS)

        print("\nAll photos copied. Building index message...")
        await post_index(client, dest, index_items)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
        await client.disconnect()

    print("\nDone.")


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("\nInterrupted.")
