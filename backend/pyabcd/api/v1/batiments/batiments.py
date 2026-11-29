from ..Database.BDD import database
from django.db import transaction
from ..Excel.ExcelCalculator import ExcelCalculator
from ..Utils.Text import simplify
from ..Utils.identifiants import L_identifiants
from ..transversalite.catalogue import entree_de, refus_d_ecriture
from ..enrichment import provenance as prov
import json


def sans_colonnes_reservees(values_dict):
    """`(valeurs sans les colonnes réservées, noms des colonnes retirées)`.

    Les colonnes réservées (transversalité, § 7.4) sont projetées par le Bilan
    thermique ou les Performances réelles : un import de parc ne les écrit
    jamais. Posé ici, dans le chemin commun des trois imports (classeur, entité,
    lot), pour qu'aucun n'y échappe ; chacun reste chargé de le dire.
    """
    retirees = [cle for cle in values_dict if refus_d_ecriture(cle)]
    return ({cle: valeur for cle, valeur in values_dict.items() if cle not in retirees},
            [entree_de(cle).nom for cle in retirees])

class calculation:
    def __init__(self,basename,historised=False,prioritize_indicators=False):
        self.kinds = []
        self.inputs = []
        self.datas = []
        self.indicators = []
        self.basename = basename
        self.historised = historised
        self.prioritize_indicators = prioritize_indicators
    def calculate_all(self, bat_id):
        """
        Lance tous les calculs pour un bâtiment donné
        Args:
            bat_id: ID du bâtiment à calculer
        Returns:
            dict: Résultat de l'opération avec détails sur les erreurs éventuelles
        """
        try:
            print(f"🔄 Début des calculs pour le bâtiment {bat_id} (basename: {self.basename})")
            # Étape 1: Récupération des kinds
            kinds_result = self.get_kinds()
            if not kinds_result.get('success', True):
                return {'status': 'error','step': 'get_kinds','message': kinds_result.get('message', 'Erreur lors de la récupération des kinds'),'bat_id': bat_id}
            if not self.kinds:
                return {'status': 'error','step': 'get_kinds','message': 'Aucun kind trouvé dans la base de données','bat_id': bat_id}
            print(f"✅ {len(self.kinds)} kinds récupérés")
            # Étape 2: Traitement par kind
            successful_kinds = 0
            failed_kinds = []
            all_calculated = []
            all_not_calculated = []
            
            for kind in self.kinds:
                try:
                    # Récupération des métadonnées
                    meta_result = self.get_meta(kind)
                    if not meta_result.get('success', True):
                        failed_kinds.append({
                            'kind_id': kind,
                            'step': 'get_meta',
                            'error': meta_result.get('message', 'Erreur métadonnées')
                        })
                        continue
                    # Vérification rapide de la table avant chargement
                    try:
                        DB_check = database(f"{self.basename}inputs", historized=self.historised)
                        exists = DB_check.exist()
                        rows_check = DB_check.get_rows_from_attr("id", bat_id) or []
                        print(f"🔎 Vérif avant load_inputs - kind={kind}: table={self.basename}inputs exist={exists} rows={len(rows_check)} historised={self.historised}")
                    except Exception as e:
                        print(f"⚠️ Vérif DB échouée avant load_inputs pour kind={kind}: {e}")
                    # Chargement et calcul des inputs
                    load_result = self.load_inputs(bat_id)
                    if not load_result.get('success', True):
                        failed_kinds.append({
                            'kind_id': kind,
                            'step': 'load_inputs',
                            'error': load_result.get('message', 'Erreur chargement inputs')
                        })
                        continue
                    # Collecte des informations de calcul
                    has_uncalculated = False
                    if 'not_calculated' in load_result and load_result['not_calculated']:
                        has_uncalculated = True
                        all_not_calculated.append({
                            'kind_id': kind,
                            'elements': load_result['not_calculated']
                        })
                        # Suppression du debug détaillé pour les éléments non calculés
                    if has_uncalculated:
                        failed_kinds.append({
                            'kind_id': kind,
                            'step': 'calculation',
                            'error': f'{len(load_result["not_calculated"])} éléments non calculés'
                        })
                        print(f"❌ Kind {kind} marqué en échec à cause d'éléments non calculés")
                        continue
                    if 'calculated_values' in load_result:
                        all_calculated.append({
                            'kind_id': kind,
                            'values': load_result['calculated_values']
                        })
                    successful_kinds += 1
                    print(f"✅ Kind {kind} traité avec succès")
                except Exception as e:
                    failed_kinds.append({
                        'kind_id': kind,
                        'step': 'processing',
                        'error': f'Exception: {str(e)}'
                    })
                    print(f"❌ Erreur lors du traitement du kind {kind}: {str(e)}")
            
            # Résultat final
            if successful_kinds > 0:
                status = 'success' if not failed_kinds else 'partial_success'
                message = f"Calculs terminés: {successful_kinds} kinds réussis"
                if failed_kinds:
                    message += f", {len(failed_kinds)} échecs"
                
                # Debug: Afficher le résumé final avec compteur d'erreurs
                print(f"\n✅ Résumé final - Bâtiment {bat_id} (tous les kinds):")
                print(f"   📊 Kinds traités avec succès: {successful_kinds}")
                if failed_kinds:
                    print(f"   ❌ Kinds en échec: {len(failed_kinds)}")
                
                # Compter le total d'éléments calculés et non calculés
                total_calculated = sum(len(item.get('values', [])) for item in all_calculated)
                total_not_calculated = sum(len(item.get('elements', [])) for item in all_not_calculated)
                
                print(f"   ✅ Total éléments calculés: {total_calculated}")
                if total_not_calculated > 0:
                    print(f"   ⚠️ Total éléments non calculés: {total_not_calculated}")
                    
                    # Compter les types de problèmes à travers tous les kinds
                    error_types = {}
                    for kind_data in all_not_calculated:
                        for elem in kind_data.get('elements', []):
                            if isinstance(elem, dict):
                                reason = elem.get('reason', 'unknown')
                                error_types[reason] = error_types.get(reason, 0) + 1
                    
                    if error_types:
                        print(f"   📋 Répartition globale des problèmes:")
                        for reason, count in error_types.items():
                            if reason == 'missing_dependencies':
                                print(f"      - Dépendances manquantes: {count}")
                            elif reason == 'calculation_error':
                                print(f"      - Erreurs de calcul: {count}")
                            elif reason == 'max_iterations_reached':
                                print(f"      - Limite d'itérations: {count}")
                            else:
                                print(f"      - {reason}: {count}")
                
                print(f"\n{message}\n")
                result = {
                    'status': status,
                    'bat_id': bat_id,
                    'successful_kinds': successful_kinds,
                    'failed_kinds': failed_kinds,
                    'message': message
                }
                if all_calculated:
                    result['calculated_values'] = all_calculated
                if all_not_calculated:
                    result['not_calculated'] = all_not_calculated
                return result
            else:
                return {
                    'status': 'error',
                    'bat_id': bat_id,
                    'message': 'Aucun kind traité avec succès',
                    'failed_kinds': failed_kinds
                }
                
        except Exception as e:
            error_msg = f"Erreur critique lors des calculs: {str(e)}"
            print(f"❌ {error_msg}")
            return {
                'status': 'error',
                'bat_id': bat_id,
                'step': 'calculate_all',
                'message': error_msg
            }
    def calculate(self, bat_id, kind):
        """
        Lance tous les calculs pour un bâtiment donné
        Args:
            bat_id: ID du bâtiment à calculer
        Returns:
            dict: Résultat de l'opération avec détails sur les erreurs éventuelles
        """
        try:
            print(f"🔄 Début des calculs pour le bâtiment {bat_id} (basename: {self.basename})")
            # Étape 1: Récupération des kinds
            kinds_result = self.get_kinds()
            if not kinds_result.get('success', True):
                return {'status': 'error','step': 'get_kinds','message': kinds_result.get('message', 'Erreur lors de la récupération des kinds'),'bat_id': bat_id}
            if not self.kinds:
                return {'status': 'error','step': 'get_kinds','message': 'Aucun kind trouvé dans la base de données','bat_id': bat_id}
            print(f"✅ {len(self.kinds)} kinds récupérés")
            # Étape 2: Traitement par kind
            successful_kinds = 0
            failed_kinds = []
            all_calculated = []
            all_not_calculated = []
            
            if kind in self.kinds:
                try:
                    # Récupération des métadonnées
                    meta_result = self.get_meta(kind)
                    if not meta_result.get('success', True):
                        failed_kinds.append({
                            'kind_id': kind,
                            'step': 'get_meta',
                            'error': meta_result.get('message', 'Erreur métadonnées')
                        })
                    else :
                        # Vérification rapide de la table avant chargement
                        try:
                            DB_check = database(f"{self.basename}inputs", historized=self.historised)
                            exists = DB_check.exist()
                            rows_check = DB_check.get_rows_from_attr("id", bat_id) or []
                            print(f"🔎 Vérif avant load_inputs - kind={kind}: table={self.basename}inputs exist={exists} rows={len(rows_check)} historised={self.historised}")
                        except Exception as e:
                            print(f"⚠️ Vérif DB échouée avant load_inputs pour kind={kind}: {e}")
                        # Chargement et calcul des inputs
                        load_result = self.load_inputs(bat_id)
                        if not load_result.get('success', True):
                            failed_kinds.append({
                                'kind_id': kind,
                                'step': 'load_inputs',
                                'error': load_result.get('message', 'Erreur chargement inputs')
                            })
                        else :
                            # Collecte des informations de calcul
                            if 'calculated_values' in load_result:
                                all_calculated.append({
                                    'kind_id': kind,
                                    'values': load_result['calculated_values']
                                })
                            if 'not_calculated' in load_result and load_result['not_calculated']:
                                all_not_calculated.append({
                                    'kind_id': kind,
                                    'elements': load_result['not_calculated']
                                })
                                # Suppression du debug détaillé pour les éléments non calculés
                            
                            successful_kinds += 1
                            print(f"✅ Kind {kind} traité avec succès")
                    
                except Exception as e:
                    failed_kinds.append({
                        'kind_id': kind,
                        'step': 'processing',
                        'error': f'Exception: {str(e)}'
                    })
                    print(f"❌ Erreur lors du traitement du kind {kind}: {str(e)}")
            
            # Résultat final
            if successful_kinds > 0:
                status = 'success' if not failed_kinds else 'partial_success'
                message = f"Calculs terminés: {successful_kinds} kinds réussis"
                if failed_kinds:
                    message += f", {len(failed_kinds)} échecs"
                
                # Debug: Afficher le résumé final avec compteur d'erreurs
                print(f"\n✅ Résumé final - Bâtiment {bat_id} - Kind {kind}:")
                print(f"   📊 Kinds traités avec succès: {successful_kinds}")
                if failed_kinds:
                    print(f"   ❌ Kinds en échec: {len(failed_kinds)}")
                
                # Compter le total d'éléments calculés et non calculés
                total_calculated = sum(len(item.get('values', [])) for item in all_calculated)
                total_not_calculated = sum(len(item.get('elements', [])) for item in all_not_calculated)
                
                print(f"   ✅ Total éléments calculés: {total_calculated}")
                if total_not_calculated > 0:
                    print(f"   ⚠️ Total éléments non calculés: {total_not_calculated}")
                    
                    # Compter les types de problèmes
                    error_types = {}
                    for kind_data in all_not_calculated:
                        for elem in kind_data.get('elements', []):
                            if isinstance(elem, dict):
                                reason = elem.get('reason', 'unknown')
                                error_types[reason] = error_types.get(reason, 0) + 1
                    
                    if error_types:
                        print(f"   📋 Répartition des problèmes:")
                        for reason, count in error_types.items():
                            if reason == 'missing_dependencies':
                                print(f"      - Dépendances manquantes: {count}")
                            elif reason == 'calculation_error':
                                print(f"      - Erreurs de calcul: {count}")
                            elif reason == 'max_iterations_reached':
                                print(f"      - Limite d'itérations: {count}")
                            else:
                                print(f"      - {reason}: {count}")
                
                print(f"\n{message}\n")
                result = {
                    'status': status,
                    'bat_id': bat_id,
                    'successful_kinds': successful_kinds,
                    'failed_kinds': failed_kinds,
                    'message': message
                }
                if all_calculated:
                    result['calculated_values'] = all_calculated
                if all_not_calculated:
                    result['not_calculated'] = all_not_calculated
                return result
            else:
                return {
                    'status': 'error',
                    'bat_id': bat_id,
                    'message': 'Aucun kind traité avec succès',
                    'failed_kinds': failed_kinds
                }
                
        except Exception as e:
            error_msg = f"Erreur critique lors des calculs: {str(e)}"
            print(f"❌ {error_msg}")
            return {
                'status': 'error',
                'bat_id': bat_id,
                'step': 'calculate_all',
                'message': error_msg
            }
    def get_kinds(self):
        """
        Récupère tous les kinds disponibles
        
        Returns:
            dict: Résultat de l'opération
        """
        try:
            DB = database("kind")
            self.kinds = DB.get_id_where([])
            
            return {
                'success': True,
                'count': len(self.kinds),
                'kinds': self.kinds
            }
            
        except Exception as e:
            error_msg = f"Erreur lors de la récupération des kinds: {str(e)}"
            print(f"❌ {error_msg}")
            self.kinds = []  # Réinitialiser en cas d'erreur
            return {
                'success': False,
                'message': error_msg,
                'count': 0
            }
    def get_meta(self, kind_id):
        """
        Récupère les métadonnées pour un kind spécifique
        
        Args:
            kind_id: ID du kind à traiter
            
        Returns:
            dict: Résultat de l'opération
        """
        try:
            # Réinitialiser les listes
            self.inputs = []
            self.datas = []
            self.indicators = []
            
            # Récupération des inputs
            try:
                DB_inputs = database("inputs")
                self.inputs = DB_inputs.get_rows_from_attr("kind_id", kind_id) or []
            except Exception as e:
                print(f"⚠️ Erreur récupération inputs pour kind {kind_id}: {str(e)}")
                # Continuer même si une table échoue
            
            # Récupération des datas
            try:
                DB_datas = database("datas")
                self.datas = DB_datas.get_rows_from_attr("kind_id", kind_id) or []
            except Exception as e:
                print(f"⚠️ Erreur récupération datas pour kind {kind_id}: {str(e)}")
                # Continuer même si une table échoue
            
            # Récupération des indicators
            try:
                DB_indicators = database("indicators")
                self.indicators = DB_indicators.get_rows_from_attr("kind_id", kind_id) or []
            except Exception as e:
                print(f"⚠️ Erreur récupération indicators pour kind {kind_id}: {str(e)}")
                # Continuer même si une table échoue
            
            # Vérification que nous avons au moins quelque chose
            total_elements = len(self.inputs) + len(self.datas) + len(self.indicators)
            
            return {
                'success': True,
                'kind_id': kind_id,
                'inputs_count': len(self.inputs),
                'datas_count': len(self.datas),
                'indicators_count': len(self.indicators),
                'total_elements': total_elements
            }
            
        except Exception as e:
            error_msg = f"Erreur critique lors de la récupération des métadonnées pour kind {kind_id}: {str(e)}"
            print(f"❌ {error_msg}")
            
            # Réinitialiser en cas d'erreur
            self.inputs = []
            self.datas = []
            self.indicators = []
            
            return {
                'success': False,
                'kind_id': kind_id,
                'message': error_msg
            }
    def load_inputs(self, bat_id):
        """
        Charge les données d'un bâtiment et effectue les calculs
        
        Args:
            bat_id: ID du bâtiment à traiter
            
        Returns:
            dict: Résultat de l'opération
        """
        if True :
        # try:
            input_dict = {}
            data_dict = {}
            indicator_dict = {}
            
            # Étape 1: Récupération des données du bâtiment
            if True :
            # try:
                DB = database(f"{self.basename}inputs",historized=self.historised)
                inputsval_rows = DB.get_rows_from_attr("id", bat_id)
                if not inputsval_rows:
                    return {
                        'success': False,
                        'step': 'data_retrieval',
                        'message': f'Bâtiment {bat_id} introuvable dans la table {self.basename}inputs'
                    }
                inputsval = inputsval_rows[0]
            else :
            # except Exception as e:
                return {
                    'success': False,
                    'step': 'data_retrieval',
                    'message': f'Erreur lors de la récupération des données du bâtiment {bat_id}: {str(e)}'
                }
            
            # Étape 2: Construction des dictionnaires de calcul
            try:
                # Construction du dictionnaire des inputs
                for inp in self.inputs:
                    try:
                        excel_name = inp.get("excel_simple_name")
                        input_name = inp.get("name")
                        
                        if excel_name and input_name:
                            simplified_name = simplify(input_name)
                            if simplified_name in inputsval:
                                value = inputsval[simplified_name]
                                input_dict[excel_name] = value
                    except Exception as e:
                        print(f"⚠️ Erreur traitement input {inp}: {str(e)}")
                        continue
                
                # Construction du dictionnaire des datas
                for data in self.datas:
                    try:
                        excel_name = data.get("excel_simple_name")
                        calculation = data.get("calculation")
                        if excel_name and calculation:
                            # Désérialiser le JSON si c'est une string
                            if isinstance(calculation, str):
                                try:
                                    calculation = json.loads(calculation)
                                except json.JSONDecodeError:
                                    # Si ce n'est pas du JSON valide, garder tel quel
                                    pass
                            data_dict[excel_name] = calculation
                    except Exception as e:
                        print(f"⚠️ Erreur traitement data {data}: {str(e)}")
                        continue
                
                # Construction du dictionnaire des indicators
                for indicator in self.indicators:
                    try:
                        excel_name = indicator.get("excel_simple_name")
                        calculation = indicator.get("calculation")
                        if excel_name and calculation:
                            # Désérialiser le JSON si c'est une string
                            if isinstance(calculation, str):
                                try:
                                    calculation = json.loads(calculation)
                                except json.JSONDecodeError:
                                    # Si ce n'est pas du JSON valide, garder tel quel
                                    pass
                            indicator_dict[excel_name] = calculation
                    except Exception as e:
                        print(f"⚠️ Erreur traitement indicator {indicator}: {str(e)}")
                        continue
                
                # Debug: Affichage des dictionnaires préparés
                print(f"📦 Préparation calculs - Bâtiment {bat_id}:")
                print(f"   📥 Inputs: {len(input_dict)} éléments")
                print(f"   📊 Datas: {len(data_dict)} éléments")
                print(f"   📈 Indicators: {len(indicator_dict)} éléments")
                
            except Exception as e:
                return {
                    'success': False,
                    'step': 'dict_construction',
                    'message': f'Erreur lors de la construction des dictionnaires: {str(e)}'
                }
            
            # Étape 3: Calcul avec ExcelCalculator
            try:
                if not input_dict and not data_dict and not indicator_dict:
                    return {
                        'success': False,
                        'step': 'calculation_preparation',
                        'message': 'Aucune donnée ou formule trouvée pour le calcul'
                    }
                
                calculator = ExcelCalculator(input_dict, {**data_dict, **indicator_dict})
                calc_result = calculator.calculate()
                
                results = calc_result.get('calculated_values', {})
                not_calculated = calc_result.get('not_calculated', [])
                
                # Debug: Affichage des statistiques de calcul
                total_expected = len(input_dict) + len(data_dict) + len(indicator_dict)
                print(f"🔍 DEBUG Calculs - Bâtiment {bat_id}:")
                print(f"   📊 Total attendu: {total_expected} éléments")
                print(f"   ✅ Calculés: {len(results)} éléments")
                print(f"   ❌ Non calculés: {len(not_calculated)} éléments")
                
                if results:
                    print(f"   📝 Exemples d'éléments calculés:")
                    for i, (key, value) in enumerate(list(results.items())[:5]):
                        print(f"      - {key}: {value}")
                    if len(results) > 5:
                        print(f"      ... et {len(results) - 5} autres")
                
                if not_calculated:
                    print(f"   📋 Détail des éléments non calculés:")
                    for i, elem_info in enumerate(not_calculated[:10]):  # Limiter à 10 pour ne pas surcharger les logs
                        if isinstance(elem_info, dict):
                            element = elem_info.get('element', 'inconnu')
                            reason = elem_info.get('reason', 'unknown')
                            print(f"      - {element}")
                            
                            if reason == 'missing_dependencies':
                                missing = elem_info.get('missing_dependencies', [])
                                if missing:
                                    print(f"        🔗 Dépendances manquantes: {', '.join(missing[:5])}")
                                    if len(missing) > 5:
                                        print(f"           ... et {len(missing) - 5} autres")
                            elif reason == 'calculation_error':
                                error = elem_info.get('error', 'Erreur inconnue')
                                print(f"        ❌ Erreur: {error[:100]}")
                            elif reason == 'max_iterations_reached':
                                print(f"        ⏱️ Limite d'itérations atteinte (dépendances circulaires?)")
                            else:
                                print(f"        ❓ Raison: {reason}")
                        else:
                            # Ancien format (rétrocompatibilité)
                            print(f"      - {elem_info}")
                    
                    if len(not_calculated) > 10:
                        print(f"      ... et {len(not_calculated) - 10} autres")
                
                if not results:
                    return {
                        'success': False,
                        'step': 'calculation_execution',
                        'message': 'Le calculateur n\'a retourné aucun résultat'
                    }
                
            except Exception as e:
                return {
                    'success': False,
                    'step': 'calculation_execution',
                    'message': f'Erreur lors du calcul Excel: {str(e)}'
                }
            
            # Étape 4: Traitement des résultats
            try:
                final_results = {}
                final_default = {}
                
                for key in results:
                    try:
                        # Traitement des indicateurs
                        if key in indicator_dict:
                            for indicator in self.indicators:
                                if indicator.get("excel_simple_name") == key:
                                    indicator_name = indicator.get("name", key)
                                    final_results[simplify(indicator_name)] = results[key]
                        
                        # Traitement des valeurs par défaut
                        for inp in self.inputs:
                            excel_simple_name = inp.get("excel_simple_name", "")
                            if excel_simple_name and excel_simple_name != key:
                                # Liste des patterns de remplacement pour les valeurs par défaut
                                replacement_patterns = [
                                    ("input", "default"), ("Input", "Default"), ("INPUT", "DEFAULT"),
                                    ("input", "validation"), ("Input", "Validation"), ("INPUT", "VALIDATION"),
                                    ("inputs", "default"), ("Inputs", "Default"), ("INPUTS", "DEFAULT"),
                                    ("inputs", "validation"), ("Inputs", "Validation"), ("INPUTS", "VALIDATION")
                                ]
                                
                                for old, new in replacement_patterns:
                                    if excel_simple_name.replace(old, new) == key:
                                        inp_name = inp.get("name", key)
                                        final_default[simplify(inp_name)] = results[key]
                                        break
                                        
                    except Exception as e:
                        print(f"⚠️ Erreur traitement résultat {key}: {str(e)}")
                        continue
                
            except Exception as e:
                return {
                    'success': False,
                    'step': 'result_processing',
                    'message': f'Erreur lors du traitement des résultats: {str(e)}'
                }
            
            # Étape 5: Sauvegarde en base de données
            saved_indicators = False
            saved_defaults = False
            
            try:
                # Sauvegarde des indicators
                DB_indicators = database(f"{self.basename}indicators",historized=self.historised)
                row = DB_indicators.get_rows_from_attr("id", bat_id)
                if row:
                    DB_indicators.update_row(row_id=bat_id, updates=final_results)
                else:
                    final_results["id"] = bat_id
                    DB_indicators.add_row(final_results)
                saved_indicators = True
            except Exception as e:
                print(f"⚠️ Erreur sauvegarde indicators: {str(e)}")
                try:
                    transaction.rollback()
                except Exception:
                    pass
            
            try:
                # Sauvegarde des defaults
                DB_defaults = database(f"{self.basename}default",historized=self.historised)
                row = DB_defaults.get_rows_from_attr("id", bat_id)
                if row:
                    DB_defaults.update_row(row_id=bat_id, updates=final_default)
                else:
                    final_default["id"] = bat_id
                    DB_defaults.add_row(final_default)
                saved_defaults = True
            except Exception as e:
                print(f"⚠️ Erreur sauvegarde defaults: {str(e)}")
                try:
                    transaction.rollback()
                except Exception:
                    pass
            
            # Résultat final
            if saved_indicators or saved_defaults:
                result_data = {
                    'success': True,
                    'bat_id': bat_id,
                    'indicators_saved': saved_indicators,
                    'defaults_saved': saved_defaults,
                    'indicators_count': len(final_results),
                    'defaults_count': len(final_default),
                    'calculation_results': len(results),
                    'calculated_values': results
                }
                if not_calculated:
                    result_data['not_calculated'] = not_calculated
                    result_data['not_calculated_count'] = len(not_calculated)
                
                # Debug: Résumé final
                print(f"✅ Résumé final - Bâtiment {bat_id}:")
                print(f"   💾 Indicators sauvegardés: {len(final_results)}")
                print(f"   💾 Defaults sauvegardés: {len(final_default)}")
                print(f"   📊 Total calculs réussis: {len(results)}")
                if not_calculated:
                    print(f"   ⚠️ Éléments non calculés: {len(not_calculated)}")
                    # Compter les types de problèmes
                    error_types = {}
                    for elem in not_calculated:
                        if isinstance(elem, dict):
                            reason = elem.get('reason', 'unknown')
                            error_types[reason] = error_types.get(reason, 0) + 1
                    
                    if error_types:
                        print(f"   📋 Répartition des problèmes:")
                        for reason, count in error_types.items():
                            if reason == 'missing_dependencies':
                                print(f"      - Dépendances manquantes: {count}")
                            elif reason == 'calculation_error':
                                print(f"      - Erreurs de calcul: {count}")
                            elif reason == 'max_iterations_reached':
                                print(f"      - Limite d'itérations: {count}")
                            else:
                                print(f"      - {reason}: {count}")
                
                return result_data
            else:
                return {
                    'success': False,
                    'step': 'database_save',
                    'message': 'Impossible de sauvegarder les résultats en base'
                }
        else :     
        # except Exception as e:
            error_msg = f"Erreur critique lors du traitement du bâtiment {bat_id}: {str(e)}"
            print(f"❌ {error_msg}")
            return {
                'success': False,
                'bat_id': bat_id,
                'step': 'load_inputs',
                'message': error_msg
            }
