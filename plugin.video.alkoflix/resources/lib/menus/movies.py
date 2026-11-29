# -*- coding: utf-8 -*-
# plugin.video.alkoflix
# resources/lib/menus/movies.py

import sys
import time
from threading import Thread
from indexers.metadata import movie_meta, cached_movie_meta, rpdb_get, tmdb_image_base
from caches.watched_cache import get_watched_info_movie, get_watched_status_movie, get_bookmarks, get_resumetime, set_resumetime
from caches.meta_cache import MetaCache
from caches.favourites_cache import favourites_context_label, favourite_type_from_context, collection_favourite_type_from_saga_type
from modules.account_menus import manager_entries
from modules.extra_fanart import item_art as extra_fanart_art, verified_neutral_background
from modules import kodi_utils, settings, user_ratings, custom_art, parental_control
#from modules.utils import manual_function_import, get_datetime, make_thread_list_enumerate, chunks
from modules.utils import manual_function_import, get_datetime, TaskPool, chunks
# logger = kodi_utils.logger

# Alias locaux pour éviter les accès répétés aux modules pendant la construction des listes.
movie_meta_function, cached_movie_meta_function, get_datetime_function, default_duration = movie_meta, cached_movie_meta, get_datetime, 5400
get_watched_function, get_watched_info_function = get_watched_status_movie, get_watched_info_movie
KODI_VERSION, make_cast_list = kodi_utils.get_kodi_version(), kodi_utils.make_cast_list
string, ls, build_url, get_infolabel = str, kodi_utils.local_string, kodi_utils.build_url, kodi_utils.get_infolabel
remove_meta_keys, dict_removals = kodi_utils.remove_meta_keys, kodi_utils.movie_dict_removals
run_plugin, container_refresh, container_update = 'RunPlugin(%s)', 'Container.Refresh(%s)', 'Container.Update(%s)'
fanart_empty = ''
poster_empty = kodi_utils.media_path('box_office.png')
item_jump = kodi_utils.media_path('item_jump.png')
item_next = kodi_utils.media_path('item_next.png')
watched_str, unwatched_str = ls(32642), ls(32643)
favmanager_str, extras_str, options_str, recomm_str = 'Favoris (alkoFlix)', 'Info & Extra', 'Options (alkoFlix)', '%s...' % ls(32503)
trailer_str = 'Bande annonce'
hide_str, clearprog_str, play_str = ls(32648), ls(32651), '%s...' % ls(32174)
nextpage_str, switchjump_str, jumpto_str = ls(32799), ls(32784), ls(32964)

ANIMATION_GENRE_NAMES = ('animation', 'dessin animé', 'dessins animés')
DEFAULT_MOVIE_EXCLUDED_GENRE_IDS = {'16', '99', '10770'}
DEFAULT_MOVIE_EXCLUDED_GENRE_NAMES = {
	'animation', 'anime', 'animé', 'dessin animé', 'dessins animés',
	'documentary', 'documentaire',
	'tv movie', 'téléfilm', 'telefilm'
}

def _normal_genre_ids(values):
	try:
		if isinstance(values, (list, tuple, set)): source = values
		else: source = str(values or '').replace('|', ',').split(',')
		return {str(item or '').strip() for item in source if str(item or '').strip()}
	except: return set()

def _normal_genre_names(values):
	try:
		if isinstance(values, (list, tuple, set)): source = values
		else: source = str(values or '').split(',')
		return {str(item or '').strip().lower() for item in source if str(item or '').strip()}
	except: return set()

def _meta_has_animation_genre(genre):
	return bool(_normal_genre_names(genre).intersection(ANIMATION_GENRE_NAMES))

def _row_has_excluded_default_movie_genre(row):
	try: return bool(_normal_genre_ids((row or {}).get('genre_ids')).intersection(DEFAULT_MOVIE_EXCLUDED_GENRE_IDS))
	except: return False

def _meta_has_excluded_default_movie_genre(meta):
	try:
		genre_ids = _normal_genre_ids((meta or {}).get('genre_ids'))
		genre_names = _normal_genre_names((meta or {}).get('genre'))
		return bool(genre_ids.intersection(DEFAULT_MOVIE_EXCLUDED_GENRE_IDS) or genre_names.intersection(DEFAULT_MOVIE_EXCLUDED_GENRE_NAMES))
	except: return False

def _collection_special_saga_context(action, params):
	# Les dossiers de collection TMDb ouverts depuis Famille / Animation / Anime
	# restent des endpoints movie/collection, mais ils ne doivent pas subir les
	# exclusions du tiroir Films général. Sinon les films d'animation japonais
	# sont bien récupérés de TMDb, puis supprimés juste avant l'affichage Kodi.
	action = str(action or '')
	if action != 'tmdb_movies_collection': return False
	params = params or {}
	saga_type = str(params.get('saga_type') or '').strip().lower()
	fav_type = str(params.get('fav_type') or '').strip().lower()
	native_type = str(params.get('native_type') or '').strip().lower()
	family_type = str(params.get('family_type') or '').strip().lower()
	return saga_type in ('family', 'animation', 'anime') or fav_type in ('collection_family', 'collection_animation', 'collection_anime') or native_type in ('anime_movie',) or family_type in ('movie_family', 'movie_animation')

def _exclude_animation_for_action(action, params):
	action = str(action or '')
	# « Parce que vous avez regardé... » est une recommandation personnelle.
	# Elle doit pouvoir recommander un documentaire/film d'animation même si le
	# tiroir Films général masque normalement ces genres pour éviter les doublons.
	if str((params or {}).get('because_you_watched', '')).lower() == 'true': return False
	# Une collection TMDb est déjà un endpoint précis de saga. Elle ne doit jamais
	# repasser dans les exclusions du tiroir Films général, sinon les sagas Famille,
	# Animation et Anime se retrouvent vidées après récupération TMDb.
	if action == 'tmdb_movies_collection': return False
	# Les favoris et les listes utilisateur doivent afficher ce que l'utilisateur
	# a réellement ajouté à la liste. On ne les recoupe pas par tiroir de menu.
	if action.startswith('favourites_'): return False
	if _collection_special_saga_context(action, params): return False
	if str(params.get('exclude_animation', '')).lower() == 'true': return True
	if not action: return False
	if action.startswith(('tmdb_moviesanime_', 'trakt_moviesanime_', 'tmdb_movies_family_', 'tmdb_movies_documentary_', 'tmdb_movies_tv_movie_')): return False
	if action in ('tmdb_movies_search', 'tmdb_movies_search_collections', 'tmdb_movies_company', 'tmdb_movies_discover', 'tmdb_movies_keyword'): return False
	if action.startswith(('tmdb_movies_', 'trakt_movies_', 'imdb_movies_')): return True
	return False

def _exclude_default_movie_genres_for_action(action, params):
	# Une recommandation « Parce que vous avez regardé... » doit suivre le média
	# regardé, y compris lorsqu'il s'agit d'un documentaire. Ne pas lui appliquer
	# les exclusions structurelles du tiroir Films général.
	if str((params or {}).get('because_you_watched', '')).lower() == 'true': return False
	# Menu Films natif : les contenus spécialisés doivent rester dans leurs tiroirs
	# dédiés (Docus & Télé, Dessins animés, Animés japonais, Famille).
	# On exclut donc un média dès qu'il porte l'un de ces genres, même en multi-genre.
	action = str(action or '')
	# Une collection TMDb est une saga explicite, pas une liste générale de films.
	# Elle doit afficher les films de la collection, même si ceux-ci sont Animation,
	# Famille, Documentaire ou Téléfilm.
	if action == 'tmdb_movies_collection': return False
	if action.startswith('favourites_'): return False
	if str(params.get('exclude_default_movie_genres', '')).lower() == 'true': return True
	if _catalogue_only_enabled(params): return False
	fav_type = str(params.get('fav_type', '') or '').lower()
	native_type = str(params.get('native_type', '') or '').lower()
	family_type = str(params.get('family_type', '') or '').lower()
	documentary_type = str(params.get('documentary_type', '') or '').lower()
	if _collection_special_saga_context(action, params): return False
	if native_type in ('anime_movie',) or family_type or documentary_type: return False
	if fav_type in ('movie_family', 'movie_animation', 'anime_movie', 'movie_documentary', 'movie_tv_movie', 'movie_concerts', 'movie_spectacles', 'collection_family', 'collection_animation', 'collection_anime'): return False
	action = str(action or '')
	if not action: return False
	if action.startswith(('tmdb_moviesanime_', 'trakt_moviesanime_', 'tmdb_movies_family_', 'tmdb_movies_documentary_', 'tmdb_movies_tv_movie_')): return False
	if action in ('tmdb_movies_search', 'tmdb_movies_search_collections', 'tmdb_movies_company', 'tmdb_movies_discover', 'tmdb_movies_keyword'): return False
	# Seulement les listes générales du tiroir Films doivent être nettoyées pour
	# éviter les doublons avec Anime / Animation / Docus & Télé. Les listes
	# personnelles et de suivi (Trakt, MDBList, TMDb, IMDb, En cours, Vu récemment,
	# Favoris) doivent afficher exactement ce que l'utilisateur suit ou a regardé.
	if action.startswith(('tmdb_movies_', 'trakt_movies_', 'imdb_movies_')): return True
	return False


