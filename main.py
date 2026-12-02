import os
import re
import json
import asyncio
import logging
import sqlite3
import hashlib
import tempfile
from pathlib import Path

import aiohttp
from telethon import TelegramClient, events, utils
from telethon.errors import FloodWaitError, RPCError
from dotenv import load_dotenv

load_dotenv()

# ---------- Configuration ----------
API_ID = int(os.environ["TG_API_ID"])
API_HASH = os.environ["TG_API_HASH"]
SESSION_NAME = os.getenv("TG_SESSION_NAME", "alkabus_user")
BOT_TOKEN = os.environ["TG_BOT_TOKEN"]
TARGET_CHANNEL = os.getenv("TARGET_CHANNEL", "@AlKabusNews")
OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
SOURCES = [
    x.strip().lstrip("@")
    for x in os.getenv("SOURCE_CHANNELS", "AlArabiya_SY,TelevisionSyria").split(",")
    if x.strip()
]
DB_PATH = os.getenv("DB_PATH", "news_seen.sqlite3")
MAX_TEXT = 12000

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(message)s",
)
log = logging.getLogger("alkabus-news")

def init_db():
    with sqlite3.connect(DB_PATH) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS published (
                source TEXT NOT NULL,
                message_id INTEGER NOT NULL,
                content_hash TEXT NOT NULL,
                published_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(source, message_id)
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_hash ON published(content_hash)")

def already_published(source, message_id, content_hash):
    with sqlite3.connect(DB_PATH) as db:
        row = db.execute(
            "SELECT 1 FROM published WHERE source=? AND message_id=?",
            (source, message_id),
        ).fetchone()
        if row:
            return True
        # Exact duplicate text across monitored sources
        row = db.execute(
            "SELECT 1 FROM published WHERE content_hash=? AND content_hash != ''",
            (content_hash,),
        ).fetchone()
        return bool(row)

def mark_published(source, message_id, content_hash):
    with sqlite3.connect(DB_PATH) as db:
        db.execute(
            "INSERT OR IGNORE INTO published(source,message_id,content_hash) VALUES(?,?,?)",
            (source, message_id, content_hash),
        )

def clean_text(value):
    value = re.sub(r"https?://\S+", "", value or "")
    value = re.sub(r"@\w+", "", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value[:MAX_TEXT]

async def rewrite_arabic(session, source, raw_text):
    """Rewrite factual content; never add unsupported details."""
    endpoint = "https://api.openai.com/v1/chat/completions"
    system_prompt = (
        "أنت محرر أخبار محترف في غرفة أخبار عربية مستقلة. "
        "أعد صياغة الخبر بالعربية الفصحى بأسلوب صحفي مهني واضح وموجز. "
        "التزم حصراً بالمعلومات الموجودة في النص الأصلي، ولا تخترع أسماء أو أرقاماً "
        "أو تواريخ أو تصريحات أو أسباباً أو نتائج. إذا كانت المعلومة غير مؤكدة "
        "فاستخدم صياغة منسوبة مثل «بحسب القناة المصدر» ولا تحولها إلى حقيقة مؤكدة. "
        "لا تضف تحليلاً أو استنتاجاً. لا تنسخ النص حرفياً. "
        "أخرج نص المنشور فقط بهذا الترتيب: عنوان قصير يبدأ برمز مناسب، "
        "ثم فقرتان موجزتان عند توفر معلومات كافية، ثم سطر «المصدر:» باسم القناة. "
        "إذا كان النص الأصلي إعلاناً أو ترويجاً أو مجرد دردشة أو لا يحتوي خبراً "
        "واضحاً، أجب حرفياً: SKIP."
    )
    payload = {
        "model": OPENAI_MODEL,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"اسم المصدر: @{source}\nالنص الأصلي:\n{raw_text}"},
        ],
    }
    headers = {"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"}
    timeout = aiohttp.ClientTimeout(total=45)
    async with session.post(endpoint, headers=headers, json=payload, timeout=timeout) as resp:
        body = await resp.text()
        if resp.status != 200:
            log.error("OpenAI API error %s: %s", resp.status, body[:500])
            raise RuntimeError(f"OpenAI API returned HTTP {resp.status}")
        data = json.loads(body)
        result = data["choices"][0]["message"]["content"].strip()
        return result

