from django.db import migrations


def prefer_gaia_dr4(apps, schema_editor):
    """
    Gaia DR4 is the release AOTS fetches: put it before DR3 in every source
    priority list that names DR3, and add default policies introduced since
    (e.g. RUWE).
    """
    Project = apps.get_model('stars', 'Project')
    Policy = apps.get_model('analysis', 'ParameterConsensusPolicy')
    from analysis.services.consensus_defaults import seed_project_consensus_policies

    for project in Project.objects.all().iterator():
        seed_project_consensus_policies(project, policy_model=Policy)
    for policy in Policy.objects.all().iterator():
        priority = list(policy.source_priority or [])
        if 'Gaia DR3' in priority and 'Gaia DR4' not in priority:
            priority.insert(priority.index('Gaia DR3'), 'Gaia DR4')
            policy.source_priority = priority
            policy.save(update_fields=['source_priority'])


class Migration(migrations.Migration):

    dependencies = [
        ('analysis', '0032_parameter_limit'),
        ('stars', '0010_star_reference'),
    ]

    operations = [
        migrations.RunPython(prefer_gaia_dr4, migrations.RunPython.noop),
    ]
