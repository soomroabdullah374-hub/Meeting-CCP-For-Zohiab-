import logging
import socket
import time

import redis
from budgets import store
from ccp_common import messages
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from live import handlers

from live.retention import purge

log = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Save agent events, watch for lost agents and delete old transcripts."

    def handle(self, *args, **options):
        name = socket.gethostname()
        last_tick = last_purge = 0.0
        store.seed_counters()
        while True:
            try:
                r = store.client()
                self.ensure_group(r)
                # Entries this consumer read before a crash come first.
                self.read(r, name, "0", block=None)
                while True:
                    self.read(r, name, ">", block=1000)
                    now = time.monotonic()
                    if now - last_tick > 5:
                        handlers.tick()
                        last_tick = now
                    if not last_purge or now - last_purge > 3600:
                        purge()
                        last_purge = now
                    close_old_connections()
            except redis.ConnectionError as exc:
                log.warning("redis is unreachable: %s", exc)
                time.sleep(2)
            except redis.ResponseError as exc:
                if "NOGROUP" not in str(exc):
                    raise
                log.warning("redis lost its data, starting again")
                store.seed_counters()

    @staticmethod
    def ensure_group(r):
        try:
            r.xgroup_create(messages.EVENTS_STREAM, messages.EVENTS_GROUP, id="0", mkstream=True)
        except redis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    @staticmethod
    def read(r, name, start, block):
        while True:
            reply = r.xreadgroup(
                messages.EVENTS_GROUP, name, {messages.EVENTS_STREAM: start}, count=50, block=block
            )
            entries = reply[0][1] if reply else []
            for entry_id, fields in entries:
                try:
                    handlers.handle(messages.decode(fields or {}))
                except (ValueError, KeyError, TypeError) as exc:
                    log.error("dropped a bad event %s: %s", entry_id, exc)
                r.xack(messages.EVENTS_STREAM, messages.EVENTS_GROUP, entry_id)
                r.xdel(messages.EVENTS_STREAM, entry_id)
            if start == ">" or not entries:
                return
