import sys
from queue import SimpleQueue, Empty
from threading import Thread
from indexers import trakt_api
from menus.episodes import Episodes
from menus.movies import Movies
from menus.seasons import Seasons
from menus.tvshows import TVShows
from modules import kodi_utils
from menus import list_search_history
from modules.utils import paginate_list, paginate_directory_items, next_page_params, jsondate_to_datetime, TaskPool, get_max_threads, strict_page_limit
from modules.list_sorting import apply_context_list_sort, format_list_label, normalise_list_sort_key
from modules.settings import paginate, page_limit, nav_jump_use_alphabet, trakt_catalogue_alkopaste_only
# logger = kodi_utils.logger

KODI_VERSION, ls = kodi_utils.get_kodi_version(), kodi_utils.local_string
build_url, make_listitem = kodi_utils.build_url, kodi_utils.make_listitem
fanart = ''
default_icon = kodi_utils.media_path('trakt.png')
item_jump = kodi_utils.media_path('item_jump.png')
copy2str = ls(33147)

# Export vers TMDb seulement si le compte TMDb est autorisé dans alkoFlix.
def tmdb_export_available():
	return kodi_utils.get_setting('tmdb.account_id') not in ('', None)
newlist_str, deletelist_str, nextpage_str, jump2_str = ls(32780), ls(32781), ls(32799), ls(32964)
likelist_str, unlikelist_str = ls(32776), ls(32783)
def _list_favourite_context(url_params, name):
	fav_params = dict(url_params or {})
	fav_params['target_mode'] = fav_params.get('mode')
	fav_params.update({'mode': 'favourites_choice', 'media_type': 'list', 'fav_type': 'list', 'list_service': 'trakt', 'title': name, 'name': name})
	return ('Favoris (alkoFlix)', 'RunPlugin(%s)' % build_url(fav_params))

def _is_trakt_catalogue_route(params):
    return str((params or {}).get('trakt_catalogue') or '').strip().lower() in ('1', 'true', 'yes', 'on')


def _trakt_list_known_empty(list_info):
    # La seule preuve gratuite d'une liste vide est son compteur Trakt.
    # Un compteur absent/invalide n'est pas une preuve de 0 résultat.
    if not isinstance(list_info, dict): return False
    count = list_info.get('item_count')
    return count == 0 or (isinstance(count, str) and count.strip() == '0')


def _trakt_list_name(list_info):
    return kodi_utils.kodi_text((list_info or {}).get('name')).strip() or 'Liste Trakt'


def _catalogue_only_enabled(params):
	params = params or {}
	if str(params.get('catalogue_only') or '').strip().lower() in ('1', 'true', 'yes', 'on'):
		return True
	is_trakt_catalogue = str(params.get('trakt_catalogue') or '').strip().lower() in ('1', 'true', 'yes', 'on')
	return bool(is_trakt_catalogue and trakt_catalogue_alkopaste_only())


def _catalogue_filter_trakt_items(results, media_filter):
	try:
		from magneto.alkopaste import alkopaste_catalogue_all_id_set
		movie_ids = alkopaste_catalogue_all_id_set('film') if media_filter in ('', None, 'movie') else set()
		tv_ids = alkopaste_catalogue_all_id_set('serie') if media_filter in ('', None, 'tvshow') else set()
		filtered = []
		for item in results or []:
			mtype = item.get('type')
			if mtype == 'movie':
				tmdb_id = str((((item.get('movie') or {}).get('ids') or {}).get('tmdb')) or '').strip()
				if tmdb_id in movie_ids: filtered.append(item)
			elif mtype == 'show':
				tmdb_id = str((((item.get('show') or {}).get('ids') or {}).get('tmdb')) or '').strip()
				if tmdb_id in tv_ids: filtered.append(item)
		return filtered
	except Exception as e:
		kodi_utils.logger('trakt catalogue-only list filter skipped', str(e))
		return results or []


def _trakt_list_plot(list_info, fallback=''):
	"""Expose la description Trakt comme synopsis de la liste."""
	description = str((list_info or {}).get('description') or '').strip()
	return description or fallback


