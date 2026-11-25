from django.utils import timezone
from rest_framework import serializers

from .models import Planning, Travail, TypeActivite, PropositionAlignement
from user.models import Utilisateur, EntiteMetier, UniteDemanderesse
from user.serializers import UniteDemanderesseSerializer
from referentiel.models import Centrale, Reference, Region
from referentiel.serializers import CentraleSerializer, ReferenceSerializer, RegionSerializer
from pilotage.serializers import WorkflowStepSerializer, WorkflowShortSerializer
from pilotage.models import WorkflowStep, Workflow


# Correspondance segment de travail ↔ type d'entité métier
SEGMENT_ENTITE_TYPE = {'PRODUCTION': 'PROD', 'TRANSPORT': 'TRANS', 'DISTRIBUTION': 'DIST'}

# Niveaux de tension admis par segment
RESEAUX_PAR_SEGMENT = {
    'TRANSPORT': {'HTB'},
    'DISTRIBUTION': {'HTA', 'BT'},
    'PRODUCTION': {'HTB', 'HTA', 'BT'},
}


def entite_matches_segment(entite, segment):
    if entite is None or not segment:
        return True
    expected = SEGMENT_ENTITE_TYPE.get(segment)
    if entite.type:
        return entite.type == expected
    return (entite.name or '').upper().startswith(segment[:4])


class UtilisateurShortSerializer(serializers.ModelSerializer):
    class Meta:
        model = Utilisateur
        fields = ['id', 'username', 'first_name', 'last_name']


class EntiteMetierShortSerializer(serializers.ModelSerializer):
    class Meta:
        model = EntiteMetier
        fields = ['id', 'name']


class TypeActiviteSerializer(serializers.ModelSerializer):
    entite_metier = EntiteMetierShortSerializer(read_only=True)
    entite_metier_id = serializers.PrimaryKeyRelatedField(
        queryset=EntiteMetier.objects.all(), source='entite_metier',
        write_only=True, allow_null=True, required=False
    )

    class Meta:
        model = TypeActivite
        fields = ['id', 'libelle', 'entite_metier', 'entite_metier_id']


#  Planning

class PlanningSerializer(serializers.ModelSerializer):

    # READ
    entite_metier = EntiteMetierShortSerializer(read_only=True)
    workflow = WorkflowShortSerializer(read_only=True)
    current_step = WorkflowStepSerializer(read_only=True)
    cree_par = UtilisateurShortSerializer(read_only=True)
    modifie_par = UtilisateurShortSerializer(read_only=True)
    nb_travaux = serializers.IntegerField(read_only=True, required=False)

    # WRITE
    entite_metier_id = serializers.PrimaryKeyRelatedField(
        queryset=EntiteMetier.objects.all(), source='entite_metier',
        write_only=True, allow_null=True, required=False
    )
    # workflow_id / current_step_id : réservés à l'administration du workflow
    # (contrôle MANAGE_WORKFLOW dans PlanningViewSet.perform_update).
    workflow_id = serializers.PrimaryKeyRelatedField(
        queryset=Workflow.objects.all(), source='workflow',
        write_only=True, allow_null=True, required=False
    )
    current_step_id = serializers.PrimaryKeyRelatedField(
        queryset=WorkflowStep.objects.all(), source='current_step',
        write_only=True, allow_null=True, required=False
    )

    class Meta:
        model = Planning
        fields = [
            'id', 'nom', 'code',
            'date_creation', 'date_modification',
            # READ
            'entite_metier', 'workflow', 'current_step',
            'cree_par', 'modifie_par', 'nb_travaux',
            # WRITE
            'entite_metier_id', 'workflow_id', 'current_step_id',
        ]
        read_only_fields = ['code', 'date_creation', 'date_modification']

    def validate_nom(self, value):
        value = (value or '').strip()
        if not value:
            raise serializers.ValidationError("Le nom du planning est obligatoire.")
        return value


class PlanningLightSerializer(serializers.ModelSerializer):
    """Planning résumé, imbriqué dans chaque travail (évite des requêtes en cascade)."""
    entite_metier = EntiteMetierShortSerializer(read_only=True)
    current_step = WorkflowStepSerializer(read_only=True)

    class Meta:
        model = Planning
        fields = ['id', 'nom', 'code', 'entite_metier', 'current_step', 'date_creation']


#  Travail

