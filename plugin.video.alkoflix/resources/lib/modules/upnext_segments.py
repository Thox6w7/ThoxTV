# -*- coding: utf-8 -*-
"""Read-only TheIntroDB v4 adapter. Up Next owns all playback decisions."""
import hashlib
import json
import math
from time import monotonic
from datetime import timedelta

API_URL = 'https://api.theintrodb.org/v4/media'


def _number(value):
    if isinstance(value, bool):
        raise ValueError('boolean timestamp')
    result = float(value)
    if not math.isfinite(result):
        raise ValueError('non-finite timestamp')
    return result


def query_for(meta, duration):
    """Use canonical TMDb aired coordinates, never custom display numbering."""
    try:
        duration = _number(duration)
        season, episode = int(meta['season']), int(meta['episode'])
        tmdb_id = int(meta['tmdb_id'])
        if duration <= 0 or season < 0 or episode < 1 or tmdb_id < 1:
            return None
        return {'tmdb_id': tmdb_id, 'season': season, 'episode': episode,
                'mapping': 'official', 'duration_ms': int(round(duration)) * 1000,
                'merge_unknown': 'false', 'details': 'true'}
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def prefetch(meta):
    """Fetch a version-labelled candidate before Kodi knows the stream duration.

    v4 accepts media lookups without duration_ms. Never apply this candidate
    until group_duration_ms has been checked against the actual playing file.
    """
    try:
        tmdb_id, season, episode = int(meta['tmdb_id']), int(meta['season']), int(meta['episode'])
        if tmdb_id < 1 or season < 0 or episode < 1:
            return {}
    except (KeyError, TypeError, ValueError, OverflowError):
        return {}
    query = {'tmdb_id': tmdb_id, 'season': season, 'episode': episode,
             'mapping': 'official', 'merge_unknown': 'false', 'details': 'true'}
    return _fetch_payload(meta, query)


def prepared_markers(meta, candidate, duration):
    """No HTTP here: use an exact-duration cache or a validated candidate."""
    query = query_for(meta, duration)
    if query is None:
        return {}
    cache = None
    try:
        from caches.main_cache import MainCache
        cache = MainCache()
        cached = cache.get(_cache_key(query))
        if isinstance(cached, dict):
            data = cached.get('payload', cached)
            if data:
                return to_upnext(data, duration)
    except Exception:
        pass
    finally:
        if cache is not None:
            try: cache.dbcon.close()
            except Exception: pass
    # A duration-less lookup must identify its release version. Do not guess
    # timestamps from TMDb's runtime or accept an unlabelled group.
    if not isinstance(candidate, dict) or candidate.get('group_duration_ms') is None:
        return {}
    return to_upnext(candidate, duration)


def to_upnext(data, duration):
    """Validate millisecond ranges and translate to Up Next's seconds."""
    result = {}
    if not isinstance(data, dict) or data.get('type') != 'tv':
        return result
    try:
        duration = _number(duration)
        group_duration = data.get('group_duration_ms')
        if group_duration is not None and abs(_number(group_duration) / 1000 - duration) > 5:
            return result
    except (TypeError, ValueError, OverflowError):
        return result
    segments = []
    for kind in ('intro', 'recap'):
        ranges = data.get(kind)
        if not isinstance(ranges, list):
            continue
        for item in ranges:
            try:
                if not isinstance(item, dict) or 'start_ms' not in item:
                    continue
                start = 0 if item['start_ms'] is None else _number(item['start_ms']) / 1000
                end = _number(item['end_ms']) / 1000
                if 0 <= start < end < duration:
                    segment = {'kind': kind, 'start': start, 'end': end}
                    if segment not in segments:
                        segments.append(segment)
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
    if segments:
        result['skip_segments'] = sorted(segments, key=lambda item: item['start'])
    credits = []
    for item in data.get('credits', []) if isinstance(data.get('credits'), list) else []:
        try:
            start = _number(item['start_ms']) / 1000
            if 0 < start < duration:
                credits.append(start)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    if credits:
        result['notification_offset'] = min(credits)
    return result


def log(meta, message, level='info'):
    # Only identifiers and outcomes: no stream URLs, credentials or raw replies.
    try:
        from modules import kodi_utils
        kodi_utils.logger('UpNext', 'TMDb=%s S%sE%s | %s' % (
            meta.get('tmdb_id', '?'), meta.get('season', '?'),
            meta.get('episode', '?'), message), level=level)
    except Exception:
        pass


def _summary(data, markers, duration):
    if markers:
        return '%s segment(s), générique=%s' % (
            len(markers.get('skip_segments', [])),
            'oui' if 'notification_offset' in markers else 'non')
    try:
        group_duration = data.get('group_duration_ms')
        if group_duration is not None and abs(_number(group_duration) / 1000 - duration) > 5:
            return 'repères rejetés : durée de version incompatible'
    except (TypeError, ValueError, OverflowError):
        return 'repères rejetés : durée de version invalide'
    if any(data.get(kind) for kind in ('intro', 'recap', 'credits')):
        return 'repères rejetés : format ou bornes invalides'
    return 'aucun repère disponible'