def search_trakt_lists(params):
	def _process():
		for item in lists:
			try:
				cm = []
				cm_append = cm.append
				list_key = item['type']
				list_info = item[list_key]
				item_count = list_info.get('item_count')
				if list_info.get('privacy') == 'private' or _trakt_list_known_empty(list_info): continue
				media_filter = params.get('media_filter')
				name, slug, list_id = _trakt_list_name(list_info), list_info['ids']['slug'], list_info['ids']['trakt']
				user, username = list_info['user']['ids']['slug'], list_info['user']['username']
				display = format_list_label(name, item_count)
				plot = _trakt_list_plot(list_info, 'Link: %s[CR][CR]Likes: %s' % (list_info['share_link'], list_info['likes']))
				url_params = {'mode': 'build_trakt_list', 'user': user, 'slug': slug, 'list_id': list_id, 'list_type': 'user_lists', 'name': name}
				if media_filter: url_params['media_filter'] = media_filter
				if params.get('catalogue_only'): url_params['catalogue_only'] = params.get('catalogue_only')
				if params.get('trakt_catalogue'): url_params['trakt_catalogue'] = params.get('trakt_catalogue')
				url = build_url(url_params)
				cm[:0] = kodi_utils.menu_editor_context(url_params, name, default_icon) + kodi_utils.list_sort_context(url_params, name, default_icon)
				cm_append(_list_favourite_context(url_params, name))
				cm_append((likelist_str, 'RunPlugin(%s)' % build_url({'mode': 'trakt.trakt_like_a_list', 'user': user, 'list_slug': slug})))
				cm_append((unlikelist_str, 'RunPlugin(%s)' % build_url({'mode': 'trakt.trakt_unlike_a_list', 'user': user, 'list_slug': slug})))
				tmdb_export_available() and cm_append((copy2str, 'RunPlugin(%s)' % build_url({'mode': 'tmdb_manager_choice', 'trakt_list_id': list_id, 'trakt_list_name': name, 'user': user, 'list_slug': slug})))
				listitem = make_listitem()
				listitem.setLabel(display)
				listitem.setArt({'icon': default_icon, 'poster': default_icon, 'thumb': default_icon, 'fanart': fanart, 'banner': default_icon})
				listitem.setInfo('video', {'plot': plot}) if KODI_VERSION < 20 else listitem.getVideoInfoTag().setPlot(plot)
				listitem.addContextMenuItems(cm)
				yield (url, listitem, True)
			except: pass
	page = params.get('new_page', '1')
	search_title = params.get('search_title')
	if not search_title:
		if params.get('new_search') == 'true':
			return list_search_history.prompt_and_update(params, 'build_trakt_list.search_trakt_lists', 'trakt_list_queries')
		return list_search_history.show_history(params, 'build_trakt_list.search_trakt_lists', 'trakt_list_queries', params.get('name') or 'Recherche de listes', default_icon)
	search_title = str(search_title).strip()
	if str(page) in ('', '1'):
		list_search_history.add_to_history(search_title, 'trakt_list_queries')
	if search_title: lists, pages = trakt_api.trakt_search_lists(search_title, page)
	else: lists, pages = [], page
	if not lists: lists = []
	if not pages: pages = page
	__handle__ = int(sys.argv[1])
	items, local_total_pages, current_page = paginate_directory_items(list(_process()), params)
	kodi_utils.add_items(__handle__, items)
	if local_total_pages > current_page:
		kodi_utils.add_dir(__handle__, next_page_params(params, current_page), nextpage_str, special_sort='bottom')
	elif int(pages) > int(page):
		url = {'mode': 'build_trakt_list.search_trakt_lists', 'search_title': search_title, 'new_page': int(page) + 1}
		if params.get('media_filter'): url['media_filter'] = params.get('media_filter')
		if params.get('catalogue_only'): url['catalogue_only'] = params.get('catalogue_only')
		if params.get('trakt_catalogue'): url['trakt_catalogue'] = params.get('trakt_catalogue')
		kodi_utils.add_dir(__handle__, url, nextpage_str, special_sort='bottom')
	kodi_utils.set_category(__handle__, search_title)
	kodi_utils.set_menu_content(__handle__, 'lists')
	kodi_utils.end_directory(__handle__)

