import sys
import json
from queue import SimpleQueue, Empty
from threading import Thread
from indexers import tmdb_api
from menus.movies import Movies
from menus.tvshows import TVShows
from modules import kodi_utils
from modules.settings import paginate, page_limit, nav_jump_use_alphabet, get_resolution
from modules.utils import paginate_list, paginate_directory_items, next_page_params, TaskPool, get_max_threads
# logger = kodi_utils.logger

KODI_VERSION, ls = kodi_utils.get_kodi_version(), kodi_utils.local_string
build_url, make_listitem = kodi_utils.build_url, kodi_utils.make_listitem
default_fanart = ''
default_icon = kodi_utils.media_path('tmdb.png')
item_jump = kodi_utils.media_path('item_jump.png')
jump2_str = ls(32964)
newlist_str, deletelist_str, nextpage_str = ls(32780), ls(32781), ls(32799)
editprop_str, clearprop_str = 'Edit List Properties', 'Actualiser la liste TMDb'
tmdb_image_base = tmdb_api.tmdb_image_base
def _list_favourite_context(url_params, name):
	fav_params = dict(url_params or {})
	fav_params['target_mode'] = fav_params.get('mode')
	fav_params.update({'mode': 'favourites_choice', 'media_type': 'list', 'fav_type': 'list', 'list_service': 'tmdb', 'title': name, 'name': name})
	return ('Favoris (alkoFlix)', 'RunPlugin(%s)' % build_url(fav_params))

def _catalogue_filter_tmdb_items(results, media_filter):
	try:
		from magneto.alkopaste import alkopaste_catalogue_all_id_set
		movie_ids = alkopaste_catalogue_all_id_set('film') if media_filter in ('', None, 'movie') else set()
		tv_ids = alkopaste_catalogue_all_id_set('serie') if media_filter in ('', None, 'tvshow') else set()
		filtered = []
		for item in results or []:
			mtype = item.get('media_type')
			tmdb_id = str(item.get('id') or '').strip()
			if mtype == 'movie' and tmdb_id in movie_ids:
				filtered.append(item)
			elif mtype == 'tv' and tmdb_id in tv_ids:
				filtered.append(item)
		return filtered
	except Exception as e:
		kodi_utils.logger('tmdb catalogue-only list filter skipped', str(e))
		return results or []


def _catalogue_list_visible(list_info, media_filter, catalogue_only, widget_cache=False):
	"""Masque les listes TMDb vides pour la branche Films/Séries demandée.

	Dans le Catalogue TMDb, il suffit qu'au moins un média du bon type existe.
	Dans le Catalogue alkoPaste, ce média doit aussi être présent dans alkoPaste.
	Une erreur API conserve la liste visible par prudence.
	"""
	if media_filter not in ('movie', 'tvshow'):
		return True
	try:
		if int((list_info or {}).get('number_of_items') or 0) <= 0:
			return False
		list_id = (list_info or {}).get('id')
		if not list_id:
			return True
		expected_type = 'movie' if media_filter == 'movie' else 'tv'
		page = 1
		while True:
			data = tmdb_api.list_details(list_id, page, widget_cache=widget_cache)
			if not isinstance(data, dict):
				return True
			results = [i for i in (data.get('results') or []) if i.get('media_type') == expected_type]
			if results:
				if not catalogue_only:
					return True
				if _catalogue_filter_tmdb_items(results, media_filter):
					return True
			total_pages = int(data.get('total_pages') or 1)
			if page >= total_pages:
				return False
			page += 1
	except Exception as e:
		kodi_utils.logger('tmdb list visibility skipped', str(e))
		return True


def get_tmdb_lists(params):
	def _process():
		for item in lists:
			try:
				media_filter = params.get('media_filter')
				if not _catalogue_list_visible(item, media_filter, params.get('catalogue_only'), widget_cache): continue
				cm = []
				cm_append = cm.append
				poster_path, fanart_path = item['poster_path'], item['backdrop_path']
				poster = tmdb_image_base % (image_resolution['poster'], poster_path) if poster_path else default_icon
				# TMDb ne renvoie aucune langue pour le fond personnalise de liste.
				# Conserver le chemin pour l'edition, pas comme fanart certifie.
				fanart = default_fanart
				name, user = item['name'], item['account_object_id']
				item_count, list_id = item['number_of_items'], item['id']
				display = '%s (x%s)' % (name, item_count) if item_count else name
