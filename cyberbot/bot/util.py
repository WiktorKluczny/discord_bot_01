"""Pure helpers (no Discord connection needed), so they can be unit tested."""
import base64
import binascii
import codecs
import hashlib
import io
import ipaddress
import json
import re
import socket
from datetime import datetime, timezone

from aiohttp.abc import AbstractResolver
from aiohttp.resolver import ThreadedResolver

ALGORITHMS = ("md5", "sha1", "sha256", "sha512", "sha3_256", "blake2b")


def hashes(data: bytes) -> dict:
    return {name: hashlib.new(name, data).hexdigest() for name in ALGORITHMS}


def identify_hash(value: str) -> list:
    value = value.strip()
    prefixes = {"$2a$": "bcrypt", "$2b$": "bcrypt", "$2y$": "bcrypt", "$argon2": "Argon2",
                "$1$": "md5crypt", "$5$": "sha256crypt", "$6$": "sha512crypt", "$y$": "yescrypt"}
    for prefix, name in prefixes.items():
        if value.startswith(prefix):
            return [name]
    if re.fullmatch(r"[0-9a-fA-F]+", value):
        return {32: ["MD5", "NTLM", "MD4"], 40: ["SHA-1", "RIPEMD-160"],
                56: ["SHA-224", "SHA3-224"], 64: ["SHA-256", "SHA3-256", "BLAKE2s"],
                96: ["SHA-384", "SHA3-384"], 128: ["SHA-512", "SHA3-512", "BLAKE2b"]}.get(len(value), [])
    return []


def codec(scheme: str, text: str, decode: bool) -> str:
    try:
        if scheme == "base64":
            if decode:
                padded = text.strip() + "=" * (-len(text.strip()) % 4)
                return base64.b64decode(padded, validate=True).decode("utf-8", "replace")
            return base64.b64encode(text.encode()).decode()
        if scheme == "hex":
            return (bytes.fromhex(text).decode("utf-8", "replace") if decode
                    else text.encode().hex(" "))
        if scheme == "url":
            from urllib.parse import quote, unquote
            return unquote(text) if decode else quote(text, safe="")
        if scheme == "binary":
            if decode:
                return bytes(int(b, 2) for b in text.split()).decode("utf-8", "replace")
            return " ".join(f"{b:08b}" for b in text.encode())
        if scheme == "rot13":
            return codecs.encode(text, "rot13")
    except (ValueError, binascii.Error) as exc:
        raise ValueError(f"Input is not valid {scheme}.") from exc
    raise ValueError("Unknown scheme.")


