"""Migration initiale unique : la structure, et l'authentification — rien d'autre.

Elle remplace la chaîne 0001 → 0010, dont neuf fichiers ont été supprimés. Ce
qu'elle porte, et ce qu'elle ne porte plus, tient en trois lignes :

- **la structure** : les trois modèles d'authentification (`roles`, `users`,
  `profil`), les onze tables du module « Bilan thermique » (`tb_*`), et le DDL
  des sept tables métier du schéma `pyabcd` que l'application lit partout
  (`kind`, `datas`, `indicators`, `inputs`, `metadatas`, `currentimports`,
  `usergroup`) — ces tables ne sont pas des modèles Django, elles sont écrites
  par la couche `api/v1/Database`, mais rien ne les crée au démarrage : sans ce
  DDL, une base neuve n'a pas de quoi fonctionner ;
- **l'authentification** : le catalogue des cinq rôles et les comptes
  administrateurs. C'est la seule donnée seedée ici, et elle l'est par nom,
  jamais par clé primaire (voir plus bas) ;
- **plus aucune donnée métier** : les ~5 800 lignes de référence exportées de
  l'environnement déployé (ex-`0003_seed_reference_data`) et le correctif du
  préfixe « COTATION » sur `inputs.help` (ex-`0004`) ne sont plus rejoués. Les
  fichiers `migrations/data/*.sql` restent dans le dépôt — ils documentent le
  format d'import (cf. `.ai_wrapper/prompts/FORMAT_IMPORT_PYABCD.md`) — mais
  aucune migration ne les lit plus. Les données métier arrivent par l'import,
  pas par `migrate`. Le catalogue de parois, lui, est un prérequis du module
  thermique (résolu **par nom** par `thermal_balance/observed_env.py`) : il
  reste seedé, par `0002_thermal_wall_catalogue`.

**Trois étapes de l'ancienne chaîne ont disparu**, parce qu'elles ne rattrapaient
que des bases déjà peuplées et qu'une migration initiale s'applique par
définition à une base vide : le dédoublonnage des attributions de rôle avant la
pose de la contrainte d'unicité, la révocation d'ADMIN aux comptes hors liste, et
l'attribution de GUEST aux comptes sans aucun rôle (ex-`0005`). Sur une base
neuve, les trois ne trouvaient rien à faire.

**Effet sur les bases existantes : aucun.** Une base déployée a déjà
`pyabcd.0001_initial` dans `django_migrations` : Django la donne appliquée et ne
rejoue rien. Les lignes orphelines des anciennes 0002 → 0010 y restent sans être
lues — elles ne sont plus dans le graphe, le chargeur les ignore. Seule
`0002_thermal_wall_catalogue`, inconnue d'elles, s'y exécutera : elle est
idempotente par nom. En revanche une base restée *au milieu* de l'ancienne
chaîne (0001 appliquée, 0005 non) n'est plus rattrapable par `migrate` : il n'en
existe pas ici, et c'est le prix de l'écrasement.

**Les rôles se seedent par nom, jamais par clé primaire.** La fixture
`initial_roles` que chargeait `backend/entrypoint.sh` faisait l'inverse : elle
écrivait `pk 1 = ADMIN, pk 2 = GUEST` et échouait sur la contrainte d'unicité de
`roles.name` — échec avalé par un `2>/dev/null ||`. Le jour où elle serait
passée, elle aurait échangé les deux noms sous des `profil.role_id` inchangés :
tous les GUEST devenus ADMIN, sans erreur ni trace. L'appel a été retiré de
l'entrypoint ; ne pas le rétablir.

Écrite à la main — rien ne s'exécute sur le poste où elle a été rédigée. À
contrôler une fois sur le devbox :

    python manage.py makemigrations --check --dry-run

doit répondre « No changes detected ». S'il propose des opérations, c'est que ce
fichier s'écarte de `models/__init__.py` : les modèles font foi.
"""
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


# ── Authentification : le catalogue de rôles ────────────────────────────────
# Noms en MAJUSCULES, source de vérité côté backend comme côté frontend
# (`frontend/src/app/app.policies.ts`). La description est documentaire : la
# table `roles` ne porte pas ce champ.
ROLES = [
    ("GUEST",         "Lecture seule."),
    ("CONTRIBUTEUR",  "Saisie et import de données. Ni suppression, ni configuration."),
    ("GESTIONNAIRE",  "Contributeur + suppressions métier et gabarits de groupe."),
    ("ANALYSTE",      "Statistiques, exports et performances réelles, en lecture seule."),
    ("ADMIN",         "Administration complète, dont la gestion des rôles."),
]

