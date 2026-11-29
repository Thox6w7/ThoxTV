# -*- coding: utf-8 -*-
# plugin.video.alkoflix
# resources/lib/modules/upnext_integration.py

import base64
import copy
import json
from threading import Lock
from modules import kodi_utils, settings

ADDON_ID = kodi_utils.get_addoninfo('id')
SENDER = '%s.SIGNAL' % ADDON_ID

# Vérifie si le service Up Next est installé et activé.
# Le test JSON-RPC est prioritaire, avec un fallback Kodi plus simple.
def service_available():
	try:
		payload = {
			'jsonrpc': '2.0',
			'id': 0,
			'method': 'Addons.GetAddonDetails',
			'params': {
				'addonid': 'service.upnext',
				'properties': ['enabled']
			}
		}
		result = json.loads(kodi_utils.execJSONRPC(json.dumps(payload)))
		return result.get('result', {}).get('addon', {}).get('enabled') is True
	except:
		try: return kodi_utils.get_visibility('System.HasAddon(service.upnext)')
		except: return False

# Envoie un signal JSON-RPC à service.upnext.
def _jsonrpc_notify(sender, message, data):
	try:
		payload = {
			'jsonrpc': '2.0',
			'id': 0,
			'method': 'JSONRPC.NotifyAll',
			'params': {
				'sender': sender,
				'message': message,
				'data': data
			}
		}
		result = json.loads(kodi_utils.execJSONRPC(json.dumps(payload)))
		return result.get('result') == 'OK'
	except:
		return False

# Prépare et envoie les informations attendues par Up Next.
def _upnext_signal(next_info):
	try:
		data = base64.b64encode(json.dumps(next_info).encode('utf-8')).decode('utf-8')
		return _jsonrpc_notify(SENDER, 'upnext_data', [data])
	except:
		return False

# Convertit une valeur en entier sans faire échouer la notification Up Next.
def _safe_int(value, fallback=0):
	try: return int(value)
	except: return fallback

# Identifiant interne utilisé pour éviter de relancer le même épisode.
def _episode_id(meta):
	return '%s:%s:%s' % (meta.get('tmdb_id', ''), meta.get('season', ''), meta.get('episode', ''))

# Prépare les images transmises à la fenêtre Up Next.
def _art(meta):
	poster_main, poster_backup, fanart_main, fanart_backup = settings.get_art_provider()
	poster = settings.resolve_poster_art(meta, meta.get('tmdbposter') or '')
	fanart = settings.resolve_fanart_art(meta, fanart_main, fanart_backup) or ''
	# Up Next peut afficher landscape comme fond : ne pas lui passer
	# une vignette avec titre. L'imagette episode reste disponible en thumb.
	landscape = fanart
	thumb = meta.get('thumb') or meta.get('still') or meta.get('screenshot')
	return {
		'thumb': thumb or landscape,
		'tvshow.clearart': meta.get('clearart') or '',
		'tvshow.clearlogo': settings.resolve_logo_art(meta),
		'tvshow.fanart': fanart,
		'tvshow.landscape': landscape,
		'tvshow.poster': poster
	}

# Formate les données d'un épisode selon la structure attendue par Up Next.
def _episode_payload(meta):
	return {
		'episodeid': _episode_id(meta),
		'tvshowid': str(meta.get('tmdb_id') or meta.get('tvdb_id') or ''),
		'title': meta.get('ep_name') or meta.get('title') or '',
		'art': _art(meta),
		'season': _safe_int(meta.get('season')),
		'episode': _safe_int(meta.get('episode')),
		'showtitle': meta.get('title') or meta.get('tvshowtitle') or '',
		'plot': meta.get('plot') or '',
		'playcount': _safe_int(meta.get('playcount')),
		'rating': meta.get('rating') or 0,
		'firstaired': meta.get('premiered') or meta.get('aired') or meta.get('air_date') or '',
		'runtime': _safe_int(meta.get('duration'))
	}

