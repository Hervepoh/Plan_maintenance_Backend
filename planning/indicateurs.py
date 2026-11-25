"""
Indicateurs calculés à partir des données réelles de l'application.

- `planning_stats()`  : compteurs des tableaux de bord (accueil opérateur /
  gestionnaire). Recalculés à chaque appel : ils reflètent immédiatement
  les créations et validations de plannings.
- `kpi_mensuels()`    : rapport KPI d'un mois donné. Chaque indicateur est
  documenté (champ `definition`) pour que l'utilisateur sache exactement
  ce qui est mesuré.
"""
from datetime import datetime, timedelta
from decimal import Decimal

from django.db.models import Avg, Count, F, Q, Sum, ExpressionWrapper, DurationField
from django.utils import timezone

from .models import Planning, Travail, PropositionAlignement

ETAPES_EN_COURS = ('EN_ATTENTE', 'COMPLETE', 'VALIDE')
STATUTS_TRAVAUX = [code for code, _ in Travail.STATUT_TRAVAUX]
SEGMENTS = [code for code, _ in Travail.Segment.choices]


def fenetre_mois(annee=None, mois=None):
    """Bornes [début, fin[ du mois en heure locale (aware)."""
    now = timezone.localtime()
    annee = annee or now.year
    mois = mois or now.month
    tz = timezone.get_current_timezone()
    debut = timezone.make_aware(datetime(annee, mois, 1), tz)
    fin = timezone.make_aware(datetime(annee + (mois == 12), 1 if mois == 12 else mois + 1, 1), tz)
    return debut, fin


def _num(value):
    if value is None:
        return 0
    if isinstance(value, Decimal):
        return float(round(value, 2))
    return value


def _taux(part, total):
    return round(100 * part / total, 1) if total else None


def planning_stats(entite_metier_id=None):
    plannings = Planning.objects.all()
    travaux = Travail.objects.all()
    if entite_metier_id:
        plannings = plannings.filter(entite_metier_id=entite_metier_id)
        travaux = travaux.filter(planning__entite_metier_id=entite_metier_id)

    par_etape = {
        (row['current_step__code'] or 'SANS_WORKFLOW'): row['n']
        for row in plannings.values('current_step__code').annotate(n=Count('id'))
    }
    debut, fin = fenetre_mois()
    par_statut = {row['statut_travaux']: row['n']
                  for row in travaux.values('statut_travaux').annotate(n=Count('id'))}

    propositions = PropositionAlignement.objects.filter(
        statut__in=[PropositionAlignement.Statut.EN_ATTENTE, PropositionAlignement.Statut.BLOQUEE]
    )
    if entite_metier_id:
        propositions = propositions.filter(planning__entite_metier_id=entite_metier_id)

    total = sum(par_etape.values())
    return {
        "plannings": {
            "total": total,
            "a_valider": par_etape.get('CREER', 0),
            "transmis": total - par_etape.get('CREER', 0) - par_etape.get('SANS_WORKFLOW', 0),
            "en_cours": sum(par_etape.get(code, 0) for code in ETAPES_EN_COURS),
            "clotures": par_etape.get('TERMINE', 0),
            "par_etape": par_etape,
        },
        "travaux": {
            "total": sum(par_statut.values()),
            "ce_mois": travaux.filter(heure_debut_planifie__gte=debut, heure_debut_planifie__lt=fin).count(),
            "a_programmer": travaux.filter(date_programmee__isnull=True)
                                   .exclude(planning__current_step__code__in=['CREER', 'TERMINE']).count(),
            "par_statut": {code: par_statut.get(code, 0) for code in STATUTS_TRAVAUX},
        },
        "conflits_non_traites": propositions.count(),
        "genere_le": timezone.now(),
    }