class TravailSerializer(serializers.ModelSerializer):

    # READ
    planning = PlanningLightSerializer(read_only=True)
    type_travaux = TypeActiviteSerializer(read_only=True)
    cree_par = UtilisateurShortSerializer(read_only=True)
    modifie_par = UtilisateurShortSerializer(read_only=True)
    entite_metier = EntiteMetierShortSerializer(read_only=True)
    unite_demanderesse = UniteDemanderesseSerializer(read_only=True)
    reference = ReferenceSerializer(read_only=True)
    charge_consignation = UtilisateurShortSerializer(read_only=True)
    centrale_thermique_sollicitee = CentraleSerializer(read_only=True)
    region_electrique = RegionSerializer(read_only=True)
    # Relations inverses OneToOne (DDR / NAPT) — nécessaires pour l'affichage
    # du verrou DDR et du bouton "Terminer" (NAPT diffusée) côté frontend.
    demande_retrait = serializers.SerializerMethodField()
    note_arret = serializers.SerializerMethodField()
    est_programme = serializers.SerializerMethodField()

    # WRITE
    planning_id = serializers.PrimaryKeyRelatedField(
        queryset=Planning.objects.all(), source='planning', write_only=True
    )
    type_travaux_id = serializers.PrimaryKeyRelatedField(
        queryset=TypeActivite.objects.all(), source='type_travaux',
        write_only=True, allow_null=True, required=False
    )
    entite_metier_id = serializers.PrimaryKeyRelatedField(
        queryset=EntiteMetier.objects.all(), source='entite_metier',
        write_only=True, allow_null=True, required=False
    )
    unite_demanderesse_id = serializers.PrimaryKeyRelatedField(
        queryset=UniteDemanderesse.objects.all(), source='unite_demanderesse',
        write_only=True, allow_null=True, required=False
    )
    reference_id = serializers.PrimaryKeyRelatedField(
        queryset=Reference.objects.all(), source='reference',
        write_only=True, allow_null=True, required=False
    )
    centrale_thermique_sollicitee_id = serializers.PrimaryKeyRelatedField(
        queryset=Centrale.objects.all(), source='centrale_thermique_sollicitee',
        write_only=True, allow_null=True, required=False
    )
    region_electrique_id = serializers.PrimaryKeyRelatedField(
        queryset=Region.objects.all(), source='region_electrique',
        write_only=True, allow_null=True, required=False
    )

    class Meta:
        model = Travail
        fields = [
            'id', 'segment', 'priorite', 'statut_travaux',
            'consistance_travaux', 'observations',
            'type_reseau', 'troncons_consignes', 'localites_impactees', 'moyens_mis_en_oeuvre',

            # Gabarit Distribution par sous-ensemble
            'sous_segment', 'unite_exploitation', 'nom_depart', 'type_ouvrage',
            'nature_travaux', 'source_financement', 'code_projet', 'responsable_travaux',

            # Planification
            'heure_debut_planifie', 'duree', 'unite_duree', 'heure_fin_planifie',
            # Programmation (fixée par le CCR via /travaux/<id>/programmer/)
            'date_programmee', 'nombre_jours_avant_travaux', 'est_programme',
            'type_alignement',   # calculé automatiquement (read-only)
            'niveau_coupure',    # rempli par l'utilisateur pour DISTRIBUTION

            # Indicateurs PRODUCTION / impact
            'disponibilite_mecanique_mw', 'prevision_puissance_sollicitee',
            'prevision_puissance_interrompue', 'qte_fuel_sollicitee', 'prevision_enf_mwh',

            # Statut
            'statut_probleme', 'probleme_rencontre', 'travail_en_alignement', 'date_report_travaux',

            # Audit
            'date_creation', 'date_modification',

            # READ
            'planning', 'type_travaux', 'cree_par', 'modifie_par',
            'entite_metier', 'unite_demanderesse', 'reference',
            'charge_consignation', 'centrale_thermique_sollicitee', 'region_electrique',
            'demande_retrait', 'note_arret',

            # WRITE
            'planning_id', 'type_travaux_id', 'entite_metier_id',
            'unite_demanderesse_id', 'reference_id',
            'centrale_thermique_sollicitee_id', 'region_electrique_id',
        ]
        read_only_fields = [
            'nombre_jours_avant_travaux', 'date_creation', 'date_modification',
            'type_alignement',
            # Le statut évolue uniquement via les actions dédiées
            'statut_travaux',
            # La programmation est séparée de la planification (rôle CCR)
            'date_programmee',
        ]
        extra_kwargs = {
            'duree': {'min_value': 1},
            'disponibilite_mecanique_mw': {'min_value': 0},
            'prevision_puissance_sollicitee': {'min_value': 0},
            'prevision_puissance_interrompue': {'min_value': 0},
            'qte_fuel_sollicitee': {'min_value': 0},
            'prevision_enf_mwh': {'min_value': 0},
            'heure_fin_planifie': {'required': False, 'allow_null': True},
        }

    # ── Lecture ──

    def get_demande_retrait(self, obj):
        ddr = getattr(obj, 'demande_retrait', None)
        if not ddr:
            return None
        return {'id': str(ddr.id), 'reference': ddr.reference, 'statut': ddr.statut}

    def get_note_arret(self, obj):
        napt = getattr(obj, 'note_arret', None)
        if not napt:
            return None
        return {
            'id': str(napt.id),
            'reference': napt.reference,
            'numero_NAPT': napt.numero_NAPT,
            'statut': napt.statut,
        }

    def get_est_programme(self, obj):
        return bool(obj.date_programmee)

    # ── Validation ──

    def _current(self, attrs, name):
        """Valeur après mise à jour : celle envoyée, sinon celle de l'instance."""
        if name in attrs:
            return attrs[name]
        return getattr(self.instance, name, None) if self.instance else None

    def validate(self, attrs):
        errors = {}
        get = lambda name: self._current(attrs, name)  # noqa: E731

        segment = get('segment')
        planning = get('planning')
        entite = get('entite_metier') or (planning.entite_metier if planning else None)

        if not segment:
            errors['segment'] = "Le segment est obligatoire."

        # 1. Cohérence segment ↔ entité du planning
        if planning and planning.entite_metier and segment and not entite_matches_segment(planning.entite_metier, segment):
            errors['segment'] = (
                f"Le segment {segment} ne correspond pas à l'entité du planning "
                f"({planning.entite_metier.name})."
            )

        # 2. Unité demanderesse, type de travaux et référence doivent relever de la même entité
        unite = get('unite_demanderesse')
        if unite and entite and unite.entite_metier_id != entite.id:
            errors['unite_demanderesse_id'] = (
                f"L'unité « {unite.nom} » n'appartient pas à l'entité {entite.name}."
            )
        type_travaux = get('type_travaux')
        if type_travaux and entite and type_travaux.entite_metier_id and type_travaux.entite_metier_id != entite.id:
            errors['type_travaux_id'] = (
                f"Le type de travaux « {type_travaux.libelle} » n'est pas un type {entite.name}."
            )
        reference = get('reference')
        if reference and entite and reference.entite_metier_id and reference.entite_metier_id != entite.id:
            errors['reference_id'] = (
                f"L'ouvrage « {reference.valeur} » n'appartient pas à l'entité {entite.name}."
            )

        # 3. Niveau de tension cohérent avec le segment / sous-ensemble
        type_reseau = get('type_reseau')
        sous_segment = get('sous_segment')
        if type_reseau and segment in RESEAUX_PAR_SEGMENT and type_reseau not in RESEAUX_PAR_SEGMENT[segment]:
            admis = ", ".join(sorted(RESEAUX_PAR_SEGMENT[segment]))
            errors['type_reseau'] = f"Type de réseau {type_reseau} incohérent avec le segment {segment} (admis : {admis})."
        if sous_segment and type_reseau:
            attendu = Travail.RESEAU_PAR_SOUS_SEGMENT.get(sous_segment)
            if attendu and type_reseau != attendu:
                errors['type_reseau'] = f"Un travail « {Travail.SousSegment(sous_segment).label} » est en {attendu}."

        # 4. Dates : la fin doit suivre le début ; durée déduite de la fin si besoin
        debut = get('heure_debut_planifie')
        fin_saisie = attrs.get('heure_fin_planifie')
        if fin_saisie is not None and debut is not None:
            if fin_saisie <= debut:
                errors['heure_fin_planifie'] = "La date de fin doit être postérieure à la date de début."
            elif 'duree' not in attrs or attrs.get('duree') in (None, ''):
                attrs['duree'] = Travail.heures_entre(debut, fin_saisie)
                attrs['unite_duree'] = Travail.UniteDuree.HEURES
        if debut is not None and not get('duree') and not attrs.get('duree'):
            errors['duree'] = "Indiquez une durée ou une date de fin."

        # 5. Règles par segment
        if segment == 'PRODUCTION' and get('disponibilite_mecanique_mw') in (None, ''):
            errors['disponibilite_mecanique_mw'] = "Requis pour le segment PRODUCTION."

        if segment and segment != 'DISTRIBUTION' and sous_segment:
            errors['sous_segment'] = "Le sous-ensemble ne s'applique qu'à la Distribution."

        # 6. Gabarit Distribution par sous-ensemble
        if segment == 'DISTRIBUTION' and sous_segment:
            obligatoires = {
                'unite_exploitation': "Unité d'exploitation",
                'type_ouvrage': "Type d'ouvrage",
                'nature_travaux': "Nature des travaux",
                'consistance_travaux': "Descriptif des travaux",
                'heure_debut_planifie': "Date et heure de début",
                'source_financement': "Source de financement",
            }
            if sous_segment == 'RESEAU_HTA':
                obligatoires['nom_depart'] = "Nom du départ"
            for field, label in obligatoires.items():
                if get(field) in (None, ''):
                    errors.setdefault(field, f"{label} : champ obligatoire pour ce sous-ensemble.")
            type_ouvrage = get('type_ouvrage')
            autorises = Travail.OUVRAGES_PAR_SOUS_SEGMENT.get(sous_segment, set())
            if type_ouvrage and type_ouvrage not in autorises:
                errors['type_ouvrage'] = (
                    f"« {Travail.TypeOuvrage(type_ouvrage).label} » n'est pas un ouvrage "
                    f"de type {Travail.SousSegment(sous_segment).label}."
                )

        if get('source_financement') == Travail.SourceFinancement.CAPEX_INTERNE and not (get('code_projet') or '').strip():
            errors['code_projet'] = "Le code projet est obligatoire pour un financement CAPEX."

        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class ProgrammationSerializer(serializers.Serializer):
    """Programmation d'un travail planifié (CCR) : date + chargé de consignation."""
    date_programmee = serializers.DateField()
    charge_consignation_id = serializers.PrimaryKeyRelatedField(
        queryset=Utilisateur.objects.filter(
            user_roles__role__code_role="CHARGE_CONSIGNATION", is_active=True
        ).distinct(),
        required=False, allow_null=True,
    )
    observations = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        travail = self.context['travail']
        date_prog = attrs['date_programmee']
        if travail.heure_debut_planifie:
            debut = timezone.localtime(travail.heure_debut_planifie).date()
            if date_prog > debut:
                raise serializers.ValidationError({
                    'date_programmee': (
                        "La date de programmation ne peut pas être postérieure au début "
                        f"des travaux ({debut.strftime('%d/%m/%Y')})."
                    )
                })
        if travail.segment == 'TRANSPORT' and not attrs.get('charge_consignation_id') and not travail.charge_consignation_id:
            raise serializers.ValidationError({
                'charge_consignation_id': "Le chargé de consignation est obligatoire pour un travail TRANSPORT."
            })
        return attrs


