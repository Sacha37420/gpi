from django.db import models
from django.urls import path
from django.utils import timezone
import uuid

urlpatterns = []


class Role(models.Model):
    """Rôles utilisateur (ADMIN, GUEST, etc.)

    Le catalogue de référence est seedé par la migration initiale (cf.
    0001_initial) : ces noms sont la source de vérité côté backend comme côté
    frontend, et ils sont en MAJUSCULES.
    """
    name = models.CharField(max_length=50, unique=True)

    class Meta:
        db_table = 'roles'

    def __str__(self):
        return self.name


class User(models.Model):
    """Utilisateur authentifié via Keycloak"""
    email = models.EmailField(max_length=255)
    orion_id = models.UUIDField(unique=True, null=True, blank=True)
    info = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = 'users'

    def __str__(self):
        return self.email


class Profil(models.Model):
    """Association utilisateur-rôle.

    Un utilisateur peut porter plusieurs rôles : ils se cumulent, et les droits
    sont l'union de ceux qu'ils accordent. La contrainte d'unicité empêche
    seulement d'attribuer deux fois le *même* rôle au même utilisateur — sans
    elle, un double clic sur la page de gestion créait une ligne de plus sans
    que rien ne le signale.
    """
    utilisateur = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='profils'
    )
    role = models.ForeignKey(
        Role,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='profils'
    )

    class Meta:
        db_table = 'profil'
        constraints = [
            models.UniqueConstraint(
                fields=['utilisateur', 'role'],
                name='profil_utilisateur_role_unique',
            ),
        ]

    def __str__(self):
        return f"{self.utilisateur.email} - {self.role.name if self.role else 'No role'}"


# =============================================================================
# Bilan thermique (pyabcd/thermal_balance) — tables préfixées `tb_`
# =============================================================================
# `tb_study` est le parent de tout le reste : chaque table fille porte une clé
# étrangère en CASCADE vers elle, donc supprimer une étude supprime en une
# instruction son environnement, son bâtiment, sa météo, ses résultats, ses
# tâches et ses liens.
#
# Le rattachement au parc, lui, n'est PAS une contrainte SQL : la table d'inputs
# change d'un groupe à l'autre (`<tablename>inputs`), une table globale ne peut
# pas la référencer. `group_id` et `bat_id` sont donc des clés logiques, tenues
# par `thermal_balance/cleanup.py`.


class ThermalWallModel(models.Model):
    """Catalogue global de parois et de vitrages — un empilement de couches.

    layers : liste de dicts {e, lam, rho, c, tau, r, alpha}, de l'extérieur vers
    l'intérieur. Référencé par id depuis les triangles d'une enveloppe
    (`paroi_model_id`). N'appartient à aucun groupe : jamais nettoyé.

    frame_u (W/m²·K, résistances superficielles comprises) et frame_fraction
    (0..1, part de l'aire occupée par le cadre) ne valent que pour un vitrage,
    et doivent être renseignés ensemble pour être exploités par le solveur.

    is_glazing ne pilote que les listes déroulantes « vitrage » / « opaque » :
    le solveur ne lit que les couches réelles, `tau` compris.
    """
    name = models.CharField(max_length=150, unique=True)
    description = models.TextField(blank=True)
    layers = models.JSONField()
    frame_u = models.FloatField(null=True, blank=True)
    frame_fraction = models.FloatField(null=True, blank=True)
    is_glazing = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tb_wall_model'
        ordering = ['name']

    def __str__(self):
        return self.name