def get_trakt_lists(params):
	def _process():
		for item in lists:
			try:
				cm = []
				cm_append = cm.append
				if list_type == 'liked_lists': item = item['list']
				media_filter = params.get('media_filter')
				if _is_trakt_catalogue_route(params) and _trakt_list_known_empty(item): continue
				name, user, slug, list_id = _trakt_list_name(item), item['user']['ids']['slug'], item['ids']['slug'], item['ids']['trakt']
				item_count, privacy = item.get('item_count'), item['privacy'] == 'private'
				url_params = {'mode': 'build_trakt_list', 'user': user, 'slug': slug, 'list_id': list_id, 'list_type': list_type, 'name': name}
				if media_filter: url_params['media_filter'] = media_filter
				if params.get('catalogue_only'): url_params['catalogue_only'] = params.get('catalogue_only')
				if params.get('trakt_catalogue'): url_params['trakt_catalogue'] = params.get('trakt_catalogue')
				url = build_url(url_params)
				cm[:0] = kodi_utils.menu_editor_context(url_params, name, default_icon) + kodi_utils.list_sort_context(url_params, name, default_icon)
				cm_append(_list_favourite_context(url_params, name))
				if list_type == 'liked_lists':
					display = format_list_label(name, item_count)
					cm_append((unlikelist_str, 'RunPlugin(%s)' % build_url({'mode': 'trakt.trakt_unlike_a_list', 'user': user, 'list_slug': slug})))
				else:
					display = format_list_label(name, item_count)
					cm_append((newlist_str, 'RunPlugin(%s)' % build_url({'mode': 'trakt.make_new_trakt_list'})))
					cm_append((deletelist_str, 'RunPlugin(%s)' % build_url({'mode': 'trakt.delete_trakt_list', 'user': user, 'list_slug': slug, 'list_id': list_id})))
				tmdb_export_available() and cm_append((copy2str, 'RunPlugin(%s)' % build_url({'mode': 'tmdb_manager_choice', 'trakt_list_id': list_id, 'trakt_list_name': name, 'user': user, 'list_slug': slug})))
				listitem = make_listitem()
				listitem.setLabel(display)
				listitem.setArt({'icon': default_icon, 'poster': default_icon, 'thumb': default_icon, 'fanart': fanart, 'banner': default_icon})
				plot = _trakt_list_plot(item)
				if plot: listitem.setInfo('video', {'plot': plot}) if KODI_VERSION < 20 else listitem.getVideoInfoTag().setPlot(plot)
				listitem.addContextMenuItems(cm, replaceItems=False)
				yield (url, listitem, True)
			except: pass
	list_type = params['list_type']
	cache_minutes = (2 if kodi_utils.home_widget_browse() else 0) if list_type == 'my_lists' else 1440
	lists = trakt_api.trakt_get_lists(list_type, cache_minutes=cache_minutes) or []
	__handle__ = int(sys.argv[1])
	# Important : filtrer les listes vides / mauvais type AVANT de découper les
	# pages. Sinon une page de 20 peut se retrouver avec seulement 12-15 dossiers.
	items, total_pages, current_page = paginate_directory_items(list(_process()), params)
	kodi_utils.add_items(__handle__, items)
	if total_pages > current_page:
		kodi_utils.add_dir(__handle__, next_page_params(params, current_page), nextpage_str, special_sort='bottom')
	kodi_utils.set_category(__handle__, params.get('name'))
	kodi_utils.set_sort_method(__handle__, 'label')
	kodi_utils.set_menu_content(__handle__, 'lists')
	kodi_utils.end_directory(__handle__)

