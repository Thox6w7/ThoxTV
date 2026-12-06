# -*- coding: utf-8 -*-
"""Gestionnaire Multi-Profils style Netflix (Fast Profile Switcher) pour ThoxTV v1.2.0.

Partage un compte AllDebrid commun tout en isolant le compte Trakt et le cache
Trakt (traktcache4.db) par utilisateur.
Aucune dépendance externe : uniquement Python 3 stdlib + xbmc/xbmcgui/xbmcaddon/xbmcvfs.
"""

import json
import os
import shutil
import uuid

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

HELPER_ID = "script.thoxtv.helper"
ALKOFLIX_ID = "plugin.video.alkoflix"
HOME_WINDOW_ID = 10000
PROFILES_WINDOW_ID = 1135
MAX_PROFILE_SLOTS = 6

AVATAR_CHOICES = [
    ("Avatar 1 — Bleu Néon", "avatars/avatar_1.png"),
    ("Avatar 2 — Rouge Cinéma", "avatars/avatar_2.png"),
    ("Avatar 3 — Vert Émeraude", "avatars/avatar_3.png"),
    ("Avatar 4 — Violet Améthyste", "avatars/avatar_4.png"),
    ("Avatar 5 — Orange Solaire", "avatars/avatar_5.png"),
    ("Avatar 6 — Cyan Glacier", "avatars/avatar_6.png"),
]

# Clés Trakt d'Alkoflix sauvegardées et restaurées par profil.
# Ne contient JAMAIS les clés AllDebrid (ad.token, ad.account_id, ad.enabled, etc.).
TRAKT_SETTING_KEYS = (
    "trakt.token",
    "trakt.refresh",
    "trakt.expires",
    "trakt_user",
    "trakt_indicators_active",
    "trakt.sync_interval",
    "trakt.calendar_focus_today",
    "trakt.calendar_sort_order",
    "trakt.calendar_previous_days",
    "trakt.calendar_future_days",
)

TRAKT_ACCOUNT_RESET_KEYS = (
    "trakt.token",
    "trakt.refresh",
    "trakt.expires",
    "trakt_user",
)


def _translate(path):
    return xbmcvfs.translatePath(path)


def _get_helper_data_dir():
    data_dir = _translate(f"special://profile/addon_data/{HELPER_ID}/")
    if not xbmcvfs.exists(data_dir):
        xbmcvfs.mkdirs(data_dir)
    return data_dir


def _get_profiles_json_path():
    return os.path.join(_get_helper_data_dir(), "profiles.json")


def _get_alkoflix_addon():
    try:
        return xbmcaddon.Addon(ALKOFLIX_ID)
    except Exception:
        return None


def _get_alkoflix_trakt_db_path():
    base = _translate(f"special://profile/addon_data/{ALKOFLIX_ID}/")
    db4 = os.path.join(base, "traktcache4.db")
    if os.path.exists(db4):
        return db4
    db_legacy = os.path.join(base, "traktcache.db")
    if os.path.exists(db_legacy):
        return db_legacy
    return db4


def _get_profile_db_backup_path(profile_id):
    return os.path.join(_get_helper_data_dir(), f"traktcache_{profile_id}.db")


def _read_alkoflix_trakt_settings():
    addon = _get_alkoflix_addon()
    if addon is None:
        return {}
    result = {}
    for key in TRAKT_SETTING_KEYS:
        try:
            result[key] = addon.getSetting(key) or ""
        except Exception:
            result[key] = ""
    return result


def _write_alkoflix_trakt_settings(settings_dict):
    addon = _get_alkoflix_addon()
    if addon is None:
        return
    for key in TRAKT_SETTING_KEYS:
        value = str((settings_dict or {}).get(key, ""))
        try:
            addon.setSetting(key, value)
        except Exception:
            pass


def _reset_alkoflix_trakt_account():
    """Réinitialise uniquement les identifiants Trakt sans jamais toucher à AllDebrid."""
    addon = _get_alkoflix_addon()
    if addon is None:
        return
    for key in TRAKT_ACCOUNT_RESET_KEYS:
        try:
            addon.setSetting(key, "")
        except Exception:
            pass