# Comptes administrateurs de départ. Avant que cette liste n'existe en base,
# `autorization.admin()` renvoyait `email.endswith("@cerema.fr")` : tout agent du
# Cerema était administrateur. Elle est désormais la seule source de vérité, lue
# par `autorized.py`.
ADMINS = ["sacha.mailler@cerema.fr"]


# ── Tables métier du schéma `pyabcd` : le DDL seul ──────────────────────────
# Reprises des en-têtes `CREATE TABLE` de `migrations/data/*.sql`, sans les
# `INSERT` ni les `setval()` qui les suivaient. `kind` avant `datas` et
# `indicators`/`inputs`/`metadatas`, qui portent un `kind_id` — clé logique, sans
# contrainte FK, donc l'ordre est documentaire. Les tables de parc
# (`bat<groupe>…`) ne figurent pas ici : `BDD_set` les crée à l'import, colonnes
# comprises.
SCHEMA = "pyabcd"

TABLES_METIER = {
    "kind": """
        CREATE TABLE IF NOT EXISTS pyabcd.kind (
            id serial NOT NULL,
            name text,
            PRIMARY KEY (id)
        )
    """,
    "datas": """
        CREATE TABLE IF NOT EXISTS pyabcd.datas (
            id serial NOT NULL,
            kind_id bigint,
            excel_simple_name text,
            calculation text,
            PRIMARY KEY (id)
        )
    """,
    "indicators": """
        CREATE TABLE IF NOT EXISTS pyabcd.indicators (
            id serial NOT NULL,
            kind_id bigint,
            excel_simple_name text,
            name text,
            calculation text,
            seuils text,
            sens text,
            titres text,
            PRIMARY KEY (id)
        )
    """,
    "inputs": """
        CREATE TABLE IF NOT EXISTS pyabcd.inputs (
            id serial NOT NULL,
            kind_id bigint,
            excel_simple_name text,
            name text,
            type text,
            help text,
            possible_values text,
            PRIMARY KEY (id)
        )
    """,
    "metadatas": """
        CREATE TABLE IF NOT EXISTS pyabcd.metadatas (
            id bigserial NOT NULL,
            kind_id integer NOT NULL,
            sheet text NOT NULL,
            col integer NOT NULL,
            row integer NOT NULL,
            value text,
            PRIMARY KEY (id)
        )
    """,
    "currentimports": """
        CREATE TABLE IF NOT EXISTS pyabcd.currentimports (
            id serial NOT NULL,
            basename text,
            owner_email text,
            type text,
            PRIMARY KEY (id)
        )
    """,
    "usergroup": """
        CREATE TABLE IF NOT EXISTS pyabcd.usergroup (
            id serial NOT NULL,
            name text,
            emails text,
            calculation text,
            tablename text,
            PRIMARY KEY (id)
        )
    """,
}


def create_tables_metier(apps, schema_editor):
    """Crée le schéma `pyabcd` et les sept tables métier, vides.

    `serial`, `bigserial` et `CREATE SCHEMA` sont propres à PostgreSQL : sur tout
    autre moteur, on ne fait rien plutôt que d'échouer. Les tables métier vivent
    dans le schéma `pyabcd` quel que soit le `search_path` de Django (cf.
    `mainscheme` dans `api/v1/Database/BDD.py`), là où les modèles Django
    ci-dessous suivent le `search_path` habituel.
    """
    if schema_editor.connection.vendor != "postgresql":
        return

    with schema_editor.connection.cursor() as cursor:
        cursor.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        for sql in TABLES_METIER.values():
            cursor.execute(sql)


def seed_roles(apps, schema_editor):
    Role = apps.get_model("pyabcd", "Role")
    for name, _description in ROLES:
        Role.objects.get_or_create(name=name)


