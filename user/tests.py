from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from core.test_fixtures import Fixtures, PASSWORD
from user.models import Utilisateur


class LoginTests(TestCase):
    def setUp(self):
        cache.clear()  # remet à zéro le compteur anti brute-force
        self.f = Fixtures()
        self.client = APIClient()

    def login(self, username, password):
        return self.client.post('/users/login/', {'username': username, 'password': password}, format='json')

    def test_login_ok(self):
        resp = self.login('operateur', PASSWORD)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('access', resp.json())

    def test_message_identique_compte_inexistant_ou_mauvais_mot_de_passe(self):
        inconnu = self.login('personne', PASSWORD)
        mauvais = self.login('operateur', 'faux-mot-de-passe')
        self.assertEqual(inconnu.status_code, 400)
        self.assertEqual(inconnu.json(), mauvais.json())

    def test_champs_manquants_ne_plantent_pas(self):
        resp = self.client.post('/users/login/', {}, format='json')
        self.assertEqual(resp.status_code, 400)

    def test_compte_bloque_revele_seulement_avec_le_bon_mot_de_passe(self):
        user = self.f.users['OPERATEUR']
        user.is_active = False
        user.save()
        self.assertEqual(self.login('operateur', 'faux').status_code, 400)
        self.assertEqual(self.login('operateur', PASSWORD).status_code, 403)


class GestionUtilisateursTests(TestCase):
    def setUp(self):
        self.f = Fixtures()
        self.admin = self.f.client('ADMIN')

    def payload(self, **kwargs):
        data = {'username': 'nouveau', 'first_name': 'Nou', 'last_name': 'Veau',
                'email': 'nouveau@test.local', 'password': PASSWORD, 'is_ldap': False,
                'code_role': 'OPERATEUR', 'entite_metier': str(self.f.dist.pk)}
        data.update(kwargs)
        return data

    def test_creation(self):
        resp = self.admin.post('/users/create-user', self.payload(), format='json')
        self.assertEqual(resp.status_code, 201, resp.content)
        user = Utilisateur.objects.get(username='nouveau')
        self.assertTrue(user.first_connection)
        self.assertEqual(user.user_roles.get().role.code_role, 'OPERATEUR')

    def test_role_inexistant_aucun_compte_cree(self):
        resp = self.admin.post('/users/create-user', self.payload(code_role='INCONNU'), format='json')
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(Utilisateur.objects.filter(username='nouveau').exists())

    def test_mot_de_passe_faible_refuse(self):
        resp = self.admin.post('/users/create-user', self.payload(password='12345678'), format='json')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('password', resp.json())

    def test_changement_de_role(self):
        user = self.f.users['OPERATEUR']
        resp = self.admin.patch(f'/users/patch-user/{user.pk}', {'code_role': 'GESTIONNAIRE'}, format='json')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(user.user_roles.get().role.code_role, 'GESTIONNAIRE')

    def test_fiche_d_un_autre_utilisateur_interdite(self):
        autre = self.f.users['CCR']
        client = self.f.client('OPERATEUR')
        self.assertEqual(client.get(f'/users/find-user/{autre.pk}/').status_code, 403)
        self.assertEqual(client.get(f'/users/find-user/{self.f.users["OPERATEUR"].pk}/').status_code, 200)

    def test_desactivation_reversible(self):
        user = self.f.users['CCR']
        self.assertEqual(self.admin.delete(f'/users/delete-user/{user.pk}').status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        ids = [u['id'] for u in self.admin.get('/users/all-users').json()]
        self.assertIn(str(user.pk), ids)
        self.assertEqual(self.admin.patch(f'/users/restore-user/{user.pk}').status_code, 200)


class ChangementMotDePasseTests(TestCase):
    def setUp(self):
        self.f = Fixtures()

    def test_ancien_mot_de_passe_exige(self):
        client = self.f.client('OPERATEUR')
        resp = client.post('/users/change-password/', {'new_password': 'Nouveau-Secret-42'}, format='json')
        self.assertEqual(resp.status_code, 400)
        resp = client.post('/users/change-password/', {'current_password': PASSWORD,
                                                       'new_password': 'Nouveau-Secret-42'}, format='json')
        self.assertEqual(resp.status_code, 200)

    def test_premiere_connexion_sans_ancien_mot_de_passe(self):
        user = self.f.user('premier', 'OPERATEUR', first_connection=True)
        resp = self.f.client(user=user).post('/users/change-password/', {'new_password': 'Nouveau-Secret-42'},
                                             format='json')
        self.assertEqual(resp.status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.first_connection)
