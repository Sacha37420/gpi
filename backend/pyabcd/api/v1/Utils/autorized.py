from django.db import connection
from django.core.cache import cache
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


def current_email(request):
    """Email de l'utilisateur courant, robuste au type de request.user.

    En mode keycloak, request.user est l'objet fabriqué par
    CustomJWTAuthentication à partir des claims (méthode .get) ; en mode guest
    sans token, c'est un AnonymousUser, dont l'attribut .email est absent.
    """
    user = getattr(request, 'user', None)
    if user is None:
        return None
    if hasattr(user, 'get'):
        return user.get('email')
    return getattr(user, 'email', None)


class autorization :
    def __init__(self,request):
        if isinstance(request,str):
            self.email = request
        else :
            # Django User model has email as an attribute, not dictionary key
            self.email = getattr(request.user, 'email', None)
            self.bat_id = request.POST.get("bat_id") or request.GET.get('bat_id') or None
            self.group_id = request.POST.get("group_id") or request.GET.get('group_id') or None
            self.kind_id = request.POST.get("kind_id") or request.GET.get('kind_id') or None
    def autorised(self)->bool:
        if self.email in [None,""] :
            return False
        if self.bat_id :
            return self.bat(int(self.bat_id))
        if self.group_id :
            return self.group(int(self.group_id))
        if self.admin():
            return True
        return False
    def connected(self)->bool:
        return self.email not in [None,""]
    def bat(self,bat_id:int)->bool:
        if self.email in [None,""] :
            return False
        L_groups = []
        with connection.cursor() as cursor:
            cursor.execute("""SELECT group_id FROM pyabcd.bat WHERE id = %s""", [bat_id])
            group_id = cursor.fetchone()
        if group_id :
            group_id = group_id[0]
        return self.group(group_id)
    def group(self,group_id:int)->bool:
        if self.email in [None,""] :
            return False
        with connection.cursor() as cursor:
            cursor.execute("""SELECT emails FROM pyabcd.usergroup WHERE id = %s""", [group_id])
            group_emails = cursor.fetchone()
        if group_emails :
            group_emails=group_emails[0]
            return self.email in group_emails
        else : 
            return False
    def roles(self)->list:
        """Rôles applicatifs de l'utilisateur, lus dans users/profil/roles.

        Les rôles se cumulent : un utilisateur peut en porter plusieurs, et la
        liste renvoyée est leur union, triée et dédoublonnée. Les noms sont en
        MAJUSCULES, comme les seede la migration 0005.

        Les tables sont désignées sans schéma, comme dans cadriciel/auth/
        users_view.py : c'est le search_path (CADRICIEL_PG_DB_SCHEMA, cf
        settings.py) qui les résout. Les qualifier en dur avec « auth. » — ce
        que faisait le code mort remplacé ici — visait un schéma inexistant.

        Le résultat est mémorisé sur l'instance : admin() et autorised() sont
        appelés plusieurs fois dans une même requête, une seule lecture suffit.
        """
        if getattr(self, '_roles', None) is not None:
            return self._roles
        if self.email in [None,""] :
            self._roles = []
            return self._roles
        with connection.cursor() as cursor:
            # users.email n'est pas unique : la jointure réunit les rôles de
            # toutes les lignes portant cet email plutôt que d'en élire une.
            cursor.execute("""
                SELECT r.name
                FROM users u
                JOIN profil p ON p.utilisateur_id = u.id
                JOIN roles r ON r.id = p.role_id
                WHERE u.email = %s
            """, [self.email])
            self._roles = sorted({row[0] for row in cursor.fetchall() if row[0]})
        return self._roles

    def has_role(self,*names)->bool:
        """True si l'utilisateur porte au moins un des rôles demandés."""
        mes_roles = self.roles()
        return any(name in mes_roles for name in names)

    def analyste(self)->bool:
        """True si l'utilisateur peut analyser et exporter.

        Les rôles se cumulent, et la hiérarchie est encodée **ici et nulle part
        ailleurs** : un endpoint écrit ``if not A.gestionnaire()`` et n'a pas à
        savoir qu'ADMIN en fait partie. Répéter la liste des rôles à chaque
        garde, c'est garantir qu'un jour l'une d'elles en oubliera un.
        """
        return self.has_role("ANALYSTE", "GESTIONNAIRE", "ADMIN")

    def contributeur(self)->bool:
        """True si l'utilisateur peut saisir et collecter de la donnée.

        Saisie à l'unité : formulaire bâtiment, valeurs du tableau, collecte via
        API, import de relevés, lancement des calculs.
        """
        return self.has_role("CONTRIBUTEUR", "GESTIONNAIRE", "ADMIN")

    def gestionnaire(self)->bool:
        """True si l'utilisateur peut agir en masse et supprimer.

        Opérations sur tout le parc : imports de bâtiments, application d'une
        carte aux bâtiments, suppressions, clés d'accès.
        """
        return self.has_role("GESTIONNAIRE", "ADMIN")

    def admin(self)->bool:
        """True si l'utilisateur porte le rôle ADMIN.

        Jusqu'à la migration 0005, cette méthode renvoyait
        ``self.email.endswith("@cerema.fr")`` : tout agent du Cerema était
        administrateur, et les 25 lignes qui interrogeaient la base étaient
        placées après ce return, donc jamais exécutées. La qualité d'admin se
        lit désormais dans la table profil, et s'attribue depuis la page
        d'administration des rôles.
        """
        return self.has_role("ADMIN")