#				plot = '[B]Updated[/B]: %s[CR]%s' % (item['updated_at'][:10], item['description'])
				edit_params = {'list_id': list_id, 'name': name, 'poster': poster_path, 'fanart': fanart_path, 'public': item['public']}
				url_params = {'mode': 'build_tmdb_list', 'user': user, 'list_id': list_id, 'name': name}
				if media_filter: url_params['media_filter'] = media_filter
				if params.get('catalogue_only'): url_params['catalogue_only'] = params.get('catalogue_only')
				url = build_url(url_params)
				cm[:0] = kodi_utils.menu_editor_context(url_params, name, poster) + kodi_utils.list_sort_context(url_params, name, poster)
				cm_append(_list_favourite_context(url_params, name))
				cm_append((editprop_str, 'RunPlugin(%s)' % build_url({'mode': 'tmdb.edit_tmdb_list', **edit_params})))
				cm_append((deletelist_str, 'RunPlugin(%s)' % build_url({'mode': 'tmdb.update_tmdb_list', 'action': 'delete', **edit_params})))
				cm_append((clearprop_str, 'RunPlugin(%s)' % build_url({'mode': 'tmdb.update_tmdb_list', 'list_id': list_id})))
				listitem = make_listitem()
				listitem.setLabel(display)
				listitem.setArt(kodi_utils.clean_art({'icon': poster, 'poster': poster, 'thumb': poster, 'fanart': fanart, 'banner': poster}))
#				listitem.setInfo('video', {'plot': plot}) if KODI_VERSION < 20 else listitem.getVideoInfoTag().setPlot(plot)
				listitem.addContextMenuItems(cm, replaceItems=False)
				yield (url, listitem, True)
			except: pass
	image_resolution = get_resolution()
	widget_cache = kodi_utils.home_widget_browse()
	lists = tmdb_api.user_lists_all(widget_cache=widget_cache)
	__handle__ = int(sys.argv[1])
	# Les listes vides / du mauvais type sont retirées avant la pagination afin
	# de respecter exactement le nombre d'items par page configuré.
	items, total_pages, current_page = paginate_directory_items(list(_process()), params)
	kodi_utils.add_items(__handle__, items)
	if total_pages > current_page:
		kodi_utils.add_dir(__handle__, next_page_params(params, current_page), nextpage_str, special_sort='bottom')
	kodi_utils.set_category(__handle__, params.get('name'))
	kodi_utils.set_sort_method(__handle__, 'label')
	kodi_utils.set_menu_content(__handle__, 'lists')
	kodi_utils.end_directory(__handle__)

def _current_list_owner(user):
	return bool(user and str(user) == kodi_utils.get_setting('tmdb.account_id') and kodi_utils.get_setting('tmdb.token'))