def kpi_mensuels(annee=None, mois=None):
    from exploitation.models import DemandeRetrait, NoteArret

    debut, fin = fenetre_mois(annee, mois)
    travaux = Travail.objects.filter(heure_debut_planifie__gte=debut, heure_debut_planifie__lt=fin)
    plannings = Planning.objects.filter(date_creation__gte=debut, date_creation__lt=fin)

    # ── 1. Plannings reçus par entité ──
    plannings_par_entite = []
    for row in (plannings.values('entite_metier__name')
                .annotate(total=Count('id'),
                          valides=Count('id', filter=~Q(current_step__code='CREER')),
                          clotures=Count('id', filter=Q(current_step__code='TERMINE')))
                .order_by('entite_metier__name')):
        plannings_par_entite.append({
            "entite": row['entite_metier__name'] or "Non renseignée",
            "recus": row['total'],
            "valides": row['valides'],
            "clotures": row['clotures'],
            "taux_validation": _taux(row['valides'], row['total']),
        })

    # ── 2. Réalisation des travaux par segment ──
    realisation = []
    for segment in SEGMENTS:
        qs = travaux.filter(segment=segment)
        total = qs.count()
        counts = {row['statut_travaux']: row['n'] for row in qs.values('statut_travaux').annotate(n=Count('id'))}
        programmes = qs.filter(date_programmee__isnull=False).count()
        realisation.append({
            "segment": segment,
            "planifies": total,
            "programmes": programmes,
            "termines": counts.get('TERMINE', 0),
            "en_cours": counts.get('EN_COURS', 0),
            "reportes": counts.get('REPORTE', 0),
            "taux_programmation": _taux(programmes, total),
            "taux_realisation": _taux(counts.get('TERMINE', 0), total),
            "taux_report": _taux(counts.get('REPORTE', 0), total),
        })

    # ── 3. Impact énergétique prévu par segment ──
    impact = []
    for segment in SEGMENTS:
        agg = travaux.filter(segment=segment).aggregate(
            puissance_interrompue=Sum('prevision_puissance_interrompue'),
            enf=Sum('prevision_enf_mwh'),
            dispo_meca=Sum('disponibilite_mecanique_mw'),
            fuel=Sum('qte_fuel_sollicitee'),
        )
        impact.append({"segment": segment, **{k: _num(v) for k, v in agg.items()}})

    # ── 4. Distribution par sous-ensemble ──
    distribution = []
    dist = travaux.filter(segment='DISTRIBUTION')
    for code, label in Travail.SousSegment.choices:
        qs = dist.filter(sous_segment=code)
        distribution.append({
            "sous_segment": code, "libelle": label,
            "planifies": qs.count(),
            "termines": qs.filter(statut_travaux='TERMINE').count(),
            "enf": _num(qs.aggregate(v=Sum('prevision_enf_mwh'))['v']),
        })
    non_classes = dist.filter(sous_segment__isnull=True).count()
    if non_classes:
        distribution.append({"sous_segment": None, "libelle": "Non classé (ancien gabarit)",
                             "planifies": non_classes,
                             "termines": dist.filter(sous_segment__isnull=True, statut_travaux='TERMINE').count(),
                             "enf": None})

    # ── 5. DDR / NAPT ──
    ddrs = DemandeRetrait.objects.filter(date_emission__gte=debut, date_emission__lt=fin)
    ddr_par_statut = {row['statut']: row['n'] for row in ddrs.values('statut').annotate(n=Count('id'))}
    delai = ddrs.filter(date_decision__isnull=False).aggregate(
        d=Avg(ExpressionWrapper(F('date_decision') - F('date_emission'), output_field=DurationField()))
    )['d']
    napts = NoteArret.objects.filter(date_emission__gte=debut, date_emission__lt=fin)
    napts_diffusees = napts.filter(statut=NoteArret.Statut.DIFFUSEE).count()
    prevenance = travaux.filter(nombre_jours_avant_travaux__isnull=False).aggregate(
        v=Avg('nombre_jours_avant_travaux'))['v']

    # ── 6. Harmonisation ──
    propositions = PropositionAlignement.objects.filter(created_at__gte=debut, created_at__lt=fin)
    prop_par_statut = {row['statut']: row['n'] for row in propositions.values('statut').annotate(n=Count('id'))}

    return {
        "periode": {"annee": debut.year, "mois": debut.month,
                    "debut": debut.date(), "fin": (fin - timedelta(days=1)).date()},
        "plannings": {
            "definition": "Plannings créés dans le mois, par entité. « Validés » = plannings ayant "
                          "dépassé l'étape « Créer » du workflow.",
            "par_entite": plannings_par_entite,
            "total": plannings.count(),
        },
        "realisation": {
            "definition": "Travaux dont le début planifié tombe dans le mois. Taux de réalisation = "
                          "travaux terminés / travaux planifiés ; taux de programmation = travaux "
                          "ayant une date programmée (fixée par le CCR) / travaux planifiés.",
            "par_segment": realisation,
            "total": travaux.count(),
        },
        "impact": {
            "definition": "Sommes des prévisions saisies sur les travaux du mois : puissance "
                          "interrompue (MW), énergie non fournie prévue (MWh), disponibilité "
                          "mécanique (MW) et quantité de fuel sollicitée.",
            "par_segment": impact,
        },
        "distribution": {
            "definition": "Travaux Distribution du mois par sous-ensemble (poste source, réseau "
                          "HTA, réseau BT).",
            "par_sous_segment": distribution,
        },
        "exploitation": {
            "definition": "DDR émises dans le mois et décision du CCR ; délai moyen de décision "
                          "(émission → décision) ; NAPT diffusées ; délai moyen de prévenance "
                          "(jours entre la programmation et le début des travaux).",
            "ddr_total": ddrs.count(),
            "ddr_par_statut": ddr_par_statut,
            "delai_moyen_decision_heures": round(delai.total_seconds() / 3600, 1) if delai else None,
            "napt_total": napts.count(),
            "napt_diffusees": napts_diffusees,
            "taux_diffusion_napt": _taux(napts_diffusees, napts.count()),
            "prevenance_moyenne_jours": round(prevenance, 1) if prevenance is not None else None,
        },
        "harmonisation": {
            "definition": "Propositions de réalignement générées par l'analyse des chevauchements "
                          "dans le mois, par issue.",
            "par_statut": prop_par_statut,
            "total": propositions.count(),
        },
        "non_disponibles": [
            {"indicateur": "SAIDI / SAIFI",
             "raison": "Nécessite les données d'incidents et de clients coupés, non gérées par l'application."},
            {"indicateur": "ENDs épargnées",
             "raison": "Nécessite l'énergie réellement non distribuée (relevés terrain), non saisie dans l'application."},
        ],
    }
