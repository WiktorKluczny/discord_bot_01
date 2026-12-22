import logging

import discord
from discord import app_commands
from discord.ext import commands

from .db import Database

DANGEROUS = ("administrator", "manage_guild", "manage_roles", "manage_channels", "manage_messages",
             "manage_webhooks", "kick_members", "ban_members", "moderate_members",
             "mention_everyone")


class CyberBot(commands.Bot):
    def __init__(self, config):
        intents = discord.Intents.default()
        intents.members = True  # privileged: enable "Server Members Intent" in the portal
        super().__init__(command_prefix=commands.when_mentioned, intents=intents,
                         allowed_mentions=discord.AllowedMentions.none(), help_command=None)
        self.config = config
        self.db = Database(config.db_path)
        self.log = logging.getLogger("cyberbot")
        self.tree.on_error = self.on_tree_error

    async def load_cogs(self):
        guild = discord.Object(self.config.guild_id)
        for name in ("general", "moderation", "tools"):
            await self.load_extension(f"bot.cogs.{name}")
        for command in self.tree.get_commands():
            self.tree.add_command(command, guild=guild, override=True)
        self.tree.clear_commands(guild=None)
        for command in self.tree.get_commands(guild=guild):
            command.guild_only = True

    async def setup_hook(self):
        await self.load_cogs()
        await self.tree.sync(guild=discord.Object(self.config.guild_id))

    def safe_autorole(self, role: discord.Role) -> bool:
        """Never hand out a role with staff permissions automatically."""
        return (not role.is_default() and not role.managed and role < role.guild.me.top_role
                and not any(getattr(role.permissions, p) for p in DANGEROUS))

    async def on_ready(self):
        self.log.info("Logged in as %s", self.user)

    async def on_tree_error(self, interaction, error):
        original = getattr(error, "original", error)
        if isinstance(original, ValueError):
            message = str(original)
        elif isinstance(original, app_commands.CommandOnCooldown):
            message = f"Slow down, retry in {original.retry_after:.0f}s."
        elif isinstance(original, discord.Forbidden):
            message = "I'm missing a permission for that."
        else:
            self.log.error("Command failed", exc_info=original)
            message = "Something went wrong. The error was logged."
        send = (interaction.followup.send if interaction.response.is_done()
                else interaction.response.send_message)
        try:
            await send(message, ephemeral=True)
        except discord.HTTPException:
            pass
