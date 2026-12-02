# AlKabus News AI

A lightweight Telegram news workflow:
- Telethon reads new posts from public Telegram channels using your own Telegram account.
- OpenAI rewrites text into professional Modern Standard Arabic without adding unsupported facts.
- Telegram Bot API publishes to your channel.
- SQLite prevents repeat publication.

## Important limitations
- This is an initial text + single-photo version. Media-only posts, albums, video, polls, and complex formatting are skipped/not fully handled.
- The reader account must be a member of, and able to view, each source channel.
- Add your publishing bot as an administrator of `@AlKabusNews` with permission to post messages.
- You are responsible for respecting source-channel terms, copyright, attribution, and applicable law. Prefer summaries, cite the original source, and do not republish protected images without permission.
- The free 128 MB plan may not have enough RAM for Telethon. If it crashes or is killed, use a larger plan. The provider must allow long-running Python processes and outbound HTTPS.
- AI rewriting requires a paid/available OpenAI API account and API key. ChatGPT subscription does not include API credits.

## 1. Upload files
Upload `main.py`, `auth.py`, `requirements.txt`, and `.env` to the Python container. Create `.env` from `.env.example` and fill it privately.

Do not upload `.env` or `*.session` to a public Git repository.

## 2. Install packages
```bash
python -m pip install --no-cache-dir -r requirements.txt
```

## 3. Create the Telegram reader session (one time)
The hosting panel must provide a console/terminal that supports interactive input:
```bash
python auth.py
```
Enter your phone number, the Telegram login code, and your 2FA password if prompted. This creates `alkabus_user.session`. Keep it private and persistent.

If the host has no interactive console, create the session on your own trusted computer with the same `auth.py`, then securely upload the `.session` file to the server. Never send it to anyone.

## 4. Start
```bash
python main.py
```
Configure the host's startup command as `python main.py` and enable auto-restart if available.

## Environment variables
See `.env.example`. The panel may have an environment-variable page instead of loading `.env` automatically. If so, enter each variable there. The project loads `.env` automatically using `python-dotenv`. You can also enter variables in the hosting panel if it provides an environment-variable manager.

## 5. Check logs
Expected:
- `Monitoring public source @...`
- `AlKabus News AI is running...`
When a new eligible post arrives, it will be rewritten and published.

## Security
- Never share bot token, API hash, OpenAI key, Telegram login code, or session file.
- Use a dedicated Telegram account if possible.
- Rotate credentials immediately if exposed.
