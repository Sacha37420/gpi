from django.urls import path

from drf_yasg.utils import swagger_auto_schema

# =============================================================================
# IMPORTS CENTRALISÉS PAR DOMAINES FONCTIONNELS
# =============================================================================

# Import depuis les modules organisés dans leurs dossiers respectifs
from .v1.endpoints.groups.group_add import add_or_replace_group
from .v1.endpoints.groups.group_get_list import get_all_groups
from .v1.endpoints.groups.group_remove import remove_group
from .v1.endpoints.groups.group_get_idtemplate import get_group_id_template
from .v1.endpoints.groups.group_set_idtemplate import set_group_id_template
from .v1.endpoints.groups.group_get_globaltemplate import get_group_global_template
from .v1.endpoints.groups.group_set_globaltemplate import set_group_global_template
from .v1.endpoints.groups.group_get_maptemplate import get_group_map_template
from .v1.endpoints.groups.group_set_maptemplate import set_group_map_template
from .v1.endpoints.groups.group_get_rapporttemplate import get_group_rapport_template
from .v1.endpoints.groups.group_set_rapporttemplate import set_group_rapport_template
from .v1.endpoints.groups.group_get_masquage import get_group_masquage
from .v1.endpoints.groups.group_set_masquage import set_group_masquage
from .v1.endpoints.groups.group_get_formtemplate import get_group_formtemplate
from .v1.endpoints.groups.group_set_formtemplate import set_group_formtemplate
from .v1.endpoints.buildings.bat_add_xlsx import add_bat_from_excel
from .v1.endpoints.buildings.bat_list import get_batiment_ids
from .v1.endpoints.buildings.bat_remove import remove_batiment
from .v1.endpoints.buildings.bat_set_position import set_building_position
from .v1.endpoints.buildings.api_rnb_unit import get_batiments_rnb_unit
from .v1.endpoints.buildings.api_dpe_tertiaire import get_batiment_dpe_tertiaire_unit
from .v1.endpoints.buildings.api_bdnb_unit import get_batiment_bdnb_unit
from .v1.endpoints.buildings.api_adresse_unit import get_batiment_adresse_unit
from .v1.endpoints.calculations.calculation_add import upload_excel
from .v1.endpoints.calculations.calculation_calculate import calculate
from .v1.endpoints.calculations.calculation_errors_get import calculation_errors_get
from .v1.endpoints.calculations.calculation_export import export_excel
from .v1.endpoints.calculations.calculation_formula_get import calculation_formula_list, calculation_formula_get
from .v1.endpoints.calculations.calculation_formula_values import calculation_formula_values
from .v1.endpoints.calculations.calculation_conseils_get import calculation_conseils_get
from .v1.endpoints.calculations.calculation_conseil_regle import (
    conseil_champs, conseil_regle_compiler, conseil_regle_lire, conseil_regle_publier,
)
from .v1.endpoints.calculations.kind_get_list import get_all_kinds
from .v1.endpoints.calculations.kind_delete import kind_delete
from .v1.endpoints.values.value_getrow import get_values_post
from .v1.endpoints.values.value_datas_get import get_value_datas
from .v1.endpoints.values.value_datas_get_public import get_value_datas_public
from .v1.endpoints.values.value_building_values_public import get_building_values_public
from .v1.endpoints.values.value_set_public import set_value_public
from .v1.endpoints.values.value_set import set_value
from .v1.endpoints.values.value_resume import get_all_values_resume_post
from .v1.endpoints.maps.map_getvalue import get_attribute_value
from .v1.endpoints.maps.map_add import upload_geojson
from .v1.endpoints.maps.map_get import export_box_features
from .v1.endpoints.maps.map_list import list_maps
from .v1.endpoints.maps.map_delete import delete_map
from .v1.endpoints.maps.map_finalize import finalize_geojson
from .v1.endpoints.maps.map_profil import get_map_profile
from .v1.endpoints.maps.map_regles_defaut import map_regles_defaut
from .v1.endpoints.maps.map_donnees import map_donnees_catalogue, map_donnees_defaut
from .v1.endpoints.maps.map_wfs import wfs_ajouter, wfs_capacites
from .v1.endpoints.files.xlsx_get_sheet_names import get_sheet_names
from .v1.endpoints.files.table_export_sql import export_table_as_flyway_sql
from .v1.endpoints.real_performances.rp_import_prepare import rp_import_prepare
from .v1.endpoints.real_performances.rp_import_process import rp_import_process
from .v1.endpoints.real_performances.rp_import_cleanup import rp_import_cleanup
from .v1.endpoints.real_performances.rp_import_sessions_get import rp_import_sessions_get
from .v1.endpoints.real_performances.rp_import_sites_get import rp_import_sites_get
from .v1.endpoints.real_performances.rp_meters_get import rp_meters_get
from .v1.endpoints.real_performances.rp_readings_get import rp_readings_get
from .v1.endpoints.real_performances.rp_quality_check import rp_quality_check
from .v1.endpoints.real_performances.rp_quality_results_get import rp_quality_results_get
from .v1.endpoints.real_performances.rp_analysis_config_get import rp_analysis_config_get
from .v1.endpoints.real_performances.rp_analysis_run import rp_analysis_run
from .v1.endpoints.real_performances.rp_analysis_results_get import rp_analysis_results_get
from .v1.endpoints.real_performances.rp_analysis_model_save import rp_analysis_model_save
from .v1.endpoints.real_performances.rp_degree_hours import rp_degree_hours
from .v1.endpoints.real_performances.rp_analysis_model_delete import rp_analysis_model_delete
from .v1.endpoints.real_performances.rp_climate_monthly_set import rp_climate_monthly_set
from .v1.endpoints.real_performances.rp_weather import rp_weather_get, rp_weather_config_set, rp_weather_apply
from .v1.endpoints.thermal_balance.tb_sites_get import tb_sites_get
from .v1.endpoints.thermal_balance.tb_site_results_get import tb_site_results_get
from .v1.endpoints.transversalite import transversalite_catalogue_get, transversalite_projeter
from .v1.endpoints.thermal_balance.tb_study_open import tb_study_open
from .v1.endpoints.thermal_balance.tb_environment_generate import tb_environment_generate
from .v1.endpoints.thermal_balance.tb_environment_get import tb_environment_get
from .v1.endpoints.thermal_balance.tb_environment_objects import tb_environment_objects
from .v1.endpoints.thermal_balance.tb_orthophoto import tb_orthophoto
from .v1.endpoints.thermal_balance.tb_building_select import tb_building_select
from .v1.endpoints.thermal_balance.tb_job_get import tb_job_get
from .v1.endpoints.thermal_balance.tb_wall_models_get import tb_wall_models_get
from .v1.endpoints.thermal_balance.tb_solar_protections_get import tb_solar_protections_get
from .v1.endpoints.thermal_balance.tb_building_get import tb_building_get
from .v1.endpoints.thermal_balance.tb_building_configure import tb_building_configure
from .v1.endpoints.thermal_balance.tb_building_thin_part import tb_building_thin_part
from .v1.endpoints.thermal_balance.tb_weather_fetch import tb_weather_fetch
from .v1.endpoints.thermal_balance.tb_weather_get import tb_weather_get
from .v1.endpoints.thermal_balance.tb_setpoints_set import tb_setpoints_set
from .v1.endpoints.thermal_balance.tb_run import tb_run
from .v1.endpoints.thermal_balance.tb_results_get import tb_results_get
from .v1.endpoints.thermal_balance.tb_parc_get import tb_parc_get
from .v1.endpoints.thermal_balance.tb_parc_config_set import tb_parc_config_set
from .v1.endpoints.thermal_balance.tb_parc_run import tb_parc_run
from .v1.endpoints.thermal_balance.tb_parc_stop import tb_parc_stop
from .v1.endpoints.thermal_balance.tb_parc_run_get import tb_parc_run_get
from .v1.endpoints.thermal_balance.tb_settings_get import tb_settings_get
from .v1.endpoints.thermal_balance.tb_settings_set import tb_settings_set
from .v1.endpoints.buildings.bat_process_all import bat_process_all
from .v1.endpoints.buildings.bat_process_entity import bat_process_entity
from .v1.endpoints.buildings.bat_cleanup_import import bat_cleanup_import
from .v1.endpoints.buildings.bat_prepare_import import bat_prepare_import
from .v1.endpoints.buildings.bat_list_user_imports import bat_list_user_imports
from .v1.endpoints.buildings.bat_list_import_rows import bat_list_import_rows
from .v1.endpoints.buildings.bat_remove_entity import bat_remove_entity
from .v1.endpoints.buildings.bat_access_create_api_key import generate_access_keys
from .v1.endpoints.buildings.bat_access_validate_key import validate_access_key
from .v1.endpoints.files.admin_delete_tables_by_prefix import admin_delete_tables_by_prefix
from .v1.endpoints.statistics.stats_get_data import get_stats_data
from .v1.endpoints.statistics.stats_get_distrib import get_distrib_data
from .v1.endpoints.statistics.parc_instantane import parc_instantane
from .v1.endpoints.display.fiche_modules_get import fiche_modules_get
from .v1.endpoints.display.parc_modules_get import parc_modules_get
from .v1.endpoints.albert.albert_status import albert_status
from .v1.endpoints.albert.albert_user_key import albert_user_key
from .v1.endpoints.enrichment.enrichment_run import enrichment_run
from .v1.endpoints.albert.albert_pdf_process import process_albert_pdf
from .v1.endpoints.albert.albert_chunked_upload import (
    init_upload as albert_init_upload,
    upload_chunk as albert_upload_chunk,
    complete_upload as albert_complete_upload,
)
from .v1.endpoints.albert.albert_document_bench import albert_document_bench
from .v1.endpoints.albert.albert_import_report import albert_import_report
from .v1.endpoints.albert.albert_calculation_errors_explain import explain_calculation_errors
from .v1.endpoints.albert.albert_import_errors_explain import explain_import_errors
from .v1.endpoints.albert.albert_template_propose import propose_template
from .v1.endpoints.albert.albert_parc_mapping_propose import propose_parc_mapping
from .v1.endpoints.agents.agent_catalogue import agent_catalogue
from .v1.endpoints.agents.agent_message import agent_message
from .v1.endpoints.agents.agent_appliquer import agent_appliquer

