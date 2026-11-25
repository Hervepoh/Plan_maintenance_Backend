"""
Jeu de données minimal pour les tests : entités, rôles/permissions identiques
à seed_all, workflow TRAVAUX_PROGRAMMES (seed_workflow) et utilisateurs.
"""
from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APIClient

from pilotage.management.commands.seed_workflow import STEPS_DATA, TRANSITIONS_DATA
from pilotage.models import Workflow, WorkflowStep, WorkflowTransition, WorkflowValidation
from planning.models import Planning, Travail, TypeActivite
from referentiel.models import Reference
from security.models import Permission, Role, RolePermission, UserRole
from user.models import EntiteMetier, UniteDemanderesse, Utilisateur

ROLES = {
    'ADMIN': ["MANAGE_USERS", "MANAGE_ROLES", "MANAGE_PERMISSIONS", "MANAGE_WORKFLOW",
              "WORKFLOW_TRANSITION", "WORKFLOW_REJECT", "CREATE_PLANNING", "UPDATE_PLANNING",
              "CREATE_TRAVAIL", "UPDATE_TRAVAIL", "ANALYSE_CHEVAUCHEMENTS", "GENERATE_DDR",
              "DECIDE_DDR", "DIFFUSE_NAPT", "PROGRAM_TRAVAUX"],
    'OPERATEUR': ["CREATE_PLANNING", "UPDATE_PLANNING", "CREATE_TRAVAIL", "UPDATE_TRAVAIL",
                  "WORKFLOW_TRANSITION"],
    'GESTIONNAIRE': ["WORKFLOW_TRANSITION", "MANAGE_WORKFLOW", "ANALYSE_CHEVAUCHEMENTS", "DIFFUSE_NAPT",
                     "CREATE_PLANNING", "UPDATE_PLANNING", "CREATE_TRAVAIL", "UPDATE_TRAVAIL"],
    'RESPONSABLE': ["WORKFLOW_TRANSITION", "WORKFLOW_REJECT", "GENERATE_DDR"],
    'CCR': ["DECIDE_DDR", "WORKFLOW_TRANSITION", "WORKFLOW_REJECT", "PROGRAM_TRAVAUX", "DIFFUSE_NAPT"],
    'CHARGE_CONSIGNATION': ["WORKFLOW_TRANSITION"],
}

PASSWORD = 'Un-Mot2Passe-Solide!'


class Fixtures:
    def __init__(self):
        self.prod = EntiteMetier.objects.create(name='Production', type='PROD')
        self.trans = EntiteMetier.objects.create(name='Transport', type='TRANS')
        self.dist = EntiteMetier.objects.create(name='Distribution', type='DIST')

        self.roles = {}
        for code_role, perms in ROLES.items():
            role = Role.objects.create(nom=code_role.title(), code_role=code_role)
            for code in perms:
                perm, _ = Permission.objects.get_or_create(code=code, defaults={'nom': code, 'module': 'PLAN'})
                RolePermission.objects.create(role=role, permission=perm)
            self.roles[code_role] = role

        self.users = {code: self.user(code.lower(), code) for code in ROLES}
        self.sans_role = self.user('sansrole', None)

        self.unite_dist = UniteDemanderesse.objects.create(nom='Exploitation Douala', entite_metier=self.dist)
        self.unite_prod = UniteDemanderesse.objects.create(nom='DCP Lagdo', entite_metier=self.prod)
        self.unite_trans = UniteDemanderesse.objects.create(nom='Transport Littoral', entite_metier=self.trans)
        self.type_dist = TypeActivite.objects.create(libelle='Maintenance des poteaux bois', entite_metier=self.dist)
        self.type_generique = TypeActivite.objects.create(libelle='MAINTENANCE')
        self.ref_dist = Reference.objects.create(valeur='DISTRIBUTION-BRGM-D11', entite_metier=self.dist)
        self.ref_trans = Reference.objects.create(valeur='TRANSPORT-LSO-LIGNE', entite_metier=self.trans)

        self.workflow = Workflow.objects.create(code='TRAVAUX_PROGRAMMES', name='Travaux Programmés',
                                                created_by=self.users['ADMIN'])
        self.steps = {}
        for s in STEPS_DATA:
            self.steps[s['code']] = WorkflowStep.objects.create(
                workflow=self.workflow, number=s['number'], code=s['code'], name=s['name'],
                is_terminal=s['is_terminal'])
        self.transitions = {}
        for t in TRANSITIONS_DATA:
            tr = WorkflowTransition.objects.create(
                workflow=self.workflow, name=t['name'], from_step=self.steps[t['from']],
                to_step=self.steps[t['to']], can_go_back=t['can_go_back'],
                comment_required=t['comment_required'])
            if t['role_code']:
                WorkflowValidation.objects.create(transition=tr, step=self.steps[t['from']],
                                                  role=self.roles[t['role_code']])
            self.transitions[(t['from'], t['to'])] = tr

    def user(self, username, role_code, **extra):
        user = Utilisateur.objects.create_user(username=username, email=f'{username}@test.local',
                                               password=PASSWORD, first_name=username.title(),
                                               last_name='Test', **extra)
        if role_code:
            UserRole.objects.create(user=user, role=self.roles[role_code])
        return user

    def client(self, role_code=None, user=None):
        client = APIClient()
        client.force_authenticate(user or (self.users[role_code] if role_code else self.sans_role))
        return client

    def planning(self, entite=None, step='CREER', nom='Planning test'):
        return Planning.objects.create(nom=nom, entite_metier=entite or self.dist, workflow=self.workflow,
                                       current_step=self.steps[step], cree_par=self.users['OPERATEUR'])

    def travail(self, planning=None, **kwargs):
        planning = planning or self.planning()
        debut = kwargs.pop('heure_debut_planifie', timezone.now() + timedelta(days=10))
        defaults = dict(segment='DISTRIBUTION', reference=self.ref_dist, unite_demanderesse=self.unite_dist,
                        entite_metier=planning.entite_metier, heure_debut_planifie=debut, duree=4,
                        consistance_travaux='Entretien', cree_par=self.users['OPERATEUR'])
        defaults.update(kwargs)
        return Travail.objects.create(planning=planning, **defaults)
