from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from security.models import Role
from security.serializers import RoleSerializer
from referentiel.models import Region
from referentiel.serializers import RegionSerializer
from .models import Utilisateur, EntiteMetier, UniteDemanderesse


class EntiteMetierSerializer(serializers.ModelSerializer):
    class Meta:
        model = EntiteMetier
        fields = '__all__'


class UniteDemanderesseSerializer(serializers.ModelSerializer):
    entite_metier = EntiteMetierSerializer(read_only=True)
    entite_metier_id = serializers.PrimaryKeyRelatedField(
        queryset=EntiteMetier.objects.all(), source='entite_metier', write_only=True
    )

    class Meta:
        model = UniteDemanderesse
        fields = ['id', 'nom', 'entite_metier', 'entite_metier_id', 'created_at']
        read_only_fields = ['created_at']


def utilisateur_queryset():
    """Queryset optimisé pour UtilisateurSerializer (rôles + permissions préchargés)."""
    return Utilisateur.objects.select_related('entite_metier', 'region').prefetch_related(
        'user_roles__role__role_permissions__permission'
    )


class UtilisateurSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()
    entite_metier = EntiteMetierSerializer(read_only=True)
    region = RegionSerializer(read_only=True)

    class Meta:
        model = Utilisateur
        fields = ['id', 'username', 'first_name', 'last_name', 'email', 'is_active', 'is_ldap',
                  'roles', 'entite_metier', 'first_connection', 'region']

    def get_roles(self, obj):
        # .all() profite du prefetch de utilisateur_queryset() (pas de requête par ligne)
        roles = [ur.role for ur in obj.user_roles.all()]
        return RoleSerializer(roles, many=True).data


class UtilisateurUpdateSerializer(serializers.ModelSerializer):
    entite_metier = EntiteMetierSerializer(read_only=True)
    entite_metier_id = serializers.PrimaryKeyRelatedField(
        queryset=EntiteMetier.objects.all(),
        source='entite_metier',
        write_only=True,
        allow_null=True,
        required=False,
    )

    class Meta:
        model = Utilisateur
        fields = [
            'username',
            'first_name',
            'last_name',
            'email',
            'first_connection',
            'is_ldap',
            'region',
            'entite_metier',
            'entite_metier_id',
        ]

    def validate_username(self, value):
        qs = Utilisateur.objects.filter(username=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Ce nom d'utilisateur est déjà utilisé.")
        return value


class LoginSerializer(serializers.Serializer):
    """Schéma d'entrée du login (la logique d'authentification est dans LoginAPIView)."""
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, trim_whitespace=False)


class CreateUserSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    first_name = serializers.CharField(max_length=100)
    last_name = serializers.CharField(max_length=100)
    email = serializers.EmailField(required=False, allow_blank=True, allow_null=True)
    password = serializers.CharField(write_only=True, required=False, allow_blank=True, trim_whitespace=False)
    is_ldap = serializers.BooleanField(default=False)
    code_role = serializers.SlugRelatedField(slug_field='code_role', queryset=Role.objects.all())
    region = serializers.PrimaryKeyRelatedField(queryset=Region.objects.all(), required=False, allow_null=True)
    entite_metier = serializers.PrimaryKeyRelatedField(
        queryset=EntiteMetier.objects.all(), required=False, allow_null=True
    )

    def validate_username(self, value):
        if Utilisateur.objects.filter(username=value).exists():
            raise serializers.ValidationError("Ce nom d'utilisateur est déjà utilisé.")
        return value

    def validate(self, attrs):
        password = attrs.get('password')
        if attrs.get('is_ldap'):
            # Le mot de passe d'un compte LDAP est géré par l'Active Directory.
            attrs['password'] = None
            return attrs
        if not password:
            raise serializers.ValidationError({"password": "Le mot de passe est obligatoire pour un compte local."})
        candidate = Utilisateur(username=attrs['username'], first_name=attrs['first_name'],
                                last_name=attrs['last_name'], email=attrs.get('email'))
        try:
            validate_password(password, user=candidate)
        except Exception as exc:  # django.core.exceptions.ValidationError
            raise serializers.ValidationError({"password": list(getattr(exc, 'messages', [str(exc)]))})
        return attrs


class SetPasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True, required=False, allow_blank=True, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)
