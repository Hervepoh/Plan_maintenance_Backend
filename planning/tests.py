from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from core.test_fixtures import Fixtures
from planning.models import Planning, Travail, PropositionAlignement


def iso(dt):
    return timezone.localtime(dt).strftime('%Y-%m-%dT%H:%M')


class TravailModeleTests(TestCase):
    def setUp(self):
        self.f = Fixtures()

    def test_duree_en_semaines(self):
        t = self.f.travail(duree=2, unite_duree='SEMAINES')
        self.assertEqual(t.heure_fin_planifie - t.heure_debut_planifie, timedelta(weeks=2))

    def test_duree_en_jours(self):
        t = self.f.travail(duree=3, unite_duree='JOURS')
        self.assertEqual(t.heure_fin_planifie - t.heure_debut_planifie, timedelta(days=3))

    def test_enf_calculee_si_non_saisie(self):
        t = self.f.travail(duree=5, prevision_puissance_interrompue=Decimal('2.5'))
        self.assertEqual(t.prevision_enf_mwh, Decimal('12.50'))

    def test_code_planning_unique_apres_suppression(self):
        p1, p2 = self.f.planning(nom='A'), self.f.planning(nom='B')
        p1.delete()
        p3 = self.f.planning(nom='C')
        self.assertNotEqual(p3.code, p2.code)