def get_trakt_trending_popular_lists(params):
	def _process():
		for item in lists:
			try:
				cm = []
				cm_append = cm.append
				item = item['list']
				media_filter = params.get('media_filter')
				if _is_trakt_catalogue_route(params) and _trakt_list_known_empty(item): continue
				name, user, slug, list_id = _trakt_list_name(item), item['user']['ids']['slug'], item['ids']['slug'], item['ids']['trakt']
				likes, share_link, item_count = item['likes'], item['share_link'], item.get('item_count', '?')
				display = format_list_label(name, item_count)
				plot = _trakt_list_plot(item, 'Link: %s[CR][CR]Likes: %s' % (share_link, likes))
				url_params = {'mode': 'build_trakt_list', 'user': user, 'slug': slug, 'list_id': list_id, 'list_type': 'user_lists', 'name': name}
				if media_filter: url_params['media_filter'] = media_filter
				if params.get('catalogue_only'): url_params['catalogue_only'] = params.get('catalogue_only')
				if params.get('trakt_catalogue'): url_params['trakt_catalogue'] = params.get('trakt_catalogue')
				url = build_url(url_params)
				cm[:0] = kodi_utils.menu_editor_context(url_params, name, default_icon) + kodi_utils.list_sort_context(url_params, name, default_icon)
				cm_append(_list_favourite_context(url_params, name))
				cm_append((likelist_str, 'RunPlugin(%s)' % build_url({'mode': 'trakt.trakt_like_a_list', 'user': user, 'list_slug': slug})))
				cm_append((unlikelist_str, 'RunPlugin(%s)' % build_url({'mode': 'trakt.trakt_unlike_a_list', 'user': user, 'list_slug': slug})))
				tmdb_export_available() and cm_append((copy2str, 'RunPlugin(%s)' % build_url({'mode': 'tmdb_manager_choice', 'trakt_list_id': list_id, 'trakt_list_name': name, 'user': user, 'list_slug': slug})))
				listitem = make_listitem()
				listitem.setLabel(display)
				listitem.setArt({'icon': default_icon, 'poster': default_icon, 'thumb': default_icon, 'fanart': fanart, 'banner': default_icon})
				listitem.setInfo('video', {'plot': plot}) if KODI_VERSION < 20 else listitem.getVideoInfoTag().setPlot(plot)
				listitem.addContextMenuItems(cm)
				yield (url, listitem, True)
			except: pass
	list_type = params['list_type']
	try: current_page = max(1, int(params.get('new_page') or 1))
	except (ValueError, TypeError): current_page = 1
	# Une page Trakt à la fois : pas d'inspection de chaque liste avant affichage.
	response = trakt_api.trakt_trending_popular_lists_page(list_type, current_page, strict_page_limit())
	lists, total_pages = response if response is not None else ([], 0)
	__handle__ = int(sys.argv[1])
	kodi_utils.add_items(__handle__, list(_process()))
	if lists and current_page < total_pages:
		kodi_utils.add_dir(__handle__, next_page_params(params, current_page), nextpage_str, special_sort='bottom')
	kodi_utils.set_category(__handle__, params.get('name'))
	kodi_utils.set_menu_content(__handle__, 'lists')
	kodi_utils.end_directory(__handle__)

