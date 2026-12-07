from django.db import migrations


def seed_missing_policies(apps, schema_editor):
    """Default policies added since 0033 (macroturbulence, Gaia correlations) for existing projects."""
    Project = apps.get_model('stars', 'Project')
    Policy = apps.get_model('analysis', 'ParameterConsensusPolicy')
    from analysis.services.consensus_defaults import seed_project_consensus_policies

    for project in Project.objects.all().iterator():
        seed_project_consensus_policies(project, policy_model=Policy)


class Migration(migrations.Migration):

    dependencies = [
        ('analysis', '0033_gaia_dr4_consensus_priority'),
    ]

    operations = [
        migrations.RunPython(seed_missing_policies, migrations.RunPython.noop),
    ]