class Bats :
    def __init__(self,baseprefix,prioritize_indicators=False):
        self.baseprefix = baseprefix
        self.inputssuffix = "inputs"
        self.indicatorssuffix = "indicators"
        self.indicatorsnames = []
        self.inputsnames = []
        self.Lids = []
        self.prioritize_indicators = prioritize_indicators
        self.__get_names()
        self.__scan_old_col()
    def __scan_old_col(self):
        DB_inputs = database(f"{self.baseprefix}{self.indicatorssuffix}")
        L_colnames = DB_inputs.get_columns()
        def value_of_type(_type_):
            if _type_=="str" :
                return "exemple"
            elif _type_=="int" :
                return 1   
            elif _type_=="float" :
                return 1.1
            elif _type_=="bool" :
                return True
            else :
                return "exemple"
        if not L_colnames:
            # Création de la table des inputs basée
            DB_main_inputs = database("indicators",historized=False)
            columns = DB_main_inputs.get().get_rows_where([])
            col_dict = {simplify(col["name"]): value_of_type("str"*(simplify(col["name"]).startswith("conseil"))+"float"*(1-simplify(col["name"]).startswith("conseil"))) for col in columns}
            DB_inputs.create_table(col_dict)
        else :
            # Ajout des colonnes manquantes
            DB_main_inputs = database("indicators",historized=False)
            columns = DB_main_inputs.get().get_rows_where([])
            col_names, col_types = [], []
            for col in columns:
                if not(simplify(col["name"]) in L_colnames) :
                    col_names.append(simplify(col["name"]))
                    if simplify(col["name"]).startswith("conseil") :
                        col_types.append("TEXT")
                    else :
                        col_types.append("DOUBLE PRECISION")
                    L_colnames.append(simplify(col["name"]))
            DB_inputs.set().add_columns(col_names, col_types)
        DB_inputs = database(f"{self.baseprefix}{self.inputssuffix}",historized=False)
        L_colnames = DB_inputs.get_columns()
        if not L_colnames:
            # Création de la table des inputs basée
            DB_main_inputs = database("inputs")
            columns = DB_main_inputs.get().get_rows_where([])
            col_dict = {simplify(col["name"]): value_of_type(col["type"]) for col in columns}
            DB_inputs.create_table(col_dict)
        else :
            # Ajout des colonnes manquantes
            DB_main_inputs = database("inputs")
            columns = DB_main_inputs.get().get_rows_where([])
            col_names, col_types = [], []
            for col in columns:
                if not(simplify(col["name"]) in L_colnames) :
                    col_names.append(simplify(col["name"]))
                    if col["type"] in ["int","float"] :
                        col_types.append("DOUBLE PRECISION")
                    elif col["type"]=="bool" :
                        col_types.append("BOOLEAN")
                    else :
                        col_types.append("TEXT")
                    L_colnames.append(simplify(col["name"]))
            DB_inputs.set().add_columns(col_names, col_types)
    def __get_names(self):
        """
        Récupère les noms des colonnes des tables inputs et indicators avec gestion d'erreurs
        """
        try:
            # Récupération des colonnes inputs
            try:
                DB_inputs = database(f"{self.baseprefix}{self.inputssuffix}",historized=False)
                self.inputsnames = DB_inputs.get_columns() or []
            except Exception as e:
                print(f"⚠️ Erreur récupération colonnes {self.baseprefix}{self.inputssuffix}: {str(e)}")
                self.inputsnames = []
            
            # Récupération des colonnes indicators
            try:
                DB_indicators = database(f"{self.baseprefix}{self.indicatorssuffix}",historized=False)
                self.indicatorsnames = DB_indicators.get_columns() or []
            except Exception as e:
                print(f"⚠️ Erreur récupération colonnes {self.baseprefix}{self.indicatorssuffix}: {str(e)}")
                self.indicatorsnames = []
            
            # Vérification finale
            if not self.inputsnames and not self.indicatorsnames:
                print(f"❌ Aucune colonne récupérée pour {self.baseprefix}")
            else:
                print(f"✅ Colonnes récupérées - Inputs: {len(self.inputsnames)}, Indicators: {len(self.indicatorsnames)}")
                
        except Exception as e:
            print(f"❌ Erreur critique lors de la récupération des colonnes: {str(e)}")
            self.inputsnames = []
            self.indicatorsnames = []
    def set_value(self, bat_id, name, value, auto_calculate=False):
        """
        Met à jour une valeur spécifique pour un bâtiment donné.

        Args:
            bat_id: ID du bâtiment à mettre à jour
            name: Nom de la colonne à mettre à jour
            value: Nouvelle valeur à assigner
            auto_calculate: Si True, déclenche les calculs de `calculate_all`
                — le second moteur, hors périmètre du compilateur SQL.
                **Défaut passé à False le 2026-11-19** (to_do_recalcul.md D6) :
                cf. `add_line`.

        Returns:
            dict: Informations sur l'opération effectuée
        """
        try:
            # Préparation du dictionnaire de mise à jour
            updates = {simplify(name): value}
            
            # Utilisation de la méthode add_line pour gérer la mise à jour et les calculs
            result = self.add_line({'id': bat_id, **updates}, auto_calculate=auto_calculate)
            
            return result
            
        except Exception as e:
            print(f"❌ Erreur lors de la mise à jour de la valeur: {str(e)}")
            return {
                'status': 'error', 
                'message': str(e),
                'building_id': bat_id
            }
    def add_line(self, values_dict, auto_calculate=False, provenance=None):
        """
        Ajoute ou met à jour une ligne dans la table inputs.

        Args:
            values_dict: Dictionnaire des valeurs à insérer/mettre à jour
            auto_calculate: Si True, déclenche `calculate_all` après
                insertion/mise à jour.

                **Défaut passé de True à False le 2026-11-19**
                (to_do_recalcul.md, décision D6). Ce chemin de calcul n'est pas
                celui de la production : il n'utilise ni le compilateur SQL ni
                `calculateForce`, et `get_kinds()` y lit **tous** les kinds de
                la base, sans filtre de groupe — donc il recalcule des méthodes
                que le groupe n'emploie pas, et élargit `{groupe}indicators` et
                `{groupe}default` de colonnes typées d'après la première valeur
                rencontrée. Tous les appelants connus passaient déjà
                explicitement `auto_calculate=False` (`bat_add_xlsx`,
                `bat_process_entity`, `bat_process_all`, `agents/application`),
                et `add_lines_batch` refuse `True` depuis l'origine : le défaut
                à True n'était plus qu'un piège pour le prochain appelant qui
                l'oublierait. Le second moteur n'est pas supprimé pour autant —
                une mort fondée sur une recherche d'appelants dans le dépôt
                n'est pas une preuve.
            provenance: Entrée de provenance (cf. `enrichment.provenance.entree`)
                à attacher à chaque colonne d'input écrite. C'est le seul moyen
                pour un import de dire d'où viennent ses valeurs : sans elle,
                elles se reliront comme d'origine inconnue, et l'enrichissement
                les traitera comme une saisie humaine.

        Returns:
            dict: Informations sur l'opération effectuée
        """
        uncalculated = []
        values_dict, reservees = sans_colonnes_reservees(values_dict)
        if "id" in values_dict :
            conditionned = True
            conditions = [["id","=",values_dict["id"]]]
        else :
            conditionned=False
            condition = {}
            conditions = []
            for identifier in L_identifiants:
                for idsec in values_dict :
                    if (simplify(idsec) == simplify(identifier)) and not(values_dict[idsec] in ["",None]):
                        condition[simplify(idsec)] = values_dict[idsec]
                        conditionned=True
            for cond in condition :
                conditions.append([cond,"=",condition[cond]])
        if conditionned :
            try:
                # Correction: utiliser la table inputs, pas indicators
                DBinp = database(f"{self.baseprefix}{self.inputssuffix}",historized=False)
                try :
                    rows = DBinp.get().get_rows_where(conditions)
                except :
                    rows = []
                if rows == [] :
                    DBinp.set().add_row(values_dict)
                    operation = 'created'
                else :
                    for row in rows :
                        DBinp.set().update_row(row_id=row["id"], updates=values_dict)
                    operation = 'updated'
                try :
                    rows = DBinp.get().get_rows_where(conditions)
                except :
                    rows = []
            except :
                return {
                    'status': 'error',
                    'message': 'Aucun identifiant valide fourni pour l\'ajout/mise à jour1',
                    'building_id': None
                }
            if provenance is not None:
                colonnes = self._provenance_des_colonnes(values_dict, provenance)
                if colonnes:
                    self._ecrire_provenance({row["id"]: colonnes for row in rows})
            calculation_result = {
                'status': 'Non calculé',
                'message': ''
            }
            if auto_calculate:
                for row in rows :
                    building_id = row["id"]
                    try:
                        print(f"🔄 Déclenchement des calculs pour le bâtiment {building_id}")
                        calc = calculation(self.baseprefix)
                        calculation_result = calc.calculate_all(building_id)
                        print(f"{building_id} : {calculation_result.get('status')}")
                        if calculation_result and calculation_result.get('status') == 'success':
                            print(f"✅ Calculs terminés avec succès pour le bâtiment {building_id}")
                        elif calculation_result and calculation_result.get('status') == 'partial_success':
                            print(f"⚠️ Calculs partiellement réussis pour le bâtiment {building_id}")
                        else:
                            print(f"❌ Échec des calculs pour le bâtiment {building_id}")
                            
                    except Exception as e:
                        print(f"❌ Erreur lors des calculs pour le bâtiment {building_id}: {str(e)}")
                        calculation_result = {
                            'status': 'error',
                            'message': f'Erreur calculs: {str(e)}'
                        }
            else :
                for row in rows :
                    uncalculated.append(row['id'])
            return {
                'status': 'success',
                'operation': operation+" "+str(len(rows)),
                'building_id': [row['id'] for row in rows],
                'fields_processed': len([x for x in values_dict if simplify(x) in self.inputsnames]),
                'auto_calculated': auto_calculate,
                'calculation_result': calculation_result,
                'uncalculated':uncalculated,
                'reserved_ignored': reservees,
            }
        else :
            return {
                'status': 'error',
                'message': 'Aucun identifiant valide fourni pour l\'ajout/mise à jour2',
                'building_id': None
            }

    def _provenance_des_colonnes(self, values_dict, entree):
        """`{colonne: entree}` pour les colonnes d'input réellement écrites.

        Le triplet d'identifiants en est exclu : il désigne l'enregistrement,
        il n'est pas une donnée dont on puisse dire d'où elle vient. Les clés
        qui ne sont pas des inputs connus le sont aussi — un en-tête de
        classeur qui ne correspond à aucun champ ne crée pas une donnée.
        """
        triplet = {simplify(nom) for nom in L_identifiants}
        colonnes = {
            simplify(cle) for cle in values_dict
            if simplify(cle) in self.inputsnames and simplify(cle) not in triplet
        }
        return {colonne: entree for colonne in colonnes}

    def _ecrire_provenance(self, par_batiment):
        """Enregistre `{bat_id: {colonne: entree}}`, sans jamais interrompre.

        Les valeurs sont déjà en base quand on arrive ici : une trace perdue
        se relit comme « origine inconnue », ce que tout l'aval sait traiter,
        alors qu'une exception remontée ferait échouer un import réussi.
        """
        if not par_batiment:
            return
        try:
            prov.ecrire(self.baseprefix, par_batiment)
        except Exception as e:
            print(f"⚠️ Provenance non écrite pour {self.baseprefix} : {str(e)}")

    @staticmethod
    def _resolve_add_line_conditions(values_dict):
        """Reproduit exactement la logique de matching de add_line(), sans accès DB."""
        if "id" in values_dict:
            return True, [["id", "=", values_dict["id"]]]
        condition = {}
        conditionned = False
        for identifier in L_identifiants:
            for idsec in values_dict:
                if (simplify(idsec) == simplify(identifier)) and not (values_dict[idsec] in ["", None]):
                    condition[simplify(idsec)] = values_dict[idsec]
                    conditionned = True
        return conditionned, [[k, "=", v] for k, v in condition.items()]

    @staticmethod
    def _row_matches_conditions(row, conditions):
        return all(row.get(key) == val for key, _op, val in conditions)

    def add_lines_batch(self, rows_list, auto_calculate=False, provenances=None):
        """
        Version batchée de add_line() pour traiter plusieurs lignes importées en un
        nombre minimal d'allers-retours DB (au lieu d'un SELECT + un INSERT/UPDATE
        par ligne, cf. Phase 1 to_do_calculate.md — add_line par ligne importée dans
        bat_process_all.py).

        `provenances` est une liste **alignée sur rows_list** : une entrée de
        provenance par ligne, ou None pour n'en écrire aucune. Une liste et non
        une entrée unique, parce que chaque ligne cite son propre rang dans le
        classeur — c'est ce qui permet de remonter à la ligne fautive.

        Ne supporte pas auto_calculate=True (bat_process_all.py appelle toujours
        add_line avec auto_calculate=False ; le déclenchement des calculs se fait a
        posteriori via buildings_to_recalculate côté appelant).

        Sécurité de fidélité : deux lignes du même lot qui résolvent aux mêmes
        conditions d'identifiants (doublon dans le fichier importé) — cas où
        add_line() séquentiel verrait la création faite par la 1re ligne lors du
        traitement de la 2e — sont délibérément exclues du chemin batché et
        traitées via l'add_line() d'origine, inchangé, pour ne jamais diverger.
        Idem pour les lignes sans identifiant valide.

        Returns:
            list[dict]: un résultat par ligne, même format que add_line().
        """
        if auto_calculate:
            raise NotImplementedError("add_lines_batch ne supporte pas auto_calculate=True")

        nettoyees = [sans_colonnes_reservees(vd) for vd in rows_list]
        rows_list = [vd for vd, _reservees in nettoyees]

        resolved = [self._resolve_add_line_conditions(vd) for vd in rows_list]

        # Détection des doublons d'identifiants DANS le lot (comparaison par la
        # valeur triée des conditions, indépendante de l'ordre d'insertion dans le dict).
        seen_at = {}
        duplicate_indices = set()
        for i, (conditionned, conditions) in enumerate(resolved):
            if not conditionned:
                continue
            key = tuple(sorted((c[0], c[2]) for c in conditions))
            if key in seen_at:
                duplicate_indices.add(i)
                duplicate_indices.add(seen_at[key])
            else:
                seen_at[key] = i

        results = [None] * len(rows_list)
        batch_indices = [
            i for i, (conditionned, _) in enumerate(resolved)
            if conditionned and i not in duplicate_indices
        ]

        if batch_indices:
            DBinp = database(f"{self.baseprefix}{self.inputssuffix}", historized=False)
            existing_rows = DBinp.get().get_all_rows()  # une seule lecture, au lieu d'une par ligne

            pending_creates = []          # [(i, values_dict)]
            pending_updates = {}          # row_id réel -> updates dict fusionné
            update_result_ids = {}        # i -> [row_ids]

            for i in batch_indices:
                _, conditions = resolved[i]
                values_dict = rows_list[i]
                matches = [r for r in existing_rows if self._row_matches_conditions(r, conditions)]
                if not matches:
                    pending_creates.append((i, values_dict))
                else:
                    ids = [r['id'] for r in matches]
                    update_result_ids[i] = ids
                    for rid in ids:
                        pending_updates.setdefault(rid, {}).update(values_dict)

            # ---- Créations groupées (une requête par sous-groupe de colonnes identiques) ----
            create_result_ids = {}
            if pending_creates:
                next_id_row = DBinp.executeone(
                    f"SELECT COALESCE(MAX(id), 0) FROM {DBinp.table_scheme}.{DBinp.table_name}"
                )
                next_id = (next_id_row[0] if next_id_row else 0) + 1
                groups: dict = {}
                for (i, values_dict) in pending_creates:
                    groups.setdefault(frozenset(values_dict.keys()), []).append((i, values_dict))
                for group_rows in groups.values():
                    ids, rows = [], []
                    for (i, values_dict) in group_rows:
                        create_result_ids[i] = next_id
                        ids.append(next_id)
                        rows.append(values_dict)
                        next_id += 1
                    DBinp.set().upsert_multiple_rows(ids, rows)
                # upsert_multiple_rows insère avec des id explicites : la séquence
                # SERIAL sous-jacente n'avance pas automatiquement. Sans resync, un
                # prochain INSERT par défaut (ex. add_line() du chemin de repli
                # ci-dessous, ou tout futur ajout normal sur cette table) réutiliserait
                # un id déjà pris et violerait la contrainte de clé primaire.
                DBinp.execute(
                    f"SELECT setval(pg_get_serial_sequence(%s, 'id'), %s)",
                    [f"{DBinp.table_scheme}.{DBinp.table_name}", next_id - 1],
                )

            # ---- Mises à jour groupées (une requête par sous-groupe de colonnes identiques) ----
            if pending_updates:
                groups: dict = {}
                for rid, updates in pending_updates.items():
                    groups.setdefault(frozenset(updates.keys()), []).append((rid, updates))
                for group_rows in groups.values():
                    ids = [rid for rid, _ in group_rows]
                    updates_list = [u for _, u in group_rows]
                    DBinp.set().update_multiple_rows(ids, updates_list)

            for i in batch_indices:
                values_dict = rows_list[i]
                if i in create_result_ids:
                    operation, ids = 'created', [create_result_ids[i]]
                else:
                    operation, ids = 'updated', update_result_ids[i]
                results[i] = {
                    'status': 'success',
                    'operation': f"{operation} {len(ids)}",
                    'building_id': ids,
                    'fields_processed': len([x for x in values_dict if simplify(x) in self.inputsnames]),
                    'auto_calculated': False,
                    'calculation_result': {'status': 'Non calculé', 'message': ''},
                    'uncalculated': ids,
                }

            # Provenance de tout le lot en un seul aller-retour : l'écrire ligne
            # à ligne annulerait le gain du chemin batché, puisque chaque appel
            # relit les provenances existantes avant de les fusionner.
            if provenances:
                par_batiment = {}
                for i in batch_indices:
                    entree = provenances[i] if i < len(provenances) else None
                    if entree is None:
                        continue
                    colonnes = self._provenance_des_colonnes(rows_list[i], entree)
                    if not colonnes:
                        continue
                    for identifiant in results[i]['building_id']:
                        par_batiment.setdefault(identifiant, {}).update(colonnes)
                self._ecrire_provenance(par_batiment)

        # Chemin séquentiel d'origine (add_line inchangé), pour les lignes exclues
        # du batch : sans identifiant valide, ou doublon d'identifiants dans le lot.
        for i in range(len(rows_list)):
            if results[i] is None:
                results[i] = self.add_line(
                    rows_list[i], auto_calculate=False,
                    provenance=provenances[i] if provenances and i < len(provenances) else None,
                )

        for resultat, (_vd, reservees) in zip(results, nettoyees):
            if resultat.get('status') == 'success':
                resultat['reserved_ignored'] = reservees
        return results

    def recalculate_building(self, building_id):
        """
        Recalcule les indicateurs pour un bâtiment spécifique
        
        Args:
            building_id: ID du bâtiment à recalculer
            
        Returns:
            dict: Résultat de l'opération
        """
        try:
            print(f"🔄 Début du recalcul pour le bâtiment {building_id}")
            
            # Vérifier que le bâtiment existe dans la table inputs
            DBinp = database(f"{self.baseprefix}{self.inputssuffix}",historized=False)
            existing_rows = DBinp.get_rows_from_attr("id", building_id)
            
            if not existing_rows:
                return {
                    'status': 'error',
                    'message': f'Bâtiment {building_id} introuvable dans la table {self.baseprefix}inputs'
                }
            
            # Déclenchement des calculs avec gestion d'erreurs
            try:
                calc = calculation(self.baseprefix)
                calculation_result = calc.calculate_all(building_id)
                
                if calculation_result and calculation_result.get('status') in ['success', 'partial_success']:
                    print(f"✅ Recalcul terminé pour le bâtiment {building_id}")
                    return {
                        'status': 'success',
                        'building_id': building_id,
                        'message': 'Recalcul effectué avec succès',
                        'calculation_details': calculation_result
                    }
                else:
                    error_msg = calculation_result.get('message', 'Échec des calculs') if calculation_result else 'Aucun résultat de calcul'
                    return {
                        'status': 'error',
                        'building_id': building_id,
                        'message': f'Erreur lors des calculs: {error_msg}',
                        'calculation_details': calculation_result
                    }
                    
            except Exception as calc_error:
                return {
                    'status': 'error',
                    'building_id': building_id,
                    'message': f'Exception lors des calculs: {str(calc_error)}'
                }
            
        except Exception as e:
            print(f"❌ Erreur lors du recalcul du bâtiment {building_id}: {str(e)}")
            return {
                'status': 'error',
                'building_id': building_id,
                'message': str(e)
            }
    
    def bulk_recalculate(self, building_ids=None):
        """
        Recalcule plusieurs bâtiments ou tous les bâtiments
        
        Args:
            building_ids: Liste des IDs à recalculer. Si None, recalcule tous les bâtiments
            
        Returns:
            dict: Résumé des opérations
        """
        try:
            if building_ids is None:
                # Récupérer tous les IDs de bâtiments
                building_ids = self.getIdsWhere([])  # Aucune condition = tous les IDs
            
            results = {
                'total': len(building_ids),
                'success': 0,
                'errors': 0,
                'details': []
            }
            
            print(f"🔄 Début du recalcul en lot pour {len(building_ids)} bâtiments")
            
            for building_id in building_ids:
                result = self.recalculate_building(building_id)
                if result['status'] == 'success':
                    results['success'] += 1
                else:
                    results['errors'] += 1
                    results['details'].append({
                        'building_id': building_id,
                        'error': result['message']
                    })
            
            print(f"✅ Recalcul en lot terminé: {results['success']} succès, {results['errors']} erreurs")
            
            return results
            
        except Exception as e:
            print(f"❌ Erreur lors du recalcul en lot: {str(e)}")
            return {
                'total': 0,
                'success': 0,
                'errors': 1,
                'details': [{'error': str(e)}]
            }

    def getValueForId(self, id, names):
        """
        Récupère les valeurs spécifiques pour un ID donné avec gestion d'erreurs robuste
        
        Args:
            id: ID du bâtiment
            names: Nom(s) des colonnes à récupérer
            
        Returns:
            dict: Dictionnaire des valeurs récupérées (ou None pour les échecs)
        """
        values = {}
        
        try:
            # Normalisation de l'input
            if isinstance(names, str):
                names = [names]
            
            if not names:
                return values
            
            # Initialisation des connexions DB avec gestion d'erreurs
            DBindic = None
            DBinp = None
            
            try:
                DBindic = database(f"{self.baseprefix}{self.indicatorssuffix}",historized=False)
            except Exception as e:
                print(f"⚠️ Impossible d'accéder à la table indicators: {str(e)}")
            
            try:
                DBinp = database(f"{self.baseprefix}{self.inputssuffix}",historized=False)
            except Exception as e:
                print(f"⚠️ Impossible d'accéder à la table inputs: {str(e)}")
            
            # Traitement de chaque nom demandé
            for name in names:
                try:
                    simplified_name = simplify(name)
                    value_found = False
                    
                    if self.prioritize_indicators:
                        # Priorité aux indicators
                        if DBindic and simplified_name in self.indicatorsnames:
                            try:
                                lines = DBindic.get_rows_from_attr("id", id)
                                if len(lines) == 1 and simplified_name in lines[0]:
                                    values[name] = lines[0][simplified_name]
                                    value_found = True
                            except Exception as e:
                                print(f"⚠️ Erreur récupération {name} dans indicators pour ID {id}: {str(e)}")
                        
                        # Recherche dans la table inputs si pas trouvé dans indicators
                        if not value_found and DBinp and simplified_name in self.inputsnames:
                            try:
                                lines = DBinp.get_rows_from_attr("id", id)
                                if len(lines) == 1 and simplified_name in lines[0]:
                                    values[name] = lines[0][simplified_name]
                                    value_found = True
                            except Exception as e:
                                print(f"⚠️ Erreur récupération {name} dans inputs pour ID {id}: {str(e)}")
                    else:
                        # Priorité aux inputs (comportement par défaut)
                        if DBinp and simplified_name in self.inputsnames:
                            try:
                                lines = DBinp.get_rows_from_attr("id", id)
                                if len(lines) == 1 and simplified_name in lines[0]:
                                    values[name] = lines[0][simplified_name]
                                    value_found = True
                            except Exception as e:
                                print(f"⚠️ Erreur récupération {name} dans inputs pour ID {id}: {str(e)}")
                        
                        # Recherche dans la table indicators si pas trouvé dans inputs
                        if not value_found and DBindic and simplified_name in self.indicatorsnames:
                            try:
                                lines = DBindic.get_rows_from_attr("id", id)
                                if len(lines) == 1 and simplified_name in lines[0]:
                                    values[name] = lines[0][simplified_name]
                                    value_found = True
                            except Exception as e:
                                print(f"⚠️ Erreur récupération {name} dans indicators pour ID {id}: {str(e)}")
                    
                    # Si aucune valeur trouvée, mettre None
                    if not value_found:
                        values[name] = None
                        
                except Exception as e:
                    print(f"⚠️ Erreur traitement du nom '{name}': {str(e)}")
                    values[name] = None
            
            return values
            
        except Exception as e:
            print(f"❌ Erreur critique dans getValueForId pour ID {id}: {str(e)}")
            # Retourner un dictionnaire avec None pour toutes les valeurs demandées
            return {name: None for name in (names if isinstance(names, list) else [names])}
    def getValuesForIds(self, ids: list, name: str) -> dict:
        """
        Récupère la valeur d'un paramètre pour une liste de bâtiments en une seule
        requête SQL (au lieu d'une requête par bâtiment comme getValueForId appelé
        en boucle). Même règle de priorité inputs/indicators que getValueForId.

        Args:
            ids: liste des IDs de bâtiments
            name: nom du paramètre (sera simplifié pour matcher les colonnes)

        Returns:
            dict {bat_id: valeur} — les IDs absents de la table cible ne sont pas
            présents dans le dict (comportement équivalent à une valeur None).
        """
        values = {}
        if not ids:
            return values
        simplified_name = simplify(name)
        if self.prioritize_indicators:
            search_order = [
                (self.indicatorsnames, self.indicatorssuffix),
                (self.inputsnames, self.inputssuffix),
            ]
        else:
            search_order = [
                (self.inputsnames, self.inputssuffix),
                (self.indicatorsnames, self.indicatorssuffix),
            ]
        for names_list, suffix in search_order:
            if simplified_name in names_list:
                DB = database(f"{self.baseprefix}{suffix}", historized=False)
                rows = DB.executeall(
                    f'SELECT id, "{simplified_name}" FROM {DB.table_scheme}.{DB.table_name} WHERE id = ANY(%s)',
                    [list(ids)],
                )
                for row_id, val in rows:
                    values[row_id] = val
                break
        return values
    def getIdsWhere(self, conditions):
        """
        Récupère les IDs correspondant aux conditions avec intersection automatique inputs/indicators
        
        Args:
            conditions: Liste des conditions de filtrage
            
        Returns:
            list: Liste des IDs cohérents entre les deux tables
        """
        self.Lids = []
        if True :
        # try:
            # Validation des conditions
            if not isinstance(conditions, list):
                print("⚠️ Les conditions doivent être une liste")
                return self.Lids
            
            inputs_cond = []
            indic_cond = []
            
            # Initialisation des connexions DB avec gestion d'erreurs
            DBindic = None
            DBinp = None
            
            if True :
            # try:
                DBinp = database(f"{self.baseprefix}{self.inputssuffix}",historized=False)
            else :
            # except Exception as e:
                print(f"❌ Impossible d'accéder à la table inputs: {str(e)}")
                return self.Lids
            
            if True :
            # try:
                DBindic = database(f"{self.baseprefix}{self.indicatorssuffix}",historized=False)
            else :
            # except Exception as e:
                print(f"❌ Impossible d'accéder à la table indicators: {str(e)}")
                return self.Lids
            
            # Classification des conditions par table
            for condition in conditions:
                if True :
                # try:
                    if not isinstance(condition, dict) or "name" not in condition:
                        print(f"⚠️ Condition invalide ignorée: {condition}")
                        continue
                    
                    name = condition["name"]
                    comparison = condition.get("comparison", "=")
                    value = condition.get("value")
                    
                    if value is None:
                        print(f"⚠️ Condition sans valeur ignorée: {name}")
                        continue
                    
                    # Vérification de l'appartenance aux colonnes
                    if name in self.inputsnames:
                        inputs_cond.append([name, comparison, value])
                    elif name in self.indicatorsnames:
                        indic_cond.append([name, comparison, value])
                    else:
                        print(f"⚠️ Colonne '{name}' introuvable dans les tables")
                        
                else :
                # except Exception as e:
                    print(f"⚠️ Erreur traitement condition {condition}: {str(e)}")
                    continue
            
            # Récupération des IDs avec gestion d'erreurs
            ids_inputs = []
            ids_indic = []
            
            if True :
            # try:
                if inputs_cond:
                    ids_inputs,supp_ids_input = DBinp.get_id_where(inputs_cond,supp_col=[simplify(x) for x in L_identifiants]) or []
                else:
                    # Si aucune condition sur inputs, récupérer tous les IDs
                    ids_inputs,supp_ids_input = DBinp.get_id_where([],supp_col=[simplify(x) for x in L_identifiants]) or []
            else :
            # except Exception as e:
                print(f"❌ Erreur récupération IDs inputs: {str(e)}")
                ids_inputs = []
            
            if True :
            # try:
                if indic_cond:
                    ids_indic= DBindic.get_id_where(indic_cond) or []
                else:
                    # Si aucune condition sur indicators, récupérer tous les IDs
                    ids_indic = ids_inputs
            else :
            # except Exception as e:
                print(f"❌ Erreur récupération IDs indicators: {str(e)}")
                ids_indic = ids_inputs
            # Correction stricte : suppression uniquement si le triplet sans '_POT' est à la même ligne.
            # Un identifiant absent (NULL en base, ex. ligne importée sans "Id Section")
            # n'est pas un potentiel : on ne l'interroge pas avec .endswith(), sinon
            # tout l'appel plante (AttributeError sur None) et l'export des clés d'accès
            # renvoie une erreur 500 dès qu'une seule ligne du groupe est incomplète.
            def _is_pot(value):
                return isinstance(value, str) and value.endswith('_POT')

            inpn = len(supp_ids_input[0]) if supp_ids_input else 0
            for _j_ in range(inpn):
                removed=0
                j = inpn - _j_ - 1
                is_pot_triplet = all(_is_pot(supp_ids_input[i][j]) for i in range(len(L_identifiants)))
                if is_pot_triplet:
                    # Vérifier que le triplet sans '_POT' existe à la même position (ligne) dans toutes les colonnes
                    for j2 in range(inpn-removed) :
                        if all(len(supp_ids_input[i])>j2 for i in range(len(L_identifiants))) and j2!=j :
                            if all(supp_ids_input[i][j2]==supp_ids_input[i][j][:-4] for i in range(len(L_identifiants))) :
                                del ids_inputs[j]
                                removed+=1
                                for i in range(len(L_identifiants)):
                                    del supp_ids_input[i][j]
                                break
            # Calcul de l'intersection pour garantir la cohérence
            if True :
            # try:
                if ids_inputs and ids_indic:
                    # Intersection des deux listes
                    for one_id in ids_inputs:
                        if one_id in ids_indic:
                            self.Lids.append(one_id)
                elif ids_inputs and not indic_cond:
                    # Seulement des conditions sur inputs, mais vérifier l'existence dans indicators
                    for one_id in ids_inputs:
                        try:
                            indic_rows = DBindic.get_rows_from_attr("id", one_id)
                            if indic_rows:
                                self.Lids.append(one_id)
                        except Exception as e:
                            print(f"⚠️ Erreur vérification ID {one_id} dans indicators: {str(e)}")
                            continue
                elif ids_indic and not inputs_cond:
                    # Seulement des conditions sur indicators, mais vérifier l'existence dans inputs
                    for one_id in ids_indic:
                        try:
                            input_rows = DBinp.get_rows_from_attr("id", one_id)
                            if input_rows:
                                self.Lids.append(one_id)
                        except Exception as e:
                            print(f"⚠️ Erreur vérification ID {one_id} dans inputs: {str(e)}")
                            continue
                
                # Suppression des doublons et tri
                self.Lids = sorted(list(set(self.Lids)))
                
            else :
            # except Exception as e:
                print(f"❌ Erreur lors du calcul de l'intersection: {str(e)}")
                self.Lids = []
            
            return self.Lids
            
        else :
        # except Exception as e:
            print(f"❌ Erreur critique dans getIdsWhere: {str(e)}")
            self.Lids = []
            return self.Lids 
    def getRowWhere(self, conditions, names):
        """
        Récupère les lignes complètes correspondant aux conditions avec colonnes spécifiques
        
        Args:
            conditions: Liste des conditions de filtrage
            names: Liste des noms de colonnes à récupérer
            
        Returns:
            list: Liste des lignes avec les valeurs demandées
        """
        try:
            # Validation des paramètres d'entrée
            if not isinstance(conditions, list):
                print("⚠️ Les conditions doivent être une liste")
                return []
                
            if not isinstance(names, list) or not names:
                print("⚠️ La liste des noms de colonnes est invalide ou vide")
                return []
            
            # Récupération des IDs avec gestion d'erreurs intégrée
            ids_list = self.getIdsWhere(conditions)
            
            if not ids_list:
                print(f"ℹ️ Aucun ID trouvé pour les conditions: {conditions}")
                return []
            
            rows = []
            successful_rows = 0
            failed_rows = 0
            
            # Traitement de chaque ID avec gestion d'erreurs
            for one_id in ids_list:
                try:
                    values = self.getValueForId(one_id, names)
                    if values is not None:
                        rows.append(values)
                        successful_rows += 1
                    else:
                        print(f"⚠️ Valeurs nulles récupérées pour l'ID {one_id}")
                        failed_rows += 1
                except Exception as e:
                    print(f"❌ Erreur récupération valeurs pour ID {one_id}: {str(e)}")
                    failed_rows += 1
                    continue
            
            # Rapport de récupération
            if successful_rows > 0:
                print(f"✅ {successful_rows} lignes récupérées avec succès")
            if failed_rows > 0:
                print(f"⚠️ {failed_rows} lignes ont échoué")
            
            return rows
            
        except Exception as e:
            print(f"❌ Erreur critique dans getRowWhere: {str(e)}")
            return []

            
    
        
        