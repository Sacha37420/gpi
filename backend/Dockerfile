# Utilisez l'image officielle de Python comme image parente
# (Python 3.12+ requis par Django 6.0)
FROM python:3.12-slim

# Définit le répertoire de travail dans le conteneur
WORKDIR /app

# Installe les dépendances système nécessaires pour GDAL
RUN apt-get update && apt-get install -y \
    libgdal-dev \
    gcc \
    g++ \
    && rm -rf /var/lib/apt/lists/*

# Installe la version Python de GDAL qui correspond à la version système
RUN pip install GDAL==$(gdal-config --version)

# Copie les fichiers de dépendances dans le conteneur
COPY requirements.txt ./

# Installe les dépendances du projet
RUN pip install --no-cache-dir -r requirements.txt

# Copie le contenu du répertoire local dans le répertoire de travail du conteneur
COPY . .

# Définit la variable d'environnement utilisée par l'application Django
ENV DJANGO_SETTINGS_MODULE=pyabcd.settings

# Collecte les fichiers statiques
RUN python manage.py collectstatic --noinput

# Fait du script `entrypoint.sh` un script exécutable
COPY entrypoint.sh /usr/src/app/entrypoint.sh
RUN chmod +x /usr/src/app/entrypoint.sh
ENTRYPOINT ["/usr/src/app/entrypoint.sh"]

# Expose le port sur lequel l'application s'exécute
EXPOSE 8000

# Commande exécutée au démarrage du conteneur
#
# --worker-class gthread --workers 2 --threads 4 : le dispatch async
# (local_executor.py) lance un thread qui rappelle l'API en HTTP loopback et
# occupe un worker pendant toute la durée du calcul (plusieurs minutes pour un
# lot de bâtiments). Avec 1 seul worker sync (défaut gunicorn), ce worker ne
# peut plus répondre à rien d'autre pendant ce temps, healthcheck compris.
# --timeout 600 : le défaut (30s) tuerait ce même worker en cours de calcul,
# gunicorn le croyant bloqué.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--worker-class", "gthread", "--workers", "2", "--threads", "4", "--timeout", "600", "pyabcd.wsgi:application"]