from rest_framework.routers import DefaultRouter
from .views import (
    PlanningViewSet, TravailViewSet,
    TypeActiviteViewSet, kpi,
)
from django.urls import path, include
from user.views import get_charges_consignation

router = DefaultRouter()

# Planning
router.register(r'plannings', PlanningViewSet, basename='planning')

# Types d'activités
router.register(r'types-activite', TypeActiviteViewSet, basename='typeactivite')

#Travaux génériques (pour lire tous les travaux)
router.register(r'travaux', TravailViewSet, basename='travail')

urlpatterns = [
    path('charges-consignation/', get_charges_consignation, name='charges-consignation'),
    path('kpi/', kpi, name='kpi'),
    path('', include(router.urls)),
]

# Ajouts recette UAT :
# POST        /plannings/importer/                    créer un planning + ses travaux (atomique)
# GET         /plannings/stats/                       compteurs temps réel des tableaux de bord
# POST        /travaux/<id>/programmer/               programmation (CCR) : date + chargé de consignation
# GET         /kpi/?annee=2026&mois=6                 rapport KPI mensuel calculé


# Routes générées :
#POST         /plannings/analyser-mois/ + body {"annee": 2026, "mois": 7} Juillet 2026
#POST         /plannings/analyser-mois/ + body {"mois": 7}           Juillet mois en cours
#POST         /plannings/analyser-mois/                            Mois en cours

# POST        /plannings/{id}/analyser-chevauchements/   
# GET         /plannings/{id}/propositions/?statut=EN_ATTENTE
# POST        /plannings/{id}/appliquer-proposition/      appliquer les propositions
# POST        /plannings/{id}/refuser-proposition/        refuser les propositions
#
# GET/POST    /plannings/                             liste / créer un planning
# GET/PATCH   /plannings/<id>/                        détail / modifier un planning
# DELETE      /plannings/<id>/                        supprimer un planning
# POST        /plannings/<id>/assigner-workflow/      assigner un workflow et initialiser le step de départ
#
# GET/POST    /travaux/                               liste / créer un travail
# GET/PATCH   /travaux/<id>/                          détail / modifier un travail
# DELETE      /travaux/<id>/                          supprimer un travail
# POST        /travaux/<id>/reporter/                 reporter
# POST        /travaux/<id>/changer_statut/           changer le statut
# POST        /travaux/<id>/soumettre/                soumettre
# POST        /travaux/<id>/valider/                  valider
# POST        /travaux/<id>/demarrer/                 démarrer
# POST        /travaux/<id>/terminer/                 terminer
# GET         /travaux/conflits/                      voir les conflits
# GET         /travaux/par_segment/?segment=XXX       filtrer par segment
#
# GET/POST    /types-activite/                        types d'activité
