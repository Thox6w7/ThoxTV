# -*- coding: utf-8 -*-
"""Mode « Surprends-moi » (Roue du Hasard) pour ThoxTV v1.1.0.

Aucune dépendance externe : uniquement la bibliothèque standard Python 3
et les modules natifs Kodi (xbmc, xbmcaddon, xbmcgui).
"""

import json
import random
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import xbmc
import xbmcaddon
import xbmcgui

ALKOFLIX_ID = "plugin.video.alkoflix"
DEFAULT_TMDB_API_KEY = "14e469d80e2ff91a051f769dbd936757"
TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMG_POSTER = "https://image.tmdb.org/t/p/w500"
TMDB_IMG_FANART = "https://image.tmdb.org/t/p/original"

MEDIA_TYPES = [
    ("Film", "movie"),
    ("Série", "tv"),
]

MOODS = [
    ("Tout", None, None),
    ("Action / Aventure", "28|12", "10759"),
    ("Comédie", "35", "35"),
    ("Thriller / Policier", "53|80", "80|9648"),
    ("Science-Fiction / Fantastique", "878|14", "10765"),
    ("Horreur", "27", "27|9648"),
]

DURATIONS = [
    ("Peu importe", None),
    ("Court (< 1h45)", 105),
]


def _get_tmdb_api_key():
    """Récupère la clé TMDb depuis les réglages d'Alkoflix si disponible."""
    try:
        addon = xbmcaddon.Addon(ALKOFLIX_ID)
        if addon.getSetting("tmdb.use_own_key") == "true":
            user_key = (addon.getSetting("tmdb_api_user") or "").strip()
            if user_key:
                return user_key
        key = (addon.getSetting("tmdb_api") or "").strip()
        if key:
            return key
    except Exception:
        pass
    return DEFAULT_TMDB_API_KEY


def _tmdb_get(path, params):
    """Exécute une requête GET JSON légère vers l'API TMDb via urllib."""
    query = dict(params)
    query["api_key"] = _get_tmdb_api_key()
    url = f"{TMDB_BASE_URL}{path}?{urlencode(query)}"
    req = Request(url, headers={"Accept": "application/json", "User-Agent": "ThoxTV/1.1.0"})
    try:
        with urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        xbmc.log(f"###ThoxTV surprise_me: TMDb error on {path}: {exc}", xbmc.LOGWARNING)
        return None


def _pick_trailer_url(videos_data):
    """Extrait l'URL de bande-annonce YouTube compatible Kodi depuis TMDb videos."""
    if not isinstance(videos_data, dict):
        return ""
    results = videos_data.get("results") or []
    youtube_videos = [v for v in results if v.get("site") == "YouTube" and v.get("key")]
    if not youtube_videos:
        return ""

    # Priorité : Trailer officiel > Trailer > Teaser > première vidéo YouTube
    for preferred_type in ("Trailer", "Teaser"):
        for vid in youtube_videos:
            if vid.get("type") == preferred_type and vid.get("official"):
                return f"plugin://plugin.video.youtube/play/?video_id={vid['key']}"
        for vid in youtube_videos:
            if vid.get("type") == preferred_type:
                return f"plugin://plugin.video.youtube/play/?video_id={vid['key']}"

    return f"plugin://plugin.video.youtube/play/?video_id={youtube_videos[0]['key']}"