def build_tmdb_list(params):
	def remove_action(media_type, tmdb_id, title):
		url = build_url({'mode': 'tmdb.update_tmdb_list', 'action': 'remove_item', 'user': user,
		                 'list_id': list_id, 'name': name or '', 'media_type': media_type,
		                 'tmdb_id': tmdb_id, 'title': title})
		return ('Retirer de cette liste TMDb', 'RunPlugin(%s)' % url)

	def _thread_target(q):
		while True:
			try: target, *args = q.get_nowait()
			except Empty: break
			except Exception: continue
			else: target(*args, list_action=list_action)
	__handle__, _queue, is_widget = int(sys.argv[1]), SimpleQueue(), kodi_utils.external_browse()
	max_threads = get_max_threads()
	use_alphabet = nav_jump_use_alphabet() > 0
	user, name, list_id = params.get('user'), params.get('name'), params.get('list_id')
	list_action = remove_action if list_id and _current_list_owner(user) else None
	letter, page = params.get('new_letter') or 'None', int(params.get('new_page') or 1)
	from modules.pagination import PageBatch, media_entries, source_next_params, collect_kodi_page, prepare_random_seed
	prepare_random_seed(params, source_only=True)
	sort = params.get('list_sort')
	results = tmdb_api.all_items(tmdb_api.list_details, list_id, widget_cache=kodi_utils.home_widget_browse(), require_complete=bool(sort))
	if results is None: return kodi_utils.notification('Impossible de charger toute la liste TMDb.')
	if sort:
		from modules.list_sorting import sort_tmdb_items
		results = sort_tmdb_items(results, sort, params.get('list_random_seed', ''))
	media_filter = params.get('media_filter')
	if media_filter == 'movie': results = [i for i in results if i.get('media_type') == 'movie']
	elif media_filter == 'tvshow': results = [i for i in results if i.get('media_type') == 'tv']
	if params.get('catalogue_only'):
		results = _catalogue_filter_tmdb_items(results, media_filter)
	if paginate() and results: process_list, total_pages = paginate_list(results, page, letter, page_limit())
	else: process_list, total_pages = results, 1
	# Les listes utilisateur doivent garder les items réellement présents dans la liste.
	exclude_animation = 'false'
	base_builder_params = dict(params)
	base_builder_params.update({'id_type': 'tmdb_id', 'exclude_animation': exclude_animation})
	if params.get('catalogue_only'): base_builder_params['catalogue_only'] = params.get('catalogue_only')
	movies, tvshows = Movies(dict(base_builder_params)), TVShows(dict(base_builder_params))
	def load(cursor):
		source_page = max(1, int(cursor.get('new_page', '1') or 1))
		if paginate(): process_list, source_total = paginate_list(results, source_page, letter, page_limit())
		else: process_list, source_total = results, 1
		for worker in (movies, tvshows):
			worker.items = []
			worker.append = worker.items.append
		for idx, tag in enumerate(process_list, 1):
			mtype = tag['media_type']
			if   mtype == 'movie':
				_queue.put((movies.build_movie_content, idx, tag['id']))
			elif mtype == 'tv':
				_queue.put((tvshows.build_tvshow_content, idx, tag['id']))
		worker_count = min(_queue.qsize(), max_threads)
		threads = (Thread(target=_thread_target, args=(_queue,)) for i in range(worker_count))
		threads = list(TaskPool.process(threads))
		[i.join() for i in threads]
		items = movies.items + tvshows.items
		items.sort(key=lambda k: int(k[1].getProperty('alkoflix_sort_order')))
		continuation = source_next_params(cursor, {'new_page': str(source_page + 1)}) if source_page < source_total else {}
		return PageBatch(media_entries(items), continuation, repr(process_list) if process_list else None)
	items, next_params = collect_kodi_page(load, params, page_limit() if paginate() else None)
	if media_filter == 'movie':
		content = 'movies'
	elif media_filter == 'tvshow':
		content = 'tvshows'
	else:
		content, total = max(
			('movies', movies), ('tvshows', tvshows), key=lambda k: len(k[1].items)
		)
	if total_pages > 2 and not is_widget and use_alphabet:
		url = {'mode': 'build_navigate_to_page', 'current_page': page, 'total_pages': total_pages,
				'user': user, 'name': name, 'list_id': list_id,
				'transfer_mode': 'build_tmdb_list', 'media_type': 'Media', 'media_filter': media_filter}
		for key in ('list_sort', 'list_random_seed', 'catalogue_only'):
			if params.get(key): url[key] = params[key]
		kodi_utils.add_dir(__handle__, url, jump2_str, iconImage=item_jump, isFolder=False)
	kodi_utils.add_items(__handle__, items)
	if next_params:
		next_params['mode'] = 'build_tmdb_list'
		kodi_utils.add_dir(__handle__, next_params, nextpage_str, special_sort='bottom')
	kodi_utils.set_category(__handle__, name)
	kodi_utils.set_content(__handle__, content)
	kodi_utils.end_directory(__handle__, False if is_widget else None)
	kodi_utils.set_view_mode('view.%s' % content, content)