def set_admins(apps, schema_editor):
    """Crée les comptes administrateurs et leur attache le rôle ADMIN.

    Le compte est créé s'il n'existe pas : au premier démarrage d'une base
    neuve, personne ne s'est encore connecté par Keycloak, et il faut bien un
    administrateur pour attribuer les premiers rôles. `info` est posé à `{}` et
    non à NULL, comme le fait `users_view` à la création d'un compte.
    """
    Role = apps.get_model("pyabcd", "Role")
    User = apps.get_model("pyabcd", "User")
    Profil = apps.get_model("pyabcd", "Profil")

    admin_role = Role.objects.filter(name="ADMIN").first()
    if admin_role is None:
        # seed_roles s'exécute juste avant : ne peut arriver que si la table a
        # été vidée à la main. On ne fabrique pas le rôle ici pour que
        # l'anomalie reste visible plutôt que rattrapée en silence.
        return

    for email in ADMINS:
        # users.email n'est pas unique : on reprend toutes les lignes portant
        # cet email plutôt que d'en supposer une seule.
        utilisateurs = list(User.objects.filter(email=email))
        if not utilisateurs:
            utilisateurs = [User.objects.create(email=email, info={})]
        for utilisateur in utilisateurs:
            Profil.objects.get_or_create(utilisateur=utilisateur, role=admin_role)


