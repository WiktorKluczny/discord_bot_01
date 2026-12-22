"""Programming, forensics and infrastructure OSINT commands. No people-lookup tools on purpose."""
import asyncio
import io
import json
from urllib.parse import quote, urljoin, urlparse

import aiohttp
import discord
import dns.asyncresolver
import dns.exception
from discord import app_commands
from discord.ext import commands

from .. import util

MAX_FILE = 8 * 1024 * 1024
MAX_JSON = 5 * 1024 * 1024
SCHEMES = [app_commands.Choice(name=s, value=s) for s in ("base64", "hex", "url", "binary", "rot13")]
cooldown = app_commands.checks.cooldown(2, 10.0)


async def reply(interaction, title, body, *, private=False, lang=""):
    """Send text in a code block; attach a file when it is too long for an embed."""
    send = (interaction.followup.send if interaction.response.is_done()
            else interaction.response.send_message)
    safe = body.replace("```", "`\u200b``") or "(empty)"
    if len(safe) <= 3900:
        await send(embed=discord.Embed(title=title[:256], description=f"```{lang}\n{safe}\n```",
                                       color=0x2B2D31), ephemeral=private)
    else:
        await send(title[:256], file=discord.File(io.BytesIO(body.encode()), "result.txt"),
                   ephemeral=private)


async def read_file(attachment: discord.Attachment) -> bytes:
    if attachment.size > MAX_FILE:
        raise ValueError("File is larger than 8 MB.")
    return await attachment.read()


def table(data: dict) -> str:
    return "\n".join(f"{k}: {v}" for k, v in data.items())


