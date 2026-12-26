from django.db import models


class BudgetDay(models.Model):
    """The internal ledger: one row per provider and day."""

    provider = models.CharField(max_length=20)
    date = models.DateField()
    requests = models.PositiveIntegerField(default=0)
    tokens = models.PositiveIntegerField(default=0)
    characters = models.PositiveIntegerField(default=0)
    seconds = models.FloatField(default=0)

    class Meta:
        ordering = ["-date", "provider"]
        constraints = [models.UniqueConstraint(fields=["provider", "date"], name="budget_day_once")]


class PanelSetting(models.Model):
    """A value saved on the Settings page. Secrets are encrypted and never sent back."""

    name = models.CharField(max_length=60, primary_key=True)
    value = models.TextField()
