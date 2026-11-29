"""Rendu PNG : un chromium dedie, sans profil et sans reseau.

C'est le point de securite du module, et il se teste plutot qu'il ne se promet.

**Le navigateur du rendu n'est pas celui de la famille `browser_*`.** Il est
lance ici, pour cette capture, et jete ensuite :

* **aucun profil, aucun cookie, aucun etat de session.** Un contexte neuf a
  chaque appel. Rendre une figure ne doit pas donner acces a ce que
  l'utilisateur a ouvert dans le navigateur valide ;
* **aucune navigation.** La page arrive par `set_content`, jamais par une URL.
  Il n'existe aucun parametre par lequel une adresse pourrait entrer ;
* **toutes les routes reseau sont interceptees et abandonnees.** Le contenu
  d'une page de ce module est integral et en ligne : une requete sortante est,
  par construction, un defaut de la figure. Elle est **comptee et rapportee**,
  jamais silencieusement satisfaite.

**Ce que le rendu apporte en plus de l'image** : la mesure reelle des textes.
La disposition estime les largeurs (`svg.largeur_texte`) parce qu'aucune mesure
n'est possible sans moteur ; ici il y en a un. Les debordements passent donc du
regime `estime` au regime `mesure`, et le rapport de la figure dit lequel des
deux l'a rempli.

**Ce que le rendu n'apporte pas** : la reproductibilite a l'octet. Les polices
disponibles changent d'une machine a l'autre, et le rendu du texte avec. La
reference d'une figure reste son SVG ou son JSON.
"""

from __future__ import annotations

from typing import Any

from ..errors import RenderError
from . import CHROMIUM_INSTALL_COMMAND, INSTALL_COMMAND, missing_render_dependencies

#: Points par pouce supposes pour convertir une taille en pixels en taille
#: physique. 96 est la valeur CSS de reference, et c'est celle que Word et
#: PowerPoint appliquent a une image sans resolution declaree. La rendre
#: explicite evite de faire deviner `largeur_pouces` a l'appelant.
PPP = 96.0

#: Schemas qui ne sortent pas de la page : les intercepter casserait
#: `set_content` sans rien proteger.
_SCHEMAS_INTERNES = ("data:", "about:", "blob:")

#: Mesure des textes, executee dans la page. Ne rend que ce qui **deborde** :
#: la liste complete des largeurs n'apprendrait rien et peserait sur la reponse.
_MESURE = """
() => {
  const debordements = [];
  document.querySelectorAll('text[data-largeur-max]').forEach((el) => {
    const disponible = parseFloat(el.getAttribute('data-largeur-max'));
    if (!isFinite(disponible)) return;
    let mesuree = 0;
    try { mesuree = el.getBBox().width; } catch (e) { return; }
    if (mesuree > disponible + 0.5) {
      debordements.push({
        ou: el.getAttribute('data-ou') || 'texte',
        texte: (el.textContent || '').slice(0, 80),
        largeur_estimee: Math.round(mesuree * 10) / 10,
        largeur_disponible: Math.round(disponible * 10) / 10
      });
    }
  });
  return debordements;
}
"""


def require_render_deps() -> None:
    """Refuse un rendu dont le pilote manque, en disant ce qui marche encore.

    Le message nomme les deux commandes parce qu'elles ne s'installent pas de la
    meme facon, et que confondre les deux est la panne la plus courante : le
    paquet vient de `pip`, le navigateur non.
    """
    absents = missing_render_dependencies()
    if absents:
        raise RenderError(
            f"Le rendu image demande {', '.join(absents)}, absent(s). Installe-les avec "
            f"`{INSTALL_COMMAND}`, puis le navigateur avec "
            f"`{CHROMIUM_INSTALL_COMMAND}`. Le HTML et le SVG, eux, sortent sans."
        )


def check_pixels(largeur: int, hauteur: int, echelle: int, plafond: int) -> int:
    """Refuse une capture trop grande **avec le compte reel**.

    Le plafond porte sur les pixels reellement peints, echelle comprise : c'est
    eux qui coutent du temps et de la memoire, pas les dimensions declarees.
    """
    pixels = largeur * hauteur * echelle * echelle
    if pixels > plafond:
        # Les nombres sont formates a part : appliquer un `.replace` au message
        # entier pour aerer les milliers emporterait aussi sa ponctuation.
        demande = f"{pixels:,}".replace(",", " ")
        limite = f"{plafond:,}".replace(",", " ")
        raise RenderError(
            f"Capture de {demande} pixels demandee ({largeur} x {hauteur} a l'echelle "
            f"{echelle}), au-dela du plafond de {limite}. Reduis les dimensions ou "
            "l'echelle -- au-dela, le poids de l'image croit comme le carre sans que "
            "rien ne devienne plus lisible."
        )
    return pixels


