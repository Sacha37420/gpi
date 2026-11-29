"""Point d'appel de `thermal_balance.cleanup.purge_orphans` (to_do, lot 7).

Filet de sécurité du module « Bilan thermique » après une suppression faite
hors de `remove_bat` et de `groupremove` — `v1/admin/delete-tables-by-prefix`,
intervention en base : supprime les études dont le groupe n'existe plus, retire
les liens dont la ligne d'inputs n'existe plus (D9 pour leurs études).

Une commande et non un appel depuis `delete-tables-by-prefix` : cet endpoint
sert à n'importe quel préfixe et tolère un échec table par table ; une purge
doit rester un geste délibéré, précédé de `--dry-run`.

    venv/bin/python manage.py tb_purge_orphans --dry-run
    venv/bin/python manage.py tb_purge_orphans
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from pyabcd.thermal_balance import cleanup


class Command(BaseCommand):
    help = (
        "Bilan thermique : supprime les études dont le groupe n'existe plus et les liens "
        "vers des lignes d'inputs disparues (--dry-run : compte sans rien écrire)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true',
            help="Fait la purge dans une transaction annulée : rend les comptes, n'écrit rien.",
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        try:
            with transaction.atomic():
                summary = cleanup.purge_orphans()
                if dry_run:
                    transaction.set_rollback(True)
        except RuntimeError as exc:
            # Refus de purge_orphans (usergroup vide) : rien n'a été écrit.
            raise CommandError(str(exc)) from exc

        prefix = "Simulation (rien n'est écrit) — " if dry_run else ""
        self.stdout.write(
            f"{prefix}études supprimées : {summary['studies_deleted']} · "
            f"études modifiées (à revoir) : {summary['studies_updated']} · "
            f"liens retirés : {summary['links_removed']}"
        )
        if dry_run:
            return
        # Transversalité : les groupes touchés sont reprojetés, après la purge et
        # hors de sa transaction — une projection en échec ne l'annule pas.
        from pyabcd.api.v1.transversalite.projection import projeter_sans_echec
        for group_id in summary.get('groups_touched', []):
            _rapport, avertissement = projeter_sans_echec(group_id, contexte="purge des orphelins")
            if avertissement:
                self.stderr.write(f"Groupe {group_id} : {avertissement}")
