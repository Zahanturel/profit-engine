"""
Get your Telegram Chat ID.

Usage:
    python get_telegram_id.py

Steps:
    1. Create a Telegram bot via @BotFather (send /newbot)
    2. Copy the bot token BotFather gives you
    3. Run this script and paste the token when prompted
    4. Open Telegram and send ANY message to your new bot
    5. This script will detect it and print your Chat ID
    6. Paste the Chat ID into your .env file
"""

import time
import urllib.request
import json


def get_updates(token: str) -> dict:
    url = f"https://api.telegram.org/bot{token}/getUpdates"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        return {"ok": False, "error": str(e)}


def main():
    print("=" * 50)
    print("  TELEGRAM CHAT ID FINDER")
    print("=" * 50)
    print()

    token = input("Paste your Telegram Bot Token: ").strip()

    if not token or ":" not in token:
        print("\nERROR: That doesn't look like a valid bot token.")
        print("Bot tokens look like: 123456789:ABCdefGhIJKlmNOPQRStuvwxyz")
        return

    # Verify the token works
    print("\nVerifying token...", end=" ")
    verify_url = f"https://api.telegram.org/bot{token}/getMe"
    try:
        with urllib.request.urlopen(verify_url, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            if data.get("ok"):
                bot_name = data["result"]["first_name"]
                bot_username = data["result"]["username"]
                print(f"OK! Bot: {bot_name} (@{bot_username})")
            else:
                print("FAILED. Token is invalid.")
                return
    except Exception as e:
        print(f"FAILED: {e}")
        return

    print(f"\nNow open Telegram and send ANY message to @{bot_username}")
    print("Waiting for your message", end="", flush=True)

    # Poll for up to 120 seconds
    for attempt in range(60):
        print(".", end="", flush=True)
        time.sleep(2)

        result = get_updates(token)
        if result.get("ok") and result.get("result"):
            for update in result["result"]:
                msg = update.get("message", {})
                chat = msg.get("chat", {})
                chat_id = chat.get("id")
                first_name = chat.get("first_name", "Unknown")
                text = msg.get("text", "")

                if chat_id:
                    print(f"\n\n{'='*50}")
                    print(f"  SUCCESS!")
                    print(f"{'='*50}")
                    print(f"  Name:     {first_name}")
                    print(f"  Chat ID:  {chat_id}")
                    print(f"  Message:  \"{text}\"")
                    print(f"{'='*50}")
                    print(f"\nAdd this to your .env file:")
                    print(f"  TELEGRAM_BOT_TOKEN={token}")
                    print(f"  TELEGRAM_CHAT_ID={chat_id}")
                    print()
                    return

    print("\n\nTimed out after 2 minutes. Make sure you sent a message to your bot.")
    print("You can also get your Chat ID manually:")
    print(f"  1. Send a message to @{bot_username}")
    print(f"  2. Open this URL in your browser:")
    print(f"     https://api.telegram.org/bot{token}/getUpdates")
    print(f"  3. Look for \"chat\":{{\"id\":YOUR_CHAT_ID}}")


if __name__ == "__main__":
    main()