def _ignore_menu_hide_watched_for_action(action):
	# Les recherches et Discover doivent rester indépendants du réglage global
	# « Masquer les éléments vus dans les menus ». Sinon une recherche peut
	# retourner peu ou pas de résultats simplement parce que l'utilisateur a déjà
	# vu certains titres.
	action = str(action or '')
	return action in (
		'watched_movies',
		'tmdb_movies_search',
		'tmdb_movies_search_collections',
		'tmdb_movies_keyword',
		'tmdb_movies_discover'
	)


def _ignore_unreleased_filter_for_action(action, params=None):
	# Les recherches manuelles et le menu « À venir » doivent rester accessibles
	# même si l'utilisateur masque les films non sortis dans les menus généraux.
	action = str(action or '')
	if action in ('trakt_catalogue_movies', 'trakt_catalogue_combined_worker'):
		list_type = str((params or {}).get('trakt_list_type') or '').strip().lower()
		return list_type in ('anticipated', 'calendar_movies')
	return action in (
		'tmdb_movies_search',
		'tmdb_movies_search_collections',
		'tmdb_movies_keyword',
		'tmdb_movies_upcoming'
	)


def _movie_date_is_future(release_date, current_date_text):
	try:
		release_date = str(release_date or '')[:10]
		if len(release_date) != 10: return False
		return release_date > current_date_text
	except: return False



def _catalogue_only_enabled(params):
	return str((params or {}).get('catalogue_only', '') or '').strip().lower() in ('1', 'true', 'yes', 'on')


def _favourite_type_for_action(action, params, meta=None):
	# Contexte du menu d'abord, puis fallback genres TMDb pour les widgets de skin.
	return favourite_type_from_context('movie', params, action, meta)


# Appelle les endpoints TMDb avec un tri contextuel optionnel, tout en gardant
# les signatures existantes intactes pour les dossiers qui ne supportent pas encore
# ce mode. Le fallback évite de casser un menu entier si une fonction n'a pas été
# prévue pour le tri régional strict.
def _tmdb_context_filter_page(data, context_sort=''):
	if not context_sort: return data
	try:
		from indexers.tmdb_api import _tmdb_filter_context_results, _tmdb_context_sort_results
		data = _tmdb_filter_context_results(data or {}, 'movie', context_sort)
		if isinstance(data, dict):
			data = dict(data)
			data['results'] = _tmdb_context_sort_results(data.get('results', []) or [], context_sort, 'movie')
		return data
	except: return data


def _call_tmdb_page_function(function, page_no, context_sort=''):
	if context_sort:
		try: return function(page_no, context_sort)
		except TypeError: pass
	return _tmdb_context_filter_page(function(page_no), context_sort)


def _call_tmdb_special_function(function, function_var, page_no, context_sort='', provider_region=None, is_provider=False):
	# Les fonctions de plateformes/diffuseurs qui acceptent une région ont la
	# signature (id, page, region, tri). Même si region est vide, il faut passer
	# le 4e argument, sinon le tri se retrouve accidentellement dans region.
	if context_sort:
		if is_provider:
			try: return function(function_var, page_no, provider_region, context_sort) or {}
			except TypeError: pass
		try: return function(function_var, page_no, context_sort) or {}
		except TypeError: pass
	if is_provider and provider_region not in ('', None):
		try: return _tmdb_context_filter_page(function(function_var, page_no, provider_region) or {}, context_sort)
		except TypeError: pass
	return _tmdb_context_filter_page(function(function_var, page_no) or {}, context_sort)


def _default_tmdb_special_context_sort(action, params_get):
	# Les dossiers de plateformes/diffuseurs doivent ouvrir sur les nouveautés,
	# comme les genres. Le choix contextuel reste prioritaire si l'utilisateur
	# sélectionne Popularité / Mieux notés / Aléatoire.
	explicit = params_get('genre_sort', '')
	if explicit: return explicit
	action = str(action or '')
	if action.endswith('_watch_provider') or action.endswith('_networks') or action in ('tmdb_movies_networks',):
		return 'date'
	return ''


TMDB_SOURCE_PAGE_SIZE = 20
ALKOPASTE_CATALOGUE_PAGE_SIZE = 20

def _safe_int(value, default=1):
	try: return int(value)
	except: return default

def _tmdb_result_rows(data):
	try:
		return [i for i in (data.get('results', []) or []) if isinstance(i, dict) and i.get('id')]
	except: return []


def _tmdb_result_ids(data):
	try:
		return [i.get('id') for i in _tmdb_result_rows(data)]
	except: return []

def _tmdb_page_number(data, fallback=1):
	try: return max(1, int((data or {}).get('page') or fallback or 1))
	except: return max(1, _safe_int(fallback, 1))

def _tmdb_total_pages(data, fallback=1):
	try: return max(1, int((data or {}).get('total_pages') or fallback or 1))
	except: return max(1, _safe_int(fallback, 1))


