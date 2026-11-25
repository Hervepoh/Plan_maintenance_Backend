import math
import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import models, transaction, IntegrityError
from django.utils import timezone
from django.utils.translation import gettext as _

from pilotage.models import Workflow, WorkflowStep
from user.models import Utilisateur, EntiteMetier
from referentiel.models import Reference, Region


def next_sequence_code(model, field, prefix, width=4):
    """
    Prochain code séquentiel « {prefix}{n:0width} » pour `model.field`.
    Basé sur le plus grand numéro existant (et non sur un count(), qui
    produit des doublons après une suppression).
    """
    last = (model.objects.filter(**{f"{field}__startswith": prefix})
            .order_by(f"-{field}").values_list(field, flat=True).first())
    number = 1
    if last:
        try:
            number = int(str(last)[len(prefix):].split('-')[0]) + 1
        except (ValueError, IndexError):
            number = model.objects.filter(**{f"{field}__startswith": prefix}).count() + 1
    return f"{prefix}{number:0{width}d}"


def save_with_unique_code(instance, field, make_code, save_super, attempts=5):
    """
    Sauvegarde en générant un code unique. En cas de collision (deux
    créations simultanées), le code est régénéré et l'enregistrement
    retenté dans un savepoint.
    """
    if getattr(instance, field):
        return save_super()
    for attempt in range(attempts):
        setattr(instance, field, make_code())
        try:
            with transaction.atomic():
                return save_super()
        except IntegrityError:
            setattr(instance, field, '')
            if attempt == attempts - 1:
                raise


class TypeActivite(models.Model):
    id = models.UUIDField(_('id'), default=uuid.uuid4, unique=True, primary_key=True, editable=False)
    libelle = models.CharField(max_length=100)
    entite_metier = models.ForeignKey('user.EntiteMetier', on_delete=models.PROTECT, null=True, blank=True, related_name='types_activite')
    date_creation = models.DateTimeField(auto_now_add=True, blank=True, null=True)

    def __str__(self):
        return self.libelle

    class Meta:
        ordering = ['libelle']


class Planning(models.Model):
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    nom = models.CharField(max_length=255)
    code = models.CharField(max_length=255, unique=True, blank=True)
    entite_metier = models.ForeignKey(EntiteMetier, on_delete=models.PROTECT, null=True, blank=True, related_name='plannings')
    workflow = models.ForeignKey(Workflow, on_delete=models.SET_NULL, null=True, blank=True)
    current_step = models.ForeignKey(WorkflowStep, on_delete=models.SET_NULL, null=True, blank=True)
    cree_par = models.ForeignKey(Utilisateur, on_delete=models.PROTECT, related_name='plannings_crees')
    modifie_par = models.ForeignKey(Utilisateur, on_delete=models.PROTECT, related_name='plannings_modifies', null=True, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)
    date_modification = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        save_with_unique_code(
            self, 'code', self._generate_code,
            lambda: super(Planning, self).save(*args, **kwargs),
        )

    def _generate_code(self):
        # Ex : PLAN-202405-0005
        prefix = f"PLAN-{timezone.now().strftime('%Y%m')}-"
        return next_sequence_code(Planning, 'code', prefix)

    def __str__(self):
        return f"{self.code} - {self.nom}"

    class Meta:
        ordering = ['-date_creation']


