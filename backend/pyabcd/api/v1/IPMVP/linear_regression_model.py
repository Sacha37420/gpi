import numpy as np
from ..Database.BDD import database
from ..Utils.Text import simplify

class LinearRegressionModel:
    @staticmethod
    def score_model(r2, cv_rmse):
        """
        Combine r² et CV(RMSE) en une seule valeur à maximiser.
        r² doit être le plus proche possible de 1, CV(RMSE) le plus faible possible.
        On propose : score = r² - alpha * CV(RMSE), avec alpha=1 par défaut.
        """
        alpha = 1.0
        return r2 - alpha * cv_rmse
    def __init__(self, basename):
        self.basename = basename
        self.y_colname = None
        self.x_colnames = None
        self.datedebutname = None
        self.datefinname = None
        self.x_integration = dict()  # {xcolname: 'auto'/'oui'/'non'}
        self.db = database(basename)

    def set_columns(self, y_colname, x_colnames, datedebutname, datefinname, x_integration=None):
        self.y_colname = y_colname
        self.x_colnames = x_colnames
        self.datedebutname = datedebutname
        self.datefinname = datefinname
        # Initialise x_integration à 'auto' pour chaque x_colname, sauf si x_integration est fourni
        if x_integration is None:
            self.x_integration = {x: 'auto' for x in x_colnames}
        else:
            # x_integration doit être un dict {xcolname: 'auto'/'oui'/'non'}
            self.x_integration = {x: x_integration.get(x, 'auto') for x in x_colnames}

    def load_data(self, ref_start, ref_end, bat_id=None):
        # Requête SQL filtrée (WHERE date BETWEEN ...) au lieu de charger toute la
        # table puis filtrer en Python (cf. Phase 1 to_do_calculate.md). Le filtre
        # bat_id reste appliqué en Python, sur l'ensemble déjà réduit par la plage
        # de dates (pas de retour à un scan complet de la table) : la comparaison
        # d'origine est tolérante aux types (str(batid_val) == str(bat_id)), un
        # comportement qu'un simple `WHERE batid = %s` SQL ne reproduirait pas de
        # façon fiable si la colonne et le paramètre ne partagent pas le même type
        # (TEXT vs BIGINT selon la promotion dynamique de colonne du groupe).
        # total_rows (nombre de lignes total de la table, hors filtre) n'est utilisé
        # que dans le message d'erreur de fit() quand aucune donnée ne correspond au
        # filtre : calculé à la demande (voir fit()) plutôt qu'à chaque appel, pour
        # ne pas ajouter de requête sur le chemin nominal (succès).
        date_conditions = [
            [self.datedebutname, ">=", ref_start],
            [self.datedebutname, "<=", ref_end],
            [self.datefinname, ">=", ref_start],
            [self.datefinname, "<=", ref_end],
        ]
        rows = self.db.get().get_rows_where(date_conditions)
        filtered_rows = []
        for row in rows:
            date_debut = row.get(self.datedebutname)
            date_fin = row.get(self.datefinname)
            if date_debut is None or date_fin is None:
                continue
            # Filtre sur batid
            if bat_id is not None:
                batid_val = row.get(simplify('batid'))
                if str(batid_val) != str(bat_id):
                    continue
            filtered_rows.append(row)
        filtered_count = len(filtered_rows)
        X = []
        y = []
        errors = []
        for idx, row in enumerate(filtered_rows):
            try:
                # Vérifie la présence de la colonne y
                if self.y_colname not in row:
                    errors.append(f"Ligne {idx}: colonne y '{self.y_colname}' absente")
                    continue
                # Conversion de y
                try:
                    y_val = float(row[self.y_colname])
                except Exception as e:
                    errors.append(f"Ligne {idx}: valeur y '{row[self.y_colname]}' non convertible: {e}")
                    continue
                x_vals = []
                for x in self.x_colnames:
                    if x not in row:
                        errors.append(f"Ligne {idx}: colonne x '{x}' absente, remplacée par 0")
                        x_vals.append(0.0)
                    else:
                        try:
                            x_val = float(row[x])
                            x_vals.append(x_val)
                        except Exception as e:
                            errors.append(f"Ligne {idx}: valeur x '{x}'='{row[x]}' non convertible, remplacée par 0: {e}")
                            x_vals.append(0.0)
                y.append(y_val)
                X.append(x_vals)
            except Exception as e:
                errors.append(f"Ligne {idx}: erreur inattendue: {e}")
                continue
        if errors:
            print("Erreurs load_data:")
            for err in errors:
                print(err)
        # Retourne aussi le nombre de lignes avant/après filtrage (total_rows=None
        # -> calculé à la demande par fit() uniquement si besoin, cf. plus haut)
        self._debug_row_counts = (None, filtered_count)
        return np.array(X), np.array(y)

    def _count_total_rows(self):
        row = self.db.executeone(
            f"SELECT COUNT(*) FROM {self.db.table_scheme}.{self.db.table_name}"
        )
        return row[0] if row else 0

    def fit(self, ref_start, ref_end, bat_id=None):
        # Trace le filtre utilisé
        filtre_info = {
            'datedebutname': self.datedebutname,
            'datefinname': self.datefinname,
            'ref_start': ref_start,
            'ref_end': ref_end,
            'bat_id': bat_id
        }
        X_full, y = self.load_data(ref_start, ref_end, bat_id)
        total_rows, filtered_count = getattr(self, '_debug_row_counts', (None, None))
        # Exclure les colonnes x qui sont toutes à 0
        if X_full.shape[0] > 0:
            nonzero_mask = np.any(X_full != 0, axis=0)
            X_used = X_full[:, nonzero_mask]
            xcols = [x for x, keep in zip(self.x_colnames, nonzero_mask) if keep]
        else:
            X_used = X_full
            xcols = []
        if len(y) == 0 or X_used.shape[1] == 0:
            if total_rows is None:
                total_rows = self._count_total_rows()
            msg = (
                f"Pas de données pour la période de référence. "
                f"Filtre appliqué: {filtre_info}. "
                f"Nombre de lignes dans la table: {total_rows}. "
                f"Nombre de lignes après filtrage: {filtered_count}. "
                f"Nombre de lignes utilisées pour la régression: {len(X_full)}. "
                f"Nombre de valeurs y: {len(y)}. "
                "Vérifiez la présence des colonnes, le format des dates, et les conversions. "
                "Consultez la sortie console pour les erreurs détaillées."
            )
            raise ValueError(msg)

        integration = {x: self.x_integration.get(x, 'auto') for x in xcols}
        true_values = {"oui", "yes", "true", True}
        false_values = {"non", "no", "false", False}
        from itertools import product
        n_auto = len([i for i, x in enumerate(xcols) if str(integration[x]).lower() not in true_values and str(integration[x]).lower() not in false_values])
        result = None
        if n_auto == 0:
            include_mask = []
            for x in xcols:
                val = str(integration[x]).lower()
                if val in true_values:
                    include_mask.append(True)
                elif val in false_values:
                    include_mask.append(False)
                else:
                    include_mask.append(True)
            X = X_used[:, [i for i, inc in enumerate(include_mask) if inc]]
            cols_used = [x for x, inc in zip(xcols, include_mask) if inc]
            n_samples, n_features = X.shape
            X_aug = np.hstack([np.ones((n_samples, 1)), X])
            beta = np.linalg.lstsq(X_aug, y, rcond=None)[0]
            intercept = float(beta[0])
            coeffs = beta[1:].tolist()
            y_pred = X_aug @ beta
            rmse = np.sqrt(np.mean((y - y_pred) ** 2))
            cv_rmse = rmse / np.mean(y) if np.mean(y) != 0 else float('nan')
            ss_tot = np.sum((y - np.mean(y)) ** 2)
            ss_res = np.sum((y - y_pred) ** 2)
            r2 = 1 - ss_res / ss_tot if ss_tot != 0 else float('nan')
            score = self.score_model(r2, cv_rmse)
            result = {
                'cv_rmse': cv_rmse,
                'r2': r2,
                'score': score,
                'coeffs': coeffs,
                'intercept': intercept,
                'columns_used': cols_used
            }
        else:
            best_score = None
            best_r2 = None
            best_cv_rmse = None
            best_cols = None
            best_coeffs = None
            best_intercept = None
            best_score_val = None
            auto_indices = [i for i, x in enumerate(xcols) if str(integration[x]).lower() not in true_values and str(integration[x]).lower() not in false_values]
            for combo in product([True, False], repeat=n_auto):
                include_mask = []
                auto_ptr = 0
                for i, x in enumerate(xcols):
                    val = str(integration[x]).lower()
                    if val in true_values:
                        include_mask.append(True)
                    elif val in false_values:
                        include_mask.append(False)
                    else:
                        include_mask.append(combo[auto_ptr])
                        auto_ptr += 1
                if not any(include_mask):
                    continue
                X = X_used[:, [i for i, inc in enumerate(include_mask) if inc]]
                cols_used = [x for x, inc in zip(xcols, include_mask) if inc]
                try:
                    n_samples, n_features = X.shape
                    X_aug = np.hstack([np.ones((n_samples, 1)), X])
                    beta = np.linalg.lstsq(X_aug, y, rcond=None)[0]
                    intercept = float(beta[0])
                    coeffs = beta[1:].tolist()
                    y_pred = X_aug @ beta
                    rmse = np.sqrt(np.mean((y - y_pred) ** 2))
                    cv_rmse = rmse / np.mean(y) if np.mean(y) != 0 else float('nan')
                    ss_tot = np.sum((y - np.mean(y)) ** 2)
                    ss_res = np.sum((y - y_pred) ** 2)
                    r2 = 1 - ss_res / ss_tot if ss_tot != 0 else float('nan')
                    score = self.score_model(r2, cv_rmse)
                    if best_score is None or score > best_score:
                        best_score = score
                        best_r2 = r2
                        best_cv_rmse = cv_rmse
                        best_cols = cols_used
                        best_coeffs = coeffs
                        best_intercept = intercept
                        best_score_val = score
                except Exception:
                    continue
            result = {
                'cv_rmse': best_cv_rmse,
                'r2': best_r2,
                'score': best_score_val,
                'coeffs': best_coeffs,
                'intercept': best_intercept,
                'columns_used': best_cols
            }
        # Convertit tous les booléens numpy en bool Python dans le résultat
        if isinstance(result, dict):
            for k, v in result.items():
                if type(v).__name__ == 'bool_' or type(v).__name__ == 'bool':
                    result[k] = bool(v)
        return result
