from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from .. import embeds


class General(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(description="List all commands")
    async def help(self, interaction: discord.Interaction):
        embed = discord.Embed(title="Commands", color=0x5865F2)
        for cog_name, cog in self.bot.cogs.items():
            lines = []
            for cmd in cog.get_app_commands():
                if isinstance(cmd, app_commands.Group):
                    lines += [f"`/{cmd.name} {sub.name}`" for sub in cmd.commands]
                else:
                    lines.append(f"`/{cmd.name}`")
            if lines:
                embed.add_field(name=cog_name, value=" ".join(lines)[:1024], inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(description="Bot latency")
    async def ping(self, interaction: discord.Interaction):
        await interaction.response.send_message(f"Pong: {self.bot.latency * 1000:.0f} ms")

    @app_commands.command(description="Information about this server")
    async def serverinfo(self, interaction: discord.Interaction):
        g = interaction.guild
        embed = discord.Embed(title=g.name, color=0x5865F2)
        embed.add_field(name="Members", value=g.member_count)
        embed.add_field(name="Channels", value=len(g.channels))
        embed.add_field(name="Roles", value=len(g.roles))
        embed.add_field(name="Created", value=discord.utils.format_dt(g.created_at, "D"))
        if g.icon:
            embed.set_thumbnail(url=g.icon.url)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(description="Information about a member")
    async def userinfo(self, interaction: discord.Interaction, member: discord.Member | None = None):
        member = member or interaction.user
        embed = discord.Embed(title=str(member), color=member.color)
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="ID", value=member.id)
        embed.add_field(name="Account created", value=discord.utils.format_dt(member.created_at, "R"))
        if member.joined_at:
            embed.add_field(name="Joined", value=discord.utils.format_dt(member.joined_at, "R"))
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(description="Show a member's avatar")
    async def avatar(self, interaction: discord.Interaction, member: discord.Member | None = None):
        member = member or interaction.user
        embed = discord.Embed(title=member.display_name).set_image(url=member.display_avatar.url)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(description="Create a native Discord poll")
    @app_commands.describe(options="2-10 answers separated by |", hours="Duration in hours")
    async def poll(self, interaction: discord.Interaction, question: app_commands.Range[str, 1, 300],
                   options: str, hours: app_commands.Range[int, 1, 168] = 24):
        answers = [o.strip() for o in options.split("|") if o.strip()]
        if not 2 <= len(answers) <= 10 or any(len(a) > 55 for a in answers):
            await interaction.response.send_message(
                "Give 2-10 answers of at most 55 characters, separated by `|`.", ephemeral=True)
            return
        poll = discord.Poll(question=question, duration=timedelta(hours=hours))
        for answer in answers:
            poll.add_answer(text=answer)
        await interaction.response.send_message(poll=poll)

    # custom commands, edited in the dashboard
    @app_commands.command(description="Run a custom command")
    async def tag(self, interaction: discord.Interaction, name: str):
        tag = self.bot.db.tags().get(name)
        if not tag:
            await interaction.response.send_message("No such tag.", ephemeral=True)
            return
        kwargs = {}
        if tag["content"]:
            kwargs["content"] = tag["content"]
        data = self.bot.db.get_embed(tag["embed"]) if tag["embed"] else None
        if data:
            kwargs["embed"] = embeds.build(data, server=interaction.guild.name)
        if not kwargs:
            await interaction.response.send_message("This tag is empty.", ephemeral=True)
            return
        await interaction.response.send_message(**kwargs)

    @tag.autocomplete("name")
    async def tag_names(self, interaction, current: str):
        return [app_commands.Choice(name=n, value=n)
                for n in self.bot.db.tags() if current.lower() in n][:25]

    @app_commands.command(description="Post a saved embed in this channel")
    @app_commands.default_permissions(manage_messages=True)
    async def embed(self, interaction: discord.Interaction, name: str):
        data = self.bot.db.get_embed(name)
        if not data:
            await interaction.response.send_message("No such embed.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        message = await interaction.channel.send(
            embed=embeds.build(data, server=interaction.guild.name))
        self.bot.db.add_sent(message.id, message.channel.id, name)
        await interaction.followup.send("Sent.", ephemeral=True)

    @embed.autocomplete("name")
    async def embed_names(self, interaction, current: str):
        return [app_commands.Choice(name=n, value=n)
                for n in self.bot.db.embeds() if current.lower() in n][:25]

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.guild.id != self.bot.config.guild_id:
            return
        settings = self.bot.db.settings()
        role = member.guild.get_role(int(settings.get("autorole") or 0))
        if role and self.bot.safe_autorole(role):
            try:
                await member.add_roles(role, reason="Autorole")
            except discord.HTTPException:
                self.bot.log.warning("Could not assign autorole")
        channel = member.guild.get_channel(int(settings.get("welcome_channel") or 0))
        data = self.bot.db.get_embed(settings.get("welcome_embed", ""))
        if channel and data:
            try:
                await channel.send(
                    content=member.mention,
                    embed=embeds.build(data, user=member.mention, server=member.guild.name,
                                       count=member.guild.member_count),
                    allowed_mentions=discord.AllowedMentions(users=[member]))
            except discord.HTTPException:
                self.bot.log.warning("Could not send welcome message")


async def setup(bot):
    await bot.add_cog(General(bot))