class Travail(models.Model):

    class Segment(models.TextChoices):
        DISTRIBUTION = "DISTRIBUTION", _("Distribution")
        TRANSPORT    = "TRANSPORT",    _("Transport")
        PRODUCTION   = "PRODUCTION",   _("Production")
        
    class Priorite(models.TextChoices):
        P1 = "P1", _("P1 - Urgent")
        P2 = "P2", _("P2 - Non urgent 1 à 7 jours")
        P3 = "P3", _("P3 -  Non urgent 7 jours")

    class TypeReseau(models.TextChoices):
        HTB = "HTB", _("HTB (Haute Tension)")
        HTA = "HTA", _("HTA (Moyenne Tension)")
        BT  = "BT",  _("BT (Basse Tension)")

    class UniteDuree(models.TextChoices):
        HEURES = "HEURES", _("Heures")
        JOURS  = "JOURS",  _("Jours")
        SEMAINES = "SEMAINES", _("Semaines")
        
    class TypeAlignement(models.TextChoices):
        TRANSPORT = "TRANSPORT",  _("transport")
        DISTRIBUTION_POSTE_SOURCE = "DISTRIBUTION_POSTE_SOURCE",  _("Distribution - Poste source")
        DISTRIBUTION_LIGNE = "DISTRIBUTION_LIGNE",  _("Distribution - Ligne")
        PRODUCTION = "PRODUCTION",  _("Production")

    class NiveauCoupure (models.TextChoices):
        POSTES = "POSTES", _("coupure au niveau du Postes(affecte tous les départs)")
        RAME  = "RAME", _("coupure au niveau de la Rame (affecte tous les départs de la rame)")
        DEPARTS = "DEPARTS", _("Départs (affecte seulement les départs concernés)")

    # ── Sous-ensembles de la Distribution (recette UAT) ──
    class SousSegment(models.TextChoices):
        POSTE_SOURCE = "POSTE_SOURCE", _("Distribution poste source")
        RESEAU_HTA   = "RESEAU_HTA",   _("Distribution réseau HTA")
        RESEAU_BT    = "RESEAU_BT",    _("Distribution réseau BT")

    class TypeOuvrage(models.TextChoices):
        TRANSFO_HTB_HTA     = "TRANSFO_HTB_HTA",     _("Transformateur HTB/HTA")
        RAME_HTA            = "RAME_HTA",            _("Rame HTA")
        CELLULE_DEPART_HTA  = "CELLULE_DEPART_HTA",  _("Cellule départ HTA")
        LIGNE_HTA           = "LIGNE_HTA",           _("Ligne HTA")
        POSTE_HTA_BT_POTEAU = "POSTE_HTA_BT_POTEAU", _("Poste HTA/BT sur poteau")
        POSTE_HTA_BT_CABINE = "POSTE_HTA_BT_CABINE", _("Poste HTA/BT en cabine")
        POSTE_HTA_HTA       = "POSTE_HTA_HTA",       _("Poste HTA/HTA")
        OCR                 = "OCR",                 _("OCR (IACM, PMR, etc.)")
        LIGNE_BT            = "LIGNE_BT",            _("Ligne / réseau BT")
        BRANCHEMENT_BT      = "BRANCHEMENT_BT",      _("Branchements BT")
        AUTRE               = "AUTRE",               _("Autre")

    class NatureTravaux(models.TextChoices):
        MAINTENANCE           = "MAINTENANCE",           _("Maintenance")
        NOUVELLE_CONSTRUCTION = "NOUVELLE_CONSTRUCTION", _("Nouvelle construction")
        DEPLACEMENT           = "DEPLACEMENT",           _("Déplacement")
        AUTRE                 = "AUTRE",                 _("Autre")

    class SourceFinancement(models.TextChoices):
        CAPEX_INTERNE = "CAPEX_INTERNE", _("Projet CAPEX interne")
        OPEX          = "OPEX",          _("OPEX")
        PFOR          = "PFOR",          _("PFOR")
        PARSEC        = "PARSEC",        _("PARSEC")
        AUTRE         = "AUTRE",         _("Autre")

    # Ouvrages autorisés par sous-ensemble Distribution
    OUVRAGES_PAR_SOUS_SEGMENT = {
        "POSTE_SOURCE": {"TRANSFO_HTB_HTA", "RAME_HTA", "CELLULE_DEPART_HTA", "AUTRE"},
        "RESEAU_HTA": {"LIGNE_HTA", "POSTE_HTA_BT_POTEAU", "POSTE_HTA_BT_CABINE",
                       "POSTE_HTA_HTA", "OCR", "AUTRE"},
        "RESEAU_BT": {"LIGNE_BT", "BRANCHEMENT_BT", "POSTE_HTA_BT_POTEAU",
                      "POSTE_HTA_BT_CABINE", "AUTRE"},
    }
    # Niveau de tension implicite de chaque sous-ensemble
    RESEAU_PAR_SOUS_SEGMENT = {"POSTE_SOURCE": "HTA", "RESEAU_HTA": "HTA", "RESEAU_BT": "BT"}

    STATUT_TRAVAUX = [
        ('BROUILLON', 'Brouillon'),
        ('SOUMIS', 'Soumis'),
        ('VALIDE', 'Validé'),
        ('EN_COURS', 'En cours'),
        ('TERMINE', 'Terminé'),
        ('REPORTE', 'Reporté')
    ]

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    planning = models.ForeignKey(Planning, on_delete=models.CASCADE, related_name='travaux')

    #  Identification
    segment = models.CharField(max_length=20, choices=Segment.choices)
    priorite = models.CharField(
        max_length=5,
        choices=Priorite.choices,
        default=Priorite.P3,
        null=True, blank=True
    )
    reference = models.ForeignKey(
        Reference, on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='travaux'
    )

    type_alignement = models.CharField(
        max_length=30, choices=TypeAlignement.choices,
        null=True, blank=True
    )
    niveau_coupure = models.CharField(
        max_length=20, choices = NiveauCoupure.choices,
        null=True, blank=True
    )
    #  Détails organisationnels
    entite_metier = models.ForeignKey(EntiteMetier, on_delete=models.PROTECT, null=True, blank=True, related_name='travaux')
    unite_demanderesse = models.ForeignKey('user.UniteDemanderesse', on_delete=models.SET_NULL, null=True, blank=True, related_name='travaux')
    type_travaux = models.ForeignKey(TypeActivite, on_delete=models.PROTECT, null=True, blank=True)
    type_reseau = models.CharField(max_length=10, choices=TypeReseau.choices, null=True, blank=True)
    consistance_travaux = models.TextField(blank=True)

    #  Gabarit Distribution par sous-ensemble
    sous_segment = models.CharField(max_length=20, choices=SousSegment.choices, null=True, blank=True)
    region_electrique = models.ForeignKey(Region, on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name='travaux')
    unite_exploitation = models.CharField(max_length=150, blank=True)
    nom_depart = models.CharField(max_length=150, blank=True)
    type_ouvrage = models.CharField(max_length=30, choices=TypeOuvrage.choices, null=True, blank=True)
    nature_travaux = models.CharField(max_length=30, choices=NatureTravaux.choices, null=True, blank=True)
    source_financement = models.CharField(max_length=20, choices=SourceFinancement.choices, null=True, blank=True)
    code_projet = models.CharField(max_length=50, blank=True)
    responsable_travaux = models.CharField(max_length=150, blank=True)

    #  Localisation & Consistance (DISTRIBUTION)
    troncons_consignes = models.TextField(blank=True)
    localites_impactees = models.CharField(max_length=255, blank=True)
    moyens_mis_en_oeuvre = models.TextField(blank=True)

    #  Charges de consignation (DISTRIBUTION + TRANSPORT)
    charge_consignation = models.ForeignKey(Utilisateur, on_delete=models.SET_NULL, null=True, blank=True)

    #  Programmation Temporelle
    heure_debut_planifie = models.DateTimeField(null=True, blank=True)
    duree = models.PositiveIntegerField(null=True, blank=True)
    unite_duree = models.CharField(max_length=10, choices=UniteDuree.choices, default=UniteDuree.HEURES)
    heure_fin_planifie = models.DateTimeField(null=True, blank=True)
    date_programmee = models.DateField(null=True, blank=True)
    nombre_jours_avant_travaux = models.IntegerField(null=True, blank=True)

    #  Indicateurs d'Impact (PRODUCTION)
    disponibilite_mecanique_mw = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    prevision_puissance_sollicitee = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    prevision_puissance_interrompue = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    prevision_enf_mwh = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    centrale_thermique_sollicitee = models.ForeignKey('referentiel.Centrale', on_delete=models.SET_NULL, null=True, blank=True)
    qte_fuel_sollicitee = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    observations = models.TextField(blank=True)

    #  Statut
    statut_travaux = models.CharField(max_length=20, choices=STATUT_TRAVAUX, default='BROUILLON')
    statut_probleme = models.BooleanField(default=False)
    probleme_rencontre = models.TextField(blank=True)
    travail_en_alignement = models.BooleanField(default=False)
    date_report_travaux = models.DateField(null=True, blank=True)

    #  Audit
    cree_par = models.ForeignKey(Utilisateur, on_delete=models.PROTECT, related_name='travaux_crees')
    modifie_par = models.ForeignKey(Utilisateur, on_delete=models.PROTECT, related_name='travaux_modifies', null=True, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)
    date_modification = models.DateTimeField(auto_now=True)

             
    UNITE_EN_HEURES = {'HEURES': 1, 'JOURS': 24, 'SEMAINES': 24 * 7}

    def duree_en_heures(self):
        if not self.duree:
            return None
        return self.duree * self.UNITE_EN_HEURES.get(self.unite_duree or 'HEURES', 1)

    def save(self, *args, **kwargs):
        # Déterminer le type_alignement automatiquement
        if not self.type_alignement and self.reference:
            self.type_alignement = self._determiner_type_alignement()

        # Distribution : le niveau de tension découle du sous-ensemble
        if self.sous_segment and not self.type_reseau:
            self.type_reseau = self.RESEAU_PAR_SOUS_SEGMENT.get(self.sous_segment)

        # Fin planifiée = début + durée (heures, jours ou semaines)
        heures = self.duree_en_heures()
        if self.heure_debut_planifie and heures:
            self.heure_fin_planifie = self.heure_debut_planifie + timedelta(hours=heures)

        # ENF prévue (MWh) = puissance interrompue (MW) × durée (h), si non saisie
        if self.prevision_enf_mwh is None and self.prevision_puissance_interrompue is not None and heures:
            self.prevision_enf_mwh = (Decimal(self.prevision_puissance_interrompue) * Decimal(heures)).quantize(Decimal('0.01'))

        if self.date_programmee and self.heure_debut_planifie:
            debut_local = timezone.localtime(self.heure_debut_planifie) if timezone.is_aware(self.heure_debut_planifie) else self.heure_debut_planifie
            self.nombre_jours_avant_travaux = (debut_local.date() - self.date_programmee).days
        elif not self.date_programmee:
            self.nombre_jours_avant_travaux = None

        super().save(*args, **kwargs)

    @staticmethod
    def heures_entre(debut, fin):
        """Durée entière (arrondie au supérieur) en heures entre deux datetimes."""
        return max(1, math.ceil((fin - debut).total_seconds() / 3600))
        
    def _determiner_type_alignement(self):
        if self.segment == 'TRANSPORT':
         return self.TypeAlignement.TRANSPORT
        if self.segment == 'PRODUCTION':
            return self.TypeAlignement.PRODUCTION
        if self.segment == 'DISTRIBUTION':
        # On regarde le SEGMENT de la Reference (ex: "DISTRIBUTION-MAINTENANCE POSTES")
            segment_item = self.reference.items.filter(  # type: ignore[attr-defined]
                type__nom='SEGMENT'
            ).first()
            if segment_item and 'MAINTENANCE POSTES' in segment_item.valeur.upper():
                return self.TypeAlignement.DISTRIBUTION_POSTE_SOURCE
            return self.TypeAlignement.DISTRIBUTION_LIGNE
        return None

    def __str__(self):
        return self.reference.valeur if self.reference else str(self.id)

    class Meta:
        ordering = ['-date_creation']