def _backup_trakt_db(profile_id):
    src = _get_alkoflix_trakt_db_path()
    dst = _get_profile_db_backup_path(profile_id)
    if os.path.exists(src):
        try:
            shutil.copy2(src, dst)
        except Exception as exc:
            xbmc.log(f"###ThoxTV profiles: backup DB failed ({profile_id}): {exc}", xbmc.LOGWARNING)


def _restore_trakt_db(profile_id):
    dst = _get_alkoflix_trakt_db_path()
    src = _get_profile_db_backup_path(profile_id)
    dst_dir = os.path.dirname(dst)
    if not os.path.exists(dst_dir):
        os.makedirs(dst_dir, exist_ok=True)
    if os.path.exists(src):
        try:
            shutil.copy2(src, dst)
        except Exception as exc:
            xbmc.log(f"###ThoxTV profiles: restore DB failed ({profile_id}): {exc}", xbmc.LOGWARNING)
    else:
        # Nouveau profil sans historique : on supprime le cache actif pour éviter la fuite de l'ancien profil
        if os.path.exists(dst):
            try:
                os.remove(dst)
            except Exception as exc:
                xbmc.log(f"###ThoxTV profiles: clear DB failed ({profile_id}): {exc}", xbmc.LOGWARNING)


def _save_data(data):
    path = _get_profiles_json_path()
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


def _load_data():
    path = _get_profiles_json_path()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict) and isinstance(data.get("profiles"), list) and data["profiles"]:
                return data
        except Exception as exc:
            xbmc.log(f"###ThoxTV profiles: failed to read profiles.json: {exc}", xbmc.LOGWARNING)

    # Création initiale automatique : Profil 1 à partir des réglages Trakt déjà présents
    default_id = "profile_1"
    data = {
        "active_profile_id": default_id,
        "profiles": [
            {
                "id": default_id,
                "name": "Profil 1",
                "avatar": "avatars/avatar_1.png",
                "trakt_settings": _read_alkoflix_trakt_settings(),
            }
        ],
    }
    _save_data(data)
    _backup_trakt_db(default_id)
    return data


def _find_profile(data, profile_id):
    for profile in data.get("profiles", []):
        if profile.get("id") == profile_id:
            return profile
    return None


def _is_trakt_connected(profile):
    settings = profile.get("trakt_settings") or {}
    return bool((settings.get("trakt.token") or "").strip())


def publish_window_properties(data=None):
    """Publie les propriétés du profil actif et des slots 1..6 sur Window(10000)."""
    if data is None:
        data = _load_data()

    home_win = xbmcgui.Window(HOME_WINDOW_ID)
    profiles = data.get("profiles") or []
    active_id = data.get("active_profile_id", "")
    active = _find_profile(data, active_id) or (profiles[0] if profiles else None)

    if active:
        home_win.setProperty("ThoxTV.ProfileId", active.get("id", ""))
        home_win.setProperty("ThoxTV.ProfileName", active.get("name", "Profil 1"))
        home_win.setProperty("ThoxTV.ProfileAvatar", active.get("avatar", "avatars/avatar_1.png"))
        home_win.setProperty(
            "ThoxTV.ProfileTraktConnected",
            "true" if _is_trakt_connected(active) else "false",
        )

    home_win.setProperty("ThoxTV.ProfilesCount", str(len(profiles)))

    for idx in range(1, MAX_PROFILE_SLOTS + 1):
        prefix = f"ThoxTV.Profile.{idx}."
        if idx <= len(profiles):
            prof = profiles[idx - 1]
            trakt_user = ((prof.get("trakt_settings") or {}).get("trakt_user") or "").strip()
            if _is_trakt_connected(prof):
                badge = f"[COLOR lime]Trakt : {trakt_user}[/COLOR]" if trakt_user else "[COLOR lime]Trakt connecté[/COLOR]"
            else:
                badge = "[COLOR grey]Trakt non lié[/COLOR]"
            home_win.setProperty(prefix + "Id", prof.get("id", ""))
            home_win.setProperty(prefix + "Name", prof.get("name", ""))
            home_win.setProperty(prefix + "Avatar", prof.get("avatar", "avatars/avatar_1.png"))
            home_win.setProperty(prefix + "TraktBadge", badge)
            home_win.setProperty(prefix + "IsActive", "true" if prof.get("id") == active_id else "false")
        else:
            for suffix in ("Id", "Name", "Avatar", "TraktBadge", "IsActive"):
                home_win.clearProperty(prefix + suffix)

    return data