async def telegram_api(session, method, data=None, form=None):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    timeout = aiohttp.ClientTimeout(total=60)
    async with session.post(url, data=data, json=None, timeout=timeout) as resp:
        result = await resp.json(content_type=None)
        if not result.get("ok"):
            raise RuntimeError(f"Telegram {method} failed: {result}")
        return result["result"]

async def publish_text(session, text):
    if len(text) <= 4000:
        await telegram_api(session, "sendMessage", {
            "chat_id": TARGET_CHANNEL,
            "text": text,
            "disable_web_page_preview": True,
        })
        return
    # Telegram message limit is 4096; split at paragraph boundaries.
    chunks = []
    current = ""
    for paragraph in text.split("\n"):
        candidate = (current + "\n" + paragraph).strip()
        if len(candidate) > 4000 and current:
            chunks.append(current)
            current = paragraph
        else:
            current = candidate
    if current:
        chunks.append(current)
    for chunk in chunks:
        await telegram_api(session, "sendMessage", {
            "chat_id": TARGET_CHANNEL,
            "text": chunk[:4096],
            "disable_web_page_preview": True,
        })

async def publish_photo(session, photo_path, caption):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    timeout = aiohttp.ClientTimeout(total=90)
    form = aiohttp.FormData()
    form.add_field("chat_id", TARGET_CHANNEL)
    form.add_field("caption", caption[:1024])
    form.add_field("photo", open(photo_path, "rb"), filename="news.jpg", content_type="application/octet-stream")
    async with session.post(url, data=form, timeout=timeout) as resp:
        result = await resp.json(content_type=None)
        if not result.get("ok"):
            raise RuntimeError(f"Telegram sendPhoto failed: {result}")

async def main():
    init_db()
    client = TelegramClient(SESSION_NAME, API_ID, API_HASH)
    await client.start()
    me = await client.get_me()
    log.info("Telegram reader signed in as %s", getattr(me, "username", None) or me.id)

    # Resolve only the public channels configured by the owner.
    entities = {}
    for source in SOURCES:
        try:
            entity = await client.get_entity(source)
            entities[utils.get_peer_id(entity)] = source
            log.info("Monitoring public source @%s", source)
        except Exception as exc:
            log.exception("Could not access source @%s: %s", source, exc)

    if not entities:
        raise RuntimeError("No source channels could be opened. Check usernames and account access.")

    async with aiohttp.ClientSession() as session:
        @client.on(events.NewMessage(chats=list(entities.keys())))
        async def on_new_message(event):
            source = entities.get(event.chat_id, "unknown")
            msg = event.message
            raw = clean_text(msg.message)
            if not raw and not msg.media:
                return
            if not raw:
                log.info("Skipping media-only post from @%s (no text to verify/rewrite)", source)
                return

            digest = hashlib.sha256(raw.lower().encode("utf-8")).hexdigest()
            if already_published(source, msg.id, digest):
                log.info("Duplicate skipped: @%s/%s", source, msg.id)
                return

            try:
                rewritten = await rewrite_arabic(session, source, raw)
                if rewritten == "SKIP" or not rewritten:
                    log.info("Non-news post skipped: @%s/%s", source, msg.id)
                    mark_published(source, msg.id, digest)
                    return

                # Add a stable source reference; the AI is instructed to retain source attribution.
                if "المصدر:" not in rewritten:
                    rewritten += f"\n\nالمصدر: @{source}"

                if msg.photo:
                    with tempfile.TemporaryDirectory() as tmp:
                        photo_path = await client.download_media(msg, file=tmp)
                        if photo_path and Path(photo_path).is_file():
                            await publish_photo(session, photo_path, rewritten)
                        else:
                            await publish_text(session, rewritten)
                else:
                    await publish_text(session, rewritten)

                mark_published(source, msg.id, digest)
                log.info("Published: @%s/%s", source, msg.id)

            except FloodWaitError as exc:
                log.warning("Telegram rate limit: waiting %s seconds", exc.seconds)
                await asyncio.sleep(exc.seconds)
            except Exception:
                log.exception("Failed processing @%s/%s; it will not be marked published", source, msg.id)

        log.info("AlKabus News AI is running. Sources: %s | Target: %s", SOURCES, TARGET_CHANNEL)
        await client.run_until_disconnected()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Stopped.")
