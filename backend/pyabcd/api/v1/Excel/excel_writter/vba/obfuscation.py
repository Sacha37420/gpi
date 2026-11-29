# -*- coding: utf-8 -*-
"""Obfuscation des formules pour l'export « valeurs (VBA) ».

RC4 + base64. Choisi pour l'OBFUSCATION (pas la confidentialité : la clé voyage
forcément dans le fichier puisque le recalcul est hors ligne) :
  - algorithme identique et court à réimplémenter en VBA pur, sans appel d'API
    Win32 ni CreateObject — donc sans déclencher les garde-fous antivirus/ASR ;
  - suffisant pour qu'un simple dézippage du .xlsm ne rende que du charabia.

Le même algorithme (KSA + PRGA standard) doit être reproduit dans
mod_Recompute.bas ; les vecteurs de test standard (test_obfuscation.py)
garantissent la conformité côté Python, la validation côté VBA se fait dans Excel.
"""
import base64


def rc4(key: bytes, data: bytes) -> bytes:
    """RC4 standard (symétrique : chiffre et déchiffre avec le même appel)."""
    if not key:
        raise ValueError("clé RC4 vide")
    s = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + s[i] + key[i % klen]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray()
    i = j = 0
    for b in data:
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out.append(b ^ s[(s[i] + s[j]) & 0xFF])
    return bytes(out)


def encrypt_to_b64(text: str, key: bytes) -> str:
    """Texte (UTF-8) -> RC4 -> base64 ASCII (valeur stockée dans le registre)."""
    return base64.b64encode(rc4(key, text.encode("utf-8"))).decode("ascii")


def decrypt_from_b64(b64_text: str, key: bytes) -> str:
    """Inverse d'encrypt_to_b64 (utilisé par les tests ; le vrai déchiffrement
    de production se fait en VBA à l'ouverture du classeur)."""
    return rc4(key, base64.b64decode(b64_text)).decode("utf-8")
