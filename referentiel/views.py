from rest_framework import viewsets, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema_view, extend_schema, OpenApiParameter
from drf_spectacular.types import OpenApiTypes
from rest_framework.permissions import IsAuthenticated
from security.permission import ReadOnlyOrHasAnyPermission
from .models import Centrale, TypeReferentiel, Reference, ReferentielItem, Region
from .serializers import(
    CentraleSerializer, TypeReferentielSerializer,
    ReferenceSerializer, ReferentielItemSerializer,
    RegionSerializer
)

# Lecture : tout utilisateur connecté. Écriture : administration, ou
# opérateurs/gestionnaires (l'import de planning crée des références).
REFERENTIEL_WRITE = ['MANAGE_USERS', 'MANAGE_WORKFLOW', 'CREATE_PLANNING', 'CREATE_TRAVAIL']


class _ReferentielPermissionMixin:
    permission_classes = [IsAuthenticated, ReadOnlyOrHasAnyPermission]
    write_permissions = REFERENTIEL_WRITE


_TAG = dict(
    list=extend_schema(tags=["Referentiel"]),
    create=extend_schema(tags=["Referentiel"]),
    retrieve=extend_schema(tags=["Referentiel"]),
    update=extend_schema(tags=["Referentiel"]),
    partial_update=extend_schema(tags=["Referentiel"]),
    destroy=extend_schema(tags=["Referentiel"]),
)


@extend_schema_view(**_TAG)
class CentraleViewSet(_ReferentielPermissionMixin, viewsets.ModelViewSet):
    queryset = Centrale.objects.all().order_by('valeur')
    serializer_class = CentraleSerializer

@extend_schema_view(**_TAG)
class RegionViewset(_ReferentielPermissionMixin, viewsets.ModelViewSet):
    queryset= Region.objects.all().order_by('code')
    serializer_class= RegionSerializer
@extend_schema_view(**_TAG)
class TypeReferentielViewSet(_ReferentielPermissionMixin, viewsets.ModelViewSet):
    queryset = TypeReferentiel.objects.all().order_by('nom')
    serializer_class = TypeReferentielSerializer


_REFERENCE_TAG = dict(
    create=extend_schema(tags=["Referentiel"]),
    retrieve=extend_schema(tags=["Referentiel"]),
    update=extend_schema(tags=["Referentiel"]),
    partial_update=extend_schema(tags=["Referentiel"]),
    destroy=extend_schema(tags=["Referentiel"]),
    list=extend_schema(
        tags=["Referentiel"],
        summary="Lister les références",
        description=(
            "Retourne la liste de toutes les références avec leurs items.\n\n"
            "Utilisez le paramètre `entite_metier_id` pour filtrer les références "
            "appartenant à une entité métier spécifique (Production, Transport ou Distribution).\n\n"
            "**Exemple :** `GET /referentiel/references/?entite_metier_id=<uuid>`"
        ),
        parameters=[
            OpenApiParameter(
                name='entite_metier_id',
                type=OpenApiTypes.UUID,
                location=OpenApiParameter.QUERY,
                required=False,
                description=(
                    "UUID de l'entité métier. "
                    "Filtre les références associées à cette entité (ex: Production, Transport, Distribution)."
                ),
            )
        ],
    ),
)


@extend_schema_view(**_REFERENCE_TAG)
class ReferenceViewSet(_ReferentielPermissionMixin, viewsets.ModelViewSet):
    queryset = Reference.objects.select_related('entite_metier').prefetch_related('items__type').all()
    serializer_class = ReferenceSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        entite_id = self.request.query_params.get('entite_metier_id')

        # Garde défensive : on ignore le paramètre s'il contient les valeurs
        # invalides "undefined" ou "null" (chaînes envoyées par JavaScript quand
        # la variable frontend n'est pas encore résolue).
        # Sans cette garde, Django lève une ValidationError en tentant de convertir
        # "undefined" en UUID → erreur 500 visible dans le navigateur.
        # Voir BUG-005 dans bug_all_planning.md
        VALEURS_INVALIDES = {'undefined', 'null', ''}
        if entite_id and entite_id not in VALEURS_INVALIDES:
            qs = qs.filter(entite_metier_id=entite_id)

        return qs

    @extend_schema(tags=["Referentiel"], responses=ReferentielItemSerializer(many=True))
    @action(detail=True, methods=['get'], url_path='items')
    def items(self, request, pk=None):
        reference = get_object_or_404(Reference, pk=pk)
        items = ReferentielItem.objects.select_related('type').filter(reference=reference)
        serializer = ReferentielItemSerializer(items, many=True)
        return Response(serializer.data)


@extend_schema_view(**_TAG)
class ReferentielItemViewSet(_ReferentielPermissionMixin, viewsets.ModelViewSet):
    queryset = ReferentielItem.objects.select_related('type', 'reference').all()
    serializer_class = ReferentielItemSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        reference_id = self.request.query_params.get('reference_id')
        type_id = self.request.query_params.get('type_id')
        if reference_id:
            qs = qs.filter(reference_id=reference_id)
        if type_id:
            qs = qs.filter(type_id=type_id)
        return qs