class TravailValidationApiTests(TestCase):
    """Remarques UAT : le système laissait passer des incohérences."""

    def setUp(self):
        self.f = Fixtures()
        self.planning = self.f.planning()
        self.client = self.f.client('OPERATEUR')
        self.debut = timezone.now() + timedelta(days=15)

    def payload(self, **kwargs):
        data = {
            'planning_id': str(self.planning.pk), 'segment': 'DISTRIBUTION',
            'reference_id': str(self.f.ref_dist.pk), 'unite_demanderesse_id': str(self.f.unite_dist.pk),
            'type_travaux_id': str(self.f.type_dist.pk), 'type_reseau': 'HTA',
            'heure_debut_planifie': iso(self.debut), 'duree': 4, 'consistance_travaux': 'Élagage',
        }
        data.update(kwargs)
        return {k: v for k, v in data.items() if v is not None}

    def post(self, **kwargs):
        return self.client.post('/travaux/', self.payload(**kwargs), format='json')

    def test_creation_valide(self):
        resp = self.post()
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()['entite_metier']['name'], 'Distribution')

    def test_unite_demanderesse_d_une_autre_entite(self):
        resp = self.post(unite_demanderesse_id=str(self.f.unite_prod.pk))
        self.assertEqual(resp.status_code, 400)
        self.assertIn('unite_demanderesse_id', resp.json())

    def test_type_travaux_d_une_autre_entite(self):
        from planning.models import TypeActivite
        type_prod = TypeActivite.objects.create(libelle='Révision groupe', entite_metier=self.f.prod)
        resp = self.post(type_travaux_id=str(type_prod.pk))
        self.assertEqual(resp.status_code, 400)
        self.assertIn('type_travaux_id', resp.json())

    def test_type_generique_accepte(self):
        self.assertEqual(self.post(type_travaux_id=str(self.f.type_generique.pk)).status_code, 201)

    def test_ouvrage_d_une_autre_entite(self):
        resp = self.post(reference_id=str(self.f.ref_trans.pk))
        self.assertEqual(resp.status_code, 400)
        self.assertIn('reference_id', resp.json())

    def test_segment_incoherent_avec_le_planning(self):
        resp = self.post(segment='TRANSPORT', type_reseau='HTB', unite_demanderesse_id=None,
                         reference_id=None, type_travaux_id=None)
        self.assertEqual(resp.status_code, 400)
        self.assertIn('segment', resp.json())

    def test_reseau_htb_interdit_en_distribution(self):
        resp = self.post(type_reseau='HTB')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('type_reseau', resp.json())

    def test_durees_et_puissances_negatives_refusees(self):
        for champ, valeur in [('duree', -3), ('duree', 0), ('prevision_puissance_sollicitee', -4),
                              ('prevision_puissance_interrompue', -1), ('prevision_enf_mwh', -2),
                              ('qte_fuel_sollicitee', -100)]:
            with self.subTest(champ=champ, valeur=valeur):
                resp = self.post(**{champ: valeur})
                self.assertEqual(resp.status_code, 400)
                self.assertIn(champ, resp.json())

    def test_enf_saisie_est_enregistree(self):
        """UAT : « l'ENF prévu ne sort pas dans la ligne après sauvegarde »."""
        resp = self.post(prevision_enf_mwh=2)
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(Decimal(resp.json()['prevision_enf_mwh']), Decimal('2'))

    def test_fin_avant_debut_refusee(self):
        resp = self.post(duree=None, heure_fin_planifie=iso(self.debut - timedelta(hours=3)))
        self.assertEqual(resp.status_code, 400)
        self.assertIn('heure_fin_planifie', resp.json())

    def test_fin_saisie_calcule_la_duree(self):
        resp = self.post(duree=None, heure_fin_planifie=iso(self.debut + timedelta(hours=6)))
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()['duree'], 6)

    def test_date_programmee_ignoree_a_la_planification(self):
        resp = self.post(date_programmee=(self.debut + timedelta(days=5)).date().isoformat())
        self.assertEqual(resp.status_code, 201)
        self.assertIsNone(resp.json()['date_programmee'])

    def test_gabarit_reseau_hta(self):
        base = dict(sous_segment='RESEAU_HTA', unite_exploitation='UE Bonabéri', type_ouvrage='LIGNE_HTA',
                    nature_travaux='MAINTENANCE', source_financement='OPEX')
        resp = self.post(**base)
        self.assertEqual(resp.status_code, 400)
        self.assertIn('nom_depart', resp.json())

        resp = self.post(**base, nom_depart='BKK.D35')
        self.assertEqual(resp.status_code, 201, resp.content)

        resp = self.post(**{**base, 'type_ouvrage': 'TRANSFO_HTB_HTA'}, nom_depart='BKK.D35')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('type_ouvrage', resp.json())

    def test_capex_exige_un_code_projet(self):
        resp = self.post(source_financement='CAPEX_INTERNE')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('code_projet', resp.json())

    def test_sans_permission(self):
        resp = self.f.client('RESPONSABLE').post('/travaux/', self.payload(), format='json')
        self.assertEqual(resp.status_code, 403)

    def test_ajout_interdit_sur_planning_valide(self):
        self.planning.current_step = self.f.steps['EN_ATTENTE']
        self.planning.save()
        self.assertEqual(self.post().status_code, 403)

    def test_statut_non_modifiable_directement(self):
        t = self.f.travail(planning=self.planning)
        self.client.patch(f'/travaux/{t.pk}/', {'statut_travaux': 'TERMINE'}, format='json')
        t.refresh_from_db()
        self.assertEqual(t.statut_travaux, 'BROUILLON')

    def test_changer_statut_ne_saute_pas_d_etape(self):
        t = self.f.travail(planning=self.planning)
        resp = self.client.post(f'/travaux/{t.pk}/changer_statut/', {'statut_travaux': 'EN_COURS'}, format='json')
        self.assertEqual(resp.status_code, 400)


class ProgrammationTests(TestCase):
    """UAT : la programmation est distincte de la planification et relève du CCR."""

    def setUp(self):
        self.f = Fixtures()
        self.planning = self.f.planning(step='EN_ATTENTE')
        self.travail = self.f.travail(planning=self.planning)
        self.charge = self.f.users['CHARGE_CONSIGNATION']
        self.url = f'/travaux/{self.travail.pk}/programmer/'

    def test_reservee_au_ccr(self):
        data = {'date_programmee': timezone.localdate().isoformat()}
        self.assertEqual(self.f.client('GESTIONNAIRE').post(self.url, data, format='json').status_code, 403)
        resp = self.f.client('CCR').post(self.url, {**data, 'charge_consignation_id': str(self.charge.pk)},
                                         format='json')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(resp.json()['est_programme'])
        self.assertEqual(resp.json()['charge_consignation']['id'], str(self.charge.pk))
        self.assertGreaterEqual(resp.json()['nombre_jours_avant_travaux'], 0)

    def test_date_apres_le_debut_refusee(self):
        date = (timezone.localtime(self.travail.heure_debut_planifie) + timedelta(days=2)).date()
        resp = self.f.client('CCR').post(self.url, {'date_programmee': date.isoformat()}, format='json')
        self.assertEqual(resp.status_code, 400)

    def test_impossible_avant_validation_du_planning(self):
        planning = self.f.planning(nom='Brouillon')
        travail = self.f.travail(planning=planning)
        resp = self.f.client('CCR').post(f'/travaux/{travail.pk}/programmer/',
                                         {'date_programmee': timezone.localdate().isoformat()}, format='json')
        self.assertEqual(resp.status_code, 400)


