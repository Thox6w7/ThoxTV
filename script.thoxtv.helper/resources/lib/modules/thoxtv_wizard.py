# -*- coding: utf-8 -*-
"""Assistant de configuration premier démarrage (Onboarding Wizard) pour ThoxTV v1.1.0."""

import xbmc
import xbmcaddon
import xbmcgui

ALKOFLIX_ID = "plugin.video.alkoflix"
HOME_WINDOW_ID = 10000


def _get_alkoflix_addon():
    """Retourne l'instance xbmcaddon.Addon d'Alkoflix si installé, sinon None."""
    try:
        return xbmcaddon.Addon(ALKOFLIX_ID)
    except Exception:
        return None


def _get_account_statuses():
    """Lit les settings de plugin.video.alkoflix pour AllDebrid et Trakt."""
    addon = _get_alkoflix_addon()
    if addon is None:
        return {
            "installed": False,
            "ad_ok": False,
            "ad_user": "",
            "trakt_ok": False,
            "trakt_user": "",
        }

    ad_token = (addon.getSetting("ad.token") or "").strip()
    ad_user = (addon.getSetting("ad.account_id") or "").strip()
    trakt_token = (addon.getSetting("trakt.token") or "").strip()
    trakt_user = (addon.getSetting("trakt_user") or "").strip()

    return {
        "installed": True,
        "ad_ok": bool(ad_token),
        "ad_user": ad_user,
        "trakt_ok": bool(trakt_token),
        "trakt_user": trakt_user,
    }


def refresh_status():
    """Met à jour les propriétés de fenêtre utilisées par Custom_1130_ThoxTVWizard.xml."""
    status = _get_account_statuses()
    home_win = xbmcgui.Window(HOME_WINDOW_ID)

    if not status["installed"]:
        home_win.setProperty("ThoxTV.Wizard.ADStatus", "[COLOR red]Alkoflix non installé[/COLOR]")
        home_win.setProperty("ThoxTV.Wizard.TraktStatus", "[COLOR red]Alkoflix non installé[/COLOR]")
        return status

    if status["ad_ok"]:
        ad_label = "[COLOR lime]OK[/COLOR]"
        if status["ad_user"]:
            ad_label = f"[COLOR lime]OK ({status['ad_user']})[/COLOR]"
    else:
        ad_label = "[COLOR orange]Manquant[/COLOR]"

    if status["trakt_ok"]:
        trakt_label = "[COLOR lime]OK[/COLOR]"
        if status["trakt_user"]:
            trakt_label = f"[COLOR lime]OK ({status['trakt_user']})[/COLOR]"
    else:
        trakt_label = "[COLOR orange]Manquant[/COLOR]"

    home_win.setProperty("ThoxTV.Wizard.ADStatus", ad_label)
    home_win.setProperty("ThoxTV.Wizard.TraktStatus", trakt_label)
    return status


def auth_alldebrid():
    """Lance l'assistant d'appairage AllDebrid d'Alkoflix."""
    if _get_alkoflix_addon() is None:
        xbmcgui.Dialog().ok(
            "ThoxTV — AllDebrid",
            "L'extension [B]Alkoflix[/B] (plugin.video.alkoflix) n'est pas installée.",
        )
        return
    xbmcgui.Dialog().notification(
        "ThoxTV — AllDebrid",
        "Sélectionnez AllDebrid pour appairer votre compte",
        xbmcgui.NOTIFICATION_INFO,
        3500,
    )
    xbmc.executebuiltin(f"RunPlugin(plugin://{ALKOFLIX_ID}/?mode=myservices)")


def auth_trakt():
    """Lance l'assistant d'appairage Trakt d'Alkoflix."""
    if _get_alkoflix_addon() is None:
        xbmcgui.Dialog().ok(
            "ThoxTV — Trakt",
            "L'extension [B]Alkoflix[/B] (plugin.video.alkoflix) n'est pas installée.",
        )
        return
    xbmcgui.Dialog().notification(
        "ThoxTV — Trakt",
        "Sélectionnez Trakt pour appairer votre compte",
        xbmcgui.NOTIFICATION_INFO,
        3500,
    )
    xbmc.executebuiltin(f"RunPlugin(plugin://{ALKOFLIX_ID}/?mode=myservices)")


def check_system():
    """Vérifie la configuration des comptes Alkoflix et affiche un récapitulatif clair."""
    status = refresh_status()
    dialog = xbmcgui.Dialog()

    if not status["installed"]:
        dialog.ok(
            "Vérification du système — ThoxTV",
            "[B]Alkoflix :[/B] [COLOR red]Non installé[/COLOR][CR]"
            "Veuillez installer plugin.video.alkoflix pour utiliser ThoxTV.",
        )
        return

    ad_line = (
        f"[COLOR lime]OK[/COLOR] ({status['ad_user']})"
        if status["ad_ok"] and status["ad_user"]
        else ("[COLOR lime]OK[/COLOR]" if status["ad_ok"] else "[COLOR orange]Manquant[/COLOR]")
    )
    trakt_line = (
        f"[COLOR lime]OK[/COLOR] ({status['trakt_user']})"
        if status["trakt_ok"] and status["trakt_user"]
        else ("[COLOR lime]OK[/COLOR]" if status["trakt_ok"] else "[COLOR orange]Manquant[/COLOR]")
    )

    if status["ad_ok"] and status["trakt_ok"]:
        footer = "[COLOR lime]Tout est prêt ! Profitez de ThoxTV.[/COLOR]"
    elif status["ad_ok"]:
        footer = "AllDebrid est configuré. Trakt est optionnel pour le suivi."
    else:
        footer = "Appairez au moins AllDebrid pour lancer la lecture."

    message = (
        f"[B]Extension Alkoflix :[/B] [COLOR lime]Installée[/COLOR][CR]"
        f"[B]Compte AllDebrid :[/B] {ad_line}[CR]"
        f"[B]Compte Trakt :[/B] {trakt_line}[CR][CR]"
        f"{footer}"
    )
    dialog.ok("Vérification du système — ThoxTV", message)