async def render(
    html: str,
    *,
    largeur: int,
    hauteur: int,
    echelle: int,
    timeout_seconds: int,
) -> tuple[bytes, dict[str, Any]]:
    """Capture la page et rend l'image avec son rapport de rendu.

    Le rapport n'est pas decoratif : il porte les requetes reseau interceptees
    (qui devraient etre nulles), les debordements **mesures**, et les dimensions
    reelles en pixels et en pouces -- de quoi regler `word_add_image` sans
    deviner.
    """
    require_render_deps()
    from playwright.async_api import async_playwright

    requetes: list[str] = []
    timeout_ms = timeout_seconds * 1000

    async with async_playwright() as pilote:
        try:
            navigateur = await pilote.chromium.launch(headless=True)
        except Exception as exc:  # noqa: BLE001 - une installation absente doit se raconter
            raise RenderError(
                "Le navigateur chromium de Playwright n'a pas pu demarrer : "
                f"{type(exc).__name__}. Il ne s'installe pas par pip -- demande a "
                f"l'utilisateur de lancer `{CHROMIUM_INSTALL_COMMAND}`. Le HTML et le "
                "SVG, eux, sortent sans navigateur."
            ) from None

        try:
            contexte = await navigateur.new_context(
                viewport={"width": largeur, "height": hauteur},
                device_scale_factor=echelle,
                # Fige le schema de couleurs : une figure en theme `auto` porte un
                # bloc sombre sous `prefers-color-scheme`, et une capture doit
                # etre reproductible plutot que de suivre le reglage du poste.
                color_scheme="light",
                # Ni profil, ni etat : `new_context` sans `storage_state` part
                # vierge, et rien de la session navigateur de l'utilisateur n'y
                # entre.
            )

            async def bloquer(route: Any, requete: Any) -> None:
                """Compte puis abandonne. Aucune requete n'est satisfaite."""
                requetes.append(str(requete.url)[:200])
                await route.abort()

            await contexte.route(
                lambda url: not str(url).startswith(_SCHEMAS_INTERNES), bloquer
            )

            page = await contexte.new_page()
            await page.set_content(html, wait_until="load", timeout=timeout_ms)
            debordements = await page.evaluate(_MESURE)

            cible = page.locator("figure").first
            if await cible.count():
                image = await cible.screenshot(timeout=timeout_ms)
                boite = await cible.bounding_box()
            else:
                # Une page sans `<figure>` ne vient pas de `page.py`. On capture
                # alors la page entiere plutot que d'echouer : c'est un cas de
                # repli, pas un cas normal.
                image = await page.screenshot(full_page=True, timeout=timeout_ms)
                boite = None
        finally:
            await navigateur.close()

    px_largeur = int(round((boite or {}).get("width", largeur) * echelle))
    px_hauteur = int(round((boite or {}).get("height", hauteur) * echelle))
    rapport: dict[str, Any] = {
        "dimensions_px": [px_largeur, px_hauteur],
        "dimensions_pouces": [
            round(px_largeur / echelle / PPP, 3),
            round(px_hauteur / echelle / PPP, 3),
        ],
        "echelle": echelle,
        "ppp": PPP,
        "octets": len(image),
        "requetes_bloquees": requetes,
        "debordements": debordements,
        "regime_de_mesure": "mesure",
        "reproductible": False,
    }
    return image, rapport


def warnings_for(rapport: dict[str, Any]) -> list[str]:
    """Ce qu'un rendu doit dire de lui-meme, en clair.

    Trois choses qui ne se devinent pas sur l'image : ce qui a tente de sortir,
    ce qui deborde reellement, et le fait qu'un PNG ne se compare pas d'une
    machine a l'autre.
    """
    messages: list[str] = []
    if rapport["requetes_bloquees"]:
        messages.append(
            f"{len(rapport['requetes_bloquees'])} requete(s) reseau interceptee(s) et "
            "abandonnee(s) pendant le rendu. Une page de ce module doit etre integrale "
            "et hors ligne : signale-le, la figure est peut-etre incomplete. "
            f"Premiere : {rapport['requetes_bloquees'][0]}"
        )
    if rapport["debordements"]:
        messages.append(
            f"{len(rapport['debordements'])} texte(s) plus large(s) que leur boite, "
            "**mesure(s)** cette fois et non estime(s). Raccourcis les libelles ou "
            "elargis la figure."
        )
    messages.append(
        "Un PNG n'est pas reproductible a l'octet d'une machine a l'autre : les polices "
        "disponibles changent. La reference de cette figure reste son SVG ou son JSON."
    )
    return messages


__all__ = ["PPP", "check_pixels", "render", "require_render_deps", "warnings_for"]