def _cache_key(query):
    return 'upnext_segments_v4_' + hashlib.sha256(
        json.dumps(query, sort_keys=True).encode('utf-8')).hexdigest()


def _fetch_payload(meta, query, accepted_types=('tv',)):
    """Bounded, cached HTTP used only during preparation, outside callbacks."""
    cache = None
    started = monotonic()
    key = _cache_key(query)
    try:
        from caches.main_cache import MainCache
        cache = MainCache()
        cached = cache.get(key)
        if isinstance(cached, dict):
            # Accept entries from the first test ZIP as well as labelled entries.
            data = cached.get('payload', cached)
            log(meta, 'Cache TheIntroDB (%s) : données prêtes avant lecture' % cached.get('status', 'ancien résultat'))
            return data
        import requests
        with requests.get(API_URL, params=query, timeout=(2, 3),
                          headers={'User-Agent': 'alkoFlix/2.3.18'},
                          allow_redirects=False) as response:
            status = 'HTTP %s' % response.status_code
            if response.status_code == 404:
                data, expiration = {}, timedelta(hours=6)
            elif response.status_code == 200:
                data, expiration = response.json(), timedelta(days=7)
                if not isinstance(data, dict) or data.get('type') not in accepted_types:
                    log(meta, 'TheIntroDB HTTP 200 : réponse de format inattendu ; fonctionnement habituel conservé', 'warning')
                    cache.set(key, {'payload': {}, 'status': 'format invalide'},
                              expiration=timedelta(minutes=10))
                    return {}
            else:
                # Brief backoff for rate limits and unavailable upstream services.
                data, expiration = {}, timedelta(minutes=10)
        cache.set(key, {'payload': data, 'status': status}, expiration=expiration)
        elapsed = int((monotonic() - started) * 1000)
        if status not in ('HTTP 200', 'HTTP 404'):
            log(meta, 'TheIntroDB %s (%s ms) : recherche indisponible, nouvel essai après 10 min ; fonctionnement habituel conservé' % (status, elapsed), 'warning')
        else:
            log(meta, 'TheIntroDB %s (%s ms) : préparation terminée avant lecture' % (status, elapsed))
        return data
    except Exception as exc:
        # Exception class only; exception strings can contain URLs or proxy data.
        error = type(exc).__name__
        reason = 'délai réseau dépassé' if 'timeout' in error.lower() else 'erreur de récupération'
        log(meta, 'TheIntroDB : %s (%s, %s ms) ; fonctionnement habituel conservé' % (
            reason, error, int((monotonic() - started) * 1000)), 'warning')
        if cache is not None:
            try:
                cache.set(key, {'payload': {}, 'status': error}, expiration=timedelta(minutes=10))
            except Exception:
                pass
        return {}
    finally:
        if cache is not None:
            try:
                cache.dbcon.close()
            except Exception:
                pass


def fetch(meta, duration):
    """Compatibility lookup for a known stream duration, outside AV callbacks."""
    query = query_for(meta, duration)
    if query is None:
        log(meta, 'Recherche ignorée : identité, épisode ou durée invalide')
        return {}
    return to_upnext(_fetch_payload(meta, query), duration)


# Les films disposent aussi d'un repère de générique dans TheIntroDB v4.
# Préchargement uniquement après qu'un prochain film de saga a été identifié,
# avant la lecture native ; zéro HTTP depuis onAVStarted et depuis les widgets.
def movie_prefetch(meta):
    try:
        movie_id = int(meta.get('tmdb_id') or 0)
        if movie_id < 1: return {}
    except (TypeError, ValueError, OverflowError):
        return {}
    return _fetch_payload(meta, {
        'tmdb_id': movie_id, 'merge_unknown': 'false', 'details': 'true'
    }, accepted_types=('movie',))


def movie_credit_start(candidate, duration):
    """Seul un repère associé à la MÊME version/durée est exploitable.

    Les éditions longues et les versions cinéma peuvent différer de plusieurs
    minutes. En l'absence de version fiable, Up Next utilisera le secours.
    """
    if not isinstance(candidate, dict) or candidate.get('type') != 'movie':
        return None
    try:
        duration = _number(duration)
        group_duration = candidate.get('group_duration_ms')
        if duration <= 0 or group_duration is None:
            return None
        if abs(_number(group_duration) / 1000 - duration) > 5:
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    starts = []
    credit_segments = candidate.get('credits')
    if not isinstance(credit_segments, list):
        return None
    for item in credit_segments:
        try:
            if not isinstance(item, dict):
                continue
            start = _number(item['start_ms']) / 1000
            end = item.get('end_ms')
            if end is not None and _number(end) / 1000 <= start:
                continue
            # Défense contre des annotations aberrantes/mal rattachées.
            if duration * 0.6 <= start < duration - 20:
                starts.append(start)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return min(starts) if starts else None