class PropositionAlignement(models.Model):

    class Statut(models.TextChoices):
        EN_ATTENTE = "EN_ATTENTE", _("En attente")
        ACCEPTEE   = "ACCEPTEE",   _("Acceptée")
        REFUSEE    = "REFUSEE",    _("Refusée")
        BLOQUEE    = "BLOQUEE",    _("Bloquée - Conflit charge consignation")

    class TypeProposition(models.TextChoices):
        ALIGNEMENT_TRANSPORT = "ALIGNEMENT_TRANSPORT", _("Alignement sur transport")
        ALIGNEMENT_TRAVAUX   = "ALIGNEMENT_TRAVAUX",   _("Alignement entre travaux")

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)

    # Le planning concerné par la proposition
    planning = models.ForeignKey(Planning, on_delete=models.CASCADE,related_name='propositions')

    # Le travail qu'on propose de modifier
    travail_a_modifier = models.ForeignKey(Travail, on_delete=models.CASCADE,related_name='propositions_modification')

    # Le travail de référence (celui sur lequel on aligne)
    travail_reference = models.ForeignKey(Travail, on_delete=models.CASCADE,related_name='propositions_reference',null=True, blank=True)

    type_proposition = models.CharField(max_length=30, choices=TypeProposition.choices)

    # Infos sur les types de travaux pour aider le gestionnaire
    type_travaux_reference = models.CharField(max_length=100, blank=True)
    type_travaux_a_modifier = models.CharField(max_length=100, blank=True)
    priorite_travail = models.CharField(max_length=5, blank=True)

    # Anciens horaires
    ancien_debut = models.DateTimeField()
    ancienne_fin = models.DateTimeField(null=True, blank=True)

    # Nouveaux horaires proposés
    nouveau_debut = models.DateTimeField()
    nouvelle_fin = models.DateTimeField(null=True, blank=True)

    # Raison et notes
    raison = models.TextField(blank=True)
    note_compatibilite_types = models.TextField(blank=True)

    # Conflit charge de consignation
    conflit_charge_consignation = models.BooleanField(default=False)
    detail_conflit = models.TextField(blank=True)

    statut = models.CharField(max_length=20, choices=Statut.choices,default=Statut.EN_ATTENTE)

    cree_par = models.ForeignKey(Utilisateur, on_delete=models.SET_NULL,null=True, related_name='propositions_creees')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Proposition {self.type_proposition} - {self.travail_a_modifier}"

    class Meta:
        ordering = ['-created_at']