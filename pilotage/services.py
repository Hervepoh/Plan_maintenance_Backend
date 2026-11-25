"""
Moteur de workflow des plannings.

Modèle de données à retenir :
  - WorkflowValidation est la CONFIGURATION d'une transition : « quel rôle
    a le droit de l'exécuter ». Elle n'est pas propre à un planning et ne
    doit donc jamais changer d'état quand un planning avance (sinon, après
    la première validation, plus aucun contrôle de rôle ne s'appliquait aux
    plannings suivants).
  - L'historique PAR PLANNING est porté par WorkflowHistory.
  - Une transition sans aucune WorkflowValidation est une transition
    SYSTÈME (déclenchée par les signaux DDR/NAPT) : elle n'est pas
    exécutable manuellement.
"""
from django.db import transaction

from .models import WorkflowTransition, WorkflowValidation, WorkflowHistory, WorkflowStep
from planning.models import Planning
from security.models import UserRole


def is_system_transition(transition: WorkflowTransition) -> bool:
    return not WorkflowValidation.objects.filter(transition=transition).exists()


def get_available_transitions(planning: Planning):
    """
    Transitions manuelles disponibles depuis l'étape actuelle du planning
    (les transitions automatiques/système sont exclues).
    """
    if not planning.current_step:
        return WorkflowTransition.objects.none()

    return (
        WorkflowTransition.objects
        .filter(from_step=planning.current_step, is_active=True, validations__isnull=False)
        .select_related('from_step', 'to_step', 'go_back_to')
        .prefetch_related('validations__role')
        .distinct()
    )


def can_user_transition(user, transition: WorkflowTransition) -> bool:
    """
    L'utilisateur doit détenir au moins un des rôles configurés sur la
    transition. Une transition système (sans rôle) n'est exécutable par
    personne manuellement, sauf super-administrateur.
    """
    if getattr(user, 'is_superuser', False):
        return True

    required_roles = set(
        WorkflowValidation.objects.filter(transition=transition).values_list('role_id', flat=True)
    )
    if not required_roles:
        return False

    user_roles = set(UserRole.objects.filter(user=user).values_list('role_id', flat=True))
    return bool(required_roles & user_roles)


def _check_transition_applicable(planning: Planning, transition: WorkflowTransition):
    if transition.workflow_id != planning.workflow_id:
        return "Transition invalide pour ce workflow"
    if transition.from_step_id != planning.current_step_id:
        return "Transition invalide depuis l'étape actuelle"
    if not transition.is_active:
        return "Transition inactive"
    return None


def execute_transition(planning: Planning, transition: WorkflowTransition, user, comment: str = "") -> dict:
    """
    Exécute une transition sur un planning :
    - verrouille le planning (évite le double clic / deux validateurs simultanés)
    - vérifie l'applicabilité, les droits et le commentaire obligatoire
    - met à jour current_step et trace dans WorkflowHistory
    """
    comment = (comment or "").strip()
    with transaction.atomic():
        planning = Planning.objects.select_for_update().get(pk=planning.pk)

        error = _check_transition_applicable(planning, transition)
        if error:
            return {"success": False, "error": error, "code": "invalid"}

        if not can_user_transition(user, transition):
            return {"success": False, "error": "Vous n'avez pas les droits pour effectuer cette transition",
                    "code": "forbidden"}

        if transition.comment_required and not comment:
            return {"success": False, "error": "Un commentaire est requis pour cette transition", "code": "invalid"}

        old_step = planning.current_step
        planning.current_step = transition.to_step
        planning.modifie_par = user
        planning.save(update_fields=['current_step', 'modifie_par', 'date_modification'])

        WorkflowHistory.objects.create(
            planning=planning,
            transition=transition,
            from_step=old_step,
            to_step=transition.to_step,
            performed_by=user,
            comment=comment,
        )

    return {
        "success": True,
        "from_step": old_step.code if old_step else None,
        "from_step_name": old_step.name if old_step else None,
        "to_step": transition.to_step.code if transition.to_step else None,
        "to_step_name": transition.to_step.name if transition.to_step else None,
    }


def reject_transition(planning: Planning, transition: WorkflowTransition, user, motif: str = "") -> dict:
    """
    Refuse une transition proposée depuis l'étape actuelle :
    - motif obligatoire
    - si la transition autorise le retour arrière (can_go_back + go_back_to),
      le planning revient à l'étape `go_back_to` ; sinon il reste à son étape
    - le refus est tracé dans WorkflowHistory
    """
    motif = (motif or "").strip()
    with transaction.atomic():
        planning = Planning.objects.select_for_update().get(pk=planning.pk)

        error = _check_transition_applicable(planning, transition)
        if error:
            return {"success": False, "error": error, "code": "invalid"}

        if not can_user_transition(user, transition):
            return {"success": False, "error": "Vous n'avez pas les droits pour effectuer cette action",
                    "code": "forbidden"}

        if not motif:
            return {"success": False, "error": "Un motif est requis pour refuser", "code": "invalid"}

        old_step = planning.current_step
        target = transition.go_back_to if (transition.can_go_back and transition.go_back_to_id) else old_step
        if target != old_step:
            planning.current_step = target
            planning.modifie_par = user
            planning.save(update_fields=['current_step', 'modifie_par', 'date_modification'])

        WorkflowHistory.objects.create(
            planning=planning,
            transition=transition,
            from_step=old_step,
            to_step=target,
            performed_by=user,
            comment=f"[REFUS] {motif}",
        )

    return {
        "success": True,
        "status": "REJECTED",
        "from_step": old_step.code if old_step else None,
        "to_step": target.code if target else None,
        "motif": motif,
    }


def get_planning_history(planning: Planning):
    """Historique complet des transitions d'un planning."""
    return WorkflowHistory.objects.filter(planning=planning).select_related(
        'from_step', 'to_step', 'performed_by', 'transition'
    )


def execute_auto_transition(planning: Planning, from_code: str, to_code: str, user=None) -> dict:
    """
    Avance automatiquement un planning de `from_code` vers `to_code`, sans
    contrôle de rôle (transition déclenchée par le système, pas par un clic).

    Utilisée par les signaux exploitation (DDR/NAPT). Idempotente : ne fait
    rien si le planning n'est plus exactement à l'étape `from_code`.
    """
    with transaction.atomic():
        planning = Planning.objects.select_for_update().select_related('current_step').get(pk=planning.pk)

        if not planning.workflow_id or not planning.current_step:
            return {"success": False, "error": "Planning sans workflow ou sans étape actuelle"}

        if planning.current_step.code != from_code:
            return {"success": False, "error": "skip", "current": planning.current_step.code}

        transition = WorkflowTransition.objects.filter(
            workflow_id=planning.workflow_id,
            from_step__code=from_code,
            to_step__code=to_code,
            is_active=True,
        ).select_related('from_step', 'to_step').first()

        if not transition:
            return {"success": False, "error": f"Transition {from_code} → {to_code} introuvable"}

        old_step = planning.current_step
        planning.current_step = transition.to_step
        planning.save(update_fields=['current_step', 'date_modification'])

        WorkflowHistory.objects.create(
            planning=planning,
            transition=transition,
            from_step=old_step,
            to_step=transition.to_step,
            performed_by=user,
            comment="Transition automatique du système",
        )

    return {"success": True, "from_step": old_step.code, "to_step": transition.to_step.code}


def first_step(workflow):
    if workflow is None:
        return None
    return WorkflowStep.objects.filter(workflow=workflow).order_by('number').first()