class Movies:
	def __init__(self, params):
		self.params = params
		self.items, self.new_page, self.total_pages = [], {}, None
		self.id_type, self.list, self.action, self.exit_list_params = (
			self.params.get('id_type', 'tmdb_id'),
			self.params.get('list', []),
			self.params.get('action'),
			self.params.get('exit_list_params')
		)
		self.append = self.items.append
		self.current_date = get_datetime_function()
		self.current_date_text = get_datetime_function(string=True)
		# Paramètres utilisés pour récupérer les métadonnées et les images selon la configuration utilisateur.
		self.meta_user_info = settings.metadata_user_info()
		self.watched_indicators = settings.watched_indicators()
		self.watched_info = get_watched_info_function(self.watched_indicators)
		self.bookmarks = get_bookmarks(self.watched_indicators, 'movie')
		self.include_year_in_title = settings.include_year_in_title('movie')
		self.media_click_opens_info = settings.media_click_opens_info()
		# Info & Extra utilise la fenêtre d'information native du skin.
		self.open_extras = False
		# Menu contextuel natif : ordre fixe, entrées externes selon services autorisés.
		self.cm_sort = settings.context_menu_sort()
		self.cm_services = settings.context_menu_services()
		self.rpdb_enabled = self.meta_user_info['extra_rpdb_movies']
		self.fanart_enabled = self.meta_user_info['extra_fanart_enabled']
		# Conserve l'identifiant brut du catalogue Stremio pendant la lecture.
		# Utilisé notamment par les catalogues personnalisés qui fournissent un ID interne en plus de TMDb/IMDb.
		self.catalogue_id = self.params.get('catalogue_id') or self.params.get('catalog_id') or ''
		self.is_widget = kodi_utils.external_browse()
		self.widget_hide_watched = self.is_widget and self.meta_user_info['widget_hide_watched']
		self.discover_hide_watched = self.params.get('discover_hide_watched', 'false') == 'true'
		self.menu_hide_watched = (not self.is_widget) and self.meta_user_info.get('menu_hide_watched', False) and not _ignore_menu_hide_watched_for_action(self.action)
		self.hide_unreleased_movies = settings.hide_unreleased_movies() and not _ignore_unreleased_filter_for_action(self.action, self.params)
		if not self.exit_list_params: self.exit_list_params = get_infolabel('Container.FolderPath')
		self.watched_title = ('alkoFlix', 'Trakt', 'MDBList')[self.watched_indicators]
		self.watchlist_label = settings.watchlist_context_label()
		self.poster_main, self.poster_backup, self.fanart_main, self.fanart_backup = settings.get_art_provider()
		self.user_ratings = user_ratings.get_active_ratings_index()
		self.parental_blocked = False
		self.exclude_animation_content = _exclude_animation_for_action(self.action, self.params)
		self.exclude_default_movie_genres = _exclude_default_movie_genres_for_action(self.action, self.params)
		self.tmdb_sort_offset = 0
		self._tmdb_full_raw_rows = []
		self.catalogue_only = _catalogue_only_enabled(self.params)
		self._catalogue_only_ids = None
		self._recommendation_section_ids = None


	def _catalogue_only_allowed(self, tmdb_id):
		if not self.catalogue_only:
			return True
		try:
			if self._catalogue_only_ids is None:
				from magneto.alkopaste import alkopaste_catalogue_all_id_set
				self._catalogue_only_ids = alkopaste_catalogue_all_id_set('film')
			return str(tmdb_id or '').strip() in self._catalogue_only_ids
		except Exception as e:
			kodi_utils.logger('catalogue-only movie filter skipped', str(e))
			return True

	def _fast_tmdb_search(self):
		# Une réponse de recherche sommaire ne fournit ni les traductions ni le pays des affiches.
		if self.meta_user_info['language'] != 'en-US' or self.meta_user_info['image_language'] != 'en-US':
			return False
		return self.action in ('tmdb_movies_search', 'tmdb_movies_keyword')

	def _set_tmdb_source(self, data, page_no, fetcher=None):
		# Prépare une page source ; la collecte commune pagine après les filtres.
		current_page = _tmdb_page_number(data, page_no)
		total_pages = _tmdb_total_pages(data, current_page)
		start_skip = max(0, _safe_int(self.params.get('tmdb_full_skip', '0'), 0))
		rows = _tmdb_result_rows(data)
		if start_skip:
			rows = rows[start_skip:] if start_skip < len(rows) else []
		if self.hide_unreleased_movies:
			rows = [i for i in rows if not _movie_date_is_future(i.get('release_date') or i.get('primary_release_date'), self.current_date_text)]
		if self.exclude_default_movie_genres:
			rows = [i for i in rows if not _row_has_excluded_default_movie_genre(i)]
		ids = [i.get('id') for i in rows if i.get('id')]
		self.tmdb_sort_offset = start_skip
		self.list = ids
		self._tmdb_full_raw_rows = rows
		return current_page, total_pages

	def _carry_context_to_next_page(self, params_get):
		# Les dossiers thématiques (Famille, Docus, Animation, Anime, Sagas)
		# doivent garder leur contexte quand Kodi ajoute « Page suivante ».
		# Sans ces clés, les favoris ajoutés depuis une page suivante peuvent
		# retomber dans les favoris globaux movie/tvshow.
		for key in ('fav_type', 'family_type', 'documentary_type', 'native_type', 'saga_type', 'catalogue_id', 'catalog_id', 'catalogue_section', 'catalogue_sort', 'catalogue_filter_type', 'catalogue_filter_value', 'catalogue_group1', 'catalogue_group2', 'exclude_animation', 'provider_region', 'hide_watched_items', 'discover_hide_watched', 'watched_indicators', 'genre_sort', 'list_sort', 'list_random_seed', 'catalogue_only', 'because_you_watched', 'recommendation_group', 'recommendation_catalogue_section', 'progress_group', 'progress_catalogue_section'):
			value = params_get(key)
			if value not in ('', None) and key not in self.new_page:
				self.new_page[key] = value

	def build_movie_search_content(self, _position, item):
		try:
			# Variante légère pour les recherches : aucune récupération meta complète,
			# aucun appel Fanart.tv/RPDb. On utilise directement la réponse TMDb.
			image_resolution = settings.get_resolution()
			tmdb_id = item.get('id')
			if not tmdb_id: return
			title = item.get('title') or item.get('name') or item.get('original_title') or ''
			if not title: return
			year = str(item.get('release_date') or '')[:4]
			label = '%s (%s)' % (title, year) if self.include_year_in_title and year else title
			poster_path = item.get('poster_path')
			search_poster = tmdb_image_base % (image_resolution['poster'], poster_path) if poster_path else poster_empty
			# Une recherche ne renseigne pas la langue de l'affiche. Le cache de
			# fiche (déjà validé pour les préférences courantes) est prioritaire.
			# Sans cache, conserver l'affiche de recherche uniquement dans ce
			# parcours rapide EN/EN : aucune nouvelle fiche n'est demandée.
			cached_art = item.get('_cached_extra_fanart_meta') or {}
			poster = settings.resolve_poster_art(cached_art, search_poster) if cached_art else search_poster
			# Les résultats rapides ne contiennent pas les langues des backdrops.
			# Seul un fanart neutre DÉJÀ présent dans le cache est autorisé.
			fanart = verified_neutral_background(cached_art)
			if not fanart and cached_art.get('qc_poster_priority'):
				_, _, first, second = settings.get_art_provider()
				fanart = settings.resolve_fanart_art(cached_art, first, second)
			# La miniature Landscape peut contenir le titre. À l'inverse du
			# fanart de fond, le backdrop brut d'une recherche y est autorisé.
			# Réutiliser d'abord les visuels de la fiche déjà en cache.
			landscape_path = item.get('backdrop_path')
			landscape = settings.resolve_landscape_art(cached_art) if cached_art else ''
			if not landscape and landscape_path:
				landscape = tmdb_image_base % (image_resolution['fanart'], landscape_path)
			thumb = landscape or fanart or poster
			base_playcount, base_overlay = get_watched_function(self.watched_info, string(tmdb_id))
			resumetime, progress = get_resumetime(self.bookmarks, string(tmdb_id))
			has_resume = progress != '0' or resumetime != '0'
			# L'état historique Vu reste indépendant de la reprise courante.
			# Une reprise pilote seulement l'affichage « En cours » ; le menu contextuel
			# conserve le vrai playcount afin de pouvoir proposer Retirer la progression
			# sans effacer le Vu d'une lecture précédente.
			playcount, overlay = (0, 4) if has_resume else (base_playcount, base_overlay)
			# Les recherches ne doivent jamais être vidées par le filtre global des menus.
			sort = _position + getattr(self, 'tmdb_sort_offset', 0)
			props = {'alkoflix_sort_order': string(sort)}
			play_params = build_url({'mode': 'play_media', 'media_type': 'movie', 'tmdb_id': tmdb_id})
			options_params = build_url({'mode': 'options_menu_choice', 'content': 'movie', 'tmdb_id': tmdb_id, 'is_widget': self.is_widget})
			info_extra_params = build_url({'mode': 'info_extra_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'is_widget': string(self.is_widget).lower()})
			trailer_params = build_url({'mode': 'play_trailer_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id})
			rating_params = build_url({'mode': 'rating_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'imdb_id': 'None', 'tvdb_id': 'None', 'title': title})
			fav_type = _favourite_type_for_action(self.action, self.params, None)
			fav_manager_label = favourites_context_label(fav_type, tmdb_id)
			fav_manager_params = build_url({'mode': 'favourites_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'imdb_id': 'None', 'tvdb_id': 'None', 'title': title, 'fav_type': fav_type, 'action': self.action})
			cm = []
			cm_append = cm.append
			cm_append((self.cm_sort['options'], options_str, run_plugin % options_params))
			cm_append((self.cm_sort['options'], trailer_str, run_plugin % trailer_params))
			cm_append((self.cm_sort['extras'], extras_str, run_plugin % info_extra_params))
			for key, manager_label, command in manager_entries(self.cm_services, 'movie', tmdb_id):
				cm_append((self.cm_sort[key], manager_label, command))
			if settings.context_rating_enabled('movie'): cm_append((self.cm_sort['rating'], ls(33135), run_plugin % rating_params))
			if settings.context_favourites_enabled(): cm_append((self.cm_sort['favourites'], fav_manager_label, run_plugin % fav_manager_params))
			cm_append((self.cm_sort['watchlist'], self.watchlist_label, run_plugin % build_url({
				'mode': 'watchlist_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id,
				'imdb_id': 'None', 'tvdb_id': 'None', 'title': title
			})))
			if has_resume: cm_append((self.cm_sort['mark'], clearprog_str, run_plugin % build_url({
				'mode': 'watched_unwatched_erase_bookmark', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'refresh': 'true'
			})))
			if base_playcount: cm_append((self.cm_sort['mark'], unwatched_str % self.watched_title, run_plugin % build_url({'mode': 'mark_as_watched_unwatched_movie', 'action': 'mark_as_unwatched', 'tmdb_id': tmdb_id, 'title': title, 'year': year})))
			else: cm_append((self.cm_sort['mark'], watched_str % self.watched_title, run_plugin % build_url({'mode': 'mark_as_watched_unwatched_movie', 'action': 'mark_as_watched', 'tmdb_id': tmdb_id, 'title': title, 'year': year})))
			cm.sort(key=lambda k: k[0])
			cm = [v for k, *v in cm if k]
			listitem = kodi_utils.make_listitem()
			listitem.addContextMenuItems(cm)
			listitem.setProperties(props)
			listitem.setLabel(label)
			listitem.setArt(kodi_utils.clean_art(custom_art.apply_art({'poster': poster, 'fanart': fanart, 'icon': poster, 'thumb': thumb, 'landscape': thumb, **extra_fanart_art(item.get('_cached_extra_fanart_meta'), fanart)}, 'movie', tmdb_id)))
			info = {'mediatype': 'movie', 'title': label, 'plot': item.get('overview', ''), 'year': year, 'premiered': item.get('release_date', ''), 'rating': item.get('vote_average', 0), 'votes': item.get('vote_count', 0), 'playcount': playcount}
			kodi_utils.set_listitem_video_info(listitem, info)
			try: listitem.getVideoInfoTag(offscreen=True).setUniqueIDs({'tmdb': string(tmdb_id)})
			except: pass
			url_params = info_extra_params if self.media_click_opens_info else play_params
			self.append((url_params, listitem, False))
		except Exception as e:
			kodi_utils.logger('quick movie search item error', str(e))

	def fast_search_worker(self):
		rows = self._tmdb_full_raw_rows or [{'id': i} for i in self.list]
		if not rows: return []
		# Ne lit que le cache existant : aucune fiche detaillee TMDb n'est chargee.
		cache = MetaCache()
		try:
			for position, item in enumerate(rows):
				cached_meta = cached_movie_meta_function('tmdb_id', item.get('id'), self.meta_user_info, cache)
				if cached_meta:
					item = dict(item)
					item['_cached_extra_fanart_meta'] = cached_meta
				self.build_movie_search_content(position, item)
		finally:
			try: cache.dbcon.close()
			except: pass
		try: self.items.sort(key=lambda k: int(k[1].getProperty('alkoflix_sort_order')))
		except: pass
		return self.items

	def build_movie_content(self, _position, _id, _cached_meta=None, *, list_action=None):
		try:
			# Si worker() a déjà validé la fiche en cache, on la réutilise directement.
			# Les threads sont ainsi réservés aux véritables cache misses.
			meta = _cached_meta if _cached_meta is not None else movie_meta_function(self.id_type, _id, self.meta_user_info, self.current_date)
			meta_get = meta.get
			if not meta or meta_get('blank_entry', False): return
			# « Parce que vous avez regardé... » doit rester dans le tiroir depuis
			# lequel il a été ouvert. Pour alkoPaste, la section de la base est la
			# source de vérité ; pour TMDb, on réutilise les mêmes critères éditoriaux
			# que « Vos suivis de lecture ».
			if str(self.params.get('because_you_watched', '')).lower() == 'true':
				recommendation_section = self.params.get('recommendation_catalogue_section', '')
				if recommendation_section:
					try:
						if self._recommendation_section_ids is None:
							from caches.watched_cache import _progress_catalogue_ids
							self._recommendation_section_ids = _progress_catalogue_ids('movie', recommendation_section)
						if self._recommendation_section_ids is not None and str(meta_get('tmdb_id')) not in self._recommendation_section_ids: return
					except Exception: pass
				recommendation_group = self.params.get('recommendation_group', '')
				if recommendation_group not in ('', 'all', 'global', 'combined'):
					try:
						from caches.watched_cache import _progress_matches_context
						if not _progress_matches_context('movie', meta, recommendation_group): return
					except Exception: pass
			if not self._catalogue_only_allowed(meta_get('tmdb_id')): return
			if self.hide_unreleased_movies and _movie_date_is_future(meta_get('premiered'), self.current_date_text): return
			if self.exclude_default_movie_genres and _meta_has_excluded_default_movie_genre(meta): return
			if self.exclude_animation_content and _meta_has_animation_genre(meta_get('genre')): return
			if not parental_control.meta_allowed(meta, self.action, 'movie'):
				self.parental_blocked = True
				return
			base_playcount, base_overlay = get_watched_function(self.watched_info, string(meta['tmdb_id']))
			# Dans les widgets ou les menus, on peut masquer les films déjà vus selon le réglage utilisateur.
			if (self.widget_hide_watched or self.menu_hide_watched or self.discover_hide_watched) and base_playcount: return
			resumetime, progress = get_resumetime(self.bookmarks, string(meta['tmdb_id']))
			has_resume = progress != '0' or resumetime != '0'
			# Sépare l'état historique Vu de l'état visuel courant. Une reprise créée
			# après une ancienne lecture affiche « En cours » sans effacer le vrai
			# playcount. Le menu contextuel peut donc retirer uniquement la reprise et
			# révéler de nouveau le Vu de la lecture précédente.
			playcount, overlay = (0, 4) if has_resume else (base_playcount, base_overlay)
			meta.update({'playcount': playcount, 'overlay': overlay})
			sort = _id.get('sort', _position) if self.id_type == 'trakt_dict' else _position + getattr(self, 'tmdb_sort_offset', 0)
			props = {'alkoflix_sort_order': string(sort)}
			cm = []
			cm_append = cm.append
			clearprog_params, unwatched_params, watched_params = '', '', ''
			rootname, title, year = meta_get('rootname'), meta_get('title'), meta_get('year')
			tmdb_id, imdb_id = meta_get('tmdb_id'), meta_get('imdb_id')
			user_rating = user_ratings.get_user_rating(self.user_ratings, 'movie', tmdb_id=tmdb_id, imdb_id=imdb_id)
			if user_rating: meta['userrating'] = user_rating
			tmdb_poster = meta_get('poster') or poster_empty
			poster = settings.resolve_poster_art(meta, tmdb_poster)
			media_fanart = settings.resolve_fanart_art(meta, self.fanart_main, self.fanart_backup)
			fanart = media_fanart or fanart_empty
			clearlogo = settings.resolve_logo_art(meta)
			if self.rpdb_enabled and not meta.get('custom_artwork', {}).get('poster') and settings.allow_rpdb_poster(meta, poster):
				rpdb_data = rpdb_get('movie', imdb_id or str(tmdb_id), self.meta_user_info['rpdb_api_key'])
				poster = rpdb_data.get('rpdb') or poster
			# Les images supplémentaires Fanart.tv restent optionnelles, mais l'image
			# landscape doit toujours respecter le choix de langue TMDb quand disponible.
			if self.fanart_enabled:
				banner, clearart, discart = meta_get('banner'), meta_get('clearart'), meta_get('discart')
				landscape = settings.resolve_landscape_art(meta, media_fanart or tmdb_poster)
			else:
				banner, clearart, discart = '', '', ''
				landscape = meta_get('landscape_tmdb') or media_fanart or tmdb_poster
			play_data = {'mode': 'play_media', 'media_type': 'movie', 'tmdb_id': tmdb_id}
			if self.catalogue_id: play_data['catalogue_id'] = self.catalogue_id
			play_params = build_url(play_data)
			options_params = build_url({'mode': 'options_menu_choice', 'content': 'movie', 'tmdb_id': tmdb_id, 'is_widget': self.is_widget})
			recommended_params = build_url({'mode': 'build_movie_list', 'action': 'tmdb_movies_recommendations', 'tmdb_id': tmdb_id})
			rating_params = build_url({'mode': 'rating_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': 'None', 'title': title})
			fav_type = _favourite_type_for_action(self.action, self.params, meta)
			fav_manager_label = favourites_context_label(fav_type, tmdb_id)
			fav_payload = {'mode': 'favourites_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': 'None', 'title': title, 'fav_type': fav_type, 'action': self.action}
			for ctx_key in ('family_type', 'documentary_type', 'native_type', 'fav_group', 'group', 'saga_type', 'catalogue_section', 'catalogue_sort', 'catalogue_filter_type', 'catalogue_filter_value', 'catalogue_group1', 'catalogue_group2'):
				ctx_value = self.params.get(ctx_key)
				if ctx_value not in ('', None): fav_payload[ctx_key] = ctx_value
			fav_manager_params = build_url(fav_payload)
			trailer_params = build_url({'mode': 'play_trailer_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id})
			info_extra_params = build_url({'mode': 'info_extra_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'is_widget': string(self.is_widget).lower()})
			# Menu contextuel natif : Info & Extra ouvre la fiche info du skin.
			cm_append((self.cm_sort['options'], options_str, run_plugin % options_params))
			cm_append((self.cm_sort['options'], trailer_str, run_plugin % trailer_params))
			cm_append((self.cm_sort['extras'], extras_str, run_plugin % info_extra_params))
			url_params = info_extra_params if self.media_click_opens_info else play_params
			for key, manager_label, command in manager_entries(self.cm_services, 'movie', tmdb_id, imdb_id):
				cm_append((self.cm_sort[key], manager_label, command))
			if settings.context_rating_enabled('movie'): cm_append((self.cm_sort['rating'], ls(33135), run_plugin % rating_params))
			if settings.context_favourites_enabled(): cm_append((self.cm_sort['favourites'], fav_manager_label, run_plugin % fav_manager_params))
			cm_append((self.cm_sort['watchlist'], self.watchlist_label, run_plugin % build_url({
				'mode': 'watchlist_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id,
				'imdb_id': imdb_id, 'tvdb_id': 'None', 'title': title
			})))
			if has_resume: cm_append((self.cm_sort['mark'], clearprog_str, run_plugin % build_url({
				'mode': 'watched_unwatched_erase_bookmark', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'refresh': 'true'
			})))
			if base_playcount: cm_append((self.cm_sort['mark'], unwatched_str % self.watched_title, run_plugin % build_url({
				'mode': 'mark_as_watched_unwatched_movie', 'action': 'mark_as_unwatched', 'tmdb_id': tmdb_id, 'title': title, 'year': year
			})))
			else: cm_append((self.cm_sort['mark'], watched_str % self.watched_title, run_plugin % build_url({
				'mode': 'mark_as_watched_unwatched_movie', 'action': 'mark_as_watched', 'tmdb_id': tmdb_id, 'title': title, 'year': year
			})))
			# Trie les entrées du menu contextuel selon l'ordre automatique.
			cm.sort(key=lambda k: k[0])
			cm = [v for k, *v in cm if k]
			if list_action: cm.insert(0, list_action('movie', tmdb_id, title))
			listitem = kodi_utils.make_listitem()
			listitem.addContextMenuItems(cm)
			listitem.setProperties(props)
			listitem.setLabel(rootname if self.include_year_in_title else title)
#			listitem.setContentLookup(False)
			# Certaines vues de skin, surtout les vues horizontales, privilégient thumb
			# plutôt que poster/landscape. Sans thumb explicite, Kodi peut afficher
			# une tuile vide même si une autre image est disponible.
			thumb = landscape or fanart or tmdb_poster
			listitem.setArt(kodi_utils.clean_art(custom_art.apply_art({'poster': poster, 'fanart': fanart, 'icon': poster, 'thumb': thumb, 'banner': banner, 'clearart': clearart,
							'clearlogo': clearlogo, 'landscape': landscape or thumb, 'discart': discart, **extra_fanart_art(meta, fanart)}, 'movie', tmdb_id)))
			if KODI_VERSION < 20:
				listitem.setCast(meta_get('cast', []))
				listitem.setUniqueIDs(kodi_utils.clean_unique_ids({'imdb': imdb_id, 'tmdb': string(tmdb_id)}))
				listitem.setInfo('video', remove_meta_keys(meta, dict_removals))
				listitem.setProperty('resumetime', resumetime)
			else:
				videoinfo = listitem.getVideoInfoTag(offscreen=True)
				videoinfo.setCast(make_cast_list(meta_get('cast', [])))
				videoinfo.setUniqueIDs(kodi_utils.clean_unique_ids({'imdb': imdb_id, 'tmdb': string(tmdb_id)}))
				videoinfo.setCountries(kodi_utils.kodi_string_list(meta_get('country')))
				videoinfo.setDirectors(kodi_utils.kodi_string_list(meta_get('director')))
				videoinfo.setDuration(int(meta_get('duration') or default_duration))
				videoinfo.setGenres(kodi_utils.kodi_string_list(meta_get('genre')))
				videoinfo.setIMDBNumber(kodi_utils.kodi_text(imdb_id))
				videoinfo.setMediaType('movie')
				videoinfo.setMpaa(kodi_utils.kodi_text(meta_get('mpaa')))
				videoinfo.setPlaycount(playcount)
				videoinfo.setPlot(kodi_utils.kodi_text(meta_get('plot')))
				videoinfo.setPremiered(kodi_utils.kodi_text(meta_get('premiered')))
				videoinfo.setRating(meta_get('rating'))
				user_ratings.apply_user_rating_to_listitem(listitem, user_rating, videoinfo)
				videoinfo.setStudios(kodi_utils.kodi_string_list((meta_get('studio'),)))
				videoinfo.setTagLine(kodi_utils.kodi_text(meta_get('tagline')))
				videoinfo.setTitle(kodi_utils.kodi_text(rootname if self.include_year_in_title else title))
				videoinfo.setTrailer(kodi_utils.kodi_text(meta_get('trailer')))
				videoinfo.setVotes(meta_get('votes'))
				videoinfo.setWriters(kodi_utils.kodi_string_list(meta_get('writer')))
				videoinfo.setYear(int(year))
				# Comme TMDb Helper, toujours réécrire explicitement l'état de reprise.
				# Si la progression vient d'être retirée, ResumePoint=0 efface la valeur
				# que Kodi/le skin pourrait conserver sur un item recyclé. La propriété
				# alkoFlix est elle aussi écrasée par une chaîne vide pour ne jamais
				# laisser survivre un ancien anneau de progression.
				if int(progress): listitem.setProperty('watchedprogress', progress)
				else: listitem.setProperty('watchedprogress', '')
				videoinfo.setResumePoint(*set_resumetime(resumetime, progress, videoinfo.getDuration()))
			self.append((url_params, listitem, False))
		except: pass

	def _build_cached_item(self, position, media_id, cache):
		# Le statut vu d'un film est connu par ID : inutile de télécharger sa
		# fiche complète quand le filtre le retirera de toute façon.
		if self.widget_hide_watched or self.menu_hide_watched or self.discover_hide_watched:
			known_id = media_id if self.id_type == 'tmdb_id' else media_id.get('tmdb') if self.id_type == 'trakt_dict' and isinstance(media_id, dict) else None
			if known_id and get_watched_function(self.watched_info, string(known_id))[0]: return True
		meta = cached_movie_meta_function(self.id_type, media_id, self.meta_user_info, cache)
		if meta is None: return False
		self.build_movie_content(position, media_id, meta)
		return True

	def worker(self):
		if not self.list: return []
		if self._fast_tmdb_search(): return self.fast_search_worker()
		# Cache-first : comme TMDb Helper, ne lancer des workers que pour les
		# médias qui nécessitent réellement une récupération/reconstruction meta.
		cache = MetaCache()
		misses = []
		for position, media_id in enumerate(self.list, 1):
			if not self._build_cached_item(position, media_id, cache):
				misses.append((position, media_id))
		kodi_utils.xbmc.log('>> alkoFlix cache-first <<: Films | total=%s | hits=%s | misses=%s' % (len(self.list), len(self.list) - len(misses), len(misses)), kodi_utils.xbmc.LOGDEBUG)
		try: cache.dbcon.close()
		except: pass
		# À froid, on conserve le parallélisme configuré par l'utilisateur. À chaud,
		# une liste entièrement en cache ne crée plus aucun worker de métadonnées.
		for i in TaskPool().tasks(self.build_movie_content, misses, Thread): i.join()
		self.items.sort(key=lambda k: int(k[1].getProperty('alkoflix_sort_order')))
		return self.items

class Menu(Movies):
	tmdb_main, trakt_main, tmdb_special_key_dict = (
		'tmdb_movies_popular', 'tmdb_movies_trending', 'tmdb_movies_random', 'tmdb_movies_top_rated', 'tmdb_movies_latest_releases', 'tmdb_movies_premieres', 'tmdb_movies_upcoming',
		'tmdb_movies_blockbusters', 'tmdb_moviesanime_popular', 'tmdb_moviesanime_random', 'tmdb_moviesanime_latest_releases',
		'tmdb_movies_family_popular', 'tmdb_movies_family_random', 'tmdb_movies_family_latest_releases',
		'tmdb_movies_family_animation_popular', 'tmdb_movies_family_animation_random', 'tmdb_movies_family_animation_latest_releases', 'tmdb_movies_disney_classics',
		'tmdb_movies_documentary_popular', 'tmdb_movies_documentary_random', 'tmdb_movies_documentary_trending', 'tmdb_movies_documentary_latest_releases',
		'tmdb_movies_tv_movie_popular', 'tmdb_movies_tv_movie_random', 'tmdb_movies_tv_movie_trending', 'tmdb_movies_tv_movie_latest_releases'
	), (
		'trakt_movies_trending', 'trakt_movies_trending_recent', 'trakt_movies_most_watched',
		'trakt_moviesanime_trending', 'trakt_moviesanime_most_watched'
	), {
		'tmdb_movies_networks': 'company', 'tmdb_movies_company': 'company_id', 'tmdb_movies_public_list': 'list_id', 'tmdb_movies_year': 'year', 'tmdb_moviesanime_year': 'year',
		'tmdb_movies_language': 'language_code', 'tmdb_movies_watch_provider': 'provider_id',
		'tmdb_moviesanime_language': 'language_code', 'tmdb_moviesanime_watch_provider': 'provider_id',
		'tmdb_movies_family_year': 'year', 'tmdb_movies_family_watch_provider': 'provider_id', 'tmdb_movies_family_kids_watch_provider': 'provider_id', 'tmdb_movies_family_genres': 'genre_id',
		'tmdb_movies_family_animation_year': 'year', 'tmdb_movies_family_animation_watch_provider': 'provider_id', 'tmdb_movies_family_animation_genres': 'genre_id',
		'tmdb_movies_documentary_year': 'year', 'tmdb_movies_documentary_language': 'language_code', 'tmdb_movies_documentary_watch_provider': 'provider_id', 'tmdb_movies_documentary_genres': 'genre_id',
		'tmdb_movies_tv_movie_year': 'year', 'tmdb_movies_tv_movie_language': 'language_code', 'tmdb_movies_tv_movie_watch_provider': 'provider_id', 'tmdb_movies_tv_movie_genres': 'genre_id',
		'tmdb_movies_keyword': 'keyword_id'
	}
	tmdb_personal = ('tmdb_watchlist', 'tmdb_favorite', 'tmdb_recommendations')
	trakt_personal = ('trakt_collection', 'trakt_watchlist', 'trakt_favorites', 'trakt_collection_lists')
	mdblist_personal = ('mdblist_collection', 'mdblist_watchlist', 'mdblist_favorites')
	imdb_personal = ('imdb_watchlist', 'imdb_user_list_contents')
	similar = ('tmdb_movies_similar', 'tmdb_movies_recommendations')
	personal_dict = {
		'in_progress_movies': ('caches.watched_cache', 'get_in_progress_movies'),
		'active_watchlist_movies': ('caches.watched_cache', 'get_active_watchlist_items'),
		'favourites_movies': ('caches.favourites_cache', 'get_favourites'),
		'favourites_movies_all': ('caches.favourites_cache', 'get_favourites_movies_all'),
		'favourites_movie_family': ('caches.favourites_cache', 'get_favourites_movie_family'),
		'favourites_movie_animation': ('caches.favourites_cache', 'get_favourites_movie_animation'),
		'favourites_anime_movie': ('caches.favourites_cache', 'get_favourites_anime_movie'),
		'favourites_movie_documentary': ('caches.favourites_cache', 'get_favourites_movie_documentary'),
		'favourites_movie_tv_movie': ('caches.favourites_cache', 'get_favourites_movie_tv_movie'),
		'favourites_movie_concerts': ('caches.favourites_cache', 'get_favourites_movie_concerts'),
		'favourites_movie_spectacles': ('caches.favourites_cache', 'get_favourites_movie_spectacles'),
		'favourites_movie_qc': ('caches.favourites_cache', 'get_favourites_movie_qc'),
		'favourites_custom_movies': ('caches.favourites_cache', 'get_favourites_custom'),
		'watched_movies': ('caches.watched_cache', 'get_watched_items')
	}

	def run(self, _source_only=False):
		from modules.pagination import prepare_random_seed, random_seed
		seed_token = None
		try:
			params_get = self.params.get
			self.handle, self.builder = int(sys.argv[1]), self.worker
			view_type, content_type = 'view.movies', 'movies'
			mode = params_get('mode')
			try: page_no = int(params_get('new_page', '1'))
			except ValueError: page_no = params_get('new_page')
			letter = params_get('new_letter', 'None')

			# Watchlist/Favoris en mode Aléatoire : même logique que les catalogues
			# « Aléatoire ». On crée le tirage au niveau du menu AVANT toute pagination,
			# puis on transporte la même graine vers les pages suivantes. Un nouvel appel
			# de la page 1 (y compris depuis un widget) reçoit donc un nouveau tirage.
			personal_sort_kind = ''
			if self.action in ('active_watchlist_movies', 'trakt_watchlist', 'mdblist_watchlist', 'tmdb_watchlist'):
				personal_sort_kind = 'watchlist'
			elif self.action.startswith('favourites_') or self.action in ('trakt_favorites', 'mdblist_favorites', 'tmdb_favorite'):
				personal_sort_kind = 'favorites'
			if personal_sort_kind:
				effective_personal_sort = params_get('list_sort', '') or settings.default_list_sort(personal_sort_kind)
				if str(effective_personal_sort or '').strip().lower() == 'random':
					self.params['list_sort'] = 'random'
					if page_no == 1 and not params_get('page_start') and not _source_only:
						try: self.params['list_random_seed'] = str(time.time_ns())
						except: self.params['list_random_seed'] = '%.6f' % time.time()
					elif not params_get('list_random_seed', ''):
						self.params['list_random_seed'] = kodi_utils.ensure_random_seed('%s_%s' % (personal_sort_kind, self.action), page_no)
					params_get = self.params.get
					# Les favoris locaux sont triés dans leur cache : on lui transmet la même
					# graine active afin que l'agrégat complet soit mélangé avant pagination.
					if self.action.startswith('favourites_'):
						kodi_utils.ensure_random_seed('favorites_local', page_no, params_get('list_random_seed', ''))
			seed_token = random_seed.set(prepare_random_seed(self.params, self.action, _source_only or bool(personal_sort_kind)))
			if self.action in Menu.personal_dict: var_module, import_function = Menu.personal_dict[self.action]
			else: var_module, import_function = 'indexers.%s_api' % self.action.split('_')[0], self.action
			try: function = manual_function_import(var_module, import_function)
			except: pass
			if self.action == 'alkopaste_qc_recommendations' or (
				self.action == 'tmdb_movies_recommendations' and (params_get('recommendation_catalogue_section') or '').startswith('qc_')):
				from magneto.alkopaste import alkopaste_qc_recommendations
				section = params_get('recommendation_catalogue_section') or params_get('catalogue_section', '')
				seed_id = params_get('tmdb_id')
				self.list, self.total_pages = alkopaste_qc_recommendations('film', section, seed_id, page_no)
				if page_no < self.total_pages:
					self.new_page = {'new_page': string(page_no + 1), 'tmdb_id': seed_id}
			elif self.action == 'alkopaste_catalogue':
				from magneto.alkopaste import alkopaste_catalogue_ids
				self.list, total_pages = alkopaste_catalogue_ids('film', params_get, page_no)
				try: catalogue_full_skip = max(0, int(params_get('catalogue_full_skip', '0') or 0))
				except: catalogue_full_skip = 0
				self.tmdb_sort_offset = ((page_no - 1) * ALKOPASTE_CATALOGUE_PAGE_SIZE) + catalogue_full_skip
				self.total_pages = total_pages
				if total_pages > page_no:
					self.new_page = {'new_page': string(page_no + 1)}
					for key in ('catalogue_section', 'catalogue_sort', 'catalogue_filter_type', 'catalogue_filter_value', 'catalogue_group1', 'catalogue_group2', 'catalogue_full_skip', 'fav_type', 'list_sort', 'list_random_seed', 'catalogue_only'):
						if params_get(key) not in (None, ''): self.new_page[key] = params_get(key)
			elif self.action in Menu.tmdb_main:
				context_sort = params_get('genre_sort', '')
				data = _call_tmdb_page_function(function, page_no, context_sort) or {}
				current_page, total_pages = self._set_tmdb_source(data, page_no, lambda source_page: _call_tmdb_page_function(function, source_page, context_sort))
				if total_pages > page_no:
					self.new_page = {'new_page': string(current_page + 1)}
					if context_sort: self.new_page['genre_sort'] = context_sort
			elif self.action == 'trakt_catalogue_movies':
				# Catalogue Trakt public / Discover : Trakt fournit uniquement les IDs et
				# l'ordre; le pipeline de métadonnées alkoFlix reste inchangé.
				self.id_type = 'trakt_dict'
				self.list, total_pages = function(self.params, page_no)
				list_sort, list_random_seed = params_get('list_sort', ''), params_get('list_random_seed', '')
				if list_sort:
					try:
						from indexers.trakt_api import trakt_catalogue_local_restricted
						# En restriction alkoPaste, trakt_api a déjà fait le tri GLOBAL avant
						# pagination. Ne surtout pas retrier chaque page ici.
						if not trakt_catalogue_local_restricted(self.params):
							from modules.list_sorting import apply_context_id_sort
							self.list = apply_context_id_sort(self.list, 'movie', {'list_sort': list_sort, 'list_random_seed': list_random_seed})
					except Exception as e:
						kodi_utils.logger('Catalogue Trakt tri local ignoré', str(e))
				try: self.total_pages = max(1, int(total_pages or 1))
				except: self.total_pages = 1
				if self.total_pages > page_no:
					self.new_page = {'new_page': string(page_no + 1)}
					for key in ('trakt_list_type', 'query', 'genres', 'years', 'languages', 'countries', 'runtimes', 'studio_ids', 'certifications', 'watchnow', 'network_ids', 'status', 'ratings', 'votes', 'tmdb_ratings', 'tmdb_votes', 'imdb_ratings', 'imdb_votes', 'rt_meters', 'rt_user_meters', 'metascores', 'trakt_catalogue', 'list_sort', 'list_random_seed'):
						if params_get(key) not in (None, ''): self.new_page[key] = params_get(key)
			elif self.action in Menu.trakt_main:
				self.id_type = 'trakt_dict'
				data = function(page_no)
				list_sort, list_random_seed = params_get('list_sort', ''), params_get('list_random_seed', '')
				if list_sort:
					try:
						from modules.list_sorting import apply_context_list_sort
						data = apply_context_list_sort(data, 'trakt', {'list_sort': list_sort, 'list_random_seed': list_random_seed})
					except Exception as e:
						kodi_utils.logger('trakt anime movie sort skipped', str(e))
				self.list = [i['movie']['ids'] for i in data]
				if self.list and self.action not in ('trakt_moviesanime_trending',):
					self.new_page = {'new_page': string(page_no + 1)}
					if list_sort: self.new_page['list_sort'] = list_sort
					if list_random_seed: self.new_page['list_random_seed'] = list_random_seed
			elif self.action in Menu.tmdb_personal:
				list_sort, list_random_seed = params_get('list_sort', ''), params_get('list_random_seed', '')
				if self.action in ('tmdb_watchlist', 'tmdb_favorite'):
					data, total_pages = function('movie', page_no, letter, list_random_seed, widget_cache=kodi_utils.home_widget_browse(), list_sort=list_sort)
				else:
					data, total_pages = function('movie', page_no, letter)
				self.list = [i['id'] for i in data]
				if total_pages > page_no:
					self.new_page = {'new_page': string(page_no + 1), 'new_letter': letter}
					if list_sort: self.new_page['list_sort'] = list_sort
					if list_random_seed: self.new_page['list_random_seed'] = list_random_seed
			elif self.action in Menu.trakt_personal:
				self.id_type = 'trakt_dict'
				list_sort, list_random_seed = params_get('list_sort', ''), params_get('list_random_seed', '')
				if self.action in ('trakt_collection', 'trakt_watchlist', 'trakt_favorites'):
					data, total_pages = function('movies', page_no, letter, list_sort, list_random_seed)
				else:
					data, total_pages = function('movies', page_no, letter)
				self.list = [i['media_ids'] for i in data]
				if total_pages > 2: self.total_pages = total_pages
				try:
					if total_pages > page_no:
						self.new_page = {'new_page': string(page_no + 1), 'new_letter': letter}
						if list_sort: self.new_page['list_sort'] = list_sort
						if list_random_seed: self.new_page['list_random_seed'] = list_random_seed
				except: pass
			elif self.action in Menu.mdblist_personal:
				self.id_type = 'trakt_dict'
				list_sort, list_random_seed = params_get('list_sort', ''), params_get('list_random_seed', '')
				if self.action in ('mdblist_watchlist', 'mdblist_favorites'):
					data, total_pages = function('movies', page_no, letter, list_sort, list_random_seed)
				else:
					data, total_pages = function('movies', page_no, letter)
				self.list = [{'imdb': i['imdb_id'], 'tmdb': i['id']} for i in data]
				if total_pages > 2: self.total_pages = total_pages
				try:
					if total_pages > page_no:
						self.new_page = {'new_page': string(page_no + 1), 'new_letter': letter}
						if list_sort: self.new_page['list_sort'] = list_sort
						if list_random_seed: self.new_page['list_random_seed'] = list_random_seed
				except: pass
			elif self.action in Menu.imdb_personal:
				self.id_type = 'imdb_id'
				list_id = params_get('list_id')
				data, next_page = function('movie', list_id, page_no)
				self.list = [i['imdb_id'] for i in data]
				if next_page: self.new_page = {'list_id': list_id, 'new_page': string(page_no + 1), 'new_letter': letter}
			elif self.action in Menu.personal_dict:
				favourite_query_type = params_get('fav_type') if self.action == 'favourites_custom_movies' else 'movie'
				list_sort, list_random_seed = params_get('list_sort', ''), params_get('list_random_seed', '')
				forced_watched_indicators = params_get('watched_indicators')
				if self.action == 'active_watchlist_movies':
					watchlist_kwargs = {'list_sort': list_sort, 'list_random_seed': list_random_seed, 'progress_group': params_get('progress_group', ''), 'catalogue_section': params_get('progress_catalogue_section', '')}
					if forced_watched_indicators not in (None, ''): watchlist_kwargs['watched_indicators'] = forced_watched_indicators
					data, total_pages = function(favourite_query_type, page_no, letter, **watchlist_kwargs)
				elif self.action == 'in_progress_movies':
					progress_kwargs = {'list_sort': list_sort, 'list_random_seed': list_random_seed, 'progress_group': params_get('progress_group', ''), 'catalogue_section': params_get('progress_catalogue_section', '')}
					if forced_watched_indicators not in (None, ''): progress_kwargs['watched_indicators'] = forced_watched_indicators
					data, total_pages = function(favourite_query_type, page_no, letter, **progress_kwargs)
				elif self.action == 'watched_movies':
					# « Films terminés » doit recevoir exactement le même contexte éditorial
					# que « Continuer à regarder ». Sans progress_group, les suivis du
					# Catalogue TMDb débordaient d'un tiroir à l'autre (Famille, Animation,
					# Docus, Anime...), alors qu'alkoPaste restait en partie protégé par son
					# filtre supplémentaire d'IDs de catalogue.
					history_kwargs = {
						'list_sort': list_sort,
						'list_random_seed': list_random_seed,
						'catalogue_section': params_get('progress_catalogue_section', ''),
						'progress_group': params_get('progress_group', '')
					}
					if forced_watched_indicators not in (None, ''): history_kwargs['watched_indicators'] = forced_watched_indicators
					data, total_pages = function(favourite_query_type, page_no, letter, **history_kwargs)
				else:
					data, total_pages = function(favourite_query_type, page_no, letter)
				self.list = [i['media_id'] for i in data]
				if total_pages > 2: self.total_pages = total_pages
				if total_pages > page_no:
					self.new_page = {'new_page': string(page_no + 1), 'new_letter': letter}
					if list_sort: self.new_page['list_sort'] = list_sort
					if list_random_seed: self.new_page['list_random_seed'] = list_random_seed
			elif self.action in Menu.similar:
				tmdb_id = params_get('tmdb_id')
				data = function(tmdb_id, page_no)
				current_page, total_pages = self._set_tmdb_source(data, page_no, lambda source_page: function(tmdb_id, source_page))
				if current_page < total_pages: self.new_page = {'new_page': string(current_page + 1), 'tmdb_id': tmdb_id}
			elif self.action in Menu.tmdb_special_key_dict:
				key = Menu.tmdb_special_key_dict[self.action]
				function_var = params_get(key)
				if not function_var: return
				provider_region = params_get('provider_region')
				context_sort = _default_tmdb_special_context_sort(self.action, params_get)
				list_sort = params_get('list_sort', '')
				list_random_seed = params_get('list_random_seed', '')
				if key == 'language_code' and str(function_var).lower() not in ('fr', 'en') and self.action not in ('tmdb_moviesanime_language',):
					context_sort = ''
				if self.action == 'tmdb_movies_public_list':
					data = function(function_var, page_no, list_sort, list_random_seed) or {}
					context_sort = ''
					fetcher = lambda source_page: function(function_var, source_page, list_sort, list_random_seed) or {}
				else:
					data = _call_tmdb_special_function(function, function_var, page_no, context_sort, provider_region if self.action.endswith('_watch_provider') else None, self.action.endswith('_watch_provider'))
					fetcher = lambda source_page: _call_tmdb_special_function(function, function_var, source_page, context_sort, provider_region if self.action.endswith('_watch_provider') else None, self.action.endswith('_watch_provider'))
				results = data.get('results', []) if isinstance(data, dict) else []
				current_page, total_pages = self._set_tmdb_source(data, page_no, fetcher)
				if self.action.endswith('_watch_provider') and not self.list:
					kodi_utils.logger('catalogue provider empty', '%s | provider_id=%s | region=%s | page=%s' % (self.action, function_var, provider_region or 'settings', page_no))
				if isinstance(data, dict):
					current_page = current_page
					total_pages = total_pages
					if current_page < total_pages:
						self.new_page = {'new_page': string(current_page + 1), key: function_var}
						if provider_region: self.new_page['provider_region'] = provider_region
						if context_sort: self.new_page['genre_sort'] = context_sort
						if list_sort: self.new_page['list_sort'] = list_sort
						if list_random_seed: self.new_page['list_random_seed'] = list_random_seed
			elif self.action in ('tmdb_person_movies', 'tmdb_person_director'):
				from menus.people import person_credit_ids, _person_credits_debug
				actor_id = params_get('actor_id')
				credit_type = 'director' if self.action == 'tmdb_person_director' else 'movie'
				credit_ids = person_credit_ids(actor_id, credit_type)
				credit_pages = list(chunks(credit_ids, 40))
				try: self.list = credit_pages[page_no - 1]
				except: self.list = []
				_person_credits_debug('menu page build', actor_id, credit_type, len(self.list), 'page=%s/%s | prepared=%s | prepared_count=%s' % (page_no, len(credit_pages), params_get('person_credit_prepared', 'false'), params_get('person_credit_count', 'N/A')))
				if len(credit_pages) > page_no:
					self.new_page = {'actor_id': actor_id, 'new_page': string(page_no + 1), 'person_credit_prepared': params_get('person_credit_prepared', 'false'), 'person_credit_type': credit_type}
			elif self.action == 'tmdb_movies_discover':
				from menus.discover import set_history
				name, query = params_get('name'), params_get('query')
				if page_no == 1 and not params_get('page_start') and not _source_only: set_history('movie', name, query)
				data = function(query, page_no)
				current_page, total_pages = self._set_tmdb_source(data, page_no, lambda source_page: function(query, source_page))
				if current_page < total_pages:
					self.new_page = {'query': query, 'name': name, 'new_page': string(current_page + 1)}
					if self.discover_hide_watched: self.new_page['discover_hide_watched'] = 'true'
			elif self.action == 'imdb_movies_oscar_winners':
				from modules.meta_lists import oscar_winners
				self.list = [i for i in chunks(oscar_winners, 20)][page_no-1]
				if self.list[-1] != 631: self.new_page = {'new_page': string(page_no + 1)}
			elif self.action in ('tmdb_movies_genres', 'tmdb_moviesanime_genres'):
				# Certains retours TMDb peuvent être vides ou incomplets.
				# On sécurise la lecture pour éviter un échec complet du répertoire Kodi.
				genre_id = params_get('genre_id')
				genre_sort = params_get('genre_sort', '')
				if not genre_id: return
				data = function(genre_id, page_no, genre_sort) if genre_sort else function(genre_id, page_no)
				data = data or {}
				results = data.get('results', []) if isinstance(data, dict) else []
				current_page, total_pages = self._set_tmdb_source(data, page_no, lambda source_page: function(genre_id, source_page, genre_sort) if genre_sort else function(genre_id, source_page))
				if isinstance(data, dict):
					current_page = current_page
					total_pages = total_pages
					if current_page < total_pages:
						self.new_page = {'new_page': string(current_page + 1), 'genre_id': genre_id}
						if genre_sort: self.new_page['genre_sort'] = genre_sort
			elif self.action == 'tmdb_movies_id':
				query = params_get('query', '')
				data = function(query, page_no)
				self._set_tmdb_source(data, page_no, lambda source_page: function(query, source_page))
			elif self.action == 'tmdb_movies_search':
				query = params_get('query')
				data = function(query, page_no)
				current_page, total_pages = self._set_tmdb_source(data, page_no, lambda source_page: function(query, source_page))
				if total_pages > current_page: self.new_page = {'new_page': string(current_page + 1), 'new_letter': letter, 'query': query}
			elif self.action == 'tmdb_movies_search_collections':
				self.builder, view_type, content_type = self.build_collections_results, 'view.movies', 'sets'
				query = params_get('query')
				data = function(query, page_no)
				self.list = data['results']
				total_pages = data['total_pages']
				if total_pages > page_no: self.new_page = {'new_page': string(page_no + 1), 'query': query}
			elif self.action == 'tmdb_movies_curated_collections':
				self.builder, view_type, content_type = self.build_collections_results, 'view.movies', 'sets'
				saga_type = params_get('saga_type', 'movie')
				fav_type = params_get('fav_type') or collection_favourite_type_from_saga_type(saga_type)
				data = function(saga_type, page_no)
				self.list = data.get('results', [])
				total_pages = data.get('total_pages', 1)
				if total_pages > page_no: self.new_page = {'new_page': string(page_no + 1), 'saga_type': saga_type, 'fav_type': fav_type}
			elif self.action == 'tmdb_movies_collection':
				collection = function(params_get('collection_id')) or {}
				parts = collection.get('parts') or []
				saga_type = params_get('saga_type', '')
				if saga_type:
					try:
						from indexers.tmdb_api import tmdb_collection_filter_parts
						parts = tmdb_collection_filter_parts(parts, saga_type)
					except Exception as e:
						kodi_utils.logger('collection saga filter skipped', str(e))
				data = sorted(parts, key=lambda k: k.get('release_date') or '2050')
				self.list = [i['id'] for i in data if i.get('id')]
			elif self.action == 'trakt_recommendations':
				self.id_type = 'trakt_dict'
				data = function('movies')
				self.list = [i['ids'] for i in data]
			from modules.pagination import menu_page_batch, collect_menu_page
			batch = menu_page_batch(self, self.builder, self.build_movie_content)
			if _source_only: return batch
			items, self.new_page = collect_menu_page(self, batch)
			# Ajoute l'entrée de navigation rapide seulement dans les listes complètes, pas dans les widgets.
			if self.total_pages and not self.is_widget and settings.nav_jump_use_alphabet():
				url_params = {
					'mode': 'build_navigate_to_page', 'current_page': page_no, 'total_pages': self.total_pages,
					'query': params_get('search_name', ''), 'actor_id': params_get('actor_id', ''),
					'transfer_mode': mode, 'transfer_action': self.action, 'media_type': 'Films'
				}
				for key in ('list_sort', 'list_random_seed', 'genre_sort', 'provider_region', 'genre_id', 'provider_id', 'company_id', 'company', 'network_id', 'year', 'language_code', 'keyword_id'):
					if params_get(key): url_params[key] = params_get(key)
				kodi_utils.add_dir(self.handle, url_params, jumpto_str, item_jump, isFolder=False)
			if items: kodi_utils.add_items(self.handle, items)
			if self.new_page:
				self._carry_context_to_next_page(params_get)
				self.new_page.update({'mode': mode, 'action': self.action, 'exit_list_params': self.exit_list_params, 'name': ls(params_get('name'))})
				kodi_utils.add_dir(self.handle, self.new_page, nextpage_str, item_next)
		except Exception as e:
			if _source_only: raise
			kodi_utils.logger('movies menu error', '%s: %s' % (self.action, e))
		finally:
			if seed_token is not None: random_seed.reset(seed_token)
		kodi_utils.set_category(self.handle, ls(params_get('name')))
		kodi_utils.set_sort_method(self.handle, content_type)
		kodi_utils.set_content(self.handle, content_type)
		kodi_utils.end_directory(self.handle, False if self.is_widget else None)
		kodi_utils.set_view_mode(view_type, content_type)

	def build_collections_results(self):
		# Construit les résultats de collections TMDb comme dossiers navigables.
		# Le contexte saga/favoris doit rester local à cette méthode : utiliser un
		# alias défini seulement dans worker() retire silencieusement le menu contextuel.
		params_get = self.params.get
		saga_type = params_get('saga_type', '')
		fav_type = params_get('fav_type') or collection_favourite_type_from_saga_type(saga_type)
		def _process():
			for item in self.list:
				collection_id = item.get('id')
				name = item.get('name') or 'Saga'
				if not collection_id: continue
				url_params = build_url({'mode': 'build_movie_list', 'action': 'tmdb_movies_collection', 'collection_id': collection_id, 'name': name, 'saga_type': saga_type, 'fav_type': fav_type})
				poster_path = item.get('poster_path')
				# Une réponse search/collection ne donne pas la langue des images :
				# ne pas exposer son backdrop_path non vérifié comme fond Kodi.
				backdrop_path = item.get('neutral_backdrop_path')
				landscape_path = item.get('landscape_backdrop_path') or item.get('backdrop_path')
				if poster_path: poster = tmdb_image_base % (image_resolution['poster'], poster_path)
				else: poster = poster_empty
				if backdrop_path: fanart = tmdb_image_base % (image_resolution['fanart'], backdrop_path)
				else: fanart = kodi_utils.media_path('transparent.png')
				landscape = tmdb_image_base % (image_resolution['fanart'], landscape_path) if landscape_path else poster
				listitem = kodi_utils.make_listitem()
				listitem.setLabel(name)
				kodi_utils.set_listitem_video_info(listitem, {'plot': item.get('overview', ''), 'mediatype': 'set', 'title': name})
				listitem.setArt(kodi_utils.clean_art(custom_art.apply_art({'icon': poster, 'poster': poster, 'thumb': landscape, 'fanart': fanart, 'landscape': landscape,
				                                  **extra_fanart_art(item, fanart)}, 'collection', collection_id)))
				try:
					context_items = []
					info_extra_params = build_url({'mode': 'info_extra_choice', 'media_type': 'collection', 'tmdb_id': collection_id, 'collection_id': collection_id, 'title': name, 'fav_type': fav_type, 'saga_type': saga_type, 'is_widget': string(self.is_widget).lower()})
					context_items.append((extras_str, run_plugin % info_extra_params))
					context_items.append((options_str, run_plugin % build_url({'mode': 'options_menu_choice', 'content': 'collection', 'tmdb_id': collection_id, 'is_widget': string(self.is_widget).lower()})))
					if settings.context_favourites_enabled():
						fav_params = build_url({'mode': 'favourites_choice', 'media_type': 'collection', 'fav_type': fav_type, 'saga_type': saga_type, 'tmdb_id': collection_id, 'title': name})
						context_items.append((favourites_context_label(fav_type, collection_id), run_plugin % fav_params))
					if context_items: listitem.addContextMenuItems(context_items, replaceItems=False)
				except Exception as e:
					kodi_utils.logger('collections context menu error', '%s: %s' % (collection_id, e))
				yield (url_params, listitem, True)
		image_resolution = settings.get_resolution()
		self.items = list(_process())
		return self.items

