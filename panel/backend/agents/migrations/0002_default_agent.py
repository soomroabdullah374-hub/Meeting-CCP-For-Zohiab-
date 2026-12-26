from django.db import migrations


def create(apps, schema_editor):
    from agents.models import DEFAULT_CHARACTER

    Agent = apps.get_model("agents", "AgentProfile")
    Variant = apps.get_model("agents", "WakeVariant")
    if Agent.objects.exists():
        return
    agent = Agent.objects.create(name="CCP", character_prompt=DEFAULT_CHARACTER, is_default=True)
    for text, script in (("CCP", "latin"), ("C C P", "latin"), ("سی سی پی", "urdu"), ("سیسیپی", "urdu")):
        Variant.objects.create(agent=agent, text=text, script=script)


class Migration(migrations.Migration):
    dependencies = [("agents", "0001_initial")]
    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
