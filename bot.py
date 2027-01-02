import os
import re
import hmac
import hashlib
import asyncio
import discord
from aiohttp import web

# ===== КОНФИГ =====
TOKEN = os.getenv("BOT_TOKEN") or os.getenv("DISCORD_TOKEN") or os.getenv("DISCORD_BOT_TOKEN")

# Каналы обновлений (полный changelog)
CHANNEL_RU = int(os.getenv("DISCORD_CHANNEL_RU", "1587927673345286224"))
CHANNEL_EN = int(os.getenv("DISCORD_CHANNEL_EN", "1587946540775903342"))

# Каналы скачивания (короткие ссылки)
DOWNLOAD_RU = int(os.getenv("DISCORD_DOWNLOAD_RU", "1587927671126364180"))
DOWNLOAD_EN = int(os.getenv("DISCORD_DOWNLOAD_EN", "1587946538607444093"))

# Баннеры (обязательно raw.githubusercontent.com, иначе Discord не покажет картинку)
BANNER_RU = "https://raw.githubusercontent.com/Scr1ptedTeam/Zenith-Launcher/main/discord/banners/ru/04-news.png"
BANNER_EN = "https://raw.githubusercontent.com/Scr1ptedTeam/Zenith-Launcher/main/discord/banners/en/04-news.png"

WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "")
PORT = int(os.getenv("PORT") or os.getenv("WEBHOOK_PORT", "3000"))
REPO_NAME = "Scr1ptedTeam/Zenith-Launcher"

DESCRIPTION_MAX = 4096
EMBED_TOTAL_MAX = 6000

CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")

# Защита от дублирования (один и тот же релиз не обрабатывается дважды)
processed_releases = set()

# ===== DISCORD =====
intents = discord.Intents.default()
client = discord.Client(intents=intents)


def detect_lang(release: dict) -> str:
    """Определяет язык релиза: 'ru', если есть кириллица, иначе 'en'."""
    text = (release.get("name") or "") + "\n" + (release.get("body") or "")
    return "ru" if CYRILLIC_RE.search(text) else "en"


def clean_body(body: str) -> str:
    """Убирает HTML-комментарии и пустые хвосты, сохраняя markdown."""
    if not body:
        return "_Примечания к релизу не указаны._"
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()
    return body or "_Примечания к релизу не указаны._"


def trim_body(body: str, budget: int, url: str, lang: str) -> str:
    """Обрезает описание до лимита Discord и добавляет ссылку на полный текст."""
    if len(body) <= budget:
        return body

    tail = (
        f"\n\n**[Читать полные примечания к релизу]({url})**"
        if lang == "ru"
        else f"\n\n**[Read full release notes]({url})**"
    )
    room = budget - len(tail)
    cut = body[:room]
    for sep in ("\n\n", "\n"):
        at = cut.rfind(sep)
        if at > room * 0.5:
            cut = cut[:at]
            break
    return cut.rstrip() + tail