class ImportPlanningTests(TestCase):
    def setUp(self):
        self.f = Fixtures()
        self.client = self.f.client('OPERATEUR')
        debut = iso(timezone.now() + timedelta(days=20))
        self.ligne = {'segment': 'DISTRIBUTION', 'reference_id': str(self.f.ref_dist.pk),
                      'unite_demanderesse_id': str(self.f.unite_dist.pk), 'type_reseau': 'HTA',
                      'heure_debut_planifie': debut, 'duree': 2, 'consistance_travaux': 'Test'}

    def test_import_atomique(self):
        """UAT : l'import renvoyait une erreur alors que le planning était quand même créé."""
        mauvaise = {**self.ligne, 'duree': -1}
        resp = self.client.post('/plannings/importer/', {
            'nom': 'Import juillet', 'entite_metier_id': str(self.f.dist.pk),
            'travaux': [self.ligne, mauvaise],
        }, format='json')
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()['lignes'][0]['ligne'], 2)
        self.assertFalse(Planning.objects.filter(nom='Import juillet').exists())
        self.assertEqual(Travail.objects.count(), 0)

    def test_import_valide(self):
        resp = self.client.post('/plannings/importer/', {
            'nom': 'Import juillet', 'entite_metier_id': str(self.f.dist.pk),
            'travaux': [self.ligne, self.ligne],
        }, format='json')
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()['travaux_crees'], 2)
        self.assertEqual(resp.json()['planning']['current_step']['code'], 'CREER')

    def test_ajout_de_lignes_a_un_planning_existant(self):
        planning = self.f.planning()
        resp = self.client.post('/plannings/importer/', {'planning_id': str(planning.pk),
                                                          'travaux': [self.ligne]}, format='json')
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(planning.travaux.count(), 1)


