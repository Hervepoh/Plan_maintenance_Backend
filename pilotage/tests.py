from django.test import TestCase

from core.test_fixtures import Fixtures
from pilotage.models import WorkflowHistory, WorkflowValidation


class WorkflowTransitionTests(TestCase):
    def setUp(self):
        self.f = Fixtures()
        self.valider = self.f.transitions[('CREER', 'EN_ATTENTE')]

    def _execute(self, role, planning, transition, comment=''):
        return self.f.client(role).post(f'/planning/{planning.pk}/transition/execute/',
                                        {'transition_id': str(transition.pk), 'comment': comment}, format='json')

    def test_controle_de_role_maintenu_apres_une_premiere_validation(self):
        """Régression : après la 1re validation, n'importe qui pouvait valider les plannings suivants."""
        p1, p2 = self.f.planning(nom='P1'), self.f.planning(nom='P2')

        self.assertEqual(self._execute('GESTIONNAIRE', p1, self.valider).status_code, 200)
        # La configuration du rôle n'est pas consommée
        self.assertTrue(WorkflowValidation.objects.filter(transition=self.valider,
                                                          status=WorkflowValidation.Status.PENDING).exists())

        # Un opérateur (WORKFLOW_TRANSITION mais pas le rôle GESTIONNAIRE) ne peut pas valider P2
        resp = self._execute('OPERATEUR', p2, self.valider)
        self.assertEqual(resp.status_code, 403)
        p2.refresh_from_db()
        self.assertEqual(p2.current_step.code, 'CREER')

    def test_transition_depuis_une_mauvaise_etape_refusee(self):
        planning = self.f.planning(step='EN_ATTENTE')
        resp = self._execute('GESTIONNAIRE', planning, self.valider)
        self.assertEqual(resp.status_code, 400)

    def test_transition_systeme_non_executable_ni_proposee(self):
        planning = self.f.planning(step='EN_ATTENTE')
        auto = self.f.transitions[('EN_ATTENTE', 'COMPLETE')]
        self.assertEqual(self._execute('GESTIONNAIRE', planning, auto).status_code, 403)

        resp = self.f.client('GESTIONNAIRE').get(f'/planning/{planning.pk}/transitions/')
        noms = [t['name'] for t in resp.json()]
        self.assertIn('Retourner pour correction', noms)
        self.assertNotIn('DDR complètes (auto)', noms)

    def test_commentaire_obligatoire(self):
        planning = self.f.planning(step='EN_ATTENTE')
        retour = self.f.transitions[('EN_ATTENTE', 'CREER')]
        self.assertEqual(self._execute('GESTIONNAIRE', planning, retour).status_code, 400)
        self.assertEqual(self._execute('GESTIONNAIRE', planning, retour, 'À corriger').status_code, 200)

    def test_refus_revient_a_l_etape_go_back_to(self):
        planning = self.f.planning(step='EN_ATTENTE')
        retour = self.f.transitions[('EN_ATTENTE', 'CREER')]
        retour.go_back_to = self.f.steps['CREER']
        retour.save()

        # Gestionnaire (rôle de la transition) qui détient aussi WORKFLOW_REJECT
        from security.models import UserRole
        user = self.f.user('gest_resp', 'GESTIONNAIRE')
        UserRole.objects.create(user=user, role=self.f.roles['RESPONSABLE'])
        client = self.f.client(user=user)
        url = f'/planning/{planning.pk}/transition/reject/'
        self.assertEqual(client.post(url, {'transition_id': str(retour.pk)}, format='json').status_code, 400)

        resp = client.post(url, {'transition_id': str(retour.pk), 'motif': 'Incomplet'}, format='json')
        self.assertEqual(resp.status_code, 200)
        planning.refresh_from_db()
        self.assertEqual(planning.current_step.code, 'CREER')
        self.assertTrue(WorkflowHistory.objects.filter(planning=planning, comment__contains='Incomplet').exists())

    def test_refus_sans_droit(self):
        planning = self.f.planning()
        resp = self.f.client('OPERATEUR').post(f'/planning/{planning.pk}/transition/reject/',
                                               {'transition_id': str(self.valider.pk), 'motif': 'x'}, format='json')
        self.assertEqual(resp.status_code, 403)

    def test_etapes_triees_par_numero(self):
        resp = self.f.client('ADMIN').get(f'/workflows/{self.f.workflow.pk}/steps/')
        self.assertEqual([s['number'] for s in resp.json()], [1, 2, 3, 4, 5])
