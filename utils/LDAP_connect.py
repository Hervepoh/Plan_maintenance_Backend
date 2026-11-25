"""
Authentification Active Directory (LDAP).

- Le filtre de recherche est échappé (protection contre l'injection LDAP).
- Aucune donnée personnelle n'est écrite dans la sortie standard : les
  erreurs sont journalisées via `logging`, sans le contenu de l'annuaire.
"""
import logging

from django.conf import settings
from ldap3 import Server, Connection, ALL, SUBTREE
from ldap3.core.exceptions import LDAPBindError, LDAPSocketOpenError
from ldap3.utils.conv import escape_filter_chars

logger = logging.getLogger(__name__)

SEARCH_BASES = (
    "OU=Guests,OU=Cameroon,DC=camlight,DC=cm",
    "OU=Eneo People,OU=People,OU=Cameroon,DC=camlight,DC=cm",
)
ATTRIBUTES = ['mail', 'givenName', 'sn', 'displayName', 'memberOf', 'distinguishedName']


class LDAPAuthError(Exception):
    """Échec d'authentification AD (message destiné à l'utilisateur)."""


def _attr(entry, name, default=""):
    return str(getattr(entry, name)) if hasattr(entry, name) else default


def ldap_login(user_id, password):
    """
    Vérifie les identifiants sur l'Active Directory et retourne les
    informations de l'utilisateur. Lève LDAPAuthError en cas d'échec.
    """
    if not user_id or not password:
        raise LDAPAuthError("Nom utilisateur ou mot de passe manquant")

    server_url = f"ldap://{settings.LDAP_SERVER}:{settings.LDAP_PORT}"
    user_dn = f"{user_id}@{settings.LDAP_DOMAIN}"
    conn = None
    try:
        server = Server(server_url, get_info=ALL, connect_timeout=5)
        conn = Connection(server, user=user_dn, password=password, auto_bind=True, receive_timeout=10)

        search_filter = (
            "(&(objectCategory=person)(objectclass=user)"
            f"(sAMAccountName={escape_filter_chars(str(user_id))}))"
        )
        for base in SEARCH_BASES:
            conn.search(search_base=base, search_filter=search_filter,
                        search_scope=SUBTREE, attributes=ATTRIBUTES)
            if conn.entries:
                break
        if not conn.entries:
            raise LDAPAuthError("Votre compte n'est pas valide dans l'annuaire de l'entreprise ENEO")

        entry = conn.entries[0]
        given, sn = _attr(entry, 'givenName'), _attr(entry, 'sn')
        dn = _attr(entry, 'distinguishedName', str(entry.entry_dn))
        return {
            'username': user_id,
            'dn': dn,
            'email': _attr(entry, 'mail'),
            'givenName': given,
            'sn': sn,
            'displayName': _attr(entry, 'displayName', f"{given} {sn}".strip()),
            'groups': [str(g) for g in entry.memberOf] if hasattr(entry, 'memberOf') else [],
            'distinguishedName': dn,
        }

    except LDAPAuthError:
        raise
    except LDAPBindError as e:
        msg = str(e)
        logger.warning("Échec du bind LDAP (code AD : %s)", _ad_code(msg))
        if 'account disabled' in msg.lower() or '533' in msg:
            raise LDAPAuthError("Compte désactivé")
        if 'account locked' in msg.lower() or '775' in msg:
            raise LDAPAuthError("Compte verrouillé")
        if 'password expired' in msg.lower() or '532' in msg:
            raise LDAPAuthError("Mot de passe expiré")
        raise LDAPAuthError("Nom utilisateur ou mot de passe incorrect")
    except LDAPSocketOpenError:
        logger.error("Serveur LDAP injoignable (%s)", server_url)
        raise LDAPAuthError("Le serveur d'annuaire est injoignable")
    except Exception:
        logger.exception("Erreur technique lors de l'authentification LDAP")
        raise LDAPAuthError("Erreur technique lors de l'authentification AD")
    finally:
        try:
            if conn is not None and conn.bound:
                conn.unbind()
        except Exception:
            logger.debug("Erreur lors de la fermeture de la connexion LDAP", exc_info=True)


def _ad_code(message):
    """Extrait le sous-code AD (52e, 533...) sans journaliser le message complet."""
    for code in ('52e', '52b', '525', '530', '531', '532', '533', '701', '773', '775'):
        if code in message:
            return code
    return 'inconnu'
