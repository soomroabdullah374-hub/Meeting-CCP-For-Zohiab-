"""Entry point of the agent container. The runner passes everything in environment variables."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys

from redis.asyncio import Redis

from ccp_common.config import Settings


async def main() -> int:
    from .session import Session, write_late_notes

    # Taken out of the environment, so no child process (the browsers) inherits them.
    meeting_id = os.environ["MEETING_ID"]
    config = json.loads(os.environ.pop("CCP_CONFIG"))
    token = os.environ.pop("CCP_TOKEN", "")
    settings = Settings.load(config.get("settings"))
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY", "AZURE_SPEECH_KEY", "ELEVENLABS_API_KEY"):
        os.environ.pop(name, None)
    redis = Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    if os.environ.get("NOTES_ONLY") == "1":
        await write_late_notes(meeting_id=meeting_id, config=config, redis=redis, settings=settings)
        return 0
    session = Session(
        meeting_id=meeting_id,
        config=config,
        token=token,
        redis=redis,
        settings=settings,
        jitsi={"url": os.environ["JITSI_URL"], "xmpp_domain": os.environ.get("JITSI_XMPP_DOMAIN", "meet.jitsi")},
    )
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, session.leave, "ended")
    try:
        await session.run()
    except Exception:
        # The runner sees the exit code, restarts the container, and reports a failure after two tries.
        logging.getLogger(__name__).exception("the agent stopped")
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    sys.exit(asyncio.run(main()))