# Les films d'une saga ne sont pas des épisodes Kodi. On transmet des données
# explicites à Up Next pour qu'il affiche le film suivant, sans construire ni
# remplacer la playlist du film en cours. Les sources restent résolues par alkoFlix.
def _saga_next_part(parts, current_tmdb_id, today=None):
	"""Film suivant sorti, selon l'ordre chronologique TMDb, ou None."""
	if not isinstance(parts, list) or not current_tmdb_id: return None
	from datetime import date
	today = today or date.today().isoformat()
	ordered = sorted((p for p in parts if isinstance(p, dict) and p.get('id')),
		key=lambda p: (str(p.get('release_date') or '9999-12-31'), str(p['id'])))
	position = next((idx for idx, p in enumerate(ordered) if str(p.get('id')) == str(current_tmdb_id)), None)
	if position is None: return None
	for part in ordered[position + 1:]:
		release = str(part.get('release_date') or '')[:10]
		if len(release) == 10 and release <= today and part.get('title'):
			return part
	return None


def _saga_image(path, size):
	if not isinstance(path, str) or not path.startswith('/'): return ''
	return 'https://image.tmdb.org/t/p/%s%s' % (size, path)


def _saga_next_fanart(next_tmdb_id, collection):
	"""Fond neutre deja disponible pour le prochain film, sans requete API.

	On prefere la fiche du prochain film si elle est *deja* en cache local,
	sinon le fond neutre de la collection TMDb recuperee pour Up Next.
	Un backdrop_path brut ne constitue jamais une preuve d'absence de texte.
	"""
	try:
		from caches.meta_cache import MetaCache
		from modules.extra_fanart import verified_neutral_background, SELECTION_VERSION, _art_id
		cache = MetaCache()
		try:
			cached = cache.get('movie', 'tmdb_id', next_tmdb_id)
		finally:
			cache.dbcon.close()
		if isinstance(cached, dict) and str(cached.get('tmdb_id') or '') == str(next_tmdb_id):
			_, _, first, second = settings.get_art_provider()
			selected = settings.resolve_fanart_art(cached, first, second) or ''
			# Le secours Quebec peut deliberement retenir un fond avec titre :
			# on ne le reutilise pas pour le prochain film d'Up Next.
			tags = {}
			for key in ('tmdb_art_languages', 'fanarttv_languages'):
				value = cached.get(key)
				if isinstance(value, dict): tags.update(value)
			if selected and (selected in tags and tags[selected] in ('', 'xx')
				or cached.get('extra_fanarts_selection_version') == SELECTION_VERSION
				and _art_id(selected) == _art_id(cached.get('extra_fanart_primary'))):
				return selected
			neutral = verified_neutral_background(cached)
			if neutral: return neutral
	except Exception:
		# Le cache de metadonnees est facultatif : Up Next ne doit jamais
		# echouer si le cache est verrouille, absent ou invalide.
		pass
	# tmdb_movies_collection() a deja selectionne un fanart sans langue
	# depuis la galerie de la collection. Reutiliser seulement cette preuve.
	if isinstance(collection, dict):
		from modules.extra_fanart import SELECTION_VERSION
		if collection.get('extra_fanarts_selection_version') == SELECTION_VERSION:
			return collection.get('extra_fanart_primary') or ''
	return ''


def _saga_payload(meta, collection_id, saga_name, current=False, next_fanart=''):
	"""Métadonnées compatibles Up Next sans fausse saison ni faux épisode."""
	tmdb_id = str(meta.get('tmdb_id') or meta.get('id') or '')
	poster = meta.get('poster') if current else _saga_image(meta.get('poster_path'), 'w780')
	if current:
		_, _, first, second = settings.get_art_provider()
		fanart = settings.resolve_fanart_art(meta, first, second)
	else:
		# Deja resolu au lancement du film, jamais pendant la notification.
		fanart = next_fanart
	poster, fanart = poster or '', fanart or ''
	return {
		'episodeid': 'saga:%s:%s' % (collection_id, tmdb_id),
		'tvshowid': 'saga:%s' % collection_id,
		'title': meta.get('title') or meta.get('name') or '',
		'showtitle': saga_name,
		'season': '', 'episode': '',
		'plot': meta.get('plot') or meta.get('overview') or '',
		'playcount': 0,
		'art': {'thumb': fanart or poster, 'tvshow.clearart': '', 'tvshow.clearlogo': '',
			'tvshow.fanart': fanart, 'tvshow.landscape': fanart,
			'tvshow.poster': poster},
		'firstaired': meta.get('premiered') or meta.get('release_date') or '',
		'runtime': _safe_int(meta.get('duration'))
	}