class AccessKeyAuth:
    """
    Classe pour gérer l'authentification par clé d'accès avec protection contre le brute force.
    
    Fonctionnalités :
    - Rate limiting configurable (tentatives par période)
    - Validation de clé avec vérification d'expiration
    - Auto-suppression des clés expirées
    - Retour des informations d'accès (group_id, triplet, etc.)
    """
    
    # Configuration rate limiting (modifiable selon besoins)
    MAX_ATTEMPTS = 10  # Nombre max de tentatives
    RATE_LIMIT_PERIOD = 300  # Période en secondes (5 minutes)
    LOCKOUT_DURATION = 900  # Durée de blocage en secondes (15 minutes)
    
    @staticmethod
    def _get_rate_limit_key(access_key, ip_address=None):
        """Génère une clé de cache unique pour le rate limiting."""
        if ip_address:
            return f"access_key_attempts_{access_key}_{ip_address}"
        return f"access_key_attempts_{access_key}"
    
    @staticmethod
    def _get_lockout_key(access_key, ip_address=None):
        """Génère une clé de cache pour le verrouillage."""
        if ip_address:
            return f"access_key_lockout_{access_key}_{ip_address}"
        return f"access_key_lockout_{access_key}"
    
    @staticmethod
    def check_rate_limit(access_key, ip_address=None):
        """
        Vérifie si la limite de tentatives n'est pas dépassée.
        
        Args:
            access_key (str): La clé d'accès tentée
            ip_address (str, optional): Adresse IP du client pour tracking additionnel
            
        Returns:
            tuple: (bool: autorisé, int: tentatives restantes, int: secondes avant déblocage)
        """
        # Vérifier si verrouillé
        lockout_key = AccessKeyAuth._get_lockout_key(access_key, ip_address)
        if cache.get(lockout_key):
            ttl = cache.ttl(lockout_key) or AccessKeyAuth.LOCKOUT_DURATION
            logger.warning(f"🔒 Clé verrouillée : {access_key[:8]}... (IP: {ip_address}) - {ttl}s restantes")
            return False, 0, ttl
        
        # Récupérer nombre de tentatives
        rate_key = AccessKeyAuth._get_rate_limit_key(access_key, ip_address)
        attempts = cache.get(rate_key, 0)
        
        remaining = AccessKeyAuth.MAX_ATTEMPTS - attempts
        
        if attempts >= AccessKeyAuth.MAX_ATTEMPTS:
            # Activer le verrouillage
            cache.set(lockout_key, True, AccessKeyAuth.LOCKOUT_DURATION)
            logger.error(f"🚫 Rate limit dépassé pour clé {access_key[:8]}... (IP: {ip_address}) - Verrouillage activé")
            return False, 0, AccessKeyAuth.LOCKOUT_DURATION
        
        return True, remaining, 0
    
    @staticmethod
    def record_attempt(access_key, ip_address=None, success=False):
        """
        Enregistre une tentative d'accès.
        
        Args:
            access_key (str): La clé d'accès
            ip_address (str, optional): Adresse IP du client
            success (bool): Si True, réinitialise le compteur. Si False, incrémente
        """
        rate_key = AccessKeyAuth._get_rate_limit_key(access_key, ip_address)
        
        if success:
            # Réinitialiser le compteur en cas de succès
            cache.delete(rate_key)
            lockout_key = AccessKeyAuth._get_lockout_key(access_key, ip_address)
            cache.delete(lockout_key)
            logger.info(f"✅ Authentification réussie pour clé {access_key[:8]}... - Compteurs réinitialisés")
        else:
            # Incrémenter le compteur d'échecs
            attempts = cache.get(rate_key, 0)
            cache.set(rate_key, attempts + 1, AccessKeyAuth.RATE_LIMIT_PERIOD)
            logger.warning(f"❌ Tentative infructueuse #{attempts + 1} pour clé {access_key[:8]}... (IP: {ip_address})")
    
    @staticmethod
    def validate_key(access_key):
        """
        Valide une clé d'accès et retourne les informations associées.
        Supprime automatiquement les clés expirées.
        
        Args:
            access_key (str): La clé d'accès à valider
            
        Returns:
            dict: Informations de la clé si valide, None sinon
            {
                'id': int,
                'access_key': str,
                'group_id': int,
                'id_site': str,
                'id_batiment': str,
                'id_section': str,
                'expiration_date': datetime,
                'created_at': datetime
            }
        """
        try:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT id, access_key, group_id, id_site, id_batiment, id_section, 
                           expiration_date, created_at
                    FROM pyabcd.acces_key
                    WHERE access_key = %s
                """, [access_key])
                
                result = cursor.fetchone()
                
                if not result:
                    logger.warning(f"⚠️ Clé d'accès inexistante : {access_key[:8]}...")
                    return None
                
                # Construire le dictionnaire de résultat
                key_info = {
                    'id': result[0],
                    'access_key': result[1],
                    'group_id': result[2],
                    'id_site': result[3],
                    'id_batiment': result[4],
                    'id_section': result[5],
                    'expiration_date': result[6],
                    'created_at': result[7] if len(result) > 7 else None
                }
                
                # Vérifier l'expiration
                expiration_date = key_info['expiration_date']
                
                # Parser la date si c'est une string
                if isinstance(expiration_date, str):
                    try:
                        expiration_date = datetime.fromisoformat(expiration_date.replace('Z', '+00:00'))
                    except Exception:
                        try:
                            expiration_date = datetime.strptime(expiration_date, '%Y-%m-%d %H:%M:%S')
                        except Exception as parse_error:
                            logger.error(f"❌ Erreur parsing date expiration : {parse_error}")
                            return None
                
                current_time = datetime.now()
                
                # Gestion timezone pour comparaison
                if expiration_date.tzinfo is not None and current_time.tzinfo is None:
                    from datetime import timezone
                    current_time = current_time.replace(tzinfo=timezone.utc)
                elif expiration_date.tzinfo is None and current_time.tzinfo is not None:
                    expiration_date = expiration_date.replace(tzinfo=current_time.tzinfo)
                
                # Vérifier si la clé est expirée
                if current_time > expiration_date:
                    logger.warning(f"⏰ Clé expirée : {access_key[:8]}... (expiration: {expiration_date})")
                    
                    # Supprimer la clé expirée
                    with connection.cursor() as delete_cursor:
                        delete_cursor.execute("""
                            DELETE FROM pyabcd.acces_key WHERE id = %s
                        """, [key_info['id']])
                    
                    logger.info(f"🗑️ Clé expirée supprimée : ID {key_info['id']}")
                    return None
                
                # Clé valide
                logger.info(f"✅ Clé valide : {access_key[:8]}... (groupe: {key_info['group_id']}, expire: {expiration_date})")
                return key_info
                
        except Exception as e:
            logger.error(f"💥 Erreur lors de la validation de la clé : {str(e)}")
            return None
    
    @staticmethod
    def authenticate(access_key, ip_address=None):
        """
        Méthode principale d'authentification par clé d'accès.
        Combine le rate limiting et la validation de clé.
        
        Args:
            access_key (str): La clé d'accès à authentifier
            ip_address (str, optional): Adresse IP du client pour rate limiting
            
        Returns:
            tuple: (bool: succès, dict|str: key_info ou message d'erreur, int: code HTTP suggéré)
            
        Exemples:
            >>> success, data, status_code = AccessKeyAuth.authenticate('abc123', '192.168.1.1')
            >>> if success:
            >>>     group_id = data['group_id']
            >>>     triplet = (data['id_site'], data['id_batiment'], data['id_section'])
        """
        # Étape 1 : Vérifier le rate limiting
        allowed, remaining, lockout_time = AccessKeyAuth.check_rate_limit(access_key, ip_address)
        
        if not allowed:
            if lockout_time > 0:
                error_msg = f"RATE_LIMIT_EXCEEDED: Trop de tentatives. Réessayez dans {lockout_time} secondes."
                return False, error_msg, 429  # HTTP 429 Too Many Requests
            else:
                error_msg = "RATE_LIMIT_EXCEEDED: Limite de tentatives dépassée."
                return False, error_msg, 429
        
        # Étape 2 : Valider la clé
        key_info = AccessKeyAuth.validate_key(access_key)
        
        if key_info is None:
            # Enregistrer l'échec
            AccessKeyAuth.record_attempt(access_key, ip_address, success=False)
            
            error_msg = f"INVALID_OR_EXPIRED_KEY: Clé invalide ou expirée. {remaining - 1} tentatives restantes."
            return False, error_msg, 401  # HTTP 401 Unauthorized
        
        # Étape 3 : Succès - Réinitialiser les compteurs
        AccessKeyAuth.record_attempt(access_key, ip_address, success=True)
        
        logger.info(f"🎉 Authentification réussie pour clé {access_key[:8]}... - Groupe {key_info['group_id']}")
        return True, key_info, 200  # HTTP 200 OK
