"""Server logs. Each category goes to the channel chosen in the dashboard (empty = off)."""
import logging

import discord
from discord import app_commands
from discord.ext import commands

from ..core import LOG_TYPES

audit_log = logging.getLogger("cyberbot.audit")
TYPE_CHOICES = [app_commands.Choice(name=label, value=t) for t, (_, label) in LOG_TYPES.items()]
SETUP_CHOICES = [app_commands.Choice(name="All log types", value="all"), *TYPE_CHOICES]
PAGE_SIZE = 8


def make(title, color=0x5865F2, **fields) -> discord.Embed:
    embed = discord.Embed(title=title[:256], color=color, timestamp=discord.utils.utcnow())
    for name, value in fields.items():
        embed.add_field(name=name.replace("_", " "), value=str(value)[:1024] or "-", inline=False)
    return embed


def who(user_or_id) -> str:
    if user_or_id is None:
        return "unknown"
    uid = getattr(user_or_id, "id", user_or_id)
    return f"<@{uid}> ({uid})"


def describe(value) -> str:
    if isinstance(value, list):
        return ", ".join(getattr(v, "name", None) or str(getattr(v, "id", v)) for v in value) or "-"
    return str(getattr(value, "name", None) or value)


class Logs(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    logs = app_commands.Group(
        name="logs", description="Configure and search logs", guild_only=True,
        default_permissions=discord.Permissions(manage_guild=True))

    @logs.command(description="Send logs to this channel (or a chosen one)")
    @app_commands.rename(log_type="type")
    @app_commands.choices(log_type=SETUP_CHOICES)
    async def setup(self, interaction: discord.Interaction, log_type: str = "all",
                    channel: discord.TextChannel | None = None):
        channel = channel or interaction.channel
        if not isinstance(channel, discord.TextChannel):
            raise ValueError("Use this in a normal text channel.")
        perms = channel.permissions_for(interaction.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            raise ValueError("I need View Channel, Send Messages and Embed Links there.")
        types = list(LOG_TYPES) if log_type == "all" else [log_type]
        for t in types:
            self.bot.db.set_setting(LOG_TYPES[t][0], str(channel.id))
        text = f"{channel.mention} now receives: " + ", ".join(LOG_TYPES[t][1] for t in types)
        if channel.permissions_for(interaction.guild.default_role).view_channel:
            text += "\n**Warning:** everyone can read this channel. Make it staff-only."
        await interaction.response.send_message(text, ephemeral=True)

    @logs.command(description="Stop posting logs to a channel")
    @app_commands.rename(log_type="type")
    @app_commands.choices(log_type=SETUP_CHOICES)
    async def off(self, interaction: discord.Interaction, log_type: str = "all"):
        for t in (list(LOG_TYPES) if log_type == "all" else [log_type]):
            self.bot.db.set_setting(LOG_TYPES[t][0], "")
        await interaction.response.send_message(
            "Channel posting turned off. Events are still kept for search.", ephemeral=True)

    @logs.command(description="Show which channel gets which log")
    async def status(self, interaction: discord.Interaction):
        settings = self.bot.db.settings()
        lines = [f"**{label}:** " + (f"<#{settings[key]}>" if settings.get(key) else "off")
                 for key, label in LOG_TYPES.values()]
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @logs.command(description="Search and filter stored log events")
    @app_commands.rename(log_type="type")
    @app_commands.describe(text="Word to look for", user="Events that involve this user",
                           days="Only the last N days")
    @app_commands.choices(log_type=TYPE_CHOICES)
    async def search(self, interaction: discord.Interaction, log_type: str = "",
                     text: app_commands.Range[str, 1, 100] | None = None,
                     user: discord.User | None = None,
                     days: app_commands.Range[int, 1, 365] | None = None,
                     page: app_commands.Range[int, 1, 10000] = 1):
        rows, total = self.bot.db.search_events(
            log_type, text or "", str(user.id) if user else "", days or 0, page, PAGE_SIZE)
        pages = max(1, -(-total // PAGE_SIZE))
        embed = discord.Embed(title=f"Logs: {total} match(es)", color=0x5865F2)
        for row in rows:
            embed.add_field(
                name=f"[{row['type']}] {row['title']}"[:256],
                value=f"<t:{int(row['created'])}:f>\n{row['detail'][:450]}", inline=False)
        if not rows:
            embed.description = "Nothing found on this page."
        embed.set_footer(text=f"Page {page} of {pages}")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    def ours(self, guild_id) -> bool:
        return guild_id == self.bot.config.guild_id

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if self.ours(member.guild.id):
            await self.bot.send_log("log_members", make(
                "Member joined", 0x57F287, Member=who(member),
                Account_created=discord.utils.format_dt(member.created_at, "R")))

    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload):
        if self.ours(payload.guild_id):
            await self.bot.send_log("log_members", make("Member left", 0xFEE75C,
                                                        Member=who(payload.user)))

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload):
        if not self.ours(payload.guild_id):
            return
        message = payload.cached_message
        if message and message.author.bot:
            return
        fields = {"Channel": f"<#{payload.channel_id}>",
                  "Author": who(message.author) if message else "unknown (not in cache)"}
        if message and message.content:
            fields["Content"] = message.content
        if message and message.attachments:
            fields["Attachments"] = ", ".join(a.filename for a in message.attachments)
        await self.bot.send_log("log_messages", make("Message deleted", 0xED4245, **fields))

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload):
        if self.ours(payload.guild_id):
            await self.bot.send_log("log_messages", make(
                "Messages bulk deleted", 0xED4245, Channel=f"<#{payload.channel_id}>",
                Count=len(payload.message_ids)))

    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        # Only fires for cached messages; content is empty without the message content intent.
        if not after.guild or not self.ours(after.guild.id) or after.author.bot:
            return
        if before.content == after.content:
            return
        await self.bot.send_log("log_messages", make(
            "Message edited", 0xFEE75C, Channel=f"<#{after.channel.id}>", Author=who(after.author),
            Before=before.content, After=after.content, Link=after.jump_url))

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry):
        """Actions done through Discord itself (manual bans, role and channel changes...)."""
        if not self.ours(entry.guild.id) or entry.user_id == self.bot.user.id:
            return
        target = getattr(entry.target, "name", None) or getattr(entry.target, "id", "-")
        before, after = dict(entry.before), dict(entry.after)
        changes = "\n".join(
            f"{key}: {describe(before.get(key))} -> {describe(after.get(key))}"
            for key in dict.fromkeys([*before, *after]))
        fields = {"By": who(entry.user_id), "Target": f"{target} ({getattr(entry.target, 'id', '-')})"}
        if entry.reason:
            fields["Reason"] = entry.reason
        if changes:
            fields["Changes"] = changes
        await self.bot.send_log("log_server", make(
            entry.action.name.replace("_", " ").capitalize(), **fields))

    @commands.Cog.listener()
    async def on_app_command_completion(self, interaction, command):
        # Arguments are deliberately not logged: they can contain tokens or personal data.
        audit_log.info("command /%s user=%s channel=%s", command.qualified_name,
                       interaction.user.id, interaction.channel_id)
        await self.bot.send_log("log_audit", make(
            f"/{command.qualified_name}", User=who(interaction.user),
            Channel=f"<#{interaction.channel_id}>"))


async def setup(bot):
    await bot.add_cog(Logs(bot))