class Migration(migrations.Migration):
    """Les marches arrière sont des `noop` : revenir avant cette migration
    supprime les tables elles-mêmes, il n'y a donc rien à « désseeder ». Les sept
    tables métier, elles, ne sont **pas** supprimées au rollback : elles portent
    les données de l'utilisateur, et `CreateModel` ne les connaît pas."""

    initial = True

    dependencies = [
    ]

    operations = [
        # ── Authentification ────────────────────────────────────────────────
        migrations.CreateModel(
            name='Role',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=50, unique=True)),
            ],
            options={
                'db_table': 'roles',
            },
        ),
        migrations.CreateModel(
            name='User',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('email', models.EmailField(max_length=255)),
                ('orion_id', models.UUIDField(blank=True, null=True, unique=True)),
                ('info', models.JSONField(blank=True, null=True)),
            ],
            options={
                'db_table': 'users',
            },
        ),
        migrations.CreateModel(
            name='Profil',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('role', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='profils', to='pyabcd.role')),
                ('utilisateur', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='profils', to='pyabcd.user')),
            ],
            options={
                'db_table': 'profil',
                'constraints': [
                    # Un utilisateur cumule plusieurs rôles ; la contrainte
                    # empêche seulement d'attribuer deux fois le *même* rôle —
                    # sans elle, un double clic sur la page de gestion créait
                    # une ligne de plus sans que rien ne le signale.
                    models.UniqueConstraint(
                        fields=['utilisateur', 'role'],
                        name='profil_utilisateur_role_unique',
                    ),
                ],
            },
        ),

        # ── Bilan thermique : tables `tb_*` ─────────────────────────────────
        migrations.CreateModel(
            name='ThermalWallModel',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=150, unique=True)),
                ('description', models.TextField(blank=True)),
                ('layers', models.JSONField()),
                ('frame_u', models.FloatField(blank=True, null=True)),
                ('frame_fraction', models.FloatField(blank=True, null=True)),
                ('is_glazing', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'db_table': 'tb_wall_model',
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='ThermalStudy',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('group_id', models.IntegerField()),
                ('id_site', models.CharField(max_length=255)),
                ('id_batiment', models.CharField(max_length=255)),
                ('latitude', models.FloatField(blank=True, null=True)),
                ('longitude', models.FloatField(blank=True, null=True)),
                ('georef_lat', models.FloatField(blank=True, null=True)),
                ('georef_lon', models.FloatField(blank=True, null=True)),
                ('georef_north_offset_deg', models.FloatField(default=0.0)),
                ('georef_ground_z', models.FloatField(blank=True, null=True)),
                ('needs_review', models.BooleanField(default=False)),
                ('review_reason', models.TextField(blank=True)),
                ('created_by', models.CharField(blank=True, max_length=255)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'db_table': 'tb_study',
                'constraints': [
                    models.UniqueConstraint(
                        fields=('group_id', 'id_site', 'id_batiment'),
                        name='tb_study_group_site_batiment_unique',
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name='ThermalStudyBat',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('group_id', models.IntegerField()),
                ('bat_id', models.BigIntegerField()),
                ('study', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='bats', to='pyabcd.thermalstudy')),
            ],
            options={
                'db_table': 'tb_study_bat',
                'indexes': [
                    models.Index(fields=['group_id', 'bat_id'], name='tb_study_bat_group_bat_idx'),
                ],
                'constraints': [
                    models.UniqueConstraint(fields=('study', 'bat_id'), name='tb_study_bat_study_bat_unique'),
                ],
            },
        ),
        migrations.CreateModel(
            name='ThermalEnvironment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('scene_objects', models.JSONField(blank=True, default=list)),
                ('envelope', models.JSONField(blank=True, default=dict)),
                ('generation', models.JSONField(blank=True, default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('study', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='environment', to='pyabcd.thermalstudy')),
            ],
            options={
                'db_table': 'tb_environment',
            },
        ),
        migrations.CreateModel(
            name='ThermalBuilding',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('object_ids', models.JSONField(blank=True, default=list)),
                ('base_envelope', models.JSONField(blank=True, default=dict)),
                ('envelope', models.JSONField(blank=True, default=dict)),
                ('params', models.JSONField(blank=True, default=dict)),
                ('sun_visibility', models.JSONField(blank=True, default=dict)),
                ('sun_visibility_stale', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('study', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='building', to='pyabcd.thermalstudy')),
            ],
            options={
                'db_table': 'tb_building',
            },
        ),
        migrations.CreateModel(
            name='ThermalWeather',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('source', models.CharField(blank=True, max_length=50)),
                ('series', models.JSONField(blank=True, default=list)),
                ('series_start', models.DateTimeField(blank=True, null=True)),
                ('hours_count', models.IntegerField(default=0)),
                ('missing_hours_count', models.IntegerField(default=0)),
                ('fetch_info', models.JSONField(blank=True, default=dict)),
                ('heating_setpoint_c', models.FloatField(blank=True, null=True)),
                ('cooling_setpoint_c', models.FloatField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('study', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='weather', to='pyabcd.thermalstudy')),
            ],
            options={
                'db_table': 'tb_weather',
            },
        ),
        migrations.CreateModel(
            name='ThermalResult',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('params', models.JSONField(blank=True, default=dict)),
                ('indicators', models.JSONField(blank=True, default=dict)),
                ('series', models.JSONField(blank=True, default=dict)),
                ('triangle_flux', models.JSONField(blank=True, default=dict)),
                ('stale', models.BooleanField(default=False)),
                ('computed_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('study', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='result', to='pyabcd.thermalstudy')),
            ],
            options={
                'db_table': 'tb_result',
            },
        ),
        migrations.CreateModel(
            name='ThermalSetting',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('key', models.CharField(max_length=100, unique=True)),
                ('value', models.JSONField()),
                ('updated_by', models.CharField(blank=True, max_length=255)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'db_table': 'tb_setting',
            },
        ),
        migrations.CreateModel(
            name='ThermalParcConfig',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('group_id', models.IntegerField(unique=True)),
                ('mapping', models.JSONField(blank=True, default=dict)),
                ('weather', models.JSONField(blank=True, default=dict)),
                ('defaults', models.JSONField(blank=True, default=dict)),
                ('created_by', models.CharField(blank=True, max_length=255)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'db_table': 'tb_parc_config',
            },
        ),
        migrations.CreateModel(
            name='ThermalParcRun',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('group_id', models.IntegerField(db_index=True)),
                ('status', models.CharField(choices=[('PENDING', 'Pending'), ('RUNNING', 'Running'), ('DONE', 'Done'), ('ERROR', 'Error')], default='PENDING', max_length=10)),
                ('mode', models.CharField(default='completer', max_length=20)),
                ('progress', models.IntegerField(default=0)),
                ('message', models.TextField(blank=True)),
                ('report', models.JSONField(blank=True, default=dict)),
                ('stop_requested', models.BooleanField(default=False)),
                ('created_by', models.CharField(blank=True, max_length=255)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'db_table': 'tb_parc_run',
                'ordering': ['-created_at'],
            },
        ),
        migrations.CreateModel(
            name='ThermalJob',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(max_length=50)),
                ('status', models.CharField(choices=[('PENDING', 'Pending'), ('RUNNING', 'Running'), ('DONE', 'Done'), ('ERROR', 'Error')], default='PENDING', max_length=10)),
                ('progress', models.IntegerField(default=0)),
                ('message', models.TextField(blank=True)),
                ('created_by', models.CharField(blank=True, max_length=255)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('study', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='jobs', to='pyabcd.thermalstudy')),
            ],
            options={
                'db_table': 'tb_job',
                'ordering': ['-created_at'],
            },
        ),

        # ── Tables métier du schéma `pyabcd` : le DDL, sans une ligne ───────
        migrations.RunPython(create_tables_metier, migrations.RunPython.noop),

        # ── Authentification : la seule donnée seedée ──────────────────────
        migrations.RunPython(seed_roles, migrations.RunPython.noop),
        migrations.RunPython(set_admins, migrations.RunPython.noop),
    ]
