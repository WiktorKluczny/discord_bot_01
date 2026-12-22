"""Validation and construction of embeds. Limits follow Discord's documented embed limits."""
import re
from urllib.parse import urlparse

import discord

LIMITS = {"title": 256, "description": 4096, "footer": 2048, "author": 256}
MAX_FIELDS, MAX_FIELD_NAME, MAX_FIELD_VALUE, MAX_TOTAL = 25, 256, 1024, 6000
URL_KEYS = ("url", "image", "thumbnail")
NAME_RE = re.compile(r"^[a-z0-9_-]{1,32}$")


def clean(data) -> dict:
    """Return a normalised copy of an embed dict, or raise ValueError."""
    if not isinstance(data, dict):
        raise ValueError("Embed must be an object.")
    out = {}
    for key, limit in LIMITS.items():
        value = str(data.get(key) or "").strip()
        if len(value) > limit:
            raise ValueError(f"{key} is longer than {limit} characters.")
        out[key] = value
    for key in URL_KEYS:
        value = str(data.get(key) or "").strip()
        if value:
            parsed = urlparse(value)
            if parsed.scheme not in ("http", "https") or not parsed.netloc or " " in value:
                raise ValueError(f"{key} must be a full http(s) URL.")
        out[key] = value
    color = str(data.get("color") or "#5865f2")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("color must look like #5865f2.")
    out["color"] = color
    out["timestamp"] = bool(data.get("timestamp"))
    fields = data.get("fields") or []
    if not isinstance(fields, list) or len(fields) > MAX_FIELDS:
        raise ValueError(f"At most {MAX_FIELDS} fields.")
    out["fields"] = []
    for f in fields:
        if not isinstance(f, dict):
            raise ValueError("Each field must be an object.")
        name, value = str(f.get("name") or "").strip(), str(f.get("value") or "").strip()
        if not name or not value:
            raise ValueError("Every field needs a name and a value.")
        if len(name) > MAX_FIELD_NAME or len(value) > MAX_FIELD_VALUE:
            raise ValueError("A field is too long.")
        out["fields"].append({"name": name, "value": value, "inline": bool(f.get("inline"))})
    total = sum(len(out[k]) for k in LIMITS) + sum(
        len(f["name"]) + len(f["value"]) for f in out["fields"])
    if total > MAX_TOTAL:
        raise ValueError(f"Embed text exceeds {MAX_TOTAL} characters in total.")
    if not (out["title"] or out["description"] or out["fields"] or out["image"] or out["author"]):
        raise ValueError("Embed is empty.")
    return out


def build(data: dict, **placeholders) -> discord.Embed:
    def fill(text, limit):
        for key, value in placeholders.items():
            text = text.replace("{" + key + "}", str(value))
        return text[:limit]

    embed = discord.Embed(
        title=fill(data["title"], 256) or None,
        description=fill(data["description"], 4096) or None,
        url=data["url"] or None,
        color=int(data["color"][1:], 16),
        timestamp=discord.utils.utcnow() if data["timestamp"] else None,
    )
    if data["author"]:
        embed.set_author(name=fill(data["author"], 256))
    if data["footer"]:
        embed.set_footer(text=fill(data["footer"], 2048))
    if data["image"]:
        embed.set_image(url=data["image"])
    if data["thumbnail"]:
        embed.set_thumbnail(url=data["thumbnail"])
    for f in data["fields"]:
        embed.add_field(name=fill(f["name"], 256), value=fill(f["value"], 1024), inline=f["inline"])
    return embed
