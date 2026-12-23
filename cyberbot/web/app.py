"""Dashboard: Discord OAuth2 login; only members with Manage Server may use it."""
import logging
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode

import aiohttp
import discord
from aiohttp import web

from bot import embeds
from bot.core import LOG_TYPES

STATIC = Path(__file__).parent / "static"
API = "https://discord.com/api/v10"
SESSION_TTL = 8 * 3600
BOT = web.AppKey("bot", object)
SESSIONS = web.AppKey("sessions", dict)
SESSION = web.RequestKey("session", dict)
log = logging.getLogger("cyberbot.web")
LOG_KEYS = ("log_channel", "log_members", "log_messages", "log_server", "log_audit")

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "img-src 'self' https: http:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def fail(status, message):
    return web.json_response({"error": message}, status=status)


def is_admin(bot, user_id: int) -> bool:
    guild = bot.get_guild(bot.config.guild_id)
    member = guild.get_member(user_id) if guild else None
    return bool(member and member.guild_permissions.manage_guild)


async def audit(request):
    user_id = request[SESSION]["user_id"]
    action = f"{request.method} {request.path}"
    log.info("dashboard %s user=%s", action, user_id)
    embed = discord.Embed(title="Dashboard change", description=f"<@{user_id}>: `{action}`",
                          color=0x5865F2, timestamp=discord.utils.utcnow())
    await request.app[BOT].send_log("log_audit", embed)


@web.middleware
async def security(request, handler):
    if request.path.startswith("/api/"):
        session = request.app[SESSIONS].get(request.cookies.get("sid", ""))
        if not session or session["expires"] < time.time():
            return fail(401, "Not logged in.")
        # re-checked on every request so demoted staff lose access immediately
        if not is_admin(request.app[BOT], session["user_id"]):
            return fail(403, "You need the Manage Server permission.")
        if request.method != "GET" and not secrets.compare_digest(
                request.headers.get("X-CSRF-Token", ""), session["csrf"]):
            return fail(403, "Bad CSRF token. Reload the page.")
        request[SESSION] = session
    try:
        response = await handler(request)
        if request.method != "GET" and request.path.startswith("/api/") and response.status == 200:
            await audit(request)
    except ValueError as exc:
        response = fail(400, str(exc))
    except discord.Forbidden:
        response = fail(400, "The bot lacks permission in that channel.")
    except discord.HTTPException as exc:
        response = fail(502, f"Discord rejected the request: {exc.text}")
    response.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff",
                             "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
    return response


def set_cookie(response, config, name, value, max_age):
    response.set_cookie(name, value, max_age=max_age, httponly=True, samesite="Lax",
                        secure=config.base_url.startswith("https://"))


async def index(request):
    return web.FileResponse(STATIC / "index.html")


async def login(request):
    config = request.app[BOT].config
    state = secrets.token_urlsafe(24)
    query = urlencode({"client_id": config.client_id, "response_type": "code", "scope": "identify",
                       "redirect_uri": f"{config.base_url}/callback", "state": state})
    response = web.HTTPFound(f"https://discord.com/oauth2/authorize?{query}")
    set_cookie(response, config, "oauth_state", state, 600)
    return response


async def fetch_user_id(config, code: str) -> int:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as http:
        async with http.post(f"{API}/oauth2/token", data={
                "grant_type": "authorization_code", "code": code,
                "redirect_uri": f"{config.base_url}/callback"},
                auth=aiohttp.BasicAuth(config.client_id, config.client_secret)) as r:
            if r.status != 200:
                raise ValueError("Discord login failed. Check client ID, secret and redirect URI.")
            token = (await r.json())["access_token"]
        async with http.get(f"{API}/users/@me", headers={"Authorization": f"Bearer {token}"}) as r:
            if r.status != 200:
                raise ValueError("Could not read your Discord user.")
            return int((await r.json())["id"])


async def callback(request):
    bot = request.app[BOT]
    state = request.query.get("state", "")
    expected = request.cookies.get("oauth_state", "")
    if not expected or not secrets.compare_digest(state, expected) or "code" not in request.query:
        return web.Response(status=400, text="Login expired or invalid. Go back and try again.")
    user_id = await fetch_user_id(bot.config, request.query["code"])
    if not is_admin(bot, user_id):
        return web.Response(status=403, text="You need the Manage Server permission.")
    sessions = request.app[SESSIONS]
    for key in [k for k, v in sessions.items() if v["expires"] < time.time()]:
        del sessions[key]
    sid = secrets.token_urlsafe(32)
    sessions[sid] = {"user_id": user_id, "csrf": secrets.token_urlsafe(32),
                     "expires": time.time() + SESSION_TTL}
    response = web.HTTPFound("/")
    set_cookie(response, bot.config, "sid", sid, SESSION_TTL)
    response.del_cookie("oauth_state")
    return response


async def body(request) -> dict:
    try:
        data = await request.json()
    except Exception as exc:
        raise ValueError("Invalid JSON.") from exc
    if not isinstance(data, dict):
        raise ValueError("Invalid request.")
    return data


def valid_name(request) -> str:
    name = request.match_info["name"]
    if not embeds.NAME_RE.match(name):
        raise ValueError("Name: 1-32 characters, a-z 0-9 _ -")
    return name


async def state(request):
    bot = request.app[BOT]
    guild = bot.get_guild(bot.config.guild_id)
    return web.json_response({
        "csrf": request[SESSION]["csrf"],
        "guild": guild.name,
        # IDs as strings: they exceed JavaScript's safe integer range
        "channels": [{"id": str(c.id), "name": c.name} for c in guild.text_channels],
        "roles": [{"id": str(r.id), "name": r.name} for r in guild.roles if bot.safe_autorole(r)],
        "embeds": bot.db.embeds(), "tags": bot.db.tags(), "settings": bot.db.settings(),
    })