def decode_jwt(token: str) -> dict:
    """Decode header and payload. The signature is NOT verified."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise ValueError("A signed JWT has exactly three dot-separated parts.")
    try:
        decoded = [json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4))) for p in parts[:2]]
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Header or payload is not base64url JSON.") from exc
    return {"header": decoded[0], "payload": decoded[1]}


def parse_time(value: str) -> datetime:
    value = value.strip()
    try:
        if not value or value == "now":
            return datetime.now(timezone.utc)
        if re.fullmatch(r"\d+(\.\d+)?", value):
            number = float(value)
            if number > 1e11:  # milliseconds
                number /= 1000
            return datetime.fromtimestamp(number, timezone.utc)
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError("Use a Unix timestamp or ISO 8601, e.g. 2026-01-31T12:00:00Z.") from exc


MAGIC = [
    (b"\x89PNG\r\n\x1a\n", "PNG image"), (b"\xff\xd8\xff", "JPEG image"), (b"GIF8", "GIF image"),
    (b"%PDF-", "PDF document"), (b"PK\x03\x04", "ZIP container (also docx/xlsx/jar/apk)"),
    (b"Rar!\x1a\x07", "RAR archive"), (b"7z\xbc\xaf\x27\x1c", "7-Zip archive"),
    (b"\x1f\x8b", "gzip data"), (b"\x7fELF", "ELF executable"), (b"MZ", "Windows PE/DOS executable"),
    (b"\xca\xfe\xba\xbe", "Java class or Mach-O universal binary"),
    (b"SQLite format 3\x00", "SQLite database"), (b"\xd4\xc3\xb2\xa1", "PCAP capture"),
    (b"\x0a\x0d\x0d\x0a", "PCAPNG capture"), (b"\xd0\xcf\x11\xe0", "Legacy MS Office (OLE2)"),
]


def file_type(data: bytes) -> str:
    return next((name for sig, name in MAGIC if data.startswith(sig)), "Unknown (no matching signature)")


def printable_strings(data: bytes, min_len: int = 6) -> list:
    return [m.decode() for m in re.findall(rb"[\x20-\x7e]{%d,}" % min_len, data)]


def exif_report(data: bytes) -> dict:
    """EXIF summary. GPS presence is reported, coordinates are deliberately not."""
    from PIL import ExifTags, Image

    try:
        with Image.open(io.BytesIO(data)) as img:
            report = {"Format": img.format, "Size": f"{img.width}x{img.height}"}
            exif = img.getexif()
            tags = dict(exif)
            tags.update(exif.get_ifd(ExifTags.IFD.Exif))
            gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    except Exception as exc:  # Pillow raises many types for malformed files
        raise ValueError("Could not read this as an image.") from exc
    wanted = ("Make", "Model", "Software", "DateTime", "DateTimeOriginal", "LensModel",
              "ExposureTime", "FNumber", "ISOSpeedRatings", "Orientation")
    for tag, value in tags.items():
        name = ExifTags.TAGS.get(tag)
        if name in wanted:
            report[name] = str(value)[:200]
    report["GPS data"] = "PRESENT (coordinates hidden; strip before sharing)" if gps else "none found"
    return report


def defang(text: str) -> str:
    text = re.sub(r"(?i)\bhttp(s?)://", r"hxxp\1://", text)
    return re.sub(r"(?<=[A-Za-z0-9])\.(?=[A-Za-z0-9])", "[.]", text)


def refang(text: str) -> str:
    text = re.sub(r"(?i)\bhxxp(s?)://", r"http\1://", text)
    return text.replace("[.]", ".").replace("(.)", ".").replace("[:]", ":")


TLDS = frozenset("com net org io de ru cn info biz xyz top onion eu uk".split())


def extract_iocs(text: str) -> dict:
    text = refang(text)
    ips = []
    for candidate in re.findall(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", text):
        try:
            ips.append(str(ipaddress.ip_address(candidate)))
        except ValueError:
            pass
    urls = re.findall(r"https?://[^\s\"'<>]+", text)
    # Split into runs first: one nested regex over hostile input backtracks quadratically.
    domains = []
    for run in re.findall(r"[A-Za-z0-9.-]+", text):
        run = run.strip(".-")
        if len(run) <= 253 and "." in run:
            labels = run.split(".")
            if labels[-1].lower() in TLDS and all(0 < len(x) <= 63 for x in labels):
                domains.append(run)
    result = {
        "URLs": urls, "IPv4": ips, "Domains": domains,
        "SHA-256": re.findall(r"\b[a-fA-F0-9]{64}\b", text),
        "SHA-1": re.findall(r"\b[a-fA-F0-9]{40}\b", text),
        "MD5": re.findall(r"\b[a-fA-F0-9]{32}\b", text),
        "CVEs": [c.upper() for c in re.findall(r"(?i)\bCVE-\d{4}-\d{4,}\b", text)],
    }
    return {k: list(dict.fromkeys(v)) for k, v in result.items() if v}


DOMAIN_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")


def clean_domain(value: str) -> str:
    value = refang(value).strip().lower().rstrip(".")
    value = re.sub(r"^[a-z]+://", "", value).split("/")[0]
    try:
        value = value.encode("idna").decode()
    except UnicodeError as exc:
        raise ValueError("Invalid domain.") from exc
    if not DOMAIN_RE.match(value):
        raise ValueError("Invalid domain.")
    return value


def is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    ip = mapped or ip
    return ip.is_global and not ip.is_multicast


class PublicOnlyResolver(AbstractResolver):
    """Refuses private/loopback addresses at connect time (SSRF and DNS rebinding guard).

    aiohttp does not call the resolver for IP literals, so check those separately.
    """

    def __init__(self):
        self._inner = ThreadedResolver()

    async def resolve(self, host, port=0, family=socket.AF_INET):
        results = await self._inner.resolve(host, port, family)
        if not results or any(not is_public_ip(r["host"]) for r in results):
            raise OSError("Target resolves to a non-public address.")
        return results

    async def close(self):
        await self._inner.close()
