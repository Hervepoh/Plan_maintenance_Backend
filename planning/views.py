from django.db import transaction
from django.db.models import Count, Prefetch
from django.utils.dateparse import parse_date
from drf_spectacular.utils import extend_schema, extend_schema_view, inline_serializer
from rest_framework import serializers as drf_serializers
from rest_framework import status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated, SAFE_METHODS
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from pilotage.models import Workflow, WorkflowStep
from pilotage.services import first_step
from referentiel.models import ReferentielItem
from security.permission import ActionPermission, ReadOnlyOrHasAnyPermission
from security.services import user_has_permission
from .alignement_service import analyser_et_proposer, analyser_mois
from .indicateurs import planning_stats, kpi_mensuels
from .models import Planning, Travail, TypeActivite, PropositionAlignement
from .serializers import (
    PlanningSerializer, TravailSerializer, TypeActiviteSerializer,
    PropositionAlignementSerializer, ProgrammationSerializer,
)

ETAPE_INITIALE = 'CREER'


def travail_queryset():
    """
    Queryset optimisé pour TravailSerializer : toutes les relations affichées
    sont chargées en quelques requêtes, quel que soit le nombre de travaux.
    """
    return Travail.objects.select_related(
        'planning__entite_metier', 'planning__current_step',
        'type_travaux__entite_metier',
        'unite_demanderesse__entite_metier',
        'reference__entite_metier',
        'entite_metier', 'cree_par', 'modifie_par',
        'charge_consignation', 'centrale_thermique_sollicitee', 'region_electrique',
        'demande_retrait', 'note_arret',
    ).prefetch_related(
        Prefetch('reference__items', queryset=ReferentielItem.objects.select_related('type'))
    ).order_by('-date_creation')


def filtrer_travaux(qs, params):
    """Filtres communs : ?planning=&segment=&statut=&sous_segment=&debut=AAAA-MM-JJ&fin=AAAA-MM-JJ&a_programmer=1"""
    if params.get('planning'):
        qs = qs.filter(planning_id=params['planning'])
    if params.get('segment'):
        qs = qs.filter(segment=params['segment'].upper())
    if params.get('statut'):
        qs = qs.filter(statut_travaux=params['statut'].upper())
    if params.get('sous_segment'):
        qs = qs.filter(sous_segment=params['sous_segment'].upper())
    if params.get('type_reseau'):
        qs = qs.filter(type_reseau=params['type_reseau'].upper())
    if params.get('entite_metier_id'):
        qs = qs.filter(planning__entite_metier_id=params['entite_metier_id'])
    debut = parse_date(params.get('debut') or '')
    fin = parse_date(params.get('fin') or '')
    if debut:
        qs = qs.filter(heure_debut_planifie__date__gte=debut)
    if fin:
        qs = qs.filter(heure_debut_planifie__date__lte=fin)
    if params.get('a_programmer') in ('1', 'true'):
        qs = qs.filter(date_programmee__isnull=True).exclude(
            planning__current_step__code__in=[ETAPE_INITIALE, 'TERMINE'])
    if params.get('mes_travaux') in ('1', 'true') and params.get('_user') is not None:
        qs = qs.filter(charge_consignation=params['_user'])
    return qs


def planning_est_modifiable(planning):
    """On n'ajoute / ne supprime des travaux que tant que le planning est à l'étape « Créer »."""
    step = planning.current_step
    return step is None or step.code == ETAPE_INITIALE


def planning_est_cloture(planning):
    """Planning à l'étape terminale du workflow (TERMINE) : plus aucune écriture."""
    step = planning.current_step if planning else None
    return bool(step and step.is_terminal)


class VerrouClotureMixin:
    """
    Cahier de recette E2E-05 : une fois le planning clôturé, aucune
    modification n'est possible (lecture seule), quelle que soit l'action.
    """
    def _planning_de(self, obj):
        raise NotImplementedError

    def get_object(self):
        obj = super().get_object()
        if self.request.method not in SAFE_METHODS and planning_est_cloture(self._planning_de(obj)):
            raise PermissionDenied("Ce planning est clôturé : il est consultable en lecture seule.")
        return obj


