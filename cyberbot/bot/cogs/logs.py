"""Server logs. Each category goes to the channel chosen in the dashboard (empty = off)."""
import logging

import discord
from discord.ext import commands

audit_log = logging.getLogger("cyberbot.audit")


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
