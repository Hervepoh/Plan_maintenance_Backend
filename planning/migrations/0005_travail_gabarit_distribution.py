import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('planning', '0004_alter_travail_niveau_coupure'),
        ('referentiel', '0005_centrale_region'),
    ]

    operations = [
        migrations.AddField(
            model_name='travail',
            name='sous_segment',
            field=models.CharField(blank=True, null=True, max_length=20, choices=[
                ('POSTE_SOURCE', 'Distribution poste source'),
                ('RESEAU_HTA', 'Distribution réseau HTA'),
                ('RESEAU_BT', 'Distribution réseau BT'),
            ]),
        ),
        migrations.AddField(
            model_name='travail',
            name='region_electrique',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='travaux', to='referentiel.region'),
        ),
        migrations.AddField(
            model_name='travail',
            name='unite_exploitation',
            field=models.CharField(blank=True, max_length=150),
        ),
        migrations.AddField(
            model_name='travail',
            name='nom_depart',
            field=models.CharField(blank=True, max_length=150),
        ),
        migrations.AddField(
            model_name='travail',
            name='type_ouvrage',
            field=models.CharField(blank=True, null=True, max_length=30, choices=[
                ('TRANSFO_HTB_HTA', 'Transformateur HTB/HTA'),
                ('RAME_HTA', 'Rame HTA'),
                ('CELLULE_DEPART_HTA', 'Cellule départ HTA'),
                ('LIGNE_HTA', 'Ligne HTA'),
                ('POSTE_HTA_BT_POTEAU', 'Poste HTA/BT sur poteau'),
                ('POSTE_HTA_BT_CABINE', 'Poste HTA/BT en cabine'),
                ('POSTE_HTA_HTA', 'Poste HTA/HTA'),
                ('OCR', 'OCR (IACM, PMR, etc.)'),
                ('LIGNE_BT', 'Ligne / réseau BT'),
                ('BRANCHEMENT_BT', 'Branchements BT'),
                ('AUTRE', 'Autre'),
            ]),
        ),
        migrations.AddField(
            model_name='travail',
            name='nature_travaux',
            field=models.CharField(blank=True, null=True, max_length=30, choices=[
                ('MAINTENANCE', 'Maintenance'),
                ('NOUVELLE_CONSTRUCTION', 'Nouvelle construction'),
                ('DEPLACEMENT', 'Déplacement'),
                ('AUTRE', 'Autre'),
            ]),
        ),
        migrations.AddField(
            model_name='travail',
            name='source_financement',
            field=models.CharField(blank=True, null=True, max_length=20, choices=[
                ('CAPEX_INTERNE', 'Projet CAPEX interne'),
                ('OPEX', 'OPEX'),
                ('PFOR', 'PFOR'),
                ('PARSEC', 'PARSEC'),
                ('AUTRE', 'Autre'),
            ]),
        ),
        migrations.AddField(
            model_name='travail',
            name='code_projet',
            field=models.CharField(blank=True, max_length=50),
        ),
        migrations.AddField(
            model_name='travail',
            name='responsable_travaux',
            field=models.CharField(blank=True, max_length=150),
        ),
    ]
