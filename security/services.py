from django.db.models import Prefetch
from rest_framework import status
from rest_framework.response import Response
from .models import Role, Permission, UserRole, RolePermission


# services.py

def user_has_permission(user, permission_code):
    # Vérifie si un utilisateur possède une permission donnée via son rôle
    if not user or not user.is_authenticated:
        return False

    # Super admin : accès total
    if user.is_superuser:
        return True

    return Permission.objects.filter(
        rolepermission__role__userrole__user=user,
        code=permission_code
    ).exists()


def _user_permission_codes(user, permission_codes):
    """Codes (parmi `permission_codes`) effectivement détenus par l'utilisateur — 1 requête."""
    return set(
        Permission.objects.filter(
            rolepermission__role__userrole__user=user,
            code__in=list(permission_codes),
        ).values_list('code', flat=True)
    )


def user_has_all_permissions(user, permission_codes: list):
    # Vérifie si l'utilisateur possède TOUTES les permissions
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or not permission_codes:
        return True
    return set(permission_codes) <= _user_permission_codes(user, permission_codes)


def user_has_any_permission(user, permission_codes: list):
    # Vérifie si l'utilisateur possède AU MOINS une permission
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    if not permission_codes:
        return False
    return bool(_user_permission_codes(user, permission_codes))

#Assigner un rôle à un utilisateur
def assign_role_to_user(user, role_code):
    try:
        role = Role.objects.get(code_role=role_code)
        UserRole.objects.get_or_create(user=user, role=role)
        return True
    except Role.DoesNotExist:
        return False

 #Retirer un rôle à un utilisateur
def remove_role_from_user(user, role_code):
    try:
        role = Role.objects.get(code_role=role_code)
        UserRole.objects.filter(user=user, role=role).delete()
        return True
    except Role.DoesNotExist:
        return False
    
#Retourne tous les rôles d’un utilisateur
def get_user_roles(user):
    return Role.objects.filter(userrole__user=user)

# Assigner une permission à un rôle
def assign_permission_to_role(role_code, permission_code):
    try:
        role = Role.objects.get(code_role=role_code)
        permission = Permission.objects.get(code=permission_code)
        RolePermission.objects.get_or_create( role=role, permission=permission)
        return True
    except (Role.DoesNotExist, Permission.DoesNotExist):
        return False

  #Retirer une permission d’un rôle
def remove_permission_from_role(role_code, permission_code):
    try:
        role = Role.objects.get(code_role=role_code)
        permission = Permission.objects.get(code=permission_code)
        RolePermission.objects.filter(role=role, permission=permission).delete()
        return True
    except (Role.DoesNotExist, Permission.DoesNotExist):
        return False

#Retourne toutes les permissions d’un rôle
def get_role_permissions(role_code):
    return Permission.objects.filter( rolepermission__role__code_role=role_code)