class ThermalStudy(models.Model):
    """Étude thermique d'un couple site + bâtiment d'un groupe.

    latitude / longitude : moyenne des lignes d'inputs rattachées, recalculée
    quand la liste des lignes change. georef_* : repère local de la scène 3D,
    fixé à la génération de l'environnement — il ne suit pas la moyenne, sans
    quoi une ligne ajoutée déplacerait un maillage déjà calculé.

    needs_review : l'étude ne décrit peut-être plus le bâtiment (lignes
    supprimées, point moyen déplacé). `review_reason` dit pourquoi.
    """
    group_id = models.IntegerField()
    id_site = models.CharField(max_length=255)
    id_batiment = models.CharField(max_length=255)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    georef_lat = models.FloatField(null=True, blank=True)
    georef_lon = models.FloatField(null=True, blank=True)
    georef_north_offset_deg = models.FloatField(default=0.0)
    georef_ground_z = models.FloatField(null=True, blank=True)
    needs_review = models.BooleanField(default=False)
    review_reason = models.TextField(blank=True)
    # users.email n'est pas unique : l'auteur est gardé par son email, pas par
    # une clé étrangère qui en supposerait une seule ligne.
    created_by = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tb_study'
        constraints = [
            models.UniqueConstraint(
                fields=['group_id', 'id_site', 'id_batiment'],
                name='tb_study_group_site_batiment_unique',
            ),
        ]

    def __str__(self):
        return f"groupe {self.group_id} — {self.id_site} / {self.id_batiment}"


class ThermalStudyBat(models.Model):
    """Lien entre une étude et une ligne de la table d'inputs de son groupe.

    Une ligne par couple (étude, `bat_id`) — une par section du bâtiment.
    `group_id` est recopié de l'étude pour nettoyer par groupe sans jointure.
    """
    study = models.ForeignKey(ThermalStudy, on_delete=models.CASCADE, related_name='bats')
    group_id = models.IntegerField()
    bat_id = models.BigIntegerField()

    class Meta:
        db_table = 'tb_study_bat'
        constraints = [
            models.UniqueConstraint(fields=['study', 'bat_id'], name='tb_study_bat_study_bat_unique'),
        ]
        indexes = [
            models.Index(fields=['group_id', 'bat_id'], name='tb_study_bat_group_bat_idx'),
        ]

    def __str__(self):
        return f"étude {self.study_id} — ligne {self.bat_id}"


class ThermalEnvironment(models.Model):
    """Environnement 3D d'une étude : obstacles alentour, dans le repère de l'étude.

    scene_objects : objets individuels (bâtiments, arbres, terrain), chacun avec
    son maillage et un statut active / removed / studied. Nommé ainsi et non
    `objects`, réservé au gestionnaire Django.
    envelope : vue dérivée des objets actifs, seul format lu par `shadow.py` —
    {"vertices": [[x,y,z],...], "triangles": [{"v":[i,j,k]}, ...]}.
    generation : compte rendu (source, dalles LiDAR, statistiques, avertissements).
    """
    study = models.OneToOneField(ThermalStudy, on_delete=models.CASCADE, related_name='environment')
    scene_objects = models.JSONField(default=list, blank=True)
    envelope = models.JSONField(default=dict, blank=True)
    generation = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tb_environment'


class ThermalBuilding(models.Model):
    """Bâtiment étudié : objets de l'environnement retenus, et leur enveloppe.

    base_envelope : enveloppe avant insertion des vitrages — c'est d'elle que
    repart toute reconfiguration. envelope : enveloppe avec vitrages et
    assignation d'un `ThermalWallModel` par triangle. params : ce que
    l'utilisateur a saisi (vitrages, parois, ventilation, capacité).
    sun_visibility : ombrage précalculé ; `sun_visibility_stale` le périme dès
    que l'enveloppe ou l'environnement change.
    heated_returns (lot 12, D31) : parties classées d'office en appendice que
    l'utilisateur a rendues au volume chauffé — une position par partie
    ({'e', 'n'} Lambert 93, ou {'x', 'y'} locaux sans repère). Jamais vidé
    par une régénération : réappliqué par position à la validation suivante.
    """
    study = models.OneToOneField(ThermalStudy, on_delete=models.CASCADE, related_name='building')
    object_ids = models.JSONField(default=list, blank=True)
    base_envelope = models.JSONField(default=dict, blank=True)
    envelope = models.JSONField(default=dict, blank=True)
    params = models.JSONField(default=dict, blank=True)
    sun_visibility = models.JSONField(default=dict, blank=True)
    sun_visibility_stale = models.BooleanField(default=True)
    heated_returns = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tb_building'