def init_profiles():
    """Initialise profiles.json si absent et publie les propriétés au démarrage."""
    data = _load_data()
    # Synchronise les tokens Trakt courants dans le profil actif (au cas où l'utilisateur vient d'appairer)
    active = _find_profile(data, data.get("active_profile_id"))
    if active is not None:
        active["trakt_settings"] = _read_alkoflix_trakt_settings()
        _save_data(data)
    publish_window_properties(data)
    return data


def open_profiles():
    """Rafraîchit les propriétés de profils et ouvre la fenêtre modale 1135."""
    init_profiles()
    xbmc.executebuiltin(f"ActivateWindow({PROFILES_WINDOW_ID})")


def switch_profile(profile_id):
    """Bascule vers le profil demandé en isolant les settings et le cache Trakt."""
    if not profile_id:
        return
    data = _load_data()
    target = _find_profile(data, profile_id)
    if target is None:
        return

    current_id = data.get("active_profile_id")
    if current_id and current_id != profile_id:
        current = _find_profile(data, current_id)
        if current is not None:
            current["trakt_settings"] = _read_alkoflix_trakt_settings()
            _backup_trakt_db(current_id)

        _write_alkoflix_trakt_settings(target.get("trakt_settings") or {})
        _restore_trakt_db(profile_id)
        data["active_profile_id"] = profile_id
        _save_data(data)

    publish_window_properties(data)
    xbmc.executebuiltin(f"Dialog.Close({PROFILES_WINDOW_ID})")
    xbmc.executebuiltin("Container.Refresh")
    xbmcgui.Dialog().notification(
        "ThoxTV",
        f"Profil actif : {target.get('name', 'Profil')}",
        xbmcgui.NOTIFICATION_INFO,
        3000,
    )


def create_profile():
    """Crée un nouveau profil, réinitialise Trakt (sans toucher à AllDebrid) et propose l'appairage."""
    dialog = xbmcgui.Dialog()
    data = _load_data()

    if len(data.get("profiles", [])) >= MAX_PROFILE_SLOTS:
        dialog.ok(
            "ThoxTV — Profils",
            f"Le nombre maximum de profils ({MAX_PROFILE_SLOTS}) est atteint.",
        )
        return

    name = dialog.input("Nom du nouveau profil", type=xbmcgui.INPUT_ALPHANUM)
    name = (name or "").strip()
    if not name:
        return

    avatar_idx = dialog.select(
        "Choisissez un avatar",
        [label for label, _ in AVATAR_CHOICES],
    )
    if avatar_idx < 0:
        return
    _, avatar_path = AVATAR_CHOICES[avatar_idx]

    # 1. Sauvegarde du profil actif précédent (tokens + cache Trakt)
    current_id = data.get("active_profile_id")
    if current_id:
        current = _find_profile(data, current_id)
        if current is not None:
            current["trakt_settings"] = _read_alkoflix_trakt_settings()
            _backup_trakt_db(current_id)

    # 2. Réinitialisation Trakt uniquement (AllDebrid reste intact)
    _reset_alkoflix_trakt_account()
    new_id = f"profile_{uuid.uuid4().hex[:8]}"
    _restore_trakt_db(new_id)  # Efface la DB active pour repartir propre

    new_profile = {
        "id": new_id,
        "name": name,
        "avatar": avatar_path,
        "trakt_settings": _read_alkoflix_trakt_settings(),
    }
    data["profiles"].append(new_profile)
    data["active_profile_id"] = new_id
    _save_data(data)
    publish_window_properties(data)

    xbmc.executebuiltin(f"Dialog.Close({PROFILES_WINDOW_ID})")
    xbmc.executebuiltin("Container.Refresh")

    if dialog.yesno(
        f"Profil « {name} » créé",
        "Souhaitez-vous lier un compte Trakt à ce profil maintenant ?[CR]"
        "(Votre compte AllDebrid partagé reste actif.)",
    ):
        xbmc.executebuiltin(f"RunPlugin(plugin://{ALKOFLIX_ID}/?mode=myservices)")