@extend_schema_view(
    list=extend_schema(tags=["Planning"]),
    create=extend_schema(tags=["Planning"]),
    retrieve=extend_schema(tags=["Planning"]),
    update=extend_schema(tags=["Planning"]),
    partial_update=extend_schema(tags=["Planning"]),
    destroy=extend_schema(tags=["Planning"]),
)
class TypeActiviteViewSet(ModelViewSet):
    queryset = TypeActivite.objects.select_related('entite_metier').all().order_by('libelle')
    serializer_class = TypeActiviteSerializer
    permission_classes = [IsAuthenticated, ReadOnlyOrHasAnyPermission]
    write_permissions = ['MANAGE_WORKFLOW', 'MANAGE_USERS']

    def get_queryset(self):
        qs = super().get_queryset()
        entite_id = self.request.query_params.get('entite_metier_id')
        if entite_id and entite_id not in ('undefined', 'null'):
            # Types propres à l'entité + types génériques (sans entité)
            from django.db.models import Q
            qs = qs.filter(Q(entite_metier_id=entite_id) | Q(entite_metier__isnull=True))
        return qs


@extend_schema_view(
    list=extend_schema(tags=["Planning"]),
    create=extend_schema(tags=["Planning"]),
    retrieve=extend_schema(tags=["Planning"]),
    update=extend_schema(tags=["Planning"]),
    partial_update=extend_schema(tags=["Planning"]),
    destroy=extend_schema(tags=["Planning"]),
    assigner_workflow=extend_schema(tags=["Planning"]),
)
class PlanningViewSet(VerrouClotureMixin, ModelViewSet):
    serializer_class = PlanningSerializer

    def _planning_de(self, obj):
        return obj

    permission_classes = [IsAuthenticated, ActionPermission]
    action_permissions = {
        'create': ['CREATE_PLANNING'],
        'update': ['UPDATE_PLANNING'],
        'partial_update': ['UPDATE_PLANNING', 'MANAGE_WORKFLOW'],
        'destroy': ['UPDATE_PLANNING', 'CREATE_PLANNING'],
        'importer': ['CREATE_PLANNING', 'CREATE_TRAVAIL'],
        'assigner_workflow': ['MANAGE_WORKFLOW'],
        'analyser_chevauchements': ['ANALYSE_CHEVAUCHEMENTS'],
        'analyser_mois_complet': ['ANALYSE_CHEVAUCHEMENTS'],
        'appliquer_proposition': ['ANALYSE_CHEVAUCHEMENTS'],
        'refuser_proposition': ['ANALYSE_CHEVAUCHEMENTS'],
    }

    def get_queryset(self):
        qs = Planning.objects.select_related(
            'entite_metier', 'workflow', 'current_step', 'cree_par', 'modifie_par'
        ).annotate(nb_travaux=Count('travaux')).order_by('-date_creation')
        params = self.request.query_params
        entite_id = params.get('entite_metier_id')
        if entite_id and entite_id not in ('undefined', 'null'):
            qs = qs.filter(entite_metier_id=entite_id)
        if params.get('etape'):
            qs = qs.filter(current_step__code=params['etape'].upper())
        return qs

    def _workflow_actif(self):
        workflow = Workflow.objects.filter(code='TRAVAUX_PROGRAMMES', is_active=True).first()
        return workflow, first_step(workflow)

    def perform_create(self, serializer):
        # Liaison automatique au workflow actif, initialisé sur sa première étape.
        workflow, step = self._workflow_actif()
        serializer.save(
            cree_par=self.request.user,
            modifie_par=self.request.user,
            workflow=workflow,
            current_step=step,
        )

    def perform_update(self, serializer):
        touche_workflow = {'workflow', 'current_step'} & set(serializer.validated_data)
        if touche_workflow and not user_has_permission(self.request.user, 'MANAGE_WORKFLOW'):
            raise PermissionDenied("Seul l'administrateur du workflow peut modifier l'étape d'un planning.")
        serializer.save(modifie_par=self.request.user)

    def update(self, request, *args, **kwargs):
        kwargs['partial'] = True
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        # Un planning ne peut être supprimé que tant qu'il est à l'étape de départ.
        planning = self.get_object()
        if not planning_est_modifiable(planning):
            return Response(
                {"error": (
                    f"Suppression impossible : le planning est déjà à l'étape "
                    f"« {planning.current_step.name} ». Seuls les plannings à l'étape « Créer » "
                    f"peuvent être supprimés."
                )},
                status=status.HTTP_403_FORBIDDEN
            )
        return super().destroy(request, *args, **kwargs)

    # ── Import / création d'un planning avec ses travaux (atomique) ──

    @extend_schema(
        tags=["Planning"],
        request=inline_serializer('ImportPlanningSerializer', fields={
            'planning_id': drf_serializers.UUIDField(required=False),
            'nom': drf_serializers.CharField(required=False),
            'entite_metier_id': drf_serializers.UUIDField(required=False),
            'travaux': drf_serializers.ListField(child=drf_serializers.DictField()),
        }),
        description=(
            "Crée un planning et tous ses travaux en une seule opération, ou ajoute des travaux "
            "à un planning existant (planning_id). Si une seule ligne est invalide, RIEN n'est "
            "enregistré et la réponse 400 détaille les erreurs ligne par ligne."
        ),
    )
    @action(detail=False, methods=['POST'], url_path='importer')
    def importer(self, request):
        lignes = request.data.get('travaux')
        if not isinstance(lignes, list) or not lignes:
            return Response({"error": "Aucun travail à importer."}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            planning_id = request.data.get('planning_id')
            if planning_id:
                planning = Planning.objects.select_for_update().filter(pk=planning_id).first()
                if planning is None:
                    return Response({"error": "Planning introuvable."}, status=status.HTTP_404_NOT_FOUND)
                if not planning_est_modifiable(planning):
                    return Response({"error": "Ce planning a déjà été validé : il n'accepte plus de nouveaux travaux."},
                                    status=status.HTTP_400_BAD_REQUEST)
                cree = False
            else:
                planning_serializer = PlanningSerializer(data={
                    'nom': request.data.get('nom'),
                    'entite_metier_id': request.data.get('entite_metier_id'),
                })
                if not planning_serializer.is_valid():
                    return Response({"planning": planning_serializer.errors}, status=status.HTTP_400_BAD_REQUEST)
                workflow, step = self._workflow_actif()
                planning = planning_serializer.save(cree_par=request.user, modifie_par=request.user,
                                                    workflow=workflow, current_step=step)
                cree = True

            erreurs, travaux = [], []
            for index, ligne in enumerate(lignes, start=1):
                data = dict(ligne)
                data['planning_id'] = str(planning.pk)
                serializer = TravailSerializer(data=data)
                if serializer.is_valid():
                    travaux.append(serializer.save(
                        cree_par=request.user, modifie_par=request.user,
                        entite_metier=serializer.validated_data.get('entite_metier') or planning.entite_metier,
                    ))
                else:
                    erreurs.append({"ligne": index, "erreurs": serializer.errors})

            if erreurs:
                transaction.set_rollback(True)
                return Response({
                    "error": f"{len(erreurs)} ligne(s) invalide(s) : aucun travail n'a été enregistré.",
                    "lignes": erreurs,
                }, status=status.HTTP_400_BAD_REQUEST)

        planning = self.get_queryset().get(pk=planning.pk)
        return Response({
            "planning": PlanningSerializer(planning).data,
            "travaux_crees": len(travaux),
            "planning_cree": cree,
        }, status=status.HTTP_201_CREATED)

    # ── Tableaux de bord ──

    @extend_schema(tags=["Planning"], description="Compteurs des tableaux de bord (temps réel).")
    @action(detail=False, methods=['GET'], url_path='stats')
    def stats(self, request):
        entite_id = request.query_params.get('entite_metier_id')
        if entite_id in ('undefined', 'null', ''):
            entite_id = None
        return Response(planning_stats(entite_id))

    @extend_schema(
        request=inline_serializer('AssignerWorkflowSerializer', fields={
            'workflow_id': drf_serializers.UUIDField()
        }),
        responses={200: PlanningSerializer, 400: {"type": "object"}, 404: {"type": "object"}},
        description="Assigner un workflow à un planning et initialiser automatiquement le step de départ"
    )
    @action(detail=True, methods=['POST'], url_path='assigner-workflow')
    def assigner_workflow(self, request, pk=None):
        planning = self.get_object()

        workflow_id = request.data.get('workflow_id')
        if not workflow_id:
            return Response({"error": "workflow_id est requis."}, status=status.HTTP_400_BAD_REQUEST)

        workflow = Workflow.objects.filter(id=workflow_id).first()
        if workflow is None:
            return Response({"error": "Workflow introuvable."}, status=status.HTTP_404_NOT_FOUND)

        initial_step = first_step(workflow)
        if not initial_step:
            return Response({"error": "Ce workflow ne possède aucun step."}, status=status.HTTP_400_BAD_REQUEST)

        planning.workflow = workflow
        planning.current_step = initial_step
        planning.modifie_par = request.user
        planning.save()
        return Response(self.get_serializer(planning).data, status=status.HTTP_200_OK)

    @extend_schema(tags=["Planning - Alignement"])
    @action(detail=True, methods=['POST'], url_path='analyser-chevauchements')
    def analyser_chevauchements(self, request, pk=None):
        """Analyse les travaux et propose des reprogrammations"""
        planning = self.get_object()
        result = analyser_et_proposer(planning, request.user)
        return Response({
            "message": result['message'],
            "resume": result['resume'],
            "chevauchements": result['chevauchements'],
            "propositions": PropositionAlignementSerializer(result['propositions'], many=True).data,
        }, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Planning - Alignement"],
        description=(
            "Analyse les chevauchements de TOUS les travaux sur une période mensuelle. "
            "Paramètres optionnels : annee, mois (par défaut : mois en cours). "
            "Inclut tout travail dont la période chevauche le mois demandé."
        )
    )
    @action(detail=False, methods=['POST'], url_path='analyser-mois')
    def analyser_mois_complet(self, request):
        annee = request.data.get('annee') or request.query_params.get('annee')
        mois = request.data.get('mois') or request.query_params.get('mois')
        try:
            annee = int(annee) if annee else None
            mois = int(mois) if mois else None
        except (ValueError, TypeError):
            return Response(
                {"error": "annee et mois doivent être des entiers (ex: annee=2026, mois=7)"},
                status=status.HTTP_400_BAD_REQUEST
            )
        if mois and not (1 <= mois <= 12):
            return Response({"error": "mois doit être entre 1 et 12"}, status=status.HTTP_400_BAD_REQUEST)

        result = analyser_mois(user=request.user, annee=annee, mois=mois)  # type: ignore[arg-type]
        return Response({
            "message": result['message'],
            "periode": result['periode'],
            "resume": result['resume'],
            "chevauchements": result['chevauchements'],
            "propositions": PropositionAlignementSerializer(result['propositions'], many=True).data,
        }, status=status.HTTP_200_OK)

    @extend_schema(tags=["Planning - Alignement"])
    @action(detail=True, methods=['GET'], url_path='propositions')
    def lister_propositions(self, request, pk=None):
        """Liste les propositions d'un planning avec filtre optionnel ?statut="""
        planning = self.get_object()
        pa = PropositionAlignement.objects.filter(planning=planning).select_related(
            'travail_a_modifier__reference', 'travail_reference__reference', 'cree_par'
        )
        statut_filtre = request.query_params.get('statut')
        if statut_filtre:
            pa = pa.filter(statut=statut_filtre)
        return Response(PropositionAlignementSerializer(pa, many=True).data, status=status.HTTP_200_OK)

    def _proposition_du_planning(self, request, pk):
        proposition_id = request.data.get('proposition_id')
        if not proposition_id:
            return None, Response({"error": "proposition_id est requis"}, status=status.HTTP_400_BAD_REQUEST)
        proposition = (PropositionAlignement.objects.select_for_update()
                       .select_related('travail_a_modifier__reference')
                       .filter(id=proposition_id, planning_id=pk).first())
        if proposition is None:
            return None, Response({
                "error-fr": "Proposition introuvable pour ce planning",
                "error-en": "Proposition not found for this planning",
            }, status=status.HTTP_404_NOT_FOUND)
        return proposition, None

    @extend_schema(tags=["Planning - Alignement"])
    @action(detail=True, methods=['POST'], url_path='appliquer-proposition')
    def appliquer_proposition(self, request, pk=None):
        """Accepter une proposition et appliquer les nouveaux horaires au travail."""
        with transaction.atomic():
            proposition, error = self._proposition_du_planning(request, pk)
            if error:
                return error

            if proposition.statut == PropositionAlignement.Statut.BLOQUEE:
                return Response({
                    "error-fr": "Proposition bloquée impossible à appliquer",
                    "error-en": "Proposition blocked impossible to apply",
                    "detail": proposition.detail_conflit or proposition.raison
                }, status=status.HTTP_400_BAD_REQUEST)

            if proposition.statut != PropositionAlignement.Statut.EN_ATTENTE:
                return Response({"error-fr": f"Proposition déjà « {proposition.statut} »."},
                                status=status.HTTP_400_BAD_REQUEST)

            travail = proposition.travail_a_modifier
            travail.heure_debut_planifie = proposition.nouveau_debut
            if proposition.nouvelle_fin and proposition.nouveau_debut:
                travail.duree = Travail.heures_entre(proposition.nouveau_debut, proposition.nouvelle_fin)
                travail.unite_duree = Travail.UniteDuree.HEURES
            travail.heure_fin_planifie = proposition.nouvelle_fin
            travail.travail_en_alignement = True
            travail.modifie_par = request.user
            travail.save()

            proposition.statut = PropositionAlignement.Statut.ACCEPTEE
            proposition.save(update_fields=['statut', 'updated_at'])

        return Response({
            "message": "Proposition acceptée. Horaires mis à jour.",
            "travail": {
                "id": str(travail.id),
                "ressource": travail.reference.valeur if travail.reference else str(travail.id),
                "nouveau_debut": travail.heure_debut_planifie,
                "nouvelle_fin": travail.heure_fin_planifie,
            },
            "proposition": PropositionAlignementSerializer(proposition).data
        }, status=status.HTTP_200_OK)

    @extend_schema(tags=["Planning - Alignement"])
    @action(detail=True, methods=['POST'], url_path='refuser-proposition')
    def refuser_proposition(self, request, pk=None):
        """Refuse une proposition sans modifier le travail."""
        with transaction.atomic():
            proposition, error = self._proposition_du_planning(request, pk)
            if error:
                return error
            if proposition.statut not in [PropositionAlignement.Statut.EN_ATTENTE,
                                          PropositionAlignement.Statut.BLOQUEE]:
                return Response({"error": f"Proposition déjà « {proposition.statut} »."},
                                status=status.HTTP_400_BAD_REQUEST)
            proposition.statut = PropositionAlignement.Statut.REFUSEE
            proposition.save(update_fields=['statut', 'updated_at'])

        return Response({
            "message": "Proposition refusée. Aucun changement appliqué.",
            "proposition": PropositionAlignementSerializer(proposition).data
        }, status=status.HTTP_200_OK)

    # GET /plannings/<id>/travaux/ — travaux d'un planning (BUG-004)
    @extend_schema(
        tags=["Planning"],
        responses={200: TravailSerializer(many=True)},
        description="Travaux d'un planning (filtres : segment, statut, sous_segment, debut, fin)"
    )
    @action(detail=True, methods=['GET'], url_path='travaux')
    def travaux_du_planning(self, request, pk=None):
        planning = self.get_object()
        travaux = filtrer_travaux(travail_queryset().filter(planning=planning), request.query_params)
        return Response(TravailSerializer(travaux, many=True).data, status=status.HTTP_200_OK)


@extend_schema_view(
    list=extend_schema(tags=["Travail"], description=(
        "Filtres : planning, segment, statut, sous_segment, type_reseau, entite_metier_id, "
        "debut / fin (AAAA-MM-JJ, sur le début planifié), a_programmer=1, mes_travaux=1"
    )),
    create=extend_schema(tags=["Travail"]),
    retrieve=extend_schema(tags=["Travail"]),
    update=extend_schema(tags=["Travail"]),
    partial_update=extend_schema(tags=["Travail"]),
    destroy=extend_schema(tags=["Travail"]),
    reporter=extend_schema(tags=["Travail"]),
    changer_statut=extend_schema(tags=["Travail"]),
    soumettre=extend_schema(tags=["Travail"]),
    valider=extend_schema(tags=["Travail"]),
    demarrer=extend_schema(tags=["Travail"]),
    terminer=extend_schema(tags=["Travail"]),
    programmer=extend_schema(tags=["Travail"]),
    par_segment=extend_schema(tags=["Travail"]),
    conflits=extend_schema(tags=["Travail"]),
)
class TravailViewSet(VerrouClotureMixin, ModelViewSet):
    serializer_class = TravailSerializer

    def _planning_de(self, obj):
        return obj.planning

    permission_classes = [IsAuthenticated, ActionPermission]
    action_permissions = {
        'create': ['CREATE_TRAVAIL'],
        'update': ['UPDATE_TRAVAIL'],
        'partial_update': ['UPDATE_TRAVAIL'],
        'destroy': ['UPDATE_TRAVAIL', 'CREATE_TRAVAIL'],
        'reporter': ['UPDATE_TRAVAIL', 'PROGRAM_TRAVAUX'],
        'changer_statut': ['UPDATE_TRAVAIL'],
        'soumettre': ['UPDATE_TRAVAIL', 'CREATE_TRAVAIL'],
        'valider': ['UPDATE_TRAVAIL', 'WORKFLOW_TRANSITION'],
        'demarrer': ['UPDATE_TRAVAIL', 'WORKFLOW_TRANSITION'],
        'terminer': ['UPDATE_TRAVAIL', 'WORKFLOW_TRANSITION'],
        'programmer': ['PROGRAM_TRAVAUX'],
    }

    def get_queryset(self):
        params = dict(self.request.query_params.items())
        params['_user'] = self.request.user
        return filtrer_travaux(travail_queryset(), params)

    def _check_planning_modifiable(self, planning):
        if planning and not planning_est_modifiable(planning):
            raise PermissionDenied(
                f"Le planning « {planning.nom} » a déjà été validé (étape « {planning.current_step.name} ») : "
                "on ne peut plus y ajouter ou en retirer de travaux."
            )

    def perform_create(self, serializer):
        # entite_metier dérivée du planning (évite la double saisie et les incohérences).
        planning = serializer.validated_data.get('planning')
        self._check_planning_modifiable(planning)
        extra = {'cree_par': self.request.user, 'modifie_par': self.request.user}
        if planning and planning.entite_metier and not serializer.validated_data.get('entite_metier'):
            extra['entite_metier'] = planning.entite_metier
        serializer.save(**extra)

    def perform_update(self, serializer):
        extra = {'modifie_par': self.request.user}
        planning = serializer.validated_data.get('planning')
        if planning and planning.pk != serializer.instance.planning_id:
            self._check_planning_modifiable(planning)
        if planning and planning.entite_metier and not serializer.validated_data.get('entite_metier'):
            extra['entite_metier'] = planning.entite_metier
        serializer.save(**extra)

    def perform_destroy(self, instance):
        self._check_planning_modifiable(instance.planning)
        instance.delete()

    def update(self, request, *args, **kwargs):
        kwargs['partial'] = True
        return super().update(request, *args, **kwargs)

    def _refresh(self, travail):
        return self.get_serializer(travail_queryset().get(pk=travail.pk)).data

    #  ACTIONS

    @extend_schema(
        request=ProgrammationSerializer,
        responses={200: TravailSerializer, 400: {"type": "object"}},
        description=(
            "PROGRAMMATION d'un travail planifié (rôle CCR) : fixe la date programmée et le "
            "chargé de consignation. Possible uniquement après validation du planning."
        )
    )
    @action(detail=True, methods=['POST'])
    def programmer(self, request, pk=None):
        travail = self.get_object()
        step = travail.planning.current_step
        if step is not None and step.code == ETAPE_INITIALE:
            return Response({"error": "Le planning doit d'abord être validé par le gestionnaire de planification."},
                            status=status.HTTP_400_BAD_REQUEST)
        serializer = ProgrammationSerializer(data=request.data, context={'travail': travail})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        travail.date_programmee = data['date_programmee']
        if 'charge_consignation_id' in data:
            travail.charge_consignation = data['charge_consignation_id']
        if data.get('observations'):
            travail.observations = data['observations']
        travail.modifie_par = request.user
        travail.save()

        # Reporter le nom du chargé de consignation sur la DDR encore modifiable
        ddr = getattr(travail, 'demande_retrait', None)
        if ddr and travail.charge_consignation and ddr.statut in ('EN_ATTENTE', 'COMPLETEE') \
                and not ddr.charge_consignation_nom:
            ddr.charge_consignation_nom = travail.charge_consignation.get_full_name()
            ddr.save(update_fields=['charge_consignation_nom'])
        return Response(self._refresh(travail))

    @extend_schema(
        request=inline_serializer('ReporterSerializer', fields={
            'date_report_travaux': drf_serializers.DateField()
        }),
        responses={200: TravailSerializer, 400: {"type": "object"}},
        description="Reporter la date du travail et passer le statut à REPORTE"
    )
    @action(detail=True, methods=['POST'])
    def reporter(self, request, pk=None):
        travail = self.get_object()
        nouvelle_date = parse_date(str(request.data.get('date_report_travaux') or ''))
        if not nouvelle_date:
            return Response({"error": "La nouvelle date est requise (AAAA-MM-JJ)."},
                            status=status.HTTP_400_BAD_REQUEST)
        if travail.statut_travaux == 'TERMINE':
            return Response({"error": "Un travail terminé ne peut pas être reporté."},
                            status=status.HTTP_400_BAD_REQUEST)
        travail.date_report_travaux = nouvelle_date
        travail.statut_travaux = 'REPORTE'
        travail.modifie_par = request.user
        travail.save()
        return Response(self._refresh(travail))

    # Transitions de statut autorisées (le statut ne « saute » plus d'étape)
    TRANSITIONS_STATUT = {
        'BROUILLON': {'SOUMIS'},
        'SOUMIS': {'VALIDE', 'BROUILLON'},
        'VALIDE': {'EN_COURS', 'REPORTE'},
        'REPORTE': {'VALIDE', 'EN_COURS'},
        'EN_COURS': {'TERMINE', 'REPORTE'},
        'TERMINE': set(),
    }

    @extend_schema(
        request=inline_serializer('ChangerStatutSerializer', fields={
            'statut_travaux': drf_serializers.ChoiceField(choices=[
                'BROUILLON', 'SOUMIS', 'VALIDE', 'REPORTE', 'EN_COURS', 'TERMINE'
            ])
        }),
        responses={200: TravailSerializer, 400: {"type": "object"}},
        description="Changer le statut du travail (uniquement vers un statut cohérent)"
    )
    @action(detail=True, methods=['POST'])
    def changer_statut(self, request, pk=None):
        travail = self.get_object()
        nouveau_statut = request.data.get('statut_travaux')
        if nouveau_statut not in dict(Travail.STATUT_TRAVAUX):
            return Response(
                {"error": f"Statut invalide. Valeurs acceptées : {list(dict(Travail.STATUT_TRAVAUX))}"},
                status=status.HTTP_400_BAD_REQUEST
            )
        autorises = self.TRANSITIONS_STATUT.get(travail.statut_travaux, set())
        if nouveau_statut not in autorises:
            return Response(
                {"error": f"Passage de {travail.statut_travaux} à {nouveau_statut} non autorisé."},
                status=status.HTTP_400_BAD_REQUEST
            )
        if nouveau_statut == 'TERMINE':
            return self.terminer(request, pk)
        travail.statut_travaux = nouveau_statut
        travail.modifie_par = request.user
        travail.save()
        return Response(self._refresh(travail))

    def _transition_simple(self, request, attendu, nouveau, message, extra=None):
        travail = self.get_object()
        if travail.statut_travaux not in attendu:
            return Response(
                {"error": f"Le travail doit être {' ou '.join(attendu)} (statut actuel : {travail.statut_travaux})."},
                status=status.HTTP_400_BAD_REQUEST
            )
        travail.statut_travaux = nouveau
        for key, value in (extra or {}).items():
            setattr(travail, key, value)
        travail.modifie_par = request.user
        travail.save()
        return Response({"status": message})

    @action(detail=True, methods=['POST'])
    def soumettre(self, request, pk=None):
        return self._transition_simple(request, ['BROUILLON'], 'SOUMIS', "Travail soumis pour validation.")

    @action(detail=True, methods=['POST'])
    def valider(self, request, pk=None):
        return self._transition_simple(request, ['SOUMIS'], 'VALIDE', "Travail validé.",
                                       {'travail_en_alignement': False})

    @action(detail=True, methods=['POST'])
    def demarrer(self, request, pk=None):
        return self._transition_simple(request, ['VALIDE', 'REPORTE'], 'EN_COURS', "Travail en cours.")

    @action(detail=True, methods=['POST'])
    def terminer(self, request, pk=None):
        travail = self.get_object()
        napt = getattr(travail, 'note_arret', None)
        if napt is None or napt.statut != 'DIFFUSEE':
            return Response(
                {"error": "La NAPT du travail doit être diffusée pour pouvoir le terminer."},
                status=status.HTTP_400_BAD_REQUEST
            )
        travail.statut_travaux = 'TERMINE'
        travail.modifie_par = request.user
        travail.save()
        return Response({"status": "Travail terminé."})

    # ── FILTRES ──

    @action(detail=False, methods=['GET'])
    def par_segment(self, request):
        segment = request.query_params.get('segment')
        if not segment:
            return Response(
                {"error": "Le paramètre segment est requis. Valeurs: DISTRIBUTION, TRANSPORT, PRODUCTION"},
                status=status.HTTP_400_BAD_REQUEST
            )
        return Response(self.get_serializer(self.get_queryset(), many=True).data)

    @action(detail=False, methods=['GET'])
    def conflits(self, request):
        """
        Travaux dont les périodes se chevauchent sur la même référence.
        Balayage trié par référence puis début : O(n log n), une seule requête.
        """
        lignes = (Travail.objects
                  .filter(heure_debut_planifie__isnull=False, heure_fin_planifie__isnull=False,
                          reference__isnull=False)
                  .order_by('reference_id', 'heure_debut_planifie')
                  .values_list('id', 'reference_id', 'heure_debut_planifie', 'heure_fin_planifie'))
        ids_en_conflit = set()
        ref_courante, fin_max, id_fin_max = None, None, None
        for travail_id, ref_id, debut, fin in lignes:
            if ref_id != ref_courante:
                ref_courante, fin_max, id_fin_max = ref_id, fin, travail_id
                continue
            if debut <= fin_max:
                ids_en_conflit.update({str(travail_id), str(id_fin_max)})
            if fin > fin_max:
                fin_max, id_fin_max = fin, travail_id
        return Response({"conflits": sorted(ids_en_conflit)})


@extend_schema(
    tags=["Planning"],
    description=(
        "Rapport KPI mensuel calculé sur les données de l'application. "
        "Paramètres : ?annee=2026&mois=6 (par défaut : mois en cours)."
    ),
)
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def kpi(request):
    try:
        annee = int(request.query_params.get('annee') or 0) or None
        mois = int(request.query_params.get('mois') or 0) or None
    except ValueError:
        return Response({"error": "annee et mois doivent être des entiers."}, status=status.HTTP_400_BAD_REQUEST)
    if mois and not 1 <= mois <= 12:
        return Response({"error": "mois doit être entre 1 et 12."}, status=status.HTTP_400_BAD_REQUEST)
    return Response(kpi_mensuels(annee, mois))
