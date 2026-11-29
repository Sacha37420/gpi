/**
 * Taille maximale d'une image déposée dans un champ photo.
 *
 * Une photo est stockée en data URL dans une colonne texte : elle voyage donc
 * dans le corps JSON de l'écriture de valeur, pas en multipart. Django plafonne
 * ce corps à DATA_UPLOAD_MAX_MEMORY_SIZE — 2,5 Mio par défaut, non surchargé
 * dans settings.py — et l'encodage base64 gonfle le fichier d'un tiers.
 *
 * 1,5 Mio de fichier donnent environ 2,1 Mio de corps : sous le plafond, avec
 * de la marge pour le nom du paramètre et le reste du JSON. Le client annonçait
 * jusqu'ici 5 Mo, que le serveur refusait dès 1,8 Mio environ.
 */
export const PHOTO_MAX_BYTES = 1.5 * 1024 * 1024;

/** Le même plafond, tel qu'il s'écrit dans les messages et les indices. */
export const PHOTO_MAX_LABEL = '1,5 Mo';