# Contexte du fichier réellement lu, mémorisé par SourceSelect au moment de
# sa résolution. Ce contexte ne doit jamais venir d'un autre film ni rester
# valable indéfiniment : il concerne uniquement cette transition Up Next.
def _saga_source_group(current_tmdb_id):
	try:
		from time import time
		stored = kodi_utils.get_property('alkoflix_saga_binge_group') or ''
		if len(stored) > 4096: return ''
		state = json.loads(stored)
		if not isinstance(state, dict) or str(state.get('tmdb_id')) != str(current_tmdb_id): return ''
		age = time() - float(state.get('created') or 0)
		if not 0 <= age <= 300: return ''
		group = state.get('group')
		if not isinstance(group, dict) or not group: return ''
		return json.dumps(group, ensure_ascii=False, separators=(',', ':'))
	except (TypeError, ValueError, OverflowError):
		return ''
	except Exception:
		return ''


def _saga_fallback_minutes():
    """Réglage indépendant d'Up Next épisodes et des fenêtres de notation."""
    try:
        minutes = int(kodi_utils.get_setting('upnext.saga_fallback_minutes', '5'))
        return max(4, min(15, minutes))
    except (TypeError, ValueError, OverflowError, AttributeError):
        return 5


def _saga_fallback_seconds(duration):
    """Temps restant : 5 minutes par défaut, mais jamais dès le début."""
    preferred = _saga_fallback_minutes() * 60
    try:
        duration = float(duration)
        if duration <= 0: return preferred
        # Pour les petits films, ne pas afficher la fenêtre au démarrage.
        return max(30, min(preferred, int(duration * 0.12)))
    except (TypeError, ValueError, OverflowError):
        return preferred


def _saga_notification_timing(candidate, duration):
    """Repère réel du générique, sinon délai anticipé configurable."""
    try:
        from modules.upnext_segments import movie_credit_start
        start = movie_credit_start(candidate, duration)
        if start is not None:
            # Up Next interprète notification_offset comme les secondes écoulées.
            return {'notification_offset': int(start)}, 'générique TheIntroDB'
    except Exception:
        pass
    # Up Next interprète notification_time comme les secondes restantes.
    return {'notification_time': _saga_fallback_seconds(duration)}, 'secours anticipé'


def prepare_saga_movie(meta):
	"""Prépare uniquement au lancement d'un film; aucun appel depuis un widget."""
	if not isinstance(meta, dict) or meta.get('media_type') not in ('movie', 'movies'): return None
	current_id = meta.get('tmdb_id')
	extra = meta.get('extra_info') or {}
	collection_id = extra.get('collection_id') if isinstance(extra, dict) else None
	if not current_id or not collection_id: return None
	if not service_available(): return 'unavailable'
	try:
		from indexers.tmdb_api import tmdb_movies_collection
		collection = tmdb_movies_collection(collection_id) or {}
		part = _saga_next_part(collection.get('parts'), current_id)
		if not part: return None
		next_id = str(part['id'])
		saga_name = collection.get('name') or extra.get('collection_name') or 'Saga'
		# Accepter la proposition Up Next est une demande d'enchaînement automatique,
		# même si les films ouverts normalement utilisent le sélecteur de liens.
		# Le pipeline habituel reste responsable des filtres, du tri et du secours.
		params = {'mode': 'play_media', 'media_type': 'movie', 'tmdb_id': next_id,
			'autoplay': 'true', 'upnext_saga_autoplay': 'true',
			'upnext_saga_from': str(current_id)}
		if meta.get('alkoflix_qc') == '1': params['alkoflix_qc'] = '1'
		group = _saga_source_group(current_id)
		if group: params['bingeGroup'] = group
		next_info = {
			'current_episode': _saga_payload(meta, collection_id, saga_name, current=True),
			'next_episode': _saga_payload(part, collection_id, saga_name,
				next_fanart=_saga_next_fanart(next_id, collection)),
			'play_info': params,
			'play_url': kodi_utils.build_url(params)
		}
		candidate = {}
		try:
			from modules.upnext_segments import movie_prefetch
			candidate = movie_prefetch(meta)
		except Exception as exc:
			try: kodi_utils.logger('UpNext', 'Repère générique saga indisponible | %s' % type(exc).__name__, level='warning')
			except Exception: pass
		return PreparedSagaMovie(meta, next_info, candidate)
	except Exception as exc:
		try: kodi_utils.logger('UpNext', 'Préparation saga indisponible | %s' % type(exc).__name__, level='warning')
		except Exception: pass
		return None


