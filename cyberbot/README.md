# CyberBot

Discord bot for an OSINT / programming / cyber forensics server, with a web dashboard.
Python 3.10+.

## Setup
1. https://discord.com/developers/applications -> New Application.
2. **Bot**: reset and copy the token. Enable **Server Members Intent**.
3. **OAuth2**: copy Client ID and Client Secret. Add redirect `http://localhost:8080/callback`.
4. Invite the bot (replace CLIENT_ID):
   `https://discord.com/oauth2/authorize?client_id=CLIENT_ID&scope=bot+applications.commands&permissions=564324611517462`
5. `cp .env.example .env` and fill it in.
6. Run:
       python -m venv .venv
       source .venv/bin/activate      # Windows: .venv\Scripts\activate
       pip install -r requirements.txt
       python main.py
7. Open http://localhost:8080 (use exactly the host in BASE_URL).
8. In Server Settings, drag the bot's role above the roles it should manage or moderate.

## Commands
- General: help, ping, serverinfo, userinfo, avatar, poll, tag, embed
- Moderation: kick, ban, unban, timeout, untimeout, purge, slowmode, warn add/list/clear
- Programming: hash, hashid, encode, decode, jwt, timestamp
- Forensics: filetype, exif, strings, defang, refang, iocs
- Infrastructure OSINT: dns, whois, subdomains, cve, unshorten

## Dashboard
Embed editor with preview (send, and later update already sent copies), custom commands
(`/tag`), welcome message, autorole, moderation log channel.

## Logs
Choose a channel per log type under Settings in the dashboard (empty = off).
- Server changes and manual staff actions need the **View Audit Log** permission on the bot's role.
- Message text: enable **Message Content Intent** in the portal, then set `LOG_MESSAGE_CONTENT=true`.
  Only messages sent while the bot is running can be shown, and edits are only logged with this on.
- Command arguments are never logged. A file log is kept in `logs/bot.log`.
- Message logs store personal data. Tell your members and limit who can read the channels.

## Putting it online
The dashboard speaks plain HTTP and listens on 127.0.0.1 only. Do not expose it directly.
Put a TLS reverse proxy (e.g. Caddy, nginx) in front, set `BASE_URL=https://your.domain`
and add `https://your.domain/callback` as a redirect. Add rate limiting at the proxy.

## Known limits
- One server per instance. Logins are lost on restart.
- The preview does not render Discord markdown.
- Warnings store user IDs and reasons (personal data). Tell members, and delete on request.
- Command text and uploads pass through Discord. Don't paste live secrets or tokens.
- Discord may strip image metadata on upload. Test `/exif` with a known file; it may report less
  than the original contained.
- `/whois`, `/subdomains`, `/cve` depend on rdap.org, crt.sh and NVD, which can be slow or down.
  Some country domains (possibly including .de) return little or nothing over RDAP.

## Tests
    pip install pytest && python -m pytest
