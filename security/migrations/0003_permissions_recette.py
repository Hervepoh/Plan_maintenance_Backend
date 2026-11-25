"""
Ajustements des droits suite à la recette utilisateur (RAPPORT TESTS) :

- Nouvelle permission PROGRAM_TRAVAUX : la PROGRAMMATION d'un travail
  (date programmée, chargé de consignation) est distincte de la
  PLANIFICATION et relève du CCR, pas du gestionnaire de planification.
- Le gestionnaire de planification doit pouvoir créer un planning et y
  ajouter des travaux directement depuis son accueil / le calendrier.

Migration idempotente : ne crée rien si les rôles n'existent pas encore
(la commande seed_all les créera avec les mêmes droits).
"""
from django.db import migrations


GRANTS = {
    'ADMIN': ['PROGRAM_TRAVAUX'],
    'CCR': ['PROGRAM_TRAVAUX'],
    'GESTIONNAIRE': ['CREATE_PLANNING', 'UPDATE_PLANNING', 'CREATE_TRAVAIL', 'UPDATE_TRAVAIL'],
}


def forwards(apps, schema_editor):
    Permission = apps.get_model('security', 'Permission')
    Role = apps.get_model('security', 'Role')
    RolePermission = apps.get_model('security', 'RolePermission')

    Permission.objects.get_or_create(
        code='PROGRAM_TRAVAUX',
        defaults={
            'nom': 'Programmer un travail',
            'module': 'PLAN',
            'description': "Fixer la date programmée et le chargé de consignation d'un travail planifié.",
        },
    )

    for role_code, codes in GRANTS.items():
        role = Role.objects.filter(code_role=role_code).first()
        if not role:
            continue
        for code in codes:
            perm = Permission.objects.filter(code=code).first()
            if perm:
                RolePermission.objects.get_or_create(role=role, permission=perm)


def backwards(apps, schema_editor):
    Permission = apps.get_model('security', 'Permission')
    Permission.objects.filter(code='PROGRAM_TRAVAUX').delete()


class Migration(migrations.Migration):

    dependencies = [
        ('security', '0002_initial'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
