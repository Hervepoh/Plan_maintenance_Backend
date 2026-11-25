import logging

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet
from rest_framework_simplejwt.tokens import RefreshToken

from security.models import Role, UserRole
from security.permission import HasPermissionFactory, ReadOnlyOrHasAnyPermission
from security.services import user_has_permission
from utils import LDAP_connect
from .models import Utilisateur, EntiteMetier, UniteDemanderesse
from .serializers import (
    CreateUserSerializer,
    SetPasswordSerializer,
    UtilisateurSerializer,
    EntiteMetierSerializer,
    UniteDemanderesseSerializer,
    UtilisateurUpdateSerializer,
    LoginSerializer,
    utilisateur_queryset,
)

logger = logging.getLogger(__name__)

INVALID_CREDENTIALS = {
    "error-en": "Invalid username or password",
    "error-fr": "Nom d'utilisateur ou mot de passe invalide",
}


@extend_schema(
    tags=["Users"],
    request=CreateUserSerializer,
    responses={201: UtilisateurSerializer, 400: {"type": "object"}},
    description="Créer un nouvel utilisateur avec rôle"
)
@api_view(['POST'])
@permission_classes([IsAuthenticated, HasPermissionFactory('MANAGE_USERS')])
def create_user(request):
    serializer = CreateUserSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data

    # Transaction : l'utilisateur n'est jamais créé sans son rôle.
    with transaction.atomic():
        user = Utilisateur.objects.create_user(
            username=data['username'],
            email=data.get('email') or None,
            password=data.get('password'),
            first_name=data['first_name'],
            last_name=data['last_name'],
            first_connection=not data['is_ldap'],
            is_ldap=data['is_ldap'],
            region=data.get('region'),
            entite_metier=data.get('entite_metier'),
            created_by=request.user.username,
        )
        UserRole.objects.create(user=user, role=data['code_role'])

    user = utilisateur_queryset().get(pk=user.pk)
    return Response(UtilisateurSerializer(user).data, status=status.HTTP_201_CREATED)


@extend_schema(
    tags=["Users"],
    responses={200: UtilisateurSerializer(many=True)},
    description="Récupérer la liste de tous les utilisateurs (actifs et désactivés)"
)
@api_view(['GET'])
@permission_classes([IsAuthenticated, HasPermissionFactory('MANAGE_USERS')])
def get_users(request):
    users = utilisateur_queryset().filter(is_deleted=False).order_by('username')
    return Response(UtilisateurSerializer(users, many=True).data)


@extend_schema(
    tags=["Users"],
    responses={200: UtilisateurSerializer, 403: {"type": "object"}, 404: {"type": "object"}},
    description="Récupérer les informations d'un utilisateur (soi-même ou avec MANAGE_USERS)"
)
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def find_user(request, user_id):
    # Un utilisateur ne peut consulter que sa propre fiche, sauf administrateur.
    if str(request.user.pk) != str(user_id) and not user_has_permission(request.user, 'MANAGE_USERS'):
        return Response({'error-fr': "Accès refusé", 'error-en': 'Forbidden'}, status=status.HTTP_403_FORBIDDEN)
    try:
        user = utilisateur_queryset().get(id=user_id)
    except Utilisateur.DoesNotExist:
        return Response({
            'error-en': 'User does not exist',
            'error-fr': "L'utilisateur n'existe pas"},
            status=status.HTTP_404_NOT_FOUND)
    return Response(UtilisateurSerializer(user).data, status=status.HTTP_200_OK)


