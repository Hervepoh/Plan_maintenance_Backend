from rest_framework.permissions import BasePermission, SAFE_METHODS
from rest_framework.request import Request
from .services import user_has_permission, user_has_all_permissions, user_has_any_permission


class HasPermission(BasePermission):
    """
    Pour APIView :
        permission_classes = [IsAuthenticated, HasPermission]
        required_permissions = ["MANAGE_ROLES"]
    """
    def has_permission(self, request: Request, view) -> bool:  # type: ignore[override]
        if not request.user or not request.user.is_authenticated:
            return False

        required_permission = getattr(view, 'required_permission', None)
        required_permissions = getattr(view, 'required_permissions', [])

        if required_permission:
            return user_has_permission(request.user, required_permission)

        if required_permissions:
            return user_has_all_permissions(request.user, required_permissions)

        return True


def HasPermissionFactory(*required_permissions):
    """
    Pour @api_view : l'utilisateur doit posséder TOUTES les permissions.
        @permission_classes([IsAuthenticated, HasPermissionFactory('MANAGE_ROLES')])
    """
    class _Permission(BasePermission):
        def has_permission(self, request: Request, view) -> bool:  # type: ignore[override]
            if not request.user or not request.user.is_authenticated:
                return False
            return user_has_all_permissions(request.user, list(required_permissions))

    return _Permission


def HasAnyPermissionFactory(*codes):
    """
    Pour @api_view : l'utilisateur doit posséder AU MOINS UNE des permissions.
    """
    class _Permission(BasePermission):
        def has_permission(self, request: Request, view) -> bool:  # type: ignore[override]
            if not request.user or not request.user.is_authenticated:
                return False
            return user_has_any_permission(request.user, list(codes))

    return _Permission


class ActionPermission(BasePermission):
    """
    Permission par action pour les ViewSets.

    La vue déclare :
        action_permissions = {
            'create': ['CREATE_PLANNING'],
            'destroy': ['UPDATE_PLANNING'],
            ...
        }
        default_write_permissions = ['UPDATE_PLANNING']   # optionnel

    - Une action listée exige AU MOINS UNE des permissions indiquées.
    - Une action non listée en lecture (GET/HEAD/OPTIONS) est autorisée à
      tout utilisateur authentifié.
    - Une action non listée en écriture exige `default_write_permissions`
      (si défini), sinon elle est autorisée.
    """
    def has_permission(self, request: Request, view) -> bool:  # type: ignore[override]
        if not request.user or not request.user.is_authenticated:
            return False

        mapping = getattr(view, 'action_permissions', {}) or {}
        action = getattr(view, 'action', None)

        if action in mapping:
            codes = mapping[action]
        elif request.method in SAFE_METHODS:
            return True
        else:
            codes = getattr(view, 'default_write_permissions', None)

        if not codes:
            return True
        return user_has_any_permission(request.user, list(codes))


class ReadOnlyOrHasAnyPermission(BasePermission):
    """
    Lecture pour tout utilisateur authentifié ; écriture réservée aux
    porteurs d'une des permissions `write_permissions` déclarées sur la vue.
    """
    def has_permission(self, request: Request, view) -> bool:  # type: ignore[override]
        if not request.user or not request.user.is_authenticated:
            return False
        if request.method in SAFE_METHODS:
            return True
        codes = getattr(view, 'write_permissions', None) or []
        return user_has_any_permission(request.user, list(codes))