def build_trakt_list(params):
	def _thread_target(q):
		while True:
			try: target, *args = q.get_nowait()
			except Empty: break
			except Exception: continue
			else: target(*args)
	__handle__, _queue, is_widget = int(sys.argv[1]), SimpleQueue(), kodi_utils.external_browse()
	max_threads = get_max_threads()
	use_alphabet = nav_jump_use_alphabet() > 0
	user, slug, name = params.get('user'), params.get('slug'), params.get('name')
	list_type, list_id = params.get('list_type'), params.get('list_id')
	account = kodi_utils.get_setting('trakt_user', '')
	personal = list_type == 'my_lists' or user == 'me' or bool(user and account and user.casefold() == account.casefold())
	cache_minutes = (2 if kodi_utils.home_widget_browse() else 0) if personal else 1440
	letter, page = params.get('new_letter', 'None'), int(params.get('new_page', '1'))
	from modules.pagination import PageBatch, media_entries, source_next_params, collect_kodi_page, prepare_random_seed
	prepare_random_seed(params)
	media_filter = params.get('media_filter')
	catalogue_only = _catalogue_only_enabled(params)
	# Comme TMDb Helper : une page de contenu à la demande, à l'ouverture.
	# Un tri global, un saut alphabétique ou la pagination désactivée exigent
	# encore une vue complète ; ces cas conservent le parcours historique.
	use_native_pages = (
		bool(user and (list_id or slug)) and paginate() and normalise_list_sort_key(params.get('list_sort')) == 'original'
		and letter in ('None', '', None)
		and (page == 1 or params.get('list_source_page'))
	)
	results, total_pages = [], 1
	if not use_native_pages:
		results = trakt_api.get_trakt_list_contents(list_type, list_id, user, slug, cache_minutes=cache_minutes)
		if results is None:
			kodi_utils.logger('list contents', 'Trakt response unavailable | list_id=%s' % list_id)
			return kodi_utils.notification('Liste Trakt indisponible. Réessayez.', 5000)
		if media_filter == 'movie': results = [i for i in results if i.get('type') == 'movie']
		elif media_filter == 'tvshow': results = [i for i in results if i.get('type') == 'show']
		if catalogue_only: results = _catalogue_filter_trakt_items(results, media_filter)
		results = apply_context_list_sort(results, 'trakt', params)
		total_pages = paginate_list(results, 1, letter, page_limit())[1] if results and paginate() else 1
	# Une liste Trakt/MDBList/TMDb est un choix utilisateur : on ne retire pas
	# l'animation par tiroir de menu après coup.
	exclude_animation = 'false'
	base_builder_params = dict(params)
	base_builder_params.update({'id_type': 'trakt_dict', 'exclude_animation': exclude_animation})
	if catalogue_only: base_builder_params['catalogue_only'] = 'true'
	movies, tvshows = Movies(dict(base_builder_params)), TVShows(dict(base_builder_params))
	episodes, seasons = Episodes({'id_type': 'trakt_dict'}), Seasons({'id_type': 'trakt_dict'})
	def load(cursor):
		if use_native_pages:
			source_page = max(1, int(cursor.get('list_source_page', '1') or 1))
			remote = trakt_api.get_trakt_list_contents_page(list_type, list_id, user, slug, page=source_page, limit=page_limit(), cache_minutes=cache_minutes)
			if remote is None:
				raise RuntimeError('Réponse Trakt indisponible pour la page %s' % source_page)
			process_list, source_more = remote
			raw_count = len(process_list)
			if media_filter == 'movie': process_list = [i for i in process_list if i.get('type') == 'movie']
			elif media_filter == 'tvshow': process_list = [i for i in process_list if i.get('type') == 'show']
			if catalogue_only: process_list = _catalogue_filter_trakt_items(process_list, media_filter)
			if raw_count and not process_list:
				kodi_utils.logger('listes filtrées', 'Trakt | list_id=%s | source=%s | visibles=0 | media=%s | alkoPaste=%s' % (list_id, raw_count, media_filter, catalogue_only))
		else:
			source_page = max(1, int(cursor.get('new_page', '1') or 1))
			if paginate(): process_list, source_total = paginate_list(results, source_page, letter, page_limit())
			else: process_list, source_total = results, 1
			source_more = source_page < source_total
		for worker in (movies, tvshows, episodes, seasons):
			worker.items = []
			worker.append = worker.items.append
		for idx, tag in enumerate(process_list, 1):
			try:
				mtype = tag.get('type')
				if mtype == 'movie':
					_queue.put((movies.build_movie_content, idx, tag[mtype]['ids']))
				elif mtype == 'show':
					_queue.put((tvshows.build_tvshow_content, idx, tag[mtype]['ids']))
				elif mtype == 'episode':
					ids = {'media_ids': {'tmdb': tag['show']['ids']['tmdb']}, 'season': tag['episode']['season'], 'episode': tag['episode']['number']}
					_queue.put((episodes.build_episode_content, idx, ids))
				elif mtype == 'season':
					ids = {'tmdb_id': tag['show']['ids']['tmdb'], 'season': tag['season']['number'], 'sort': idx}
					_queue.put((seasons.build_season_list, ids))
			except (AttributeError, KeyError, TypeError, ValueError):
				continue
		worker_count = min(_queue.qsize(), max_threads)
		threads = (Thread(target=_thread_target, args=(_queue,)) for i in range(worker_count))
		threads = list(TaskPool.process(threads))
		[i.join() for i in threads]
		items = movies.items + tvshows.items + episodes.items + seasons.items
		items.sort(key=lambda k: int(k[1].getProperty('alkoflix_sort_order')))
		if use_native_pages:
			continuation = source_next_params(cursor, {'list_source_page': str(source_page + 1)}) if source_more else {}
		else:
			continuation = source_next_params(cursor, {'new_page': str(source_page + 1)}) if source_more else {}
		return PageBatch(media_entries(items), continuation, repr(process_list) if process_list else None)
	items, next_params = collect_kodi_page(load, params, page_limit() if paginate() else None)
	if next_params and use_native_pages:
		next_params['new_page'] = str(page + 1)
	if media_filter == 'movie':
		content = 'movies'
	elif media_filter == 'tvshow':
		content = 'tvshows'
	else:
		content, total = max(
			('movies', movies), ('tvshows', tvshows), ('seasons', seasons), ('episodes', episodes), key=lambda k: len(k[1].items)
		)
	if total_pages > 2 and not is_widget and use_alphabet:
		url = {'mode': 'build_navigate_to_page', 'current_page': page, 'total_pages': total_pages,
				'user': user, 'slug': slug, 'name': name, 'list_id': list_id, 'list_type': list_type,
				'transfer_mode': 'build_trakt_list', 'media_type': 'Media', 'media_filter': media_filter}
		if params.get('list_sort'): url['list_sort'] = params.get('list_sort')
		if params.get('list_random_seed'): url['list_random_seed'] = params.get('list_random_seed')
		if params.get('regional_filter'): url['regional_filter'] = params.get('regional_filter')
		if params.get('catalogue_only'): url['catalogue_only'] = params.get('catalogue_only')
		if params.get('trakt_catalogue'): url['trakt_catalogue'] = params.get('trakt_catalogue')
		kodi_utils.add_dir(__handle__, url, jump2_str, iconImage=item_jump, isFolder=False)
	kodi_utils.add_items(__handle__, items)
	if next_params:
		next_params['mode'] = 'build_trakt_list'
		kodi_utils.add_dir(__handle__, next_params, nextpage_str, special_sort='bottom')
	kodi_utils.set_category(__handle__, name)
	kodi_utils.set_content(__handle__, content)
	kodi_utils.end_directory(__handle__, False if is_widget else None)
	kodi_utils.set_view_mode('view.%s' % content, content)