from .v1.endpoints.async_dispatch.dispatch_view import async_dispatch
from .v1.endpoints.async_dispatch.dispatch_file_view import async_dispatch_file
from .v1.endpoints.async_dispatch.status_view import async_status
from .v1.endpoints.async_dispatch.tasks_view import async_tasks_list
from .v1.endpoints.async_dispatch.dispatch_status_view import async_dispatch_status

# =============================================================================
# URL PATTERNS ORGANISÉS PAR DOMAINES FONCTIONNELS
# =============================================================================




urlpatterns = [
    # =============================================================================
    # GROUPS MANAGEMENT ENDPOINTS
    # =============================================================================
    path('v1/groupadd', add_or_replace_group, name="Ajout ou modification d'un groupe"),
    path('v1/grouplist', get_all_groups, name="Liste les groupes"),
    path('v1/groupremove', remove_group, name="Suppression d'un groupe"),
    path('v1/groupgetidtemplate', get_group_id_template, name="Récupère le template de carte d'identité d'un groupe"),
    path('v1/groupsetidtemplate', set_group_id_template, name="Modifie le template de carte d'identité d'un groupe"),
    path('v1/groupgetglobaltemplate', get_group_global_template, name="Récupère le template de tableau de bord d'un groupe"),
    path('v1/groupsetglobaltemplate', set_group_global_template, name="Modifie le template de tableau de bord d'un groupe"),
    path('v1/groupgetmaptemplate', get_group_map_template, name="Récupère le template de page carte géographique d'un groupe"),
    path('v1/groupsetmaptemplate', set_group_map_template, name="Modifie le template de page carte géographique d'un groupe (sommaire des fonds, bulles, déplacement)"),
    # Le plan de rapport de parc : une liste ordonnée de sections qui CITENT les
    # éléments du tableau de bord par identifiant, et des textes dont les
    # chiffres ne viennent que de placeholders d'un vocabulaire fermé. Lecture
    # ouverte aux membres comme le tableau de bord, écriture ADMIN.
    path('v1/groupgetrapporttemplate', get_group_rapport_template, name="Récupère le plan de rapport de parc d'un groupe"),
    path('v1/groupsetrapporttemplate', set_group_rapport_template, name="Modifie le plan de rapport de parc d'un groupe"),
    path('v1/groupgetmasquage', get_group_masquage, name="Réglage de masquage des champs par origine de leur valeur, et réglage effectif"),
    path('v1/groupsetmasquage', set_group_masquage, name="Modifie le masquage des champs par origine — visible, lecture seule ou caché (ADMIN)"),
    path('v1/groupgetformtemplate', get_group_formtemplate, name="Organisation des formulaires de saisie du groupe : sections, sous-sections et champs (null : automatique)"),
    path('v1/groupsetformtemplate', set_group_formtemplate, name="Modifie l'organisation des formulaires de saisie du groupe (ADMIN)"),
    
    # =============================================================================
    # BUILDINGS (BAT) MANAGEMENT ENDPOINTS
    # =============================================================================
    path('v1/bataddxlsx', add_bat_from_excel, name="Ajout ou modification d'un bâtiment dans un groupe"),
    path('v1/batlist', get_batiment_ids, name="Liste les identifiants des bâtiments d'un groupe"),
    path('v1/buildings/remove_bat', remove_batiment, name="Supprime un bâtiment"),
    path('v1/batrnbfromsite', get_batiments_rnb_unit, name="Récupère tout les bâtiments d'un site via l'API RNB"),
    path('v1/buildings/get_batiment_dpe_tertiaire_unit', get_batiment_dpe_tertiaire_unit, name="Récupère les données DPE tertiaire d'un bâtiment via l'API DPE Tertiaire"),
    path('v1/buildings/get_batiment_bdnb_unit', get_batiment_bdnb_unit, name="Récupère les données BDNB d'un bâtiment via l'API BDNB"),
    path('v1/buildings/get_batiment_adresse_unit', get_batiment_adresse_unit, name="Récupère l'adresse d'un bâtiment via l'API Adresse"),
    path('v1/batprocessall', bat_process_all, name="Traitement de toutes les données d'import de bâtiments pour une session"),
    path('v1/batprocessentity', bat_process_entity, name="Traitement d'une ligne spécifique depuis les données temporaires et l'ajoute aux tables finales"),
    path('v1/batprepareimport', bat_prepare_import, name="Prépare l import de données de bâtiments en stockant temporairement les données"),
    path('v1/batcleanupimport', bat_cleanup_import, name="Nettoie   les données temporaires d'une session d'import de bâtiments"),
    path('v1/batlistuserimports', bat_list_user_imports, name="Liste les imports de bâtiments créés par l'utilisateur"),
    path('v1/batlistimportrows', bat_list_import_rows, name="Liste les lignes d'un import de bâtiments spécifique"),
    path('v1/batremoveentity', bat_remove_entity, name="Supprime une ligne spécifique des données temporaires d'import"),
    path('v1/batsetposition', set_building_position, name="Déplace un bâtiment sur la carte — réel et potentiel écrits dans la même transaction, provenance manuelle"),
    path('v1/batgenerateaccesskeys', generate_access_keys, name="Génère des clés d'accès pour tous les bâtiments d'un groupe"),
    path('v1/batvalidateaccesskey', validate_access_key, name="Valide une clé d'accès et retourne les informations associées"),
    
    # =============================================================================
    # CALCULATIONS MANAGEMENT ENDPOINTS
    # =============================================================================
    path('v1/calculationadd', upload_excel, name="Ajout d'une méthode de calcul"),
    path('v1/calculationcalculate', calculate, name="Calcul des indicateurs pour un bâtiment"),
    path('v1/calculationerrors', calculation_errors_get, name="Erreurs du dernier calcul et inputs suspects"),
    path('v1/calculationexport', export_excel, name="Export Excel des données calculées"),
    path('v1/calculationformulalist', calculation_formula_list, name="Liste les indicateurs d'un kind (visualiseur de formules)"),
    path('v1/calculationformula', calculation_formula_get, name="Arbre résolu de la formule d'un indicateur"),
    path('v1/calculationformulavalues', calculation_formula_values, name="Valeurs d'un bâtiment sous une formule, avec leur nature"),
    path('v1/calculationconseils', calculation_conseils_get, name="Inventaire des fiches de conseil d'un kind"),
    path('v1/conseilchamps', conseil_champs, name="Champs citables dans une règle de conseil"),
    path('v1/conseilreglecompiler', conseil_regle_compiler, name="Compile une règle de conseil, sans rien écrire"),
    path('v1/conseilreglelire', conseil_regle_lire, name="Lit une règle de conseil existante"),
    path('v1/conseilreglepublier', conseil_regle_publier, name="Publie une règle de conseil, motif obligatoire"),
    path('v1/kindlist', get_all_kinds, name="Liste les types de calculs disponibles"),
    path('v1/kinddelete', kind_delete, name="Aperçu (GET) ou suppression définitive (DELETE) d'un kind"),

    # =============================================================================
    # VALUES MANAGEMENT ENDPOINTS
    # =============================================================================
    path('v1/valuegetrow', get_values_post, name="Récupère les valeurs de plusieurs paramètres pour un bâtiment"),
    path('v1/valuedatas', get_value_datas, name="Récupère les informations sur les données récupérées ou calculées"),
    path('v1/valueset', set_value, name="Définit la valeur d'un paramètre pour un bâtiment"),
    path('v1/valueresume', get_all_values_resume_post, name="Récupère des informations sur les distributions de valeurs pour plusieurs paramètres et tout les bâtiments"),
    
    # =============================================================================
    # MAPS & GEOJSON MANAGEMENT ENDPOINTS
    # =============================================================================
    path('v1/mapgetvalue', get_attribute_value, name="Récupère la valeur d'un attribut pour une position donnée"),
    path('v1/mapadd', upload_geojson, name="Ajout ou modification d'une carte GeoJSON"),
    path('v1/mapget', export_box_features, name="Récupère les features d'une carte dans une zone donnée"),
    path('v1/maplist', list_maps, name="Liste des cartes disponibles"),
    path('v1/mapdelete', delete_map, name="Supprime une carte GeoJSON, ou un seul de ses lots (Admin)"),
    path('v1/mapfinalize', finalize_geojson, name="Clôt l'import d'un lot — remplace l'ancienne version ou annule (Admin)"),
    path('v1/mapprofil', get_map_profile, name="Profil des attributs d'une carte"),
    path('v1/mapreglesdefaut', map_regles_defaut, name="Règles cartographiques par défaut, communes à tous les groupes"),
    path('v1/mapdonneescatalogue', map_donnees_catalogue, name="Entrées et indicateurs de chaque méthode d'un groupe, pour la page carte"),
    path('v1/mapdonneesdefaut', map_donnees_defaut, name="Données affichées sur les bâtiments par défaut, communes à tous les groupes"),
    path('v1/wfscapacites', wfs_capacites, name="Couches publiées par un service WFS (Admin)"),
    path('v1/wfsajout', wfs_ajouter, name="Ajoute des couches WFS aux fonds de la page carte (Admin)"),
    
    # =============================================================================
    # FILE & EXCEL MANAGEMENT ENDPOINTS
    # =============================================================================
    path('v1/getsheetnames', get_sheet_names, name="Récupérer la liste de feuilles excel"),
    path('v1/exporttablesql', export_table_as_flyway_sql, name="Exporter une table en fichier SQL Flyway (Admin)"),
    path('v1/admin/delete-tables-by-prefix', admin_delete_tables_by_prefix, name="Supprime toutes les tables du schéma pyabcd commençant par un préfixe (Admin)"),

    # =============================================================================
    # STATISTICS ENDPOINTS
    # =============================================================================
    path('v1/statsgetdata',   get_stats_data,   name="Calcule les statistiques descriptives pour un groupe et ses paramètres numériques"),
    path('v1/statsgetdistrib', get_distrib_data, name="Calcule les distributions en bins pour un groupe et ses paramètres numériques"),
    # Le chemin du RAPPORT : un appel, une réponse, une date. Les deux endpoints
    # ci-dessus servent la page interactive et découpent les catégories à
    # 1,5 / 2,5 / 3,5 ; celui-ci honore les seuils et le sens déclarés par
    # chaque méthode, rend la complétude par indicateur, et croise les
    # indicateurs finaux pour en tirer des familles de profils et un classement.
    path('v1/parcinstantane', parc_instantane, name="Instantané de parc : populations, chapitres par méthode, croisement et classement"),

    # =============================================================================
    # AFFICHAGE — BLOCS DE MODULE
    # Lecture des résultats des modules métier à travers les seuls affichages
    # que l'administrateur du groupe a posés : le template EST l'autorisation
    # (voir v1/display/capacites.py). Aucun rôle exigé, aucun nom de bloc reçu.
    # =============================================================================
    path('v1/fichemodulesget', fiche_modules_get, name="Blocs de module de la carte d'identité d'un bâtiment"),
    path('v1/parcmodulesget', parc_modules_get, name="Blocs de module du tableau de bord du parc (filtre final)"),

    # =============================================================================
    # ALBERT (API d'inférence de la DINUM) — couche d'appel dans api/v1/albert/,
    # socle d'extraction documentaire dans api/v1/documents/.
    #
    # Remplace la famille `mistral` (v1/mistralpdfprocess, v1/mistralpdfupload/*),
    # retirée : clé institutionnelle côté serveur au lieu d'une clé saisie par
    # l'utilisateur, valeurs prouvées par citation avant d'être proposées, et
    # découpage des documents qui parlent de plusieurs bâtiments.
    # =============================================================================
    path('v1/albertstatus', albert_status, name="État de l'intégration Albert et catalogue des modèles visibles par la clé"),
    path('v1/albertuserkey', albert_user_key, name="Clé d'API Albert personnelle — est-elle permise, et vérification sans conservation"),
    path('v1/enrichmentrun', enrichment_run, name="Lance un parcours d'enrichissement du parc (parc défini ou sites seuls), fiabilités d'appariement tracées"),
    path('v1/albertdocumentprocess', process_albert_pdf, name="OCRise un document par Albert, le découpe par enregistrement et en extrait les valeurs prouvées par citation"),
    path('v1/albertdocumentupload/init', albert_init_upload, name="Ouvre une session de dépôt fragmenté d'un document pour Albert"),
    path('v1/albertdocumentupload/chunk', albert_upload_chunk, name="Dépose un fragment du document pour Albert"),
    path('v1/albertdocumentupload/complete', albert_complete_upload, name="Réassemble le document et lance l'extraction Albert"),
    path('v1/albertimportreport', albert_import_report, name="Rapport de remplissage et de fiabilité d'un import documentaire"),
    path('v1/albertdocumentbench', albert_document_bench, name="Compare plusieurs modèles sur un même document — incohérences et taux de remplissage par donnée d'entrée et par enregistrement"),
    path('v1/albertcalculationerrorsexplain', explain_calculation_errors, name="Explique les erreurs du dernier calcul d'un bâtiment et ordonne les champs à corriger"),
    path('v1/albertimporterrorsexplain', explain_import_errors, name="Groupe par cause un lot d'erreurs d'import et dit par où commencer"),
    path('v1/alberttemplatepropose', propose_template, name="Propose un template d'affichage modifié selon une demande en français, vérifié par le gardien, sans rien enregistrer"),
    path('v1/albertparcmappingpropose', propose_parc_mapping, name="Propose le mappage d'orchestration du parc d'un groupe, vérifié par la validation de l'enregistrement, sans rien enregistrer"),

    # =============================================================================
    # AGENTS LATÉRAUX — panneau d'assistant des pages de paramétrage et d'import.
    # Ils lisent et proposent ; seul `agentappliquer` écrit, sur validation humaine.
    # =============================================================================
    path('v1/agentcatalogue', agent_catalogue, name="Agents disponibles sur une page, avec la clé et les modèles Albert de l'utilisateur"),
    path('v1/agentmessage', agent_message, name="Envoie un message à un agent, qui répond par écrit et rend ses propositions sans rien enregistrer"),
    path('v1/agentappliquer', agent_appliquer, name="Écrit dans le parc les sites et bâtiments proposés par un agent et validés par l'utilisateur"),

    # =============================================================================
    # REAL PERFORMANCES ENDPOINTS
    # =============================================================================
    path('v1/realperformancesimportprepare', rp_import_prepare, name="Prépare l'import de données capteurs (étape 1)"),
    path('v1/realperformancesimportprocess', rp_import_process, name="Traite une entité de l'import capteurs (étape 2)"),
    path('v1/realperformancesimportcleanup', rp_import_cleanup, name="Nettoie la session d'import capteurs (étape 3)"),
    path('v1/realperformancesimportsessioncancel', rp_import_cleanup, name="Annule une session d'import capteurs"),
    path('v1/realperformancesimportsessionsget', rp_import_sessions_get, name="Liste les sessions d'import actives"),
    path('v1/realperformancesimportsitesget', rp_import_sites_get, name="Liste les id_site existants pour le mode un-fichier-par-site"),
    path('v1/realperformancemetersget', rp_meters_get, name="Liste les compteurs d'un groupe"),
    path('v1/realperformancereadingsget', rp_readings_get, name="Récupère les relevés d'un compteur"),
    path('v1/realperformancequalitycheck', rp_quality_check, name="Lance le contrôle qualité sur la période"),
    path('v1/realperformancequalityresultsget', rp_quality_results_get, name="Récupère les résultats de contrôle qualité"),
    path('v1/realperformanceanalysisconfigget', rp_analysis_config_get, name="Années qualifiées et fluides disponibles pour l'analyse"),
    path('v1/realperformanceanalysisrun', rp_analysis_run, name="Lance l'analyse performance (régressions + gains)"),
    path('v1/realperformanceanalysisresultsget', rp_analysis_results_get, name="Récupère les résultats d'analyse performance"),
    path('v1/realperformanceanalysismodelsave', rp_analysis_model_save, name="Enregistre un modèle d'analyse manuel"),
    path('v1/realperformancedegreehoursrun', rp_degree_hours, name="Calcule les degrés heures réglementaires"),
    path('v1/realperformanceanalysismodeldelete', rp_analysis_model_delete, name="Supprime un modèle d'analyse manuel (retour en automatique)"),
    path('v1/realperformanceclimatemonthlyset', rp_climate_monthly_set, name="Modifie les DJU/DJF mensuels d'un bâtiment"),
    path('v1/realperformanceweatherget', rp_weather_get, name="Météo — bâtiments, position, bases DJU/DJF, couverture"),
    path('v1/realperformanceweatherconfigset', rp_weather_config_set, name="Météo — bases DJU/DJF d'un bâtiment"),
    path('v1/realperformanceweatherapply', rp_weather_apply, name="Météo — calcule et remplace les DJU/DJF depuis Open-Meteo"),

    # =============================================================================
    # THERMAL BALANCE ENDPOINTS (module « Bilan thermique », to_do_bilan_thermique.md § 4.1)
    # =============================================================================
    path('v1/thermalbalancesitesget', tb_sites_get, name="Sites et bâtiments d'un groupe, avec point moyen et étude existante"),
    path('v1/thermalbalancestudyopen', tb_study_open, name="Ouvre ou crée l'étude d'un couple site + bâtiment, et la resynchronise"),
    path('v1/thermalbalanceenvironmentgenerate', tb_environment_generate, name="Lance la génération de l'environnement 3D d'une étude"),
    path('v1/thermalbalanceenvironmentget', tb_environment_get, name="Scène 3D d'une étude, sélection proposée et bâtiment retenu"),
    path('v1/thermalbalanceenvironmentobjects', tb_environment_objects, name="Retire ou restaure des obstacles de l'environnement"),
    path('v1/thermalbalanceorthophoto', tb_orthophoto, name="Orthophoto IGN de l'emprise d'un environnement"),
    path('v1/thermalbalancebuildingselect', tb_building_select, name="Valide les objets qui forment le bâtiment étudié"),
    path('v1/thermalbalancejobget', tb_job_get, name="État d'une tâche du module Bilan thermique"),
    path('v1/thermalbalancewallmodelsget', tb_wall_models_get, name="Catalogue des parois et vitrages du Bilan thermique"),
    path('v1/thermalbalancesolarprotectionsget', tb_solar_protections_get, name="Gabarit de saisie des protections solaires du Bilan thermique"),
    path('v1/thermalbalancebuildingget', tb_building_get, name="Bâtiment étudié, paramètres, enveloppe configurée et compte rendu"),
    path('v1/thermalbalancebuildingconfigure', tb_building_configure, name="Configure vitrages, parois, ventilation et capacité du bâtiment étudié"),
    path('v1/thermalbalancebuildingthinpart', tb_building_thin_part, name="Rend une partie classée appendice au volume chauffé, ou l'y reclasse"),
    path('v1/thermalbalanceweatherfetch', tb_weather_fetch, name="Lance la récupération de la météo horaire d'une étude"),
    path('v1/thermalbalanceweatherget', tb_weather_get, name="Météo d'une étude, résumé, températures journalières et consignes"),
    path('v1/thermalbalancesetpointsset', tb_setpoints_set, name="Enregistre les consignes de chaud et de froid d'une étude"),
    path('v1/thermalbalancerun', tb_run, name="Lance le calcul du bilan thermique d'une étude (ombrage, passes A et B)"),
    path('v1/thermalbalanceresultsget', tb_results_get, name="Derniers résultats d'une étude, prérequis du calcul et dernière tâche"),
    path('v1/thermalbalancesiteresultsget', tb_site_results_get, name="Carte des flux d'un site, ses bâtiments étudiés dans un repère commun, une seule légende"),
    path('v1/thermalbalanceparcget', tb_parc_get, name="Orchestration du parc — configuration, inputs, études et dernier passage"),
    path('v1/thermalbalanceparcconfigset', tb_parc_config_set, name="Enregistre la configuration d'orchestration du parc d'un groupe"),
    path('v1/thermalbalanceparcrun', tb_parc_run, name="Lance le pipeline du bilan thermique sur tous les bâtiments d'un groupe"),
    path('v1/thermalbalanceparcstop', tb_parc_stop, name="Demande l'arrêt du passage de pipeline en cours sur un groupe"),
    path('v1/thermalbalanceparcrunget', tb_parc_run_get, name="État et rapport d'un passage de pipeline du parc"),
    path('v1/thermalbalancesettingsget', tb_settings_get, name="Réglages du Bilan thermique — plafond de triangles et bornes"),
    path('v1/thermalbalancesettingsset', tb_settings_set, name="Modifie le plafond de triangles du Bilan thermique (ADMIN)"),
    path('v1/transversalitecatalogueget', transversalite_catalogue_get, name="Noms réservés du Bilan thermique et des Performances réelles, par module"),
    path('v1/transversaliteprojeter', transversalite_projeter, name="Projette le Bilan thermique et les Performances réelles dans les colonnes réservées du parc"),

    # =============================================================================
    # ASYNC DISPATCH ENDPOINTS (thread en arrière-plan, pas de worker — voir local_executor.py)
    # =============================================================================
    path('v1/async/dispatch', async_dispatch, name="Soumet une requête à exécuter de façon asynchrone"),
    path('v1/async/dispatch_file', async_dispatch_file, name="Soumet une requête multipart (fichier) à exécuter de façon asynchrone"),
    path('v1/async/status/<str:task_id>', async_status, name="Récupère le statut d'une tâche asynchrone"),
    path('v1/async/tasks', async_tasks_list, name="Liste les tâches asynchrones de l'utilisateur courant"),
    path('v1/async/dispatch-status', async_dispatch_status, name="Indique si le dispatch asynchrone est actif"),

    # =============================================================================
    # PUBLIC API ENDPOINTS (ACCESS KEY BASED)
    # =============================================================================
    path('public-api/valuedatas', get_value_datas_public, name="Récupère les métadonnées des inputs/indicators via clé d'accès"),
    path('public-api/valuebuildingvalues', get_building_values_public, name="Récupère toutes les valeurs d'un bâtiment spécifique via clé d'accès"),
    path('public-api/valueset', set_value_public, name="Modifie la valeur d'un paramètre pour un bâtiment via clé d'accès"),
]

