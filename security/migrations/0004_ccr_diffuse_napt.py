"""
Le CCR édite ET diffuse la NAPT (cahier de recette §12.4, parcours E2E-01
étape 7) : il lui manquait la permission DIFFUSE_NAPT, si bien que le bouton
« Diffuser » de son écran renvoyait systématiquement une erreur 403.
"""
from django.db import migrations


def forwards(apps, schema_editor):
    Permission = apps.get_model('security', 'Permission')
    Role = apps.get_model('security', 'Role')
    RolePermission = apps.get_model('security', 'RolePermission')
    role = Role.objects.filter(code_role='CCR').first()
    perm = Permission.objects.filter(code='DIFFUSE_NAPT').first()
    if role and perm:
        RolePermission.objects.get_or_create(role=role, permission=perm)


def backwards(apps, schema_editor):
    RolePermission = apps.get_model('security', 'RolePermission')
    RolePermission.objects.filter(role__code_role='CCR', permission__code='DIFFUSE_NAPT').delete()


class Migration(migrations.Migration):

    dependencies = [
        ('security', '0003_permissions_recette'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
