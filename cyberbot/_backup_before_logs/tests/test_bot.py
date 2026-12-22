import asyncio
import time
from types import SimpleNamespace as NS

import pytest
from aiohttp.test_utils import TestClient, TestServer

from bot import embeds, util
from bot.config import Config
from bot.core import CyberBot
from web.app import BOT, SESSIONS, create_app

CFG = Config("t", "1", "s", 42, "http://localhost:8080", "127.0.0.1", 8080, "", ":memory:")


def test_codecs_roundtrip():
    for scheme in ("base64", "hex", "url", "binary", "rot13"):
        assert util.codec(scheme, util.codec(scheme, "Hällo World", False), True) == "Hällo World"
    with pytest.raises(ValueError):
        util.codec("hex", "zz", True)


def test_forensics_helpers():
    assert util.file_type(b"\x89PNG\r\n\x1a\nxxxx") == "PNG image"
    assert "MD5" in util.identify_hash("d41d8cd98f00b204e9800998ecf8427e")
    found = util.extract_iocs("hxxps://evil[.]com/a from 8.8.8.8 and 999.1.1.1 CVE-2021-44228")
    assert found["IPv4"] == ["8.8.8.8"] and found["CVEs"] == ["CVE-2021-44228"]
    assert util.refang(util.defang("http://a.example.com/x")) == "http://a.example.com/x"
    assert util.decode_jwt("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.x")["payload"] == {"sub": "1"}
    with pytest.raises(ValueError):
        util.parse_time("99999999999999999999")


def test_exif_hides_gps():
    import io
    from PIL import Image
    exif = Image.Exif()
    exif[271] = "Canon"
    exif[34853] = {1: "N", 2: (50.0, 46.0, 30.0)}
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, "JPEG", exif=exif)
    report = util.exif_report(buf.getvalue())
    assert report["Make"] == "Canon" and report["GPS data"].startswith("PRESENT")
    assert "46" not in report["GPS data"]


def test_ssrf_guard():
    for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "::ffff:127.0.0.1"):
        assert not util.is_public_ip(ip)
    assert util.is_public_ip("1.1.1.1")

    async def resolve_localhost():
        await util.PublicOnlyResolver().resolve("localhost", 80)

    with pytest.raises(OSError):
        asyncio.run(resolve_localhost())


def test_embed_validation():
    data = embeds.clean({"title": "Hi {server}"})
    assert embeds.build(data, server="Lab").title == "Hi Lab"
    for bad in ({}, {"title": "x" * 257}, {"title": "a", "image": "javascript:alert(1)"},
                {"description": "x" * 4096, "footer": "y" * 2000}):
        with pytest.raises(ValueError):
            embeds.clean(bad)


def test_command_tree_builds():
    async def run():
        bot = CyberBot(CFG)
        await bot.load_cogs()
        import discord
        cmds = bot.tree.get_commands(guild=discord.Object(42))
        payload = [c.to_dict(bot.tree) for c in cmds]
        for c in payload:
            assert len(c["description"]) <= 100
            for o in c.get("options", []):
                assert len(o["description"]) <= 100
        for name in list(bot.extensions):
            await bot.unload_extension(name)
        return sorted(c["name"] for c in payload)

    names = asyncio.run(run())
    assert {"help", "ban", "warn", "cve", "exif", "embed", "tag"} <= set(names)
    assert len(names) <= 100


def test_dashboard_auth_and_crud():
    admin = NS(guild_permissions=NS(manage_guild=True))
    guild = NS(name="Lab", text_channels=[], roles=[], get_member=lambda i: admin if i == 1 else None,
               get_channel=lambda i: None)

    async def run():
        real = CyberBot(CFG)
        bot = NS(config=CFG, db=real.db, get_guild=lambda i: guild, safe_autorole=lambda r: True)
        app = create_app(bot)
        app[SESSIONS]["ok"] = {"user_id": 1, "csrf": "c", "expires": time.time() + 60}
        app[SESSIONS]["outsider"] = {"user_id": 2, "csrf": "c", "expires": time.time() + 60}
        async with TestClient(TestServer(app)) as client:
            assert (await client.get("/api/state")).status == 401
            client.session.cookie_jar.update_cookies({"sid": "outsider"})
            assert (await client.get("/api/state")).status == 403
            client.session.cookie_jar.update_cookies({"sid": "ok"})
            assert (await client.put("/api/embeds/a", json={"title": "x"})).status == 403  # no CSRF
            h = {"X-CSRF-Token": "c"}
            assert (await client.put("/api/embeds/a", json={"title": "x"}, headers=h)).status == 200
            assert (await client.put("/api/embeds/A!", json={"title": "x"}, headers=h)).status == 400
            assert (await client.put("/api/tags/t", json={"embed": "a"}, headers=h)).status == 200
            assert (await client.post("/api/embeds/a/send", json={"channel": "5"}, headers=h)).status == 400
            state = await (await client.get("/api/state")).json()
            assert state["embeds"]["a"]["title"] == "x" and state["tags"]["t"]["embed"] == "a"
            assert (await client.get("/callback?state=a&code=b")).status == 400

    asyncio.run(run())


def test_ioc_extraction_is_fast_on_hostile_input():
    start = time.time()
    for text in ("a." * 100_000, "a" * 200_000, "1." * 100_000, "x@" * 100_000, "http://" * 28_000):
        util.extract_iocs(text)
    assert time.time() - start < 5