@extend_schema(
    tags=["Users"],
    request=UtilisateurUpdateSerializer,
    responses={200: UtilisateurSerializer, 400: {"type": "object"}, 404: {"type": "object"}},
    description="Mettre à jour un utilisateur. `code_role` (optionnel) remplace son rôle principal."
)
@api_view(['PUT', 'PATCH'])
@permission_classes([IsAuthenticated, HasPermissionFactory('MANAGE_USERS')])
def get_update_user(request, user_id):
    try:
        user = Utilisateur.objects.get(id=user_id)
    except Utilisateur.DoesNotExist:
        return Response({'error-en': 'User not found',
                         'error-fr': "L'utilisateur n'existe pas"},
                        status=status.HTTP_404_NOT_FOUND)

    serializer = UtilisateurUpdateSerializer(user, data=request.data, partial=request.method == 'PATCH')
    serializer.is_valid(raise_exception=True)

    code_role = request.data.get('code_role')
    role = None
    if code_role:
        role = Role.objects.filter(code_role=code_role).first()
        if role is None:
            return Response({'code_role': ["Rôle inexistant."]}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        serializer.save(modify_by=request.user.username, modify_at=timezone.now())
        if role is not None:
            user_role = UserRole.objects.filter(user=user).first()
            if user_role:
                if user_role.role_id != role.id:
                    user_role.role = role
                    user_role.save()
            else:
                UserRole.objects.create(user=user, role=role)

    user = utilisateur_queryset().get(pk=user.pk)
    return Response(UtilisateurSerializer(user).data, status=status.HTTP_200_OK)


@extend_schema(
    tags=["Users"],
    responses={200: {"type": "object"}, 404: {"type": "object"}},
    description="Désactiver un utilisateur (il reste visible dans la liste et peut être réactivé)"
)
@api_view(['DELETE'])
@permission_classes([IsAuthenticated, HasPermissionFactory('MANAGE_USERS')])
def delete_user(request, user_id):
    # NB : « suppression » = désactivation réversible. Le compte reste dans la
    # liste (is_deleted=False) pour pouvoir être restauré via restore_user.
    try:
        user = Utilisateur.objects.get(id=user_id)
    except Utilisateur.DoesNotExist:
        return Response({'error-en': 'User not found',
                         'error-fr': "L'utilisateur n'existe pas"},
                        status=status.HTTP_404_NOT_FOUND)
    if user.pk == request.user.pk:
        return Response({'error-fr': "Vous ne pouvez pas désactiver votre propre compte",
                         'error-en': 'You cannot deactivate your own account'},
                        status=status.HTTP_400_BAD_REQUEST)
    user.is_active = False
    user.modify_by = request.user.username
    user.modify_at = timezone.now()
    user.save(update_fields=['is_active', 'modify_by', 'modify_at'])
    return Response({
        "message-en": "User deactivated successfully",
        "message-fr": "Utilisateur désactivé avec succès"},
        status=status.HTTP_200_OK)


@extend_schema(
    tags=["Users"],
    responses={200: {"type": "object"}, 400: {"type": "object"}, 404: {"type": "object"}},
    description="Réactiver un utilisateur"
)
@api_view(['PATCH'])
@permission_classes([IsAuthenticated, HasPermissionFactory('MANAGE_USERS')])
def restore_user(request, user_id):
    try:
        user = Utilisateur.objects.get(id=user_id)
    except Utilisateur.DoesNotExist:
        return Response({'error-fr': 'Utilisateur non trouvé',
                         'error-en': 'User not found'},
                        status=status.HTTP_404_NOT_FOUND)

    if user.is_active:
        return Response({'error-fr': 'Cet utilisateur est déjà actif',
                         'error-en': 'User is already active'},
                        status=status.HTTP_400_BAD_REQUEST)

    user.is_active = True
    user.is_deleted = False
    user.save(update_fields=['is_active', 'is_deleted'])
    return Response({'message-fr': 'Utilisateur restauré avec succès',
                     'message-en': 'User reactivated successfully'},
                    status=status.HTTP_200_OK)


@extend_schema(
    tags=["Users"],
    request=SetPasswordSerializer,
    responses={200: {"type": "object"}, 400: {"type": "object"}},
    description=(
        "Changer le mot de passe de l'utilisateur connecté. "
        "`current_password` est obligatoire, sauf lors de la première connexion."
    )
)
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def change_password(request):
    user = request.user
    serializer = SetPasswordSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    new_password = serializer.validated_data['new_password']
    current_password = serializer.validated_data.get('current_password') or ''

    if user.is_ldap:
        return Response({"error-fr": "Le mot de passe d'un compte LDAP se change dans l'Active Directory.",
                         "error-en": "LDAP account passwords are managed by Active Directory."},
                        status=status.HTTP_400_BAD_REQUEST)

    if not user.first_connection and not user.check_password(current_password):
        return Response({"current_password": ["Mot de passe actuel incorrect."]},
                        status=status.HTTP_400_BAD_REQUEST)

    try:
        validate_password(new_password, user=user)
    except DjangoValidationError as exc:
        return Response({"new_password": list(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)

    user.set_password(new_password)
    user.first_connection = False
    user.save(update_fields=['password', 'first_connection'])

    return Response({"message-fr": "Mot de passe mis à jour avec succès !",
                     "message-en": "Password updated!"},
                    status=status.HTTP_200_OK)


class LoginAPIView(APIView):
    """
    Authentification (locale ou LDAP).

    - Message d'erreur identique que le compte existe ou non (pas
      d'énumération des comptes).
    - Le statut « compte bloqué » n'est révélé qu'après vérification du mot
      de passe.
    - Nombre de tentatives limité par IP (throttle « login »).
    """
    permission_classes = []
    authentication_classes = []
    throttle_scope = 'login'

    @extend_schema(
        tags=["Users"],
        request=LoginSerializer,
        responses={
            200: {
                "type": "object",
                "properties": {
                    "user_id": {"type": "string"},
                    "access": {"type": "string"},
                    "refresh": {"type": "string"},
                    "user": {"type": "object"},
                    "first_connection": {"type": "boolean"},
                }
            }
        },
        description="Authentification utilisateur avec username et password"
    )
    def post(self, request):
        username = (request.data.get("username") or "").strip()
        password = request.data.get("password") or ""

        if not username or not password:
            return Response(
                {'error-en': 'Username and password are required',
                 'error-fr': "Nom d'utilisateur et mot de passe requis"},
                status=status.HTTP_400_BAD_REQUEST)

        user = utilisateur_queryset().filter(username=username, is_deleted=False).first()
        if user is None:
            return Response(INVALID_CREDENTIALS, status=status.HTTP_400_BAD_REQUEST)

        if user.is_ldap:
            try:
                LDAP_connect.ldap_login(username, password)
            except LDAP_connect.LDAPAuthError as exc:
                return Response({**INVALID_CREDENTIALS, "detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        elif not user.check_password(password):
            return Response(INVALID_CREDENTIALS, status=status.HTTP_400_BAD_REQUEST)

        if not user.is_active:
            return Response(
                {"error-en": "Account blocked",
                 "error-fr": "Compte bloqué. Contactez l'administrateur."},
                status=status.HTTP_403_FORBIDDEN
            )

        user.last_connection_at = timezone.now()
        user.save(update_fields=['last_connection_at'])

        refresh = RefreshToken.for_user(user)
        return Response({
            "user_id": str(user.id),
            "access": str(refresh.access_token),
            "user": UtilisateurSerializer(user).data,
            "refresh": str(refresh),
            "first_connection": user.first_connection,
        }, status=status.HTTP_200_OK)


class LogoutAPIView(APIView):
    """Déconnexion de l'utilisateur : blacklist du refresh token"""
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Users"],
        request={"type": "object", "properties": {"refresh": {"type": "string"}}},
        responses={200: {"type": "object", "properties": {"success": {"type": "boolean"}, "message": {"type": "string"}}}},
        description="Déconnexion et blacklist du refresh token"
    )
    def post(self, request):
        refresh_token = request.data.get('refresh')
        if refresh_token:
            try:
                RefreshToken(refresh_token).blacklist()
            except Exception:
                # Jeton déjà expiré ou invalide : la déconnexion reste effective.
                pass
        return Response({'success': True, 'message': 'Déconnexion réussie'}, status=status.HTTP_200_OK)


_USERS_TAGS = dict(
    list=extend_schema(tags=["Users"]),
    create=extend_schema(tags=["Users"]),
    retrieve=extend_schema(tags=["Users"]),
    update=extend_schema(tags=["Users"]),
    partial_update=extend_schema(tags=["Users"]),
    destroy=extend_schema(tags=["Users"]),
)


@extend_schema_view(**_USERS_TAGS)
class EntiteMetierViewSet(ModelViewSet):
    queryset = EntiteMetier.objects.select_related('region').all().order_by('name')
    serializer_class = EntiteMetierSerializer
    permission_classes = [IsAuthenticated, ReadOnlyOrHasAnyPermission]
    write_permissions = ['MANAGE_USERS', 'MANAGE_WORKFLOW']


@extend_schema_view(**_USERS_TAGS)
class UniteDemanderesseViewSet(ModelViewSet):
    queryset = UniteDemanderesse.objects.select_related('entite_metier').all().order_by('nom')
    serializer_class = UniteDemanderesseSerializer
    permission_classes = [IsAuthenticated, ReadOnlyOrHasAnyPermission]
    write_permissions = ['MANAGE_USERS', 'MANAGE_WORKFLOW']

    def get_queryset(self):
        qs = super().get_queryset()
        entite_id = self.request.query_params.get('entite_metier_id')
        if entite_id and entite_id not in ('undefined', 'null'):
            qs = qs.filter(entite_metier_id=entite_id)
        return qs


@extend_schema(
    tags=["Users"],
    responses={200: UtilisateurSerializer(many=True)},
    description="Récupérer la liste des chargés de consignation actifs"
)
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_charges_consignation(request):
    users = utilisateur_queryset().filter(
        user_roles__role__code_role="CHARGE_CONSIGNATION",
        is_active=True, is_deleted=False,
    ).distinct().order_by('last_name', 'first_name')
    return Response(UtilisateurSerializer(users, many=True).data)
