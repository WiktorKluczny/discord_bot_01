import asyncio
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from aiohttp import web

from bot.config import load_config
from bot.core import CyberBot
from web.app import create_app


async def main():
    folder = Path(__file__).parent / "logs"
    folder.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(),
                  RotatingFileHandler(folder / "bot.log", maxBytes=1_000_000, backupCount=5,
                                      encoding="utf-8")])
    config = load_config()
    bot = CyberBot(config)
    runner = web.AppRunner(create_app(bot))
    await runner.setup()
    await web.TCPSite(runner, config.web_host, config.web_port).start()
    logging.info("Dashboard: %s", config.base_url)
    try:
        async with bot:
            await bot.start(config.token)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