def readable(guild, text: str) -> str:
    """Turn <@id> and <#id> into names for the browser."""
    def name(match):
        kind, raw = match.group(1), int(match.group(2))
        found = guild.get_member(raw) if kind == "@" else guild.get_channel(raw)
        return f"{kind}{found.name}" if found else match.group(0)

    return re.sub(r"<([@#])(\d+)>", name, text)


async def search_logs(request):
    bot, query = request.app[BOT], request.query
    type_ = query.get("type", "")
    if type_ and type_ not in LOG_TYPES:
        raise ValueError("Unknown log type.")

    def number(key, default):
        raw = query.get(key) or str(default)
        if not raw.isdecimal() or len(raw) > 6:
            raise ValueError(f"{key} must be a number.")
        return int(raw)

    user = query.get("user", "").strip()
    if user and not (user.isdecimal() and len(user) <= 20):
        raise ValueError("User must be a numeric Discord ID.")
    rows, total = bot.db.search_events(type_, query.get("q", "")[:100], user,
                                       number("days", 0), number("page", 1), 25)
    guild = bot.get_guild(bot.config.guild_id)
    return web.json_response({"total": total, "events": [
        {"created": r["created"], "type": r["type"], "title": r["title"],
         "detail": readable(guild, r["detail"])} for r in rows]})


async def save_embed(request):
    request.app[BOT].db.save_embed(valid_name(request), embeds.clean(await body(request)))
    return web.json_response({"ok": True})


async def delete_embed(request):
    request.app[BOT].db.delete_embed(valid_name(request))
    return web.json_response({"ok": True})


def text_channel(bot, raw):
    guild = bot.get_guild(bot.config.guild_id)
    channel = guild.get_channel(int(raw)) if str(raw).isdigit() else None
    if not isinstance(channel, discord.TextChannel):
        raise ValueError("Pick a text channel.")
    return channel


async def send_embed(request):
    bot, name = request.app[BOT], valid_name(request)
    data = bot.db.get_embed(name)
    if not data:
        raise ValueError("Save the embed first.")
    channel = text_channel(bot, (await body(request)).get("channel"))
    message = await channel.send(embed=embeds.build(data, server=channel.guild.name))
    bot.db.add_sent(message.id, channel.id, name)
    log.info("User %s sent embed %s to #%s", request[SESSION]["user_id"], name, channel.name)
    return web.json_response({"ok": True})


async def update_sent(request):
    bot, name = request.app[BOT], valid_name(request)
    data = bot.db.get_embed(name)
    if not data:
        raise ValueError("Save the embed first.")
    guild = bot.get_guild(bot.config.guild_id)
    updated = 0
    for row in bot.db.sent_messages(name):
        channel = guild.get_channel_or_thread(row["channel_id"])
        if channel is None:
            continue  # e.g. an archived thread that isn't cached: keep the record
        try:
            await channel.get_partial_message(row["message_id"]).edit(
                embed=embeds.build(data, server=guild.name))
            updated += 1
        except discord.NotFound:
            bot.db.forget_sent(row["message_id"])
    return web.json_response({"ok": True, "updated": updated})


async def save_tag(request):
    bot, name = request.app[BOT], valid_name(request)
    data = await body(request)
    content, embed = str(data.get("content") or "").strip(), str(data.get("embed") or "")
    if len(content) > 2000:
        raise ValueError("Text is longer than 2000 characters.")
    if embed and not bot.db.get_embed(embed):
        raise ValueError("That embed does not exist.")
    if not content and not embed:
        raise ValueError("Give a text or an embed.")
    bot.db.save_tag(name, content, embed)
    return web.json_response({"ok": True})


async def delete_tag(request):
    request.app[BOT].db.delete_tag(valid_name(request))
    return web.json_response({"ok": True})


async def save_settings(request):
    bot = request.app[BOT]
    data = await body(request)
    guild = bot.get_guild(bot.config.guild_id)
    values = {k: str(data.get(k) or "") for k in
              ("welcome_channel", "welcome_embed", "autorole", *LOG_KEYS)}
    for key in ("welcome_channel", *LOG_KEYS):
        if values[key]:
            text_channel(bot, values[key])
    if values["welcome_embed"] and not bot.db.get_embed(values["welcome_embed"]):
        raise ValueError("That embed does not exist.")
    if values["autorole"]:
        role = guild.get_role(int(values["autorole"])) if values["autorole"].isdigit() else None
        if not role or not bot.safe_autorole(role):
            raise ValueError("That role can't be used as autorole.")
    for key, value in values.items():
        bot.db.set_setting(key, value)
    return web.json_response({"ok": True})


async def logout(request):
    request.app[SESSIONS].pop(request.cookies.get("sid", ""), None)
    response = web.json_response({"ok": True})
    response.del_cookie("sid")
    return response


def create_app(bot) -> web.Application:
    app = web.Application(middlewares=[security], client_max_size=64 * 1024)
    app[BOT], app[SESSIONS] = bot, {}
    app.add_routes([
        web.get("/", index), web.get("/login", login), web.get("/callback", callback),
        web.static("/static", STATIC),
        web.get("/api/state", state),
        web.get("/api/logs", search_logs),
        web.put("/api/embeds/{name}", save_embed), web.delete("/api/embeds/{name}", delete_embed),
        web.post("/api/embeds/{name}/send", send_embed),
        web.post("/api/embeds/{name}/update", update_sent),
        web.put("/api/tags/{name}", save_tag), web.delete("/api/tags/{name}", delete_tag),
        web.put("/api/settings", save_settings), web.post("/api/logout", logout),
    ])
    return app