class PreparedSagaMovie:
	"""Publication unique après le démarrage vidéo : aucune requête réseau ici."""
	def __init__(self, meta, info, candidate=None):
		self.meta, self.info, self.candidate = meta, info, candidate or {}
		self._lock = Lock()
		self.attempted, self.sent = False, False

	def publish(self, player=None):
		if not self._lock.acquire(False): return False
		try:
			if self.attempted: return self.sent
			if player is not None and (not player.isPlayingVideo()
				or player.playback_event in ('stop', 'error')): return False
			self.attempted = True
			info = copy.deepcopy(self.info)
			try: duration = player.getTotalTime() if player is not None else 0
			except Exception: duration = 0
			timing, timing_source = _saga_notification_timing(self.candidate, duration)
			info.update(timing)
			self.sent = _upnext_signal(info)
			try:
				kodi_utils.logger('UpNext', 'Saga | film=%s | suivant=%s | timing=%s | transmis=%s' % (
					self.meta.get('tmdb_id'), self.info['next_episode']['episodeid'], timing_source, self.sent),
					level='info' if self.sent else 'warning')
			except Exception: pass
			return self.sent
		finally: self._lock.release()


# Prépare les paramètres de lecture que Up Next renverra à alkoFlix.
def _next_play_info(current_meta, next_meta, next_params, autoplay=True):
	params = dict(next_params)
	if current_meta.get('alkoflix_qc') == '1': params['alkoflix_qc'] = '1'
	binge_group = ''
	try: binge_group = kodi_utils.get_property('alkoflix_binge_group') or ''
	except: binge_group = ''

	# En mode Up Next, lorsqu'un premier lien a été choisi manuellement,
	# le groupe de continuité permet de poursuivre automatiquement avec
	# un lien similaire, même si l'autoplay global des épisodes est désactivé.
	# Sans groupe mémorisé, on conserve le comportement demandé par l'appelant.
	upnext_binge_autoplay = bool(binge_group and not autoplay)
	params.update({
		'mode': 'play_media',
		'media_type': 'episode',
		'autoplay': 'true' if (autoplay or upnext_binge_autoplay) else 'false',
		'nextep_handoff': _episode_id(current_meta),
		'tmdb_id': next_meta.get('tmdb_id') or params.get('tmdb_id'),
		'season': next_meta.get('season') or params.get('season'),
		'episode': next_meta.get('episode') or params.get('episode'),
		'tvshowtitle': next_meta.get('rootname') or next_meta.get('title') or params.get('tvshowtitle', '')
	})
	if binge_group: params['bingeGroup'] = binge_group
	if upnext_binge_autoplay: params['upnext_binge_autoplay'] = 'true'
	# Si la séance a été lancée par le player TMDb Helper Play, les épisodes
	# suivants qui partent déjà en autoplay gardent cette même intention. Cela
	# permet de rester en lecture directe même si les filtres doivent être ignorés,
	# sans modifier le comportement normal de l'addon ni celui du player Select.
	try:
		if current_meta.get('tmdbh_force_play') and (autoplay or upnext_binge_autoplay):
			params['tmdbh_player'] = 'true'
			params['force_play'] = 'true'
	except: pass
	if next_meta.get('custom_title'): params['custom_title'] = next_meta.get('custom_title')
	if next_meta.get('custom_year'): params['custom_year'] = next_meta.get('custom_year')
	# Les champs custom/anime peuvent déjà venir de nextep_playback_info(). On les
	# conserve explicitement pour service.upnext, qui renverra ces paramètres au clic.
	for key in ('custom_season', 'custom_episode', 'episode_group_id', 'episode_subgroup_id', 'anime_context', 'anime_include_episode_groups', 'anime_group_id', 'parent_fav_type'):
		if key in next_params and next_params.get(key) not in ('', None): params[key] = next_params.get(key)
	return params

