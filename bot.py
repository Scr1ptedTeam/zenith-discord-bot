import os
import hmac
import hashlib
import discord
from discord.ext import commands
from aiohttp import web
import asyncio

# ===== КОНФИГ =====
# Токен: хостинг bothost подставляет BOT_TOKEN из поля "Bot Token".
# На всякий случай поддерживаем и DISCORD_TOKEN.
TOKEN = os.getenv("BOT_TOKEN") or os.getenv("DISCORD_TOKEN")

# ID канала Discord — единственная переменная, которую нужно добавить вручную
CHANNEL_ID = int(os.getenv("DISCORD_CHANNEL_ID", "0"))

# Секрет для проверки подписи GitHub (необязательно)
WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "")

# Порт: bothost передаёт PORT (по умолчанию 3000)
PORT = int(os.getenv("PORT") or os.getenv("WEBHOOK_PORT", "3000"))

REPO_NAME = "Scr1ptedTeam/Zenith-Launcher"

# Лимиты Discord Embed
DESCRIPTION_MAX = 4096
EMBED_TOTAL_MAX = 6000

# ===== DISCORD =====
intents = discord.Intents.default()
client = discord.Client(intents=intents)


def trim_body(body: str, budget: int, url: str) -> str:
    """Обрезает текст до лимита Discord и добавляет ссылку на полный релиз."""
    if len(body) <= budget:
        return body
    tail = f"\n\n**[Читать полные примечания к релизу]({url})**"
    room = budget - len(tail)
    cut = body[:room]
    for sep in ("\n\n", "\n"):
        at = cut.rfind(sep)
        if at > room * 0.5:
            cut = cut[:at]
            break
    return cut.rstrip() + tail


def build_embed(release: dict) -> discord.Embed:
    tag = release.get("tag_name", "unknown")
    name = release.get("name") or tag
    html_url = release.get("html_url") or f"https://github.com/{REPO_NAME}/releases/tag/{tag}"
    body = release.get("body") or "_Примечания к релизу не указаны._"
    is_prerelease = release.get("prerelease", False)

    color = 0xFFAA00 if is_prerelease else 0x3FB950  # янтарный для pre-release, зелёный для стабильного

    embed = discord.Embed(
        title=f"🚀 {name}",
        url=html_url,
        color=color,
        timestamp=discord.utils.utcnow(),
    )

    author = release.get("author") or {}
    if author.get("login"):
        embed.set_author(
            name=author["login"],
            url=author.get("html_url"),
            icon_url=author.get("avatar_url"),
        )

    body_budget = min(DESCRIPTION_MAX, EMBED_TOTAL_MAX - 900)
    embed.description = trim_body(body, body_budget, html_url)

    embed.add_field(
        name="📦 Скачать / Подробнее",
        value=f"[Открыть страницу релиза]({html_url})",
        inline=False,
    )
    embed.set_footer(text=f"{REPO_NAME} · GitHub Releases")
    return embed


async def send_to_discord(embed: discord.Embed):
    channel = client.get_channel(CHANNEL_ID)
    if channel is None:
        print(f"[ERROR] Канал {CHANNEL_ID} не найден")
        return
    try:
        await channel.send(embed=embed)
        print(f"[OK] Уведомление отправлено в #{channel.name}")
    except discord.HTTPException as e:
        print(f"[ERROR] Не удалось отправить: {e}")


# ===== WEBHOOK SERVER =====
async def handle_github_webhook(request: web.Request) -> web.Response:
    raw = await request.read()

    # Проверка подписи, если задан секрет
    if WEBHOOK_SECRET:
        sig = request.headers.get("X-Hub-Signature-256", "")
        expected = "sha256=" + hmac.new(
            WEBHOOK_SECRET.encode(), raw, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return web.Response(status=403, text="Invalid signature")

    event = request.headers.get("X-GitHub-Event", "")
    if event != "release":
        return web.Response(status=200, text="Ignored: not a release event")

    try:
        payload = await request.json()
    except Exception:
        return web.Response(status=400, text="Invalid JSON")

    action = payload.get("action", "")
    if action != "published":
        return web.Response(status=200, text=f"Ignored: action={action}")

    release = payload.get("release", {})
    embed = build_embed(release)
    asyncio.create_task(send_to_discord(embed))

    return web.Response(status=200, text="OK")


async def health(request: web.Request) -> web.Response:
    return web.Response(text="Zenith release bot is running")


async def start_webhook_server():
    app = web.Application()
    app.router.add_post("/webhook/github", handle_github_webhook)
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    print(f"[INFO] Webhook-сервер запущен на порту {PORT}")


@client.event
async def on_ready():
    print(f"[INFO] Бот вошёл как {client.user}")
    print(f"[INFO] Канал: {CHANNEL_ID}")
    if not hasattr(client, "_webhook_started"):
        client._webhook_started = True
        asyncio.create_task(start_webhook_server())


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Не найден токен бота (BOT_TOKEN / DISCORD_TOKEN)")
    if CHANNEL_ID == 0:
        raise SystemExit("Не задан DISCORD_CHANNEL_ID")
    client.run(TOKEN)
