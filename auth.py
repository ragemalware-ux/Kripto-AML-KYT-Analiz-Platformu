import os
from telethon.sync import TelegramClient

api_id = int(os.environ["TG_API_ID"])
api_hash = os.environ["TG_API_HASH"]
session = os.getenv("TG_SESSION_NAME", "alkabus_user")

client = TelegramClient(session, api_id, api_hash)
client.start()
print("Login successful. Session file created:", session + ".session")
print("Keep this session file private; never share it.")
client.disconnect()