def build_main_embed(release: dict, lang: str) -> discord.Embed:
    tag = release.get("tag_name", "unknown")
    name = release.get("name") or tag
    html_url = release.get("html_url") or f"https://github.com/{REPO_NAME}/releases/tag/{tag}"
    body = clean_body(release.get("body"))
    is_prerelease = release.get("prerelease", False)

    color = 0xFFAA00 if is_prerelease else 0x3FB950
    banner = BANNER_RU if lang == "ru" else BANNER_EN

    embed = discord.Embed(
        title=f"🚀 {name}",
        url=html_url,
        color=color,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_image(url=banner)

    author = release.get("author") or {}
    if author.get("login"):
        embed.set_author(
            name=author["login"],
            url=author.get("html_url"),
            icon_url=author.get("avatar_url"),
        )

    body_budget = min(DESCRIPTION_MAX, EMBED_TOTAL_MAX - 900)
    embed.description = trim_body(body, body_budget, html_url, lang)

    if lang == "ru":
        embed.add_field(
            name="📦 Скачать / Подробнее",
            value=f"[Открыть страницу релиза]({html_url})",
            inline=False,
        )
        embed.set_footer(text=f"{REPO_NAME} · GitHub Releases · RU")
    else:
        embed.add_field(
            name="📦 Download / Details",
            value=f"[Open release page]({html_url})",
            inline=False,
        )
        embed.set_footer(text=f"{REPO_NAME} · GitHub Releases · EN")

    return embed


def build_main_view(html_url: str, lang: str) -> discord.ui.View:
    view = discord.ui.View()
    if lang == "ru":
        view.add_item(discord.ui.Button(label="Подробнее", emoji="📖", url=html_url, style=discord.ButtonStyle.link))
        view.add_item(discord.ui.Button(label="Скачать", emoji="⬇️", url=html_url, style=discord.ButtonStyle.link))
    else:
        view.add_item(discord.ui.Button(label="Read more", emoji="📖", url=html_url, style=discord.ButtonStyle.link))
        view.add_item(discord.ui.Button(label="Download", emoji="⬇️", url=html_url, style=discord.ButtonStyle.link))
    return view


def build_download_embed(release: dict, lang: str) -> discord.Embed:
    tag = release.get("tag_name", "unknown")
    name = release.get("name") or tag
    html_url = release.get("html_url") or f"https://github.com/{REPO_NAME}/releases/tag/{tag}"
    is_prerelease = release.get("prerelease", False)
    color = 0xFFAA00 if is_prerelease else 0x3FB950

    if lang == "ru":
        title = f"⬇️ Доступно обновление {tag}"
        desc = f"**{name}**\n\n[Скачать релиз]({html_url})"
        footer = f"{REPO_NAME} · Скачать"
    else:
        title = f"⬇️ Update available {tag}"
        desc = f"**{name}**\n\n[Download release]({html_url})"
        footer = f"{REPO_NAME} · Download"

    embed = discord.Embed(title=title, description=desc, url=html_url, color=color)
    embed.set_footer(text=footer)
    return embed


async def send_message(channel_id: int, embed: discord.Embed, view: discord.ui.View | None = None):
    channel = client.get_channel(channel_id)
    if channel is None:
        print(f"[ERROR] Канал {channel_id} не найден", flush=True)
        return
    try:
        if view:
            await channel.send(embed=embed, view=view)
        else:
            await channel.send(embed=embed)
        print(f"[OK] Отправлено в #{channel.name} ({channel_id})", flush=True)
    except discord.HTTPException as e:
        print(f"[ERROR] Не удалось отправить в {channel_id}: {e}", flush=True)


async def handle_release(release: dict):
    # Защита от дублей по ID релиза
    release_id = release.get("id")
    if release_id in processed_releases:
        print(f"[SKIP] Релиз {release_id} уже обработан", flush=True)
        return
    processed_releases.add(release_id)

    lang = detect_lang(release)
    html_url = release.get("html_url") or f"https://github.com/{REPO_NAME}/releases/tag/{release.get('tag_name', 'unknown')}"

    main_channel = CHANNEL_RU if lang == "ru" else CHANNEL_EN
    download_channel = DOWNLOAD_RU if lang == "ru" else DOWNLOAD_EN

    main_embed = build_main_embed(release, lang)
    main_view = build_main_view(html_url, lang)
    await send_message(main_channel, main_embed, main_view)

    download_embed = build_download_embed(release, lang)
    await send_message(download_channel, download_embed)


# ===== WEBHOOK SERVER =====
async def handle_github_webhook(request: web.Request) -> web.Response:
    raw = await request.read()

    if WEBHOOK_SECRET:
        sig = request.headers.get("X-Hub-Signature-256", "")
        expected = "sha256=" + hmac.new(WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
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
    # Реагируем ТОЛЬКО на публикацию. Draft, edited, created, released — игнорируем.
    if action != "published":
        return web.Response(status=200, text=f"Ignored: action={action}")

    release = payload.get("release", {})
    if release.get("draft", False):
        return web.Response(status=200, text="Ignored: draft release")

    asyncio.create_task(handle_release(release))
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
    print(f"[INFO] Webhook-сервер запущен на порту {PORT}", flush=True)


@client.event
async def on_ready():
    print(f"[INFO] Бот вошёл как {client.user}", flush=True)
    print(f"[INFO] RU main={CHANNEL_RU}, EN main={CHANNEL_EN}", flush=True)
    print(f"[INFO] RU download={DOWNLOAD_RU}, EN download={DOWNLOAD_EN}", flush=True)
    if not hasattr(client, "_webhook_started"):
        client._webhook_started = True
        asyncio.create_task(start_webhook_server())


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Не найден токен (BOT_TOKEN / DISCORD_TOKEN / DISCORD_BOT_TOKEN)")
    client.run(TOKEN)