def _build_listitem(media_type, details):
    """Construit un ListItem Kodi 21 prêt pour DialogVideoInfo (Lecture + Bande-annonce)."""
    tmdb_id = str(details.get("id", ""))
    is_movie = media_type == "movie"

    title = details.get("title") if is_movie else details.get("name")
    title = title or "Titre inconnu"
    original_title = (
        details.get("original_title") if is_movie else details.get("original_name")
    ) or title

    date_str = (
        details.get("release_date") if is_movie else details.get("first_air_date")
    ) or ""
    year = int(date_str[:4]) if len(date_str) >= 4 and date_str[:4].isdigit() else 0

    plot = details.get("overview") or "Aucun synopsis disponible."
    tagline = details.get("tagline") or ""
    rating = float(details.get("vote_average") or 0.0)
    votes = int(details.get("vote_count") or 0)
    genres = [g.get("name", "") for g in (details.get("genres") or []) if g.get("name")]

    runtime_min = 0
    if is_movie:
        runtime_min = int(details.get("runtime") or 0)
    else:
        ep_runtimes = details.get("episode_run_time") or []
        if ep_runtimes:
            runtime_min = int(ep_runtimes[0] or 0)

    trailer_url = _pick_trailer_url(details.get("videos"))

    poster = f"{TMDB_IMG_POSTER}{details['poster_path']}" if details.get("poster_path") else ""
    fanart = f"{TMDB_IMG_FANART}{details['backdrop_path']}" if details.get("backdrop_path") else ""

    if is_movie:
        plugin_path = (
            f"plugin://{ALKOFLIX_ID}/?mode=play_media&media_type=movie&tmdb_id={tmdb_id}"
        )
    else:
        plugin_path = f"plugin://{ALKOFLIX_ID}/?mode=build_season_list&tmdb_id={tmdb_id}"

    listitem = xbmcgui.ListItem(label=title, offscreen=True)
    listitem.setPath(plugin_path)
    listitem.setArt({
        "poster": poster,
        "thumb": poster,
        "fanart": fanart,
    })

    info_tag = listitem.getVideoInfoTag()
    info_tag.setMediaType("movie" if is_movie else "tvshow")
    info_tag.setTitle(title)
    info_tag.setOriginalTitle(original_title)
    info_tag.setPlot(plot)
    if tagline:
        info_tag.setTagLine(tagline)
    if year:
        info_tag.setYear(year)
    if rating:
        info_tag.setRating(rating)
    if votes:
        info_tag.setVotes(votes)
    if runtime_min:
        info_tag.setDuration(runtime_min * 60)
    if genres:
        info_tag.setGenres(genres)
    if trailer_url:
        info_tag.setTrailer(trailer_url)
    if tmdb_id:
        info_tag.setUniqueIDs({"tmdb": tmdb_id}, "tmdb")

    return listitem


def run_surprise_me():
    """Assistant 3 étapes « Surprends-moi » -> ouvre DialogVideoInfo sur un titre aléatoire."""
    dialog = xbmcgui.Dialog()

    # Étape 1 : Type (Film ou Série)
    type_idx = dialog.select(
        "Surprends-moi — Étape 1/3 : Que voulez-vous regarder ?",
        [label for label, _ in MEDIA_TYPES],
    )
    if type_idx < 0:
        return
    _, media_type = MEDIA_TYPES[type_idx]

    # Étape 2 : Ambiance
    mood_idx = dialog.select(
        "Surprends-moi — Étape 2/3 : Quelle ambiance ?",
        [label for label, _, _ in MOODS],
    )
    if mood_idx < 0:
        return
    _, movie_genre, tv_genre = MOODS[mood_idx]
    genre_filter = movie_genre if media_type == "movie" else tv_genre

    # Étape 3 : Durée (si Film)
    max_runtime = None
    if media_type == "movie":
        dur_idx = dialog.select(
            "Surprends-moi — Étape 3/3 : Durée souhaitée ?",
            [label for label, _ in DURATIONS],
        )
        if dur_idx < 0:
            return
        _, max_runtime = DURATIONS[dur_idx]

    dialog.notification(
        "ThoxTV — Surprends-moi",
        "Tirage au sort en cours...",
        xbmcgui.NOTIFICATION_INFO,
        2000,
    )

    params = {
        "language": "fr-FR",
        "sort_by": "popularity.desc",
        "include_adult": "false",
        "vote_count.gte": "80",
        "vote_average.gte": "6.0",
        "page": str(random.randint(1, 5)),
    }
    if genre_filter:
        params["with_genres"] = genre_filter
    if max_runtime is not None:
        params["with_runtime.lte"] = str(max_runtime)

    data = _tmdb_get(f"/discover/{media_type}", params)
    results = (data or {}).get("results") or []

    # Repli sur la page 1 si la page aléatoire était vide
    if not results and params["page"] != "1":
        params["page"] = "1"
        data = _tmdb_get(f"/discover/{media_type}", params)
        results = (data or {}).get("results") or []

    if not results:
        dialog.ok(
            "Surprends-moi — ThoxTV",
            "Impossible de récupérer un titre pour ces critères. Vérifiez votre connexion Internet.",
        )
        return

    chosen = random.choice(results)
    tmdb_id = chosen.get("id")
    if not tmdb_id:
        return

    # Récupère les détails complets + bande-annonce (FR, avec fallback EN pour les vidéos)
    details = _tmdb_get(
        f"/{media_type}/{tmdb_id}",
        {
            "language": "fr-FR",
            "append_to_response": "videos",
            "include_video_language": "fr,en,null",
        },
    )
    if not details:
        details = chosen

    listitem = _build_listitem(media_type, details)
    dialog.info(listitem)