class PropositionAlignementSerializer(serializers.ModelSerializer):

    travail_a_modifier_ref = serializers.SerializerMethodField()
    travail_reference_ref = serializers.SerializerMethodField()
    cree_par_nom = serializers.CharField(source='cree_par.get_full_name', read_only=True)
    planning = serializers.SerializerMethodField()

    class Meta:
        model = PropositionAlignement

        fields = [
            'id', 'type_proposition', 'statut',
            'priorite_travail', 'type_travaux_reference',
            'type_travaux_a_modifier',
            'note_compatibilite_types', 'ancien_debut',
            'ancienne_fin', 'nouveau_debut', 'nouvelle_fin',
            'raison', 'conflit_charge_consignation',
            'detail_conflit', 'travail_a_modifier',
            'travail_a_modifier_ref', 'travail_reference',
            'travail_reference_ref', 'cree_par_nom', 'created_at',
            'planning',
        ]

    def get_travail_a_modifier_ref(self, obj):
        if obj.travail_a_modifier and obj.travail_a_modifier.reference:
            return obj.travail_a_modifier.reference.valeur
        return str(obj.travail_a_modifier.id)

    def get_travail_reference_ref(self, obj):
        if obj.travail_reference and obj.travail_reference.reference:
            return obj.travail_reference.reference.valeur
        return str(obj.travail_reference.id) if obj.travail_reference else None

    def get_planning(self, obj):
        if obj.travail_a_modifier and obj.travail_a_modifier.planning_id:
            return str(obj.travail_a_modifier.planning_id)
        return None
