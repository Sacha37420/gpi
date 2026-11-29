-- Create Keycloak database
CREATE DATABASE keycloak;

-- Grant privileges
-- CURRENT_USER, et non `postgres` : ce script est joué par l'entrypoint de
-- l'image postgres sous l'identité de POSTGRES_USER. Avec POSTGRES_USER=pyabcd
-- (cf. .doc/documentation_technique/02-infrastructure-serveur-debian.md), le rôle
-- `postgres` n'existe pas, et l'entrypoint s'arrête à la première erreur SQL :
-- le premier démarrage de la base échouait.
GRANT ALL PRIVILEGES ON DATABASE keycloak TO CURRENT_USER;
