#!/usr/bin/env python3
"""Test autonome de obfuscation.py (RC4 + base64).

Convention du dépôt : script autonome à assertions. Chargé par chemin de fichier
(le dossier excel_writter/ contient un types.py qui masquerait le stdlib).

Exécution : `python -P test_obfuscation.py` depuis ce dossier.
"""
import importlib.util
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))


def _load(module_name):
    spec = importlib.util.spec_from_file_location(
        module_name, os.path.join(_HERE, module_name + ".py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


obf = _load("obfuscation")
failures = []


def check(label, condition):
    status = "OK" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        failures.append(label)


def test_rc4_standard_vectors():
    print("--- Vecteurs de test RC4 standard ---")
    # Vecteurs de référence (spec RC4 / cas de test publics).
    check("Key/Plaintext",
          obf.rc4(b"Key", b"Plaintext").hex() == "bbf316e8d940af0ad3")
    check("Wiki/pedia",
          obf.rc4(b"Wiki", b"pedia").hex() == "1021bf0420")
    check("Secret/Attack at dawn",
          obf.rc4(b"Secret", b"Attack at dawn").hex() == "45a01f645fc35b383552544b9bf5")


def test_roundtrip():
    print("--- Aller-retour chiffrement/déchiffrement ---")
    key = b"pyabcd-cle-projet"
    for formula in [
        "IF(sheet_Inputs!A2>0,sheet_hidden!C2,0)",
        'IF(sheet_data!$B$3="CO2","Conforme","Non conforme")',
        "SUM(sheet_hidden!A2,sheet_hidden!B2)",
    ]:
        b64 = obf.encrypt_to_b64(formula, key)
        back = obf.decrypt_from_b64(b64, key)
        check(f"round-trip: {formula[:32]}...", back == formula)
        check("le b64 ne laisse pas fuir la formule en clair",
              "sheet_" not in b64 and "IF(" not in b64)


if __name__ == "__main__":
    test_rc4_standard_vectors()
    test_roundtrip()
    print()
    if failures:
        print(f"❌ {len(failures)} vérification(s) en échec : {failures}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