# Exemple d'ajout de tags sur les endpoints (à placer dans chaque fichier endpoint concerné)
# Pour chaque fonction, ajoute le décorateur avec le tag correspondant :

# --- Dans v1/endpoints/groups/group_add.py ---
# @swagger_auto_schema(tags=['Groupes'])
# def add_or_replace_group(request):
#     # ...
#     pass

# --- Dans v1/endpoints/buildings/bat_add_xlsx.py ---
# @swagger_auto_schema(tags=['Bâtiments'])
# def add_bat_from_excel(request):
#     # ...
#     pass

# --- Dans v1/endpoints/calculations/calculation_add.py ---
# @swagger_auto_schema(tags=['Calculs'])
# def upload_excel(request):
#     # ...
#     pass

# --- Dans v1/endpoints/maps/map_add.py ---
# @swagger_auto_schema(tags=['Cartes'])
# def upload_geojson(request):
#     # ...
#     pass

# --- Dans v1/endpoints/tasks/task_status.py ---
# @swagger_auto_schema(tags=['Tâches'])
# def get_task_status(request, task_id):
#     # ...
#     pass

# ...etc pour chaque domaine...

# Cela regroupera les endpoints dans Swagger par section (Groupes, Bâtiments, Calculs, Cartes, Tâches, etc.)
# Il faut placer le décorateur sur chaque fonction ou classe API concernée dans les fichiers endpoint, pas directement dans __init__.py.