def trakt_account_info():
	from datetime import timedelta
	try:
		kodi_utils.show_busy_dialog()
		account_info = trakt_api.call_trakt('users/settings', with_auth=True)
		stats = trakt_api.call_trakt('users/%s/stats' % account_info['user']['ids']['slug'], with_auth=True)
		username = account_info['user']['username']
		timezone = account_info['account']['timezone']
		joined = jsondate_to_datetime(account_info['user']['joined_at'], '%Y-%m-%dT%H:%M:%S.%fZ')
		private = account_info['user']['private']
		vip = account_info['user']['vip']
		if vip: vip = '%s Years' % str(account_info['user']['vip_years'])
		total_given_ratings = stats['ratings']['total']
		movies_collected = stats['movies']['collected']
		movies_watched = stats['movies']['watched']
		movie_minutes = stats['movies']['minutes']
		if movie_minutes == 0: movies_watched_minutes = ['0 jours', '0:00:00']
		elif movie_minutes < 1440: movies_watched_minutes = ['0 jours', '{:0>8}'.format(str(timedelta(minutes=movie_minutes)))]
		else: movies_watched_minutes = ('{:0>8}'.format(str(timedelta(minutes=movie_minutes)))).split(', ')
		movies_watched_minutes = ('%s %s heures %s minutes' % (movies_watched_minutes[0], movies_watched_minutes[1].split(':')[0], movies_watched_minutes[1].split(':')[1]))
		shows_collected = stats['shows']['collected']
		shows_watched = stats['shows']['watched']
		episodes_watched = stats['episodes']['watched']
		episode_minutes = stats['episodes']['minutes']
		if episode_minutes == 0: episodes_watched_minutes = ['0 days', '0:00:00']
		elif episode_minutes < 1440: episodes_watched_minutes = ['0 days', '{:0>8}'.format(str(timedelta(minutes=episode_minutes)))]
		else: episodes_watched_minutes = ('{:0>8}'.format(str(timedelta(minutes=episode_minutes)))).split(', ')
		episodes_watched_minutes = ('%s %s heures %s minutes' % (episodes_watched_minutes[0], episodes_watched_minutes[1].split(':')[0], episodes_watched_minutes[1].split(':')[1]))
		body = []
		append = body.append
		append('Utilisateur: %s' % username)
		append('Fuseau horaire: %s' % timezone)
		append('A rejoint: %s' % joined)
		append('Privé: %s' % private)
		append('Statut VIP: %s' % vip)
		append('Notes données: %s' % str(total_given_ratings))
		append('Films: %s collecté(s), %s visionné(s) pendant %s' % (movies_collected, movies_watched, movies_watched_minutes))
		append('Séries: %s collectée(s), %s vue(s)' % (shows_collected, shows_watched))
		append('Épisodes: %s visionné(s) pendant %s' % (episodes_watched, episodes_watched_minutes))
		kodi_utils.hide_busy_dialog()
		return kodi_utils.show_text(ls(32037).upper(), '\n\n'.join(body), font_size='large')
	except: kodi_utils.hide_busy_dialog()