def sync_profile_trakt():
    """Sauvegarde les réglages Trakt actuels d'Alkoflix dans le profil actif."""
    data = _load_data()
    active_id = data.get("active_profile_id")
    active = _find_profile(data, active_id)
    if active is None:
        return
    active["trakt_settings"] = _read_alkoflix_trakt_settings()
    _backup_trakt_db(active_id)
    _save_data(data)
    publish_window_properties(data)
    xbmcgui.Dialog().notification(
        "ThoxTV — Profils",
        f"Trakt synchronisé pour {active.get('name', 'Profil')}",
        xbmcgui.NOTIFICATION_INFO,
        2500,
    )


def manage_profiles():
    """Menu natif de gestion : renommer, changer d'avatar, lier Trakt ou supprimer un profil."""
    dialog = xbmcgui.Dialog()
    data = _load_data()
    profiles = data.get("profiles") or []
    if not profiles:
        return

    labels = [
        f"{p.get('name')} {'(Actif)' if p.get('id') == data.get('active_profile_id') else ''}".strip()
        for p in profiles
    ]
    idx = dialog.select("Gérer un profil", labels)
    if idx < 0:
        return

    target = profiles[idx]
    target_id = target.get("id")

    actions = [
        "Renommer le profil",
        "Changer d'avatar",
        "Lier / Synchroniser Trakt",
        "Supprimer le profil",
    ]
    act = dialog.select(f"Gérer — {target.get('name')}", actions)
    if act < 0:
        return

    if act == 0:
        new_name = dialog.input(
            "Nouveau nom du profil",
            defaultt=target.get("name", ""),
            type=xbmcgui.INPUT_ALPHANUM,
        )
        new_name = (new_name or "").strip()
        if new_name:
            target["name"] = new_name
            _save_data(data)
            publish_window_properties(data)
    elif act == 1:
        av_idx = dialog.select(
            "Choisissez un nouvel avatar",
            [label for label, _ in AVATAR_CHOICES],
        )
        if av_idx >= 0:
            target["avatar"] = AVATAR_CHOICES[av_idx][1]
            _save_data(data)
            publish_window_properties(data)
    elif act == 2:
        if target_id != data.get("active_profile_id"):
            switch_profile(target_id)
        xbmc.executebuiltin(f"RunPlugin(plugin://{ALKOFLIX_ID}/?mode=myservices)")
    elif act == 3:
        if len(profiles) <= 1:
            dialog.ok(
                "ThoxTV — Profils",
                "Impossible de supprimer le dernier profil restant.",
            )
            return
        if not dialog.yesno(
            "Supprimer le profil",
            f"Voulez-vous vraiment supprimer le profil « {target.get('name')} » ?",
        ):
            return
        backup_db = _get_profile_db_backup_path(target_id)
        if os.path.exists(backup_db):
            try:
                os.remove(backup_db)
            except Exception:
                pass
        data["profiles"] = [p for p in profiles if p.get("id") != target_id]
        if data.get("active_profile_id") == target_id:
            fallback = data["profiles"][0]
            data["active_profile_id"] = fallback["id"]
            _write_alkoflix_trakt_settings(fallback.get("trakt_settings") or {})
            _restore_trakt_db(fallback["id"])
        _save_data(data)
        publish_window_properties(data)
        xbmc.executebuiltin("Container.Refresh")
