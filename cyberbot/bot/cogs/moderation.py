from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands


def hierarchy_error(interaction: discord.Interaction, target) -> str | None:
    """Stop moderators (and the bot) from acting on people at or above their own rank."""
    guild = interaction.guild
    if not isinstance(target, discord.Member):
        return None
    if target.id in (interaction.user.id, guild.owner_id, guild.me.id):
        return "You can't use this on yourself, the owner or the bot."
    if interaction.user.id != guild.owner_id and target.top_role >= interaction.user.top_role:
        return "That member's top role is not below yours."
    if target.top_role >= guild.me.top_role:
        return "That member's top role is not below mine."
    return None


@app_commands.default_permissions(moderate_members=True)
class Warn(app_commands.Group):
    def __init__(self, cog):
        super().__init__(name="warn", description="Warnings", guild_only=True)
        self.cog = cog

    @app_commands.command(description="Warn a member")
    async def add(self, interaction: discord.Interaction, member: discord.Member,
                  reason: app_commands.Range[str, 1, 400]):
        if error := hierarchy_error(interaction, member):
            return await interaction.response.send_message(error, ephemeral=True)
        self.cog.bot.db.add_warning(member.id, interaction.user.id, reason)
        await interaction.response.send_message(f"Warned {member.mention}.", ephemeral=True)
        await self.cog.log(interaction, "Warn", member, reason)

    @app_commands.command(description="Show a member's warnings")
    async def list(self, interaction: discord.Interaction, member: discord.User):
        rows = self.cog.bot.db.warnings(member.id)
        text = "\n".join(f"<t:{int(r['created'])}:d> by <@{r['mod_id']}>: {r['reason']}"
                         for r in rows[-10:]) or "No warnings."
        embed = discord.Embed(title=f"Warnings for {member} ({len(rows)})", description=text[:4096])
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(description="Delete all warnings of a member")
    async def clear(self, interaction: discord.Interaction, member: discord.User):
        count = self.cog.bot.db.clear_warnings(member.id)
        await interaction.response.send_message(f"Removed {count} warning(s).", ephemeral=True)
        await self.cog.log(interaction, "Warnings cleared", member, f"{count} removed")


class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.warn = Warn(self)

    def get_app_commands(self):
        return [*super().get_app_commands(), self.warn]

    async def cog_load(self):
        self.bot.tree.add_command(self.warn, guild=discord.Object(self.bot.config.guild_id),
                                  override=True)

    async def log(self, interaction, action, target, reason):
        channel = interaction.guild.get_channel(int(self.bot.db.get_setting("log_channel") or 0))
        if not channel:
            return
        embed = discord.Embed(title=action, color=0xED4245, timestamp=discord.utils.utcnow())
        embed.add_field(name="Target", value=f"{target} ({target.id})")
        embed.add_field(name="Moderator", value=interaction.user.mention)
        embed.add_field(name="Reason", value=reason[:1024], inline=False)
        try:
            await channel.send(embed=embed)
        except discord.HTTPException:
            self.bot.log.warning("Could not write to the mod log channel")

    async def _act(self, interaction, member, action, reason, coro_factory):
        if error := hierarchy_error(interaction, member):
            return await interaction.response.send_message(error, ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        await coro_factory()
        await interaction.followup.send(f"{action}: {member}", ephemeral=True)
        await self.log(interaction, action, member, reason)

    @app_commands.command(description="Kick a member")
    @app_commands.default_permissions(kick_members=True)
    async def kick(self, interaction: discord.Interaction, member: discord.Member,
                   reason: str = "No reason given"):
        await self._act(interaction, member, "Kick", reason, lambda: member.kick(reason=reason[:500]))

    @app_commands.command(description="Ban a user")
    @app_commands.default_permissions(ban_members=True)
    async def ban(self, interaction: discord.Interaction, user: discord.User,
                  reason: str = "No reason given",
                  delete_days: app_commands.Range[int, 0, 7] = 0):
        target = interaction.guild.get_member(user.id) or user
        await self._act(interaction, target, "Ban", reason, lambda: interaction.guild.ban(
            target, reason=reason[:500], delete_message_seconds=delete_days * 86400))

    @app_commands.command(description="Unban a user (paste the user ID)")
    @app_commands.default_permissions(ban_members=True)
    async def unban(self, interaction: discord.Interaction, user: discord.User,
                    reason: str = "No reason given"):
        await interaction.response.defer(ephemeral=True)
        try:
            await interaction.guild.unban(user, reason=reason[:500])
        except discord.NotFound:
            return await interaction.followup.send("That user is not banned.", ephemeral=True)
        await interaction.followup.send(f"Unbanned {user}.", ephemeral=True)
        await self.log(interaction, "Unban", user, reason)

    @app_commands.command(description="Time out a member")
    @app_commands.default_permissions(moderate_members=True)
    async def timeout(self, interaction: discord.Interaction, member: discord.Member,
                      minutes: app_commands.Range[int, 1, 40320], reason: str = "No reason given"):
        await self._act(interaction, member, "Timeout", f"{reason} ({minutes} min)",
                        lambda: member.timeout(timedelta(minutes=minutes), reason=reason[:500]))

    @app_commands.command(description="Remove a timeout")
    @app_commands.default_permissions(moderate_members=True)
    async def untimeout(self, interaction: discord.Interaction, member: discord.Member):
        await self._act(interaction, member, "Timeout removed", "-", lambda: member.timeout(None))

    @app_commands.command(description="Delete recent messages in this channel")
    @app_commands.default_permissions(manage_messages=True)
    async def purge(self, interaction: discord.Interaction,
                    amount: app_commands.Range[int, 1, 100]):
        await interaction.response.defer(ephemeral=True)
        deleted = await interaction.channel.purge(limit=amount)
        await interaction.followup.send(f"Deleted {len(deleted)} messages.", ephemeral=True)
        await self.log(interaction, "Purge", interaction.channel, f"{len(deleted)} messages")

    @app_commands.command(description="Set slowmode for this channel")
    @app_commands.default_permissions(manage_channels=True)
    async def slowmode(self, interaction: discord.Interaction,
                       seconds: app_commands.Range[int, 0, 21600]):
        await interaction.channel.edit(slowmode_delay=seconds)
        await interaction.response.send_message(f"Slowmode: {seconds}s", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Moderation(bot))