class Tools(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.session: aiohttp.ClientSession | None = None
        self.public: aiohttp.ClientSession | None = None

    async def cog_load(self):
        timeout = aiohttp.ClientTimeout(total=25)
        headers = {"User-Agent": "cyberbot/1.0"}
        # trust_env=False: a proxy would resolve names itself and bypass the SSRF guard.
        self.session = aiohttp.ClientSession(timeout=timeout, headers=headers)
        self.public = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=10), headers=headers,
            connector=aiohttp.TCPConnector(resolver=util.PublicOnlyResolver()),
            cookie_jar=aiohttp.DummyCookieJar(), trust_env=False)

    async def cog_unload(self):
        await self.session.close()
        await self.public.close()

    async def get_json(self, url, **kwargs):
        try:
            async with self.session.get(url, **kwargs) as response:
                if response.status == 404:
                    raise ValueError("Not found.")
                if response.status != 200:
                    raise ValueError(f"Upstream service answered HTTP {response.status}. Try later.")
                raw = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    raw += chunk
                    if len(raw) > MAX_JSON:
                        raise ValueError("Upstream result is too large.")
                return json.loads(bytes(raw))
        except (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError) as exc:
            raise ValueError("Upstream service is unavailable. Try later.") from exc

    # ---- programming ----
    @app_commands.command(description="Hash a text or a file")
    async def hash(self, interaction: discord.Interaction, text: str | None = None,
                   file: discord.Attachment | None = None):
        if (text is None) == (file is None):
            raise ValueError("Give either text or a file.")
        await interaction.response.defer(ephemeral=True)
        data = await read_file(file) if file else text.encode()
        await reply(interaction, "Hashes", table(util.hashes(data)), private=True)

    @app_commands.command(description="Guess the type of a hash")
    async def hashid(self, interaction: discord.Interaction, value: str):
        guesses = util.identify_hash(value)
        await reply(interaction, "Possible types (by format only)",
                    "\n".join(guesses) or "Unknown format", private=True)

    @app_commands.command(description="Encode text")
    @app_commands.choices(scheme=SCHEMES)
    async def encode(self, interaction: discord.Interaction, scheme: str, text: str):
        await reply(interaction, f"{scheme} encoded", util.codec(scheme, text, False), private=True)

    @app_commands.command(description="Decode text")
    @app_commands.choices(scheme=SCHEMES)
    async def decode(self, interaction: discord.Interaction, scheme: str, text: str):
        await reply(interaction, f"{scheme} decoded", util.codec(scheme, text, True), private=True)

    @app_commands.command(description="Decode a JWT (signature is not verified, only you see it)")
    async def jwt(self, interaction: discord.Interaction, token: str):
        await reply(interaction, "JWT (signature NOT verified)",
                    json.dumps(util.decode_jwt(token), indent=2), private=True, lang="json")

    @app_commands.command(description="Convert Unix or ISO 8601 time")
    async def timestamp(self, interaction: discord.Interaction, value: str = "now"):
        moment = util.parse_time(value)
        unix = int(moment.timestamp())
        await interaction.response.send_message(
            f"Unix: `{unix}`\nISO: `{moment.isoformat()}`\nLocal: <t:{unix}:F> (<t:{unix}:R>)")

    # ---- forensics ----
    @app_commands.command(description="Identify a file by its magic bytes")
    async def filetype(self, interaction: discord.Interaction, file: discord.Attachment):
        await interaction.response.defer(ephemeral=True)
        data = await read_file(file)
        await reply(interaction, "File type", table({
            "Name": file.filename, "Detected": util.file_type(data), "Bytes": len(data),
            "Header": data[:16].hex(" ")}), private=True)

    @app_commands.command(description="Read image metadata (GPS coordinates are hidden)")
    async def exif(self, interaction: discord.Interaction, image: discord.Attachment):
        await interaction.response.defer(ephemeral=True)
        report = util.exif_report(await read_file(image))
        await reply(interaction, "EXIF", table(report), private=True)

    @app_commands.command(description="Extract printable strings from a file")
    async def strings(self, interaction: discord.Interaction, file: discord.Attachment,
                      min_length: app_commands.Range[int, 4, 64] = 6):
        await interaction.response.defer(ephemeral=True)
        found = util.printable_strings(await read_file(file), min_length)
        await reply(interaction, f"{len(found)} strings (first 2000)",
                    "\n".join(found[:2000]), private=True)

    @app_commands.command(description="Defang URLs/IPs so they can't be clicked")
    async def defang(self, interaction: discord.Interaction, text: str):
        await reply(interaction, "Defanged", util.defang(text))

    @app_commands.command(description="Reverse defanging (only you see the result)")
    async def refang(self, interaction: discord.Interaction, text: str):
        await reply(interaction, "Refanged", util.refang(text), private=True)

    @app_commands.command(description="Extract indicators of compromise from text or a file")
    async def iocs(self, interaction: discord.Interaction, text: str | None = None,
                   file: discord.Attachment | None = None):
        await interaction.response.defer(ephemeral=True)
        if file:
            text = (await read_file(file)).decode("utf-8", "replace")[:200_000]
        if not text:
            raise ValueError("Give text or a file.")
        found = await asyncio.to_thread(util.extract_iocs, text)
        body = "\n\n".join(f"{k}:\n" + "\n".join(util.defang(x) for x in v)
                           for k, v in found.items())
        await reply(interaction, "Indicators (defanged)", body or "Nothing found.", private=True)

    # ---- infrastructure OSINT ----
    @app_commands.command(name="dns", description="DNS records of a domain")
    @cooldown
    async def dns_lookup(self, interaction: discord.Interaction, domain: str):
        domain = util.clean_domain(domain)
        await interaction.response.defer()
        resolver = dns.asyncresolver.Resolver()
        resolver.lifetime = 5

        async def query(kind):
            try:
                answer = await resolver.resolve(domain, kind)
                return [f"{kind:5} {r.to_text()}" for r in answer]
            except dns.exception.DNSException:
                return []

        results = await asyncio.gather(*(query(k) for k in
                                         ("A", "AAAA", "CNAME", "MX", "NS", "TXT", "SOA", "CAA")))
        await reply(interaction, f"DNS: {domain}",
                    "\n".join(line for r in results for line in r) or "No records.")

    @app_commands.command(description="Registration data (RDAP) of a domain")
    @cooldown
    async def whois(self, interaction: discord.Interaction, domain: str):
        domain = util.clean_domain(domain)
        await interaction.response.defer()
        data = await self.get_json(f"https://rdap.org/domain/{domain}")
        events = {e.get("eventAction"): e.get("eventDate") for e in data.get("events", [])}
        registrar = "unknown"
        for entity in data.get("entities", []):
            if "registrar" in entity.get("roles", []):
                for item in entity.get("vcardArray", [None, []])[1]:
                    if item[0] == "fn":
                        registrar = item[3]
        await reply(interaction, f"RDAP: {domain}", table({
            "Registrar": registrar,
            "Registered": events.get("registration", "?"),
            "Expires": events.get("expiration", "?"),
            "Status": ", ".join(data.get("status", [])) or "?",
            "Nameservers": ", ".join(n.get("ldhName", "") for n in data.get("nameservers", [])) or "?",
        }))

    @app_commands.command(description="Subdomains from certificate transparency logs")
    @cooldown
    async def subdomains(self, interaction: discord.Interaction, domain: str):
        domain = util.clean_domain(domain)
        await interaction.response.defer(ephemeral=True)
        data = await self.get_json("https://crt.sh/", params={"q": f"%.{domain}", "output": "json"})
        names = sorted({n.lower() for row in data for n in row.get("name_value", "").split("\n")
                        if n.lower().endswith("." + domain) and "@" not in n})
        await reply(interaction, f"{len(names)} names for {domain}",
                    "\n".join(names) or "None found.", private=True)

    @app_commands.command(description="Look up a CVE in the NVD")
    @cooldown
    async def cve(self, interaction: discord.Interaction, cve_id: str):
        found = util.extract_iocs(cve_id).get("CVEs")
        if not found:
            raise ValueError("Format: CVE-2021-44228")
        await interaction.response.defer()
        key = self.bot.config.nvd_api_key
        data = await self.get_json("https://services.nvd.nist.gov/rest/json/cves/2.0",
                                   params={"cveId": found[0]},
                                   headers={"apiKey": key} if key else {})
        if not data.get("vulnerabilities"):
            raise ValueError("Not found in NVD.")
        item = data["vulnerabilities"][0]["cve"]
        summary = next((d["value"] for d in item.get("descriptions", []) if d["lang"] == "en"), "-")
        embed = discord.Embed(title=found[0], description=summary[:4000], color=0xED4245,
                              url=f"https://nvd.nist.gov/vuln/detail/{quote(found[0])}")
        for version in ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30", "cvssMetricV2"):
            if metrics := item.get("metrics", {}).get(version):
                cvss = metrics[0]["cvssData"]
                severity = cvss.get("baseSeverity") or metrics[0].get("baseSeverity", "")
                embed.add_field(name=f"CVSS {cvss.get('version', '')}",
                                value=f"{cvss['baseScore']} {severity}")
                break
        embed.add_field(name="Published", value=item.get("published", "?")[:10])
        await interaction.followup.send(embed=embed)

    @app_commands.command(description="Show where a short link redirects, without opening it")
    @cooldown
    async def unshorten(self, interaction: discord.Interaction, url: str):
        await interaction.response.defer(ephemeral=True)
        current, chain = util.refang(url).strip(), []
        for _ in range(8):
            parsed = urlparse(current)
            host = parsed.hostname or ""
            if parsed.scheme not in ("http", "https") or parsed.port not in (None, 80, 443):
                raise ValueError("Only http(s) on ports 80/443.")
            # IP literals skip the resolver, so refuse them outright.
            if not host or ":" in host or host.replace(".", "").isdigit():
                raise ValueError("Use a host name, not an IP address.")
            chain.append(current)
            try:
                async with self.public.get(current, allow_redirects=False) as response:
                    location = response.headers.get("Location")
                    if response.status not in (301, 302, 303, 307, 308) or not location:
                        break
                    current = urljoin(current, location)
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                raise ValueError("Could not reach that address (or it is not public).") from exc
        await reply(interaction, "Redirect chain (defanged)",
                    "\n-> ".join(util.defang(u) for u in chain), private=True)


async def setup(bot):
    await bot.add_cog(Tools(bot))
