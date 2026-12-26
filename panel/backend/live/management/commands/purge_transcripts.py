from django.core.management.base import BaseCommand

from live.retention import purge


class Command(BaseCommand):
    help = "Delete transcript lines older than TRANSCRIPT_KEEP_DAYS now."

    def handle(self, *args, **options):
        self.stdout.write(f"Deleted {purge()} lines.")