# Prépare toutes les données réseau AVANT de remettre l'URL au lecteur Kodi.
def prepare(meta, autoplay=True, with_segments=True):
	if not service_available(): return 'unavailable'
	try:
		current_meta = copy.deepcopy(meta)
		from modules.episode_tools import nextep_playback_info
		next_meta_source = copy.deepcopy(meta)
		next_meta, next_params = nextep_playback_info(next_meta_source)
		if next_params == 'error': return None
		has_next = isinstance(next_params, dict)
		if not has_next and next_params != 'no_next_episode': return None
		play_info = _next_play_info(current_meta, next_meta, next_params, autoplay) if has_next else {}

		next_info = {
			'current_episode': _episode_payload(current_meta),
			'next_episode': _episode_payload(next_meta) if has_next else {},
			'play_info': play_info
		}
		if has_next:
			# Up Next queues this playable plugin route in Kodi, then advances its
			# own playlist. Every episode receives a fresh resolver handle instead
			# of replacing the stream behind the first episode's playlist entry.
			next_info['play_url'] = kodi_utils.build_url(play_info)
		candidate = {}
		if with_segments:
			try:
				from modules.upnext_segments import prefetch
				candidate = prefetch(current_meta)
			except Exception as exc:
				try: kodi_utils.logger('UpNext', 'Préparation des repères indisponible : %s' % type(exc).__name__, level='warning')
				except Exception: pass
		return PreparedNext(current_meta, next_info, candidate)
	except:
		return None


class PreparedNext:
	"""One prepared episode, published once from onAVStarted without HTTP."""
	def __init__(self, meta, info, candidate):
		self.meta, self.info, self.candidate = meta, info, candidate
		self._lock = Lock()
		self.attempted, self.sent = False, False

	def publish(self, player=None):
		if not self._lock.acquire(False): return False
		try:
			if self.attempted: return self.sent
			if player is not None:
				if (not player.isPlayingVideo() or player.playback_event in ('stop', 'error')
						or not settings.use_upnext_episode()): return False
			self.attempted = True
			info = copy.deepcopy(self.info)
			markers = {}
			if player is not None:
				try:
					from modules.upnext_segments import prepared_markers
					markers = prepared_markers(self.meta, self.candidate, player.getTotalTime())
				except Exception: pass
			info.update(markers)
			self.sent = _upnext_signal(info)
			try:
				kodi_utils.logger('UpNext', 'Transmission au démarrage | courant=%s | suivant=%s | segments=%s | générique=%s | succès=%s' % (
					info['current_episode']['episodeid'], info.get('next_episode', {}).get('episodeid', 'fin'),
					len(markers.get('skip_segments', [])), 'notification_offset' in markers, self.sent),
					level='info' if self.sent else 'warning')
			except Exception: pass
			return self.sent
		finally:
			self._lock.release()


def send(meta, notification_time, autoplay=True, player=None):
	"""Compatibility entry point; normal playback uses prepare before start."""
	prepared = prepare(meta, autoplay=autoplay, with_segments=player is not None)
	if prepared is None or prepared == 'unavailable': return prepared
	return prepared.publish(player)