# Lot 17 (D32) : `ThermalSolarProtection` (`tb_solar_protection`) a été
# supprimé par la migration 0015. Une protection solaire ne se choisit plus
# dans un catalogue, elle se SAISIT sur la façade : la surcharge d'un mur
# porte `protections` = {famille: paramètres}, contrôlé par
# `building_config._protections` et `thermal_balance.protections`. Les valeurs
# par défaut vivent dans `protections.DEFAULTS` (module pur) ; les trois
# parois « Protection — … » restent au catalogue `tb_wall_model`.


class ThermalShading(models.Model):
    """Ombrage précalculé du bâtiment étudié, en binaire (lot 13, D26).

    Remplace `ThermalBuilding.sun_visibility` (JSON) : à 200 000 triangles et
    une grille de 2,5°, la visibilité compte des centaines de millions de
    valeurs — intenable en JSON, et lourde à relire avec la ligne du
    bâtiment. `data` : archive numpy compressée (`shading_store.pack`),
    `meta` : format, axes de la grille, pas, lecture, comptes. Hors de la
    ligne `ThermalBuilding` : rien ne la relit sans la demander. Sa
    fraîcheur reste celle de `ThermalBuilding.sun_visibility_stale`.
    """
    study = models.OneToOneField(ThermalStudy, on_delete=models.CASCADE, related_name='shading')
    data = models.BinaryField()
    meta = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tb_shading'


class ThermalWeather(models.Model):
    """Météo horaire d'une étude, conservée côté serveur, et consignes.

    Les consignes se saisissent indépendamment de la série : une ligne peut
    exister sans série (`hours_count` = 0).

    series : points au format de `building_solver` (`weather`), chacun avec son
    `hour_index` — heures depuis minuit, heure normale de la France (UTC+1),
    du jour de `series_start` : la date d'un point est `series_start` +
    `hour_index` heures (D5). Pour une année type, `series_start` est le
    1ᵉʳ janvier d'une année nominale (`fetch_info.nominal_year`).
    fetch_info (lot 4) : ce qui a produit la série — point de calcul et cap du
    repère, période demandée, base de rayonnement et décalage solaire
    appliqué, avertissements — et son résumé (températures journalières pour la
    courbe). Lu sans la série, qui pèse plus d'un Mo.
    """
    study = models.OneToOneField(ThermalStudy, on_delete=models.CASCADE, related_name='weather')
    source = models.CharField(max_length=50, blank=True)
    series = models.JSONField(default=list, blank=True)
    series_start = models.DateTimeField(null=True, blank=True)
    hours_count = models.IntegerField(default=0)
    missing_hours_count = models.IntegerField(default=0)
    fetch_info = models.JSONField(default=dict, blank=True)
    heating_setpoint_c = models.FloatField(null=True, blank=True)
    cooling_setpoint_c = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tb_weather'


class ThermalResult(models.Model):
    """Dernier calcul d'une étude — l'historique n'est pas conservé.

    stale : l'environnement, le bâtiment, la météo, les consignes ou les lignes
    rattachées ont changé depuis ; les chiffres restent lisibles, mais ne
    décrivent plus l'étude telle qu'elle est.
    computed_at est posé par le calcul, pas par `auto_now` : marquer un résultat
    périmé ne doit pas en rajeunir la date.
    """
    study = models.OneToOneField(ThermalStudy, on_delete=models.CASCADE, related_name='result')
    params = models.JSONField(default=dict, blank=True)
    indicators = models.JSONField(default=dict, blank=True)
    series = models.JSONField(default=dict, blank=True)
    triangle_flux = models.JSONField(default=dict, blank=True)
    stale = models.BooleanField(default=False)
    computed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'tb_result'


class ThermalSetting(models.Model):
    """Réglages d'administration du module « Bilan thermique » (lot 10, D17).

    Globaux — tous les groupes, tous les utilisateurs — comme le catalogue de
    parois : jamais nettoyés. Une ligne par clé ; les bornes sont tenues par
    le code qui lit (`thermal_balance/settings_store.py`), pas par le schéma.
    Seule clé aujourd'hui : `max_triangles`.
    """
    key = models.CharField(max_length=100, unique=True)
    value = models.JSONField()
    updated_by = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tb_setting'

    def __str__(self):
        return f"{self.key} = {self.value!r}"