def _remove_list_item(params):
	user, media_type = params.get('user'), params.get('media_type')
	if not _current_list_owner(user):
		return kodi_utils.notification('Ce compte TMDb ne peut pas modifier cette liste.')
	try:
		list_id, tmdb_id = int(params['list_id']), int(params['tmdb_id'])
	except (KeyError, TypeError, ValueError):
		return kodi_utils.notification(32574)
	if min(list_id, tmdb_id) < 1 or media_type not in ('movie', 'tv'):
		return kodi_utils.notification(32574)
	name = params.get('name') or 'Liste TMDb %s' % list_id
	title = params.get('title') or ('Film %s' if media_type == 'movie' else 'Série %s') % tmdb_id
	text = 'Retirer « %s » de la liste TMDb « %s » ?' % (title, name)
	if not kodi_utils.confirm_dialog(text=text, ok_label='Retirer', cancel_label='Annuler', top_space=True): return
	if not _current_list_owner(user) or not tmdb_api.list_remove_item(list_id, media_type, tmdb_id):
		return kodi_utils.notification('TMDb n’a pas confirmé le retrait.')
	kodi_utils.container_refresh()
	kodi_utils.notification('Le titre ne figure plus dans « %s ».' % name)


def update_tmdb_list(params):
	if params.get('action') == 'remove_item':
		return _remove_list_item(params)
	if params.get('action', '') == 'delete':
		if not kodi_utils.confirm_dialog(): return
		result = tmdb_api.list_delete(params['list_id'])
		if not isinstance(result, dict) or not result.get('success'): return
	elif params.get('list_id'):
		tmdb_api.invalidate_tmdb_account_lists(params['list_id'], directory=True)
	else:
		# Ancien raccourci 2.3.66, sans identifiant de liste.
		tmdb_api.clear_tmdbl_cache(silent=True)
	kodi_utils.container_refresh()

def edit_tmdb_list(params):
	image_resolution = get_resolution()
	heading = ls(tmdb_api.list_heading).replace('[B]', '').replace('[/B]', '').replace('[I]', '').replace('[/I]', '')
	choices = [
		('name', params['name']),
		('poster', params['poster']),
		('fanart', params['fanart']),
		('public', 'true' if params['public'] in ('true', '1') else 'false'),
		('save', ls(33182)),
		('cancel', ls(32840))
	]
	list_items = [
		{'line1': i[1], 'line2': i[0], 'icon':
		tmdb_image_base % (image_resolution['poster' if i[0] == 'poster' else 'fanart'], i[1])
		if i[0] in ('poster', 'fanart') and not i[1] in ('clear', 'None') else
		default_icon}
		for i in choices
	]
	kwargs = {'items': json.dumps(list_items), 'heading': heading, 'multi_line': 'true'}
	choice = kodi_utils.select_dialog([i[0] for i in choices], **kwargs)
	if choice in ('cancel', None): return
	if   'name' in choice:
		name = kodi_utils.dialog.input('New List Name', defaultt=params['name'])
		params['name'] = name.strip() or params['name']
	elif choice in ('poster', 'fanart'):
		art = artwork_choice_tmdb_list(choice, params['list_id'], params['name'], image_resolution, default_icon)
		params[choice] = params[choice] if art is None else art
	elif 'public' in choice:
		text = 'Make %s Private?' % params['name']
		params['public'] = 'true' if not kodi_utils.confirm_dialog(text=text, top_space=True) else 'false'
	else:
		data = {
			'name': params['name'],
			'poster_path': '' if params['poster'] == 'clear' else params['poster'],
			'backdrop_path': '' if params['fanart'] == 'clear' else params['fanart'],
			'public': 'true' if params.get('public') in ('true', '1') else 'false',
		}
		data = {k: v for k, v in data.items() if not v in ('None', None)}
		if tmdb_api.list_update(params['list_id'], data)['success']:
			kodi_utils.container_refresh()
			return kodi_utils.notification(32576)
		else: return kodi_utils.notification(32574)
	return edit_tmdb_list(params)

def artwork_choice_tmdb_list(key, list_id, list_title, resolution, icon):
	path = 'poster_path' if key == 'poster' else 'backdrop_path'
	choices = [
		(item[path], item['title'] if item['media_type'] == 'movie' else item['name'],
		tmdb_image_base % (resolution[key], item[path]) if item[path] else icon)
		for item in tmdb_api.all_items(tmdb_api.list_details, list_id)
	]
	choices += [('clear', 'Clear', icon)]
	list_items = [{'line1': item[1], 'line2': item[0], 'icon': item[2]} for item in choices]
	kwargs = {'items': json.dumps(list_items), 'heading': list_title, 'enumerate': 'true', 'multi_line': 'true'}
	return kodi_utils.select_dialog([i[0] for i in choices], **kwargs)