class PlanningApiTests(TestCase):
    def setUp(self):
        self.f = Fixtures()

    def test_creation_initialise_le_workflow(self):
        resp = self.f.client('GESTIONNAIRE').post('/plannings/', {'nom': 'Planning gestionnaire',
                                                                  'entite_metier_id': str(self.f.dist.pk)},
                                                  format='json')
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()['current_step']['code'], 'CREER')

    def test_creation_interdite_sans_permission(self):
        resp = self.f.client('CCR').post('/plannings/', {'nom': 'X'}, format='json')
        self.assertEqual(resp.status_code, 403)

    def test_modification_d_etape_reservee_au_workflow(self):
        planning = self.f.planning()
        resp = self.f.client('OPERATEUR').patch(f'/plannings/{planning.pk}/',
                                                {'current_step_id': str(self.f.steps['TERMINE'].pk)}, format='json')
        self.assertEqual(resp.status_code, 403)

    def test_stats_temps_reel(self):
        client = self.f.client('GESTIONNAIRE')
        avant = client.get('/plannings/stats/').json()
        self.f.planning(step='EN_ATTENTE')
        self.f.planning(step='TERMINE')
        apres = client.get('/plannings/stats/').json()
        self.assertEqual(apres['plannings']['total'], avant['plannings']['total'] + 2)
        self.assertEqual(apres['plannings']['en_cours'], avant['plannings']['en_cours'] + 1)
        self.assertEqual(apres['plannings']['clotures'], avant['plannings']['clotures'] + 1)

    def test_kpi(self):
        self.f.travail(heure_debut_planifie=timezone.now(), prevision_enf_mwh=Decimal('3'))
        now = timezone.localtime()
        resp = self.f.client('GESTIONNAIRE').get(f'/kpi/?annee={now.year}&mois={now.month}')
        self.assertEqual(resp.status_code, 200)
        dist = next(s for s in resp.json()['realisation']['par_segment'] if s['segment'] == 'DISTRIBUTION')
        self.assertEqual(dist['planifies'], 1)

    def test_filtres_travaux(self):
        planning = self.f.planning()
        self.f.travail(planning=planning, heure_debut_planifie=timezone.now() + timedelta(days=40))
        self.f.travail(planning=planning)
        debut = (timezone.localdate() + timedelta(days=30)).isoformat()
        resp = self.f.client('GESTIONNAIRE').get(f'/travaux/?planning={planning.pk}&debut={debut}')
        self.assertEqual(len(resp.json()), 1)

    def test_conflits(self):
        planning = self.f.planning()
        debut = timezone.now() + timedelta(days=5)
        a = self.f.travail(planning=planning, heure_debut_planifie=debut, duree=4)
        b = self.f.travail(planning=planning, heure_debut_planifie=debut + timedelta(hours=2), duree=4)
        self.f.travail(planning=planning, heure_debut_planifie=debut + timedelta(days=2), duree=1)
        resp = self.f.client('GESTIONNAIRE').get('/travaux/conflits/')
        self.assertEqual(set(resp.json()['conflits']), {str(a.pk), str(b.pk)})

    def test_harmonisation_coupure_au_poste(self):
        """Deux travaux sur le même poste qui se chevauchent → proposition d'harmonisation."""
        from referentiel.models import Region, ReferentielItem, TypeReferentiel
        region = Region.objects.create(code='UAT')
        type_poste = TypeReferentiel.objects.create(nom='POSTE')
        self.f.ref_dist.region = region
        self.f.ref_dist.save()
        ReferentielItem.objects.create(reference=self.f.ref_dist, type=type_poste, valeur='POSTE BRGM')
        planning = self.f.planning()
        debut = (timezone.localtime() + timedelta(days=3)).replace(hour=8, minute=0, second=0, microsecond=0)
        self.f.travail(planning=planning, heure_debut_planifie=debut, duree=4, niveau_coupure='POSTES')
        self.f.travail(planning=planning, heure_debut_planifie=debut + timedelta(hours=2), duree=4,
                       niveau_coupure='POSTES')
        resp = self.f.client('GESTIONNAIRE').post('/plannings/analyser-mois/',
                                                 {'annee': debut.year, 'mois': debut.month}, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertGreater(len(resp.json()['propositions']), 0)

    def test_planning_cloture_en_lecture_seule(self):
        """Cahier E2E-05 : après clôture, aucune modification possible."""
        planning = self.f.planning(step='TERMINE')
        travail = self.f.travail(planning=planning)
        op = self.f.client('OPERATEUR')
        self.assertEqual(op.get(f'/travaux/{travail.pk}/').status_code, 200)
        self.assertEqual(op.patch(f'/travaux/{travail.pk}/', {'observations': 'x'}, format='json').status_code, 403)
        self.assertEqual(op.delete(f'/travaux/{travail.pk}/').status_code, 403)
        self.assertEqual(op.patch(f'/plannings/{planning.pk}/', {'nom': 'Renommé'}, format='json').status_code, 403)
        self.assertEqual(self.f.client('CCR').post(f'/travaux/{travail.pk}/programmer/',
                         {'date_programmee': timezone.localdate().isoformat()}, format='json').status_code, 403)

    def test_proposition_d_un_autre_planning(self):
        p1, p2 = self.f.planning(nom='P1'), self.f.planning(nom='P2')
        t = self.f.travail(planning=p1)
        prop = PropositionAlignement.objects.create(
            planning=p1, travail_a_modifier=t, type_proposition='ALIGNEMENT_TRAVAUX',
            ancien_debut=t.heure_debut_planifie, nouveau_debut=t.heure_debut_planifie + timedelta(hours=1))
        client = self.f.client('GESTIONNAIRE')
        resp = client.post(f'/plannings/{p2.pk}/appliquer-proposition/', {'proposition_id': str(prop.pk)},
                           format='json')
        self.assertEqual(resp.status_code, 404)
        resp = client.post(f'/plannings/{p1.pk}/appliquer-proposition/', {'proposition_id': str(prop.pk)},
                           format='json')
        self.assertEqual(resp.status_code, 200)