class ThermalParcConfig(models.Model):
    """Configuration d'orchestration du parc d'un groupe (lot 9, D13).

    mapping : par cible (clé de `building_config.DEFAULT_PARAMS` aplatie,
    consignes, `max_edge_m`), une constante ou un mappage de combinaisons de
    valeurs d'inputs du groupe vers une valeur — voir `thermal_balance/parc.py`.
    weather : source et période de la récupération météo du pipeline.
    defaults : paramètres bâtiment par défaut, consignes, rayon et options de
    génération. `group_id` est une clé logique, comme sur `tb_study` : tenue
    par `cleanup.py`, pas par une contrainte SQL vers le parc.
    """
    group_id = models.IntegerField(unique=True)
    mapping = models.JSONField(default=dict, blank=True)
    weather = models.JSONField(default=dict, blank=True)
    defaults = models.JSONField(default=dict, blank=True)
    created_by = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tb_parc_config'

    def __str__(self):
        return f"orchestration du groupe {self.group_id}"


class ThermalParcRun(models.Model):
    """Passage du pipeline sur tous les bâtiments d'un groupe (lot 9, D15).

    Une tâche de groupe, pas d'étude : `ThermalJob` porte une clé étrangère
    obligatoire vers `tb_study` et ne peut pas la représenter. Même discipline
    que `tb_job` — battement, ancienneté, un seul travail lourd à la fois sur
    la plateforme (exclusion mutuelle des deux tables sous le même verrou
    consultatif). `report` : une entrée par bâtiment (étape atteinte, source
    de chaque choix, avertissements, erreur, durées, indicateurs clés).
    """
    PENDING = 'PENDING'
    RUNNING = 'RUNNING'
    DONE = 'DONE'
    ERROR = 'ERROR'
    STATUS_CHOICES = [(PENDING, 'Pending'), (RUNNING, 'Running'), (DONE, 'Done'), (ERROR, 'Error')]

    MODE_COMPLETE = 'completer'
    MODE_REDO = 'tout_refaire'

    # Lus par `jobs.JobBusy` quand un lancement d'étude se heurte à un run de
    # parc : il n'y a pas d'étude, et le genre est constant.
    study_id = None
    kind = 'parc'

    group_id = models.IntegerField(db_index=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    mode = models.CharField(max_length=20, default=MODE_COMPLETE)
    progress = models.IntegerField(default=0)
    message = models.TextField(blank=True)
    report = models.JSONField(default=dict, blank=True)
    stop_requested = models.BooleanField(default=False)
    created_by = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tb_parc_run'
        ordering = ['-created_at']

    def __str__(self):
        return f"pipeline du groupe {self.group_id} #{self.pk} [{self.status}]"


class ThermalJob(models.Model):
    """Tâche longue du module (génération d'environnement, météo, calcul).

    L'état est écrit par le thread qui exécute la tâche (`thermal_balance/jobs.py`)
    et relu par le frontend en polling. `message` est un TextField : dans le
    module d'origine il était plafonné à 500 caractères, et une erreur plus
    longue faisait échouer l'écriture de l'échec elle-même — la tâche restait
    « en cours » et gardait le verrou.
    """
    PENDING = 'PENDING'
    RUNNING = 'RUNNING'
    DONE = 'DONE'
    ERROR = 'ERROR'
    STATUS_CHOICES = [(PENDING, 'Pending'), (RUNNING, 'Running'), (DONE, 'Done'), (ERROR, 'Error')]

    study = models.ForeignKey(ThermalStudy, on_delete=models.CASCADE, related_name='jobs')
    kind = models.CharField(max_length=50)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    progress = models.IntegerField(default=0)
    message = models.TextField(blank=True)
    created_by = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tb_job'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.kind} #{self.pk} [{self.status}]"
