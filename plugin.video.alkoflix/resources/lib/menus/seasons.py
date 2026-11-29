import sys
from threading import Thread
from indexers.metadata import tvshow_meta, season_episodes_meta, all_episodes_meta, tmdb_image_base
from caches.favourites_cache import favourites_context_label, favourites_cache, favourite_type_from_context, season_favourite_type_from_tv, episode_favourite_type_from_tv, tv_favourite_type_from_child
from caches.watched_cache import get_watched_info_tv, get_watched_status_season, get_bookmarks, get_resumetime, set_resumetime, get_watched_status_episode, get_continue_watching_episode_keys, continue_episode_is_eligible, extend_continue_provider_keys
from modules.account_menus import show_manager_items
from modules.extra_fanart import item_art as extra_fanart_art
from modules import kodi_utils, settings, user_ratings, custom_art
from modules.utils import adjust_premiered_date, get_datetime, paginate_list
# from modules.kodi_utils import logger

tv_meta_function, season_meta_function, default_duration = tvshow_meta, season_episodes_meta, 3600
KODI_VERSION, make_cast_list = kodi_utils.get_kodi_version(), kodi_utils.make_cast_list
string, ls, build_url = str, kodi_utils.local_string, kodi_utils.build_url
remove_meta_keys, dict_removals = kodi_utils.remove_meta_keys, kodi_utils.episode_dict_removals
get_art_provider, show_specials = settings.get_art_provider, settings.show_specials
adjust_premiered_date_function, get_datetime_function = adjust_premiered_date, get_datetime
run_plugin, container_refresh, container_update = 'RunPlugin(%s)', 'Container.Refresh(%s)', 'Container.Update(%s)'
fanart_empty = ''
poster_empty = kodi_utils.media_path('box_office.png')
watched_str, unwatched_str, extras_str, options_str = ls(32642), ls(32643), 'Info & Extra', 'Options (alkoFlix)'
trailer_str = 'Bande annonce'
clearprog_str, season_str, unaired_label = ls(32651), ls(32537), '[COLOR cyan]%s[/COLOR]'

# Récupère un visuel Fanart.tv propre à une saison, si disponible.
def get_season_specific_art(meta, key, season_number):
	try:
		items = meta.get(key) or {}
		season_key = string(season_number)
		return items.get(season_key) or items.get(season_key.zfill(2)) or ''
	except:
		return ''

def localize_season(meta, item, user_info):
	from indexers.tmdb_api import season_details
	from indexers.metadata import localized_season_art
	original = meta.get('original_language', '')
	details = season_details(meta['tmdb_id'], item['season_number'], user_info['language'], user_info['tmdb_api'], original)
	return dict(item, name=details.get('name') or item.get('name'), overview=details.get('overview') or item.get('overview'),
	            **localized_season_art(details, user_info, original))


def get_season_poster(meta, season_data, season_number, poster_main, fanart_enabled, show_poster):
	custom = custom_art.get('season', meta.get('tmdb_id'), season_number).get('poster')
	if custom: return custom
	from modules.regional_language import preferred_art, qc_request
	qc = meta.get('qc_poster_priority', qc_request())
	season = dict(meta)
	season['season_tmdb'] = season_data.get('localized_poster')
	season['tmdb_art_languages'] = {**meta.get('tmdb_art_languages', {}), **season_data.get('season_art_languages', {})}
	posters = ('season_tmdb',)
	if fanart_enabled or not qc:
		for key in ('season_posters', 'season_posters_text'):
			season[key] = get_season_specific_art(meta, key, season_number)
		# Fanart.tv n'a ici que des affiches FR/EN : sans correspondance,
		# le sélecteur normal retombe sur l'affiche TMDb de cette saison.
		if settings.fanarttv_any_language() and fanart_enabled:
			fanart_poster = season.get('season_posters_text') or season.get('season_posters')
			if fanart_poster: return fanart_poster
		posters = ('season_tmdb', 'season_posters', 'season_posters_text')
		if fanart_enabled and poster_main == 'poster2':
			posters = ('season_posters_text', 'season_tmdb', 'season_posters')
	if qc:
		# Une affiche française de la série peut combler le manque de la saison.
		# À langue égale, la saison garde la priorité, quel que soit le fournisseur.
		show_language = meta.get('tmdb_art_languages', {}).get(show_poster)
		if show_language is None and fanart_enabled:
			show_language = meta.get('fanarttv_languages', {}).get(show_poster)
		if show_language in ('fr-CA', 'fr'):
			season['show_poster'] = show_poster
			posters += ('show_poster',)
	return preferred_art(season, posters, poster=True) or show_poster


def episode_season_art(meta, item, season_number, poster_main, fanart_enabled, show_poster):
	# Même priorité linguistique et même préférence de fournisseur que le dossier
	# Saison, y compris dans les calendriers et les widgets d'épisodes. Les
	# informations de langue sont déjà stockées dans la fiche de saison en cache.
	poster = get_season_poster(meta, item, season_number, poster_main, fanart_enabled, show_poster)
	return {'season.poster': poster}


def get_season_art(meta, season_data, season_number, image_resolution, poster_main, fanart_enabled, show_poster, show_landscape, fanart):
	from modules.regional_language import preferred_art
	poster = get_season_poster(meta, season_data, season_number, poster_main, fanart_enabled, show_poster)
	season = dict(meta)
	for key in ('season_landscapes', 'season_landscapes_text'):
		season[key] = get_season_specific_art(meta, key, season_number)
	fanart_first = fanart_enabled and poster_main == 'poster2'
	season['show_landscape'] = show_landscape
	# Fanart.tv : priorité au paysage FR/EN propre à cette saison.
	# S'il manque, les choix TMDb/de la série reprennent le relais.
	if fanart_enabled and settings.fanarttv_any_language():
		season_landscape = season.get('season_landscapes_text') or season.get('season_landscapes')
		if season_landscape: return poster, season_landscape
	landscapes = ('season_landscapes_text', 'show_landscape', 'season_landscapes') if fanart_first else ('show_landscape', 'season_landscapes', 'season_landscapes_text')
	return poster, preferred_art(season, landscapes, landscape=True) or fanart or poster


class Seasons:
	def __init__(self, params):
		self.params = params
		self.cm_services = settings.context_menu_services()
		self.items = []
		self.append = self.items.append
		self.current_date = get_datetime_function()
		self.meta_user_info = settings.metadata_user_info()
		try: self.watched_indicators = int(self.params.get('watched_indicators', settings.watched_indicators()))
		except: self.watched_indicators = settings.watched_indicators()
		self.hide_watched_items = self.params.get('hide_watched_items', 'false') == 'true'
		self.watched_info = get_watched_info_tv(self.watched_indicators)
		self.watched_title = ('alkoFlix', 'Trakt', 'MDBList')[self.watched_indicators]
		self.show_unaired = settings.show_unaired()
		self.is_widget = kodi_utils.external_browse()
		self.fanart_enabled = self.meta_user_info['extra_fanart_enabled']
		self.widget_hide_watched = self.is_widget and self.meta_user_info['widget_hide_watched']
		self.menu_hide_watched = (not self.is_widget) and self.meta_user_info.get('menu_hide_watched', False) and self.params.get('ignore_menu_hide_watched') != 'true'
		self.poster_main, self.poster_backup, self.fanart_main, self.fanart_backup = get_art_provider()
		self.catalogue_id = self.params.get('catalogue_id') or self.params.get('catalog_id') or ''
		self.user_ratings = user_ratings.get_active_ratings_index()

	def _paginate_continue_episodes(self, episodes_data, tmdb_id, provider_keys, adjust_hours, bookmarks=None):
		"""Page the eligible flat list before constructing Kodi ListItems.

	Season metadata is loaded concurrently, so its arrival order is not a
	stable page order. Sort the complete eligible list by S/E first. Keep the
	existing provider rules; an active bookmark takes priority over dates and
	the previous watched status, including when rewatching an episode.
	"""
		if bookmarks is None: bookmarks = get_bookmarks(self.watched_indicators, 'episode') or []
		eligible_episode = continue_episode_is_eligible
		if self.params.get('series_view') == 'follow':
			from modules.series_navigation import follow_episode_is_eligible
			eligible_episode = follow_episode_is_eligible
		eligible = {}
		for item in episodes_data or []:
			try:
				key = (int(item['season']), int(item['episode']))
				if not eligible_episode(item, tmdb_id, self.watched_info, provider_keys, bookmarks, self.current_date, adjust_hours): continue
				eligible.setdefault(key, item)
			except (TypeError, ValueError, KeyError):
				continue
		ordered = [eligible[key] for key in sorted(eligible)]
		limit = 20
		total_pages = max(1, (len(ordered) + limit - 1) // limit)
		try: page = int(self.params.get('new_page', '1'))
		except (TypeError, ValueError): page = 1
		page = max(1, min(page, total_pages))
		self._continue_current_page, self._continue_total_pages = page, total_pages
		page_items = ordered[(page - 1) * limit:page * limit]
		is_follow = self.params.get('series_view') == 'follow'
		kodi_utils.logger('À suivre' if is_follow else 'Continuer à regarder', 'tmdb=%s | %s=%s | page=%s/%s | épisodes=%s' % (
			tmdb_id, 'affichables' if is_follow else 'disponibles', len(ordered), page, total_pages, len(page_items)), level='info')
		return page_items

	def build_season_list(self, params):
		def _process_season_list():
			use_season_title = settings.use_season_title()
			image_resolution = self.meta_user_info['image_resolution']['poster']

			def _aired_count_from_episode_dates(season_number, fallback):
				"""Compte uniquement les épisodes réellement diffusés de la saison.

				TMDb peut créer plusieurs fiches d'épisodes futurs dans la saison en
				cours. Leur présence ne doit pas augmenter TotalEpisodes/UnwatchedEpisodes
				avant leur date de diffusion. On ne charge les détails que pour S00 et
				la dernière saison d'une série encore en diffusion : les anciennes
				saisons restent donc sans surcoût.
				"""
				try:
					episodes = season_meta_function(season_number, meta, self.meta_user_info) or []
					count = 0
					for ep in episodes:
						ep_date = adjust_premiered_date_function(ep.get('premiered'), 0)[0]
						if ep_date and ep_date <= self.current_date: count += 1
					return count
				except:
					try: return max(0, int(fallback or 0))
					except: return 0

			season_data = meta_get('season_data')
			if season_data:
				if 'season' in params:
					try: selected_season = int(params['season'])
					except: selected_season = params['season']
					season_data = [i for i in season_data if i['season_number'] == selected_season]
				if not show_specials(): season_data = [i for i in season_data if not i['season_number'] == 0]
				season_data.sort(key=lambda k: k['season_number'])
			else: season_data = []
			if season_data:
				from concurrent.futures import ThreadPoolExecutor
				with ThreadPoolExecutor(max_workers=min(4, len(season_data))) as pool:
					season_data = list(pool.map(lambda row: localize_season(meta, row, self.meta_user_info), season_data))
			for item in season_data:
				try:
					props = {}
					cm = []
					cm_append = cm.append
					item_get = item.get
					name, overview, rating = item_get('name'), item_get('overview'), item_get('vote_average')
					season_number, episode_count = item_get('season_number'), item_get('episode_count')
					user_rating = user_ratings.get_user_rating(self.user_ratings, 'season', tmdb_id=tmdb_id, imdb_id=imdb_id, tvdb_id=tvdb_id, season=season_number)
					air_date = item_get('air_date')
					poster, season_landscape = get_season_art(meta, item, season_number, image_resolution, self.poster_main, self.fanart_enabled, show_poster, landscape, fanart)
					season_air_date = adjust_premiered_date_function(air_date, 0)[0]
					if season_number == 0:
						# Les Specials sont leur propre groupe : leur indicateur ne compte que
						# ceux déjà diffusés, sans intervenir dans le total de la série.
						unaired = False
						episode_count = _aired_count_from_episode_dates(season_number, episode_count)
					elif episode_count == 0:
						unaired = True
					elif season_air_date and self.current_date < season_air_date:
						unaired = True
					else:
						unaired = False
						# Pour la dernière saison d'une série active, TMDb episode_count peut
						# inclure les épisodes futurs déjà créés. Le marqueur Kodi doit suivre
						# les dates réelles, comme TMDb Helper (AiredEpisodes).
						if season_number == total_seasons and show_status not in ('Ended', 'Canceled', 'Cancelled'):
							episode_count = _aired_count_from_episode_dates(season_number, episode_count)
					if unaired:
						if not self.show_unaired: return
						episode_count = 0
					try: year = air_date.split('-')[0]
					except: year = show_year
					plot = overview or show_plot
					if season_number == 0:
						title = 'Épisodes spéciaux'
					else:
						title = name if use_season_title and name else ' '.join([season_str, string(season_number)])
					if 'season' in params: title = '%s: %s' % (show_title, title)
					if unaired: title = '%s' % (unaired_label % title)
					playcount, overlay, watched, unwatched = get_watched_status_season(self.watched_info, string(tmdb_id), season_number, episode_count)
					if (self.widget_hide_watched or self.menu_hide_watched) and watched: continue
					url_data = {'mode': 'build_episode_list', 'tmdb_id': tmdb_id, 'season': season_number}
					if self.params.get('ignore_menu_hide_watched') == 'true': url_data['ignore_menu_hide_watched'] = 'true'
					if self.catalogue_id: url_data['catalogue_id'] = self.catalogue_id
					if parent_fav_type: url_data['parent_fav_type'] = parent_fav_type
					if 'anime' in str(parent_fav_type or '').lower(): url_data['anime_context'] = 'true'
					url_params = build_url(url_data)
					options_params = build_url({'mode': 'options_menu_choice', 'content': 'season', 'tmdb_id': tmdb_id, 'season': season_number, 'is_widget': self.is_widget})
					trailer_params = build_url({'mode': 'play_trailer_choice', 'media_type': 'tvshow', 'tmdb_id': tmdb_id})
					info_extra_params = build_url({'mode': 'info_extra_choice', 'media_type': 'season', 'tmdb_id': tmdb_id, 'season': season_number})
					rating_params = build_url({'mode': 'rating_choice', 'media_type': 'season', 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id, 'season': season_number, 'title': show_title})
					fav_id = '%s:%s' % (tmdb_id, season_number)
					fav_params = build_url({'mode': 'favourites_choice', 'media_type': 'season', 'fav_type': season_fav_type, 'parent_fav_type': parent_fav_type, 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id, 'season': season_number, 'title': '%s - %s' % (show_title, title)})
					cm_append((options_str, run_plugin % options_params))
					cm_append((trailer_str, run_plugin % trailer_params))
					cm_append((extras_str, run_plugin % info_extra_params))
					if settings.context_favourites_enabled(): cm_append((favourites_context_label(season_fav_type, fav_id), run_plugin % fav_params))
					if settings.context_rating_enabled('season'): cm_append((ls(33141), run_plugin % rating_params))
					if not playcount: cm_append((watched_str % self.watched_title, run_plugin % build_url({
						'mode': 'mark_as_watched_unwatched_season', 'action': 'mark_as_watched', 'year': show_year,
						'tmdb_id': tmdb_id, 'tvdb_id': tvdb_id, 'season': season_number, 'title': show_title
					})))
					if watched: cm_append((unwatched_str % self.watched_title, run_plugin % build_url({
						'mode': 'mark_as_watched_unwatched_season', 'action': 'mark_as_unwatched', 'year': show_year,
						'tmdb_id': tmdb_id, 'tvdb_id': tvdb_id, 'season': season_number, 'title': show_title
					})))
					cm.extend(show_manager_items(self.cm_services, 'season', tmdb_id, imdb_id, tvdb_id))
					# Expose la progression de visionnage de la saison aux skins Kodi.
					# Arctic Fuse / TMDb Helper utilisent WatchedProgress (1..99) pour
					# afficher l'anneau de progression sur un dossier Saison.
					try:
						season_progress = min(100, max(0, int((watched * 100) / episode_count))) if episode_count else 0
					except:
						season_progress = 0
					props['watchedepisodes'] = string(watched)
					props['unwatchedepisodes'] = string(unwatched)
					props['totalepisodes'] = string(episode_count)
					# WatchedProgress sert uniquement à l'état partiellement vu. À 100 %,
					# laisser playcount/overlay piloter le crochet « vu » du skin.
					if not playcount and 0 < season_progress < 100:
						props['WatchedProgress'] = string(season_progress)
					props['alkoflix_sort_order'] = string(params.get('sort', ''))
					listitem = kodi_utils.make_listitem()
					listitem.addContextMenuItems(cm)
					listitem.setProperties(props)
					listitem.setLabel(title)
#					listitem.setContentLookup(False)
					listitem.setArt(kodi_utils.clean_art(custom_art.apply_art({'poster': poster, 'icon': poster, 'thumb': poster, 'fanart': fanart, 'banner': banner, 'clearart': clearart, 'clearlogo': clearlogo,
									'landscape': season_landscape, 'season.poster': poster if meta.get('qc_poster_priority') else '', 'tvshow.poster': show_poster, 'tvshow.clearart': clearart, 'tvshow.clearlogo': clearlogo, 'tvshow.landscape': landscape, 'tvshow.banner': banner, **extra_fanart_art(meta, fanart, tvshow=True)}, 'season', tmdb_id, season_number)))
					if KODI_VERSION < 20:
						listitem.setCast(show_cast)
						listitem.setUniqueIDs(kodi_utils.clean_unique_ids({'imdb': imdb_id, 'tmdb': string(tmdb_id), 'tvdb': string(tvdb_id)}))
						info = {'mediatype': 'season', 'trailer': trailer, 'title': title, 'size': '0', 'duration': episode_run_time, 'plot': plot,
									'rating': rating, 'premiered': air_date, 'studio': studio, 'year': year, 'genre': genre, 'mpaa': mpaa, 'tvshowtitle': show_title,
									'imdbnumber': imdb_id, 'votes': votes, 'season': season_number, 'playcount': playcount, 'overlay': overlay}
						if user_rating: info['userrating'] = user_rating
						listitem.setInfo('video', info)
						listitem.setProperty('watchedepisodes', string(watched))
					else:
						videoinfo = listitem.getVideoInfoTag(offscreen=True)
						videoinfo.setCast(make_cast_list(show_cast))
						videoinfo.setUniqueIDs(kodi_utils.clean_unique_ids({'imdb': imdb_id, 'tmdb': string(tmdb_id), 'tvdb': string(tvdb_id)}))
						videoinfo.setDuration(episode_run_time)
						videoinfo.setGenres(kodi_utils.kodi_string_list(genre))
						videoinfo.setIMDBNumber(kodi_utils.kodi_text(imdb_id))
						videoinfo.setMediaType('season')
						videoinfo.setMpaa(kodi_utils.kodi_text(mpaa))
						videoinfo.setPlaycount(playcount)
						videoinfo.setPlot(kodi_utils.kodi_text(plot))
						videoinfo.setPremiered(kodi_utils.kodi_text(air_date))
						videoinfo.setRating(rating)
						user_ratings.apply_user_rating_to_listitem(listitem, user_rating, videoinfo)
						videoinfo.setSeason(season_number)
						videoinfo.setStudios(kodi_utils.kodi_string_list((studio,)))
						videoinfo.setTitle(kodi_utils.kodi_text(title))
						videoinfo.setTrailer(kodi_utils.kodi_text(trailer))
						videoinfo.setTvShowStatus(kodi_utils.kodi_text(show_status))
						videoinfo.setTvShowTitle(kodi_utils.kodi_text(show_title))
						videoinfo.setVotes(votes)
						videoinfo.setYear(int(year))
					self.append((url_params, listitem, True))
				except: pass
		def _process_episode_list():
			thumb_fanart = settings.thumb_fanart()
			adjust_hours = settings.date_offset()
			bookmarks = get_bookmarks(self.watched_indicators, 'episode') or []
			all_episodes = True if params.get('season') == 'all' else False
			provider_continue_keys = None
			series_view = params.get('series_view')

			if series_view == 'follow':
				from modules.series_navigation import follow_episode_data
				self.hide_watched_items = True
				episodes_data, provider_continue_keys = follow_episode_data(
					meta, self.meta_user_info, self.watched_indicators, self.watched_info, bookmarks, self.current_date, adjust_hours)
				episodes_data = self._paginate_continue_episodes(episodes_data, tmdb_id, provider_continue_keys, adjust_hours, bookmarks)
			elif series_view == 'group':
				from indexers.tmdb_api import episode_group_details
				from modules.series_navigation import group_episode_rows, visible_group_rows, enrich_group_rows
				group_id = params['episode_group_id']
				groups = episode_group_details(group_id, self.meta_user_info.get('tmdb_api'))
				groups = [group for group in groups if str(group.get('id')) == str(params.get('episode_subgroup_id'))]
				rows = visible_group_rows(
					group_episode_rows(groups, group_id), tmdb_id, self.watched_info, bookmarks, self.current_date,
					adjust_hours, self.show_unaired, self.widget_hide_watched or self.menu_hide_watched)
				self._series_total_pages = max(1, (len(rows) + 19) // 20)
				try: page = int(params.get('new_page', '1'))
				except (ValueError, TypeError): page = 1
				self._series_current_page = max(1, min(page, self._series_total_pages))
				start = (self._series_current_page - 1) * 20
				episodes_data = enrich_group_rows(rows[start:start + 20], meta, self.meta_user_info)
				kodi_utils.logger('Groupes alternatifs', 'tmdb=%s | groupe=%s | sous-groupe=%s | page=%s/%s | épisodes=%s' % (
					tmdb_id, group_id, params.get('episode_subgroup_id'), self._series_current_page,
					self._series_total_pages, len(episodes_data)), level='info')
			elif all_episodes:
				episodes_data = all_episodes_meta(meta, self.meta_user_info, Thread)
				if not show_specials(): episodes_data = [i for i in episodes_data if not i['season'] == 0]
				if self.hide_watched_items:
					# Avec Trakt/MDBList, le fournisseur décide quels épisodes font réellement
					# partie de la progression. Ne jamais reconstruire cette liste avec
					# « tous les épisodes TMDb moins ceux marqués vus ».
					provider_continue_keys = get_continue_watching_episode_keys(self.watched_indicators, tmdb_id, self.watched_info)
					# Repli très ciblé : si le fournisseur annonce encore des épisodes non vus
					# mais s'arrête à une frontière de saison, compléter uniquement vers l'avant.
					provider_continue_keys = extend_continue_provider_keys(self.watched_indicators, tmdb_id, self.watched_info, provider_continue_keys, episodes_data, self.current_date, adjust_hours)
					episodes_data = self._paginate_continue_episodes(episodes_data, tmdb_id, provider_continue_keys, adjust_hours, bookmarks)
			else: episodes_data = season_meta_function(params['season'], meta, self.meta_user_info)
			for item in episodes_data:
				try:
					props = {}
					cm = []
					cm_append = cm.append
					item_get = item.get
					season, episode, ep_name = item_get('season'), item_get('episode'), item_get('title')
					user_rating = user_ratings.get_user_rating(self.user_ratings, 'episode', tmdb_id=tmdb_id, imdb_id=imdb_id, tvdb_id=tvdb_id, season=season, episode=episode)
					if user_rating: item['userrating'] = user_rating
					premiered, cast = item_get('premiered'), show_cast + item_get('guest_stars', [])
					episode_date, premiered = adjust_premiered_date_function(premiered, adjust_hours)
					follow_unaired = series_view == 'follow' and (not episode_date or self.current_date < episode_date)
					if series_view == 'follow': premiered = premiered or ''
					playcount, overlay = get_watched_status_episode(self.watched_info, string(tmdb_id), season, episode)
					resumetime, progress = get_resumetime(bookmarks, tmdb_id, season, episode)
					has_resume = progress != '0' or resumetime != '0'
					if provider_continue_keys is not None and not has_resume and not follow_unaired:
						try:
							if (int(season), int(episode)) not in provider_continue_keys: continue
						except: continue
					thumb = item_get('thumb') or fanart
					if thumb_fanart: background = thumb
					else: background = fanart
					# Conserver la durée propre à l'épisode ; la durée générale de la
					# série n'est qu'un repli si TMDb ne la renseigne pas.
					item.update({'trailer': trailer, 'tvshowtitle': show_title, 'premiered': premiered, 'genre': genre, 'duration': item_get('duration') or episode_run_time or default_duration, 'mpaa': mpaa, 'studio': studio,
								'playcount': playcount, 'overlay': overlay})
					options_params = build_url({'mode': 'options_menu_choice', 'content': 'episode', 'tmdb_id': tmdb_id, 'season': season, 'episode': episode, 'is_widget': self.is_widget})
					trailer_params = build_url({'mode': 'play_trailer_choice', 'media_type': 'tvshow', 'tmdb_id': tmdb_id})
					info_extra_params = build_url({'mode': 'info_extra_choice', 'media_type': 'episode', 'tmdb_id': tmdb_id, 'season': season, 'episode': episode})
					rating_params = build_url({'mode': 'rating_choice', 'media_type': 'episode', 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id, 'season': season, 'episode': episode, 'title': show_title})
					fav_id = '%s:%s:%s' % (tmdb_id, season, episode)
					fav_params = build_url({'mode': 'favourites_choice', 'media_type': 'episode', 'fav_type': episode_fav_type, 'parent_fav_type': parent_fav_type, 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id, 'season': season, 'episode': episode, 'title': '%s - S%sE%s - %s' % (show_title, string(season).zfill(1), string(episode).zfill(2), ep_name)})
					url_data = {'mode': 'play_media', 'media_type': 'episode', 'tmdb_id': tmdb_id, 'season': season, 'episode': episode}
					if self.catalogue_id: url_data['catalogue_id'] = self.catalogue_id
					if parent_fav_type: url_data['parent_fav_type'] = parent_fav_type
					if 'anime' in str(parent_fav_type or '').lower(): url_data['anime_context'] = 'true'
					if item_get('episode_group_id'):
						for key in ('custom_season', 'custom_episode', 'episode_group_id', 'episode_subgroup_id'):
							url_data[key] = item[key]
						props.update({'group_season': string(item['custom_season']), 'group_episode': string(item['custom_episode'])})
					play_params = build_url(url_data)
					url_params = play_params
					if item_get('episode_group_id'):
						display = '%sx%s - %s' % (item['custom_season'], string(item['custom_episode']).zfill(2), ep_name)
						item['code'] = '%sx%s' % (item['custom_season'], string(item['custom_episode']).zfill(2))
					else:
						display = '%sx%s - %s' % (string(season).zfill(1), string(episode).zfill(2), ep_name) if self.hide_watched_items and all_episodes else ep_name
					unaired = False
					if not episode_date or self.current_date < episode_date:
						# Une reprise prouve que l'épisode est déjà accessible à l'utilisateur,
						# même si sa date TMDb est future ou encore inconnue.
						if self.hide_watched_items and not has_resume and not follow_unaired: continue
						if not self.show_unaired and not has_resume and not follow_unaired: continue
						if season != 0:
							unaired = True
							display = '%s' % (unaired_label % (display if series_view else ep_name))
							item['title'] = display
					if self.hide_watched_items and playcount and not has_resume: continue
					if (self.widget_hide_watched or self.menu_hide_watched) and playcount and not unaired and not has_resume: continue
					try: year = premiered.split('-')[0] or show_year
					except: year = show_year
					cm_append((options_str, run_plugin % options_params))
					cm_append((trailer_str, run_plugin % trailer_params))
					cm_append((extras_str, run_plugin % info_extra_params))
					if settings.context_favourites_enabled(): cm_append((favourites_context_label(episode_fav_type, fav_id), run_plugin % fav_params))
					if settings.context_rating_enabled('episode'): cm_append((ls(33137), run_plugin % rating_params))
					clearprog_params, unwatched_params, watched_params = '', '', ''
					# La date n'interdit jamais de gérer manuellement son suivi.
					if has_resume: cm_append((clearprog_str, run_plugin % build_url({
						'mode': 'watched_unwatched_erase_bookmark', 'media_type': 'episode',
						'tmdb_id': tmdb_id, 'season': season, 'episode': episode, 'refresh': 'true'
					})))
					if playcount: cm_append((unwatched_str % self.watched_title, run_plugin % build_url({
						'mode': 'mark_as_watched_unwatched_episode', 'action': 'mark_as_unwatched', 'year': show_year,
						'tmdb_id': tmdb_id, 'tvdb_id': tvdb_id, 'season': season, 'episode': episode, 'title': show_title
					})))
					else: cm_append((watched_str % self.watched_title, run_plugin % build_url({
						'mode': 'mark_as_watched_unwatched_episode', 'action': 'mark_as_watched', 'year': show_year,
						'tmdb_id': tmdb_id, 'tvdb_id': tvdb_id, 'season': season, 'episode': episode, 'title': show_title
					})))
					cm.extend(show_manager_items(self.cm_services, 'episode', tmdb_id, imdb_id, tvdb_id))
					props['episode_type'] = item_get('episode_type')
					if item_get('episode_group_id'): props['label_override'] = display
					listitem = kodi_utils.make_listitem()
					listitem.addContextMenuItems(cm)
					listitem.setProperties({key: kodi_utils.kodi_text(value) for key, value in props.items()})
					listitem.setLabel(display)
#					listitem.setContentLookup(False)
					listitem.setArt(kodi_utils.clean_art({'poster': show_poster, 'fanart': background, 'thumb': thumb, 'icon': thumb, 'banner': banner, 'clearart': clearart, 'clearlogo': clearlogo,
									'landscape': thumb, 'tvshow.poster': show_poster, 'tvshow.clearart': clearart, 'tvshow.clearlogo': clearlogo, 'tvshow.landscape': thumb, 'tvshow.banner': banner,
									**episode_season_art(meta, item, season, self.poster_main, self.fanart_enabled, show_poster), **extra_fanart_art(meta, fanart, tvshow=True)}))
					if KODI_VERSION < 20:
						listitem.setCast(cast)
						listitem.setUniqueIDs(kodi_utils.clean_unique_ids({'imdb': imdb_id, 'tmdb': string(tmdb_id), 'tvdb': string(tvdb_id)}))
						listitem.setInfo('video', remove_meta_keys(item, dict_removals))
						listitem.setProperty('resumetime', resumetime)
					else:
						videoinfo = listitem.getVideoInfoTag(offscreen=True)
						videoinfo.setCast(make_cast_list(cast))
						videoinfo.setUniqueIDs(kodi_utils.clean_unique_ids({'imdb': imdb_id, 'tmdb': string(tmdb_id), 'tvdb': string(tvdb_id)}))
						videoinfo.setDirectors(kodi_utils.kodi_string_list(item_get('director')))
						videoinfo.setDuration(int(item_get('duration') or default_duration))
						videoinfo.setEpisode(episode)
						if item_get('episode_group_id'): videoinfo.setProductionCode(kodi_utils.kodi_text(item['code']))
						videoinfo.setFirstAired(kodi_utils.kodi_text(premiered))
						videoinfo.setGenres(kodi_utils.kodi_string_list(genre))
						videoinfo.setIMDBNumber(kodi_utils.kodi_text(imdb_id))
						videoinfo.setMediaType('episode')
						videoinfo.setMpaa(kodi_utils.kodi_text(mpaa))
						videoinfo.setPlaycount(playcount)
						videoinfo.setPlot(kodi_utils.kodi_text(item_get('plot')))
						videoinfo.setRating(item_get('rating'))
						user_ratings.apply_user_rating_to_listitem(listitem, user_rating, videoinfo)
						videoinfo.setSeason(season)
						videoinfo.setStudios(kodi_utils.kodi_string_list((studio,)))
						videoinfo.setTitle(kodi_utils.kodi_text(item_get('title')))
						videoinfo.setTrailer(kodi_utils.kodi_text(trailer))
						videoinfo.setTvShowStatus(kodi_utils.kodi_text(show_status))
						videoinfo.setTvShowTitle(kodi_utils.kodi_text(show_title))
						videoinfo.setVotes(item_get('votes'))
						videoinfo.setWriters(kodi_utils.kodi_string_list(item_get('writer')))
						videoinfo.setYear(int(year))
						if int(progress):
							listitem.setProperty('watchedprogress', progress)
							videoinfo.setResumePoint(*set_resumetime(resumetime, progress, videoinfo.getDuration()))
					self.append((url_params, listitem, False))
				except: pass
		meta = tv_meta_function('tmdb_id', params['tmdb_id'], self.meta_user_info, self.current_date)
		meta_get = meta.get
		tmdb_id, tvdb_id, imdb_id = meta_get('tmdb_id'), meta_get('tvdb_id'), meta_get('imdb_id')
		rootname, show_status = meta_get('rootname'), meta_get('status')
		show_title, show_year, show_plot = meta_get('title'), meta_get('year'), meta_get('plot')
		show_poster = settings.resolve_poster_art(meta, poster_empty)
		media_fanart = settings.resolve_fanart_art(meta, self.fanart_main, self.fanart_backup)
		fanart = media_fanart or fanart_empty
		clearlogo = settings.resolve_logo_art(meta)
		# Fanart.tv reste optionnel, mais les landscapes TMDb sélectionnés selon la
		# langue doivent rester disponibles pour les vues paysage.
		if self.fanart_enabled:
			banner, clearart = meta_get('banner'), meta_get('clearart')
			landscape = settings.resolve_landscape_art(meta, media_fanart or show_poster)
		else:
			banner, clearart = '', ''
			landscape = meta_get('landscape_tmdb') or media_fanart or show_poster
		show_cast, mpaa, votes = meta_get('cast', []), meta_get('mpaa'), meta_get('votes')
		trailer, genre, studio = string(meta_get('trailer')), meta_get('genre'), meta_get('studio')
		episode_run_time, rating, premiered = meta_get('duration'), meta_get('rating'), meta_get('premiered')
		total_seasons, total_aired_eps = meta_get('total_seasons'), meta_get('total_aired_eps')
		parent_fav_type = self.params.get('parent_fav_type') or self.params.get('series_fav_type') or self.params.get('tv_fav_type') or ''
		if not parent_fav_type:
			parent_fav_type = favourite_type_from_context('tvshow', self.params, self.params.get('action'), meta)
		season_fav_type = season_favourite_type_from_tv(parent_fav_type)
		episode_fav_type = episode_favourite_type_from_tv(parent_fav_type)
		mode = self.params.get('mode', 'build_season_list')
		if 'episode' in mode:
			# Single-season shows and the flatten setting also need access to groups.
			if params.get('season') == 'all' and not self.hide_watched_items and not params.get('series_view'):
				from menus.series_folders import special_season_items
				folder_params = dict(params, parent_fav_type=parent_fav_type)
				if self.catalogue_id: folder_params['catalogue_id'] = self.catalogue_id
				self.items.extend(special_season_items(folder_params, meta))
			_process_episode_list()
		else:
			_process_season_list()
			from menus.series_folders import special_season_items
			folder_params = dict(params, parent_fav_type=parent_fav_type)
			if self.catalogue_id: folder_params['catalogue_id'] = self.catalogue_id
			self.items.extend(special_season_items(folder_params, meta))
		self.params['show_title'] = show_title
		return self.items

	def _parse_favourite_ref(self, value):
		parts = str(value or '').split(':')
		try: return [int(i) for i in parts]
		except: return []

	def _favourite_rows_for_types(self, fav_type, kind):
		if fav_type == 'all_seasons': fav_types = ('season', 'season_family', 'season_animation', 'season_documentary', 'season_qc', 'season_replay')
		elif fav_type == 'all_episodes': fav_types = ('episode', 'episode_family', 'episode_animation', 'episode_documentary', 'episode_qc', 'episode_replay')
		else: fav_types = (fav_type,)
		section = self.params.get('catalogue_section', '')
		allowed = None
		if section:
			from caches.watched_cache import _progress_catalogue_ids
			allowed = _progress_catalogue_ids('tvshow', section)
		rows = []
		for item_type in fav_types:
			for fav in favourites_cache.get_favourites(item_type) or []:
				if allowed is not None and str(fav.get('tmdb_id') or '').split(':', 1)[0] not in allowed:
					continue
				fav = dict(fav)
				fav['_fav_type'] = item_type
				rows.append(fav)
		return rows

	def _paginate_favourite_rows(self, rows):
		# Les favoris saisons/épisodes suivent la même règle que films/séries :
		# 20 items maximum par page, indépendamment d'un ancien réglage local.
		try: page_no = int(self.params.get('new_page', '1') or 1)
		except: page_no = 1
		letter = self.params.get('new_letter', 'None')
		if rows:
			rows, total_pages = paginate_list(rows, page_no, letter, settings.page_limit())
		else:
			total_pages = 1
		self._favourites_total_pages = total_pages
		self._favourites_current_page = page_no
		self._favourites_letter = letter
		return rows

	def build_favourite_seasons(self, fav_type='season'):
		items = []
		rows = self._paginate_favourite_rows(self._favourite_rows_for_types(fav_type, 'season'))
		for fav in rows:
			item_fav_type = fav.get('_fav_type', fav_type)
			parts = self._parse_favourite_ref(fav.get('tmdb_id'))
			if len(parts) < 2: continue
			show_id, season_no = parts[0], parts[1]
			try:
				meta = tv_meta_function('tmdb_id', show_id, self.meta_user_info, self.current_date) or {}
				show_title = meta.get('title') or fav.get('title') or str(show_id)
				season_data = next((i for i in meta.get('season_data', []) if int(i.get('season_number')) == int(season_no)), {'season_number': season_no})
				season_data = localize_season(meta, season_data, self.meta_user_info)
				show_poster = settings.resolve_poster_art(meta, poster_empty)
				fanart = settings.resolve_fanart_art(meta, self.fanart_main, self.fanart_backup) or fanart_empty
				show_landscape = settings.resolve_landscape_art(meta, fanart or show_poster)
				poster, season_landscape = get_season_art(meta, season_data, season_no, self.meta_user_info['image_resolution']['poster'], self.poster_main, self.fanart_enabled, show_poster, show_landscape, fanart)
				title = fav.get('title') or '%s - Saison %s' % (show_title, season_no)
				url = build_url({'mode': 'build_episode_list', 'tmdb_id': show_id, 'season': season_no, 'parent_fav_type': tv_favourite_type_from_child(item_fav_type)})
				fav_params = build_url({'mode': 'favourites_choice', 'media_type': 'season', 'fav_type': item_fav_type, 'tmdb_id': show_id, 'imdb_id': meta.get('imdb_id'), 'tvdb_id': meta.get('tvdb_id'), 'season': season_no, 'title': title})
				li = kodi_utils.make_listitem()
				li.setLabel(title)
				li.setArt(kodi_utils.clean_art(custom_art.apply_art({'poster': poster, 'icon': poster, 'thumb': poster, 'fanart': fanart, 'landscape': season_landscape,
				                'season.poster': poster if meta.get('qc_poster_priority') else '', **extra_fanart_art(meta, fanart, tvshow=True)}, 'season', show_id, season_no)))
				cm = [(favourites_context_label(item_fav_type, fav.get('tmdb_id')), run_plugin % fav_params)]
				cm.append((options_str, run_plugin % build_url({'mode': 'options_menu_choice', 'content': 'season', 'tmdb_id': show_id, 'season': season_no, 'is_widget': self.is_widget})))
				cm.extend(show_manager_items(self.cm_services, 'season', show_id, meta.get('imdb_id'), meta.get('tvdb_id')))
				li.addContextMenuItems(cm)
				items.append((url, li, True))
			except: pass
		return items

	def build_favourite_episodes(self, fav_type='episode'):
		items = []
		rows = self._paginate_favourite_rows(self._favourite_rows_for_types(fav_type, 'episode'))
		for fav in rows:
			item_fav_type = fav.get('_fav_type', fav_type)
			parts = self._parse_favourite_ref(fav.get('tmdb_id'))
			if len(parts) < 3: continue
			show_id, season_no, episode_no = parts[0], parts[1], parts[2]
			try:
				meta = tv_meta_function('tmdb_id', show_id, self.meta_user_info, self.current_date) or {}
				show_title = meta.get('title') or str(show_id)
				episodes = season_meta_function(season_no, meta, self.meta_user_info) or []
				ep = next((i for i in episodes if int(i.get('episode')) == int(episode_no)), {})
				ep_name = ep.get('title') or ''
				title = fav.get('title') or '%s - S%sE%s - %s' % (show_title, season_no, episode_no, ep_name)
				show_fanart = settings.resolve_fanart_art(meta, self.fanart_main, self.fanart_backup) or fanart_empty
				thumb = ep.get('thumb') or show_fanart
				poster = settings.resolve_poster_art(meta, poster_empty)
				url = build_url({'mode': 'play_media', 'media_type': 'episode', 'tmdb_id': show_id, 'season': season_no, 'episode': episode_no, 'parent_fav_type': tv_favourite_type_from_child(item_fav_type), 'anime_context': 'true' if 'anime' in str(tv_favourite_type_from_child(item_fav_type) or '').lower() else 'false'})
				fav_params = build_url({'mode': 'favourites_choice', 'media_type': 'episode', 'fav_type': item_fav_type, 'tmdb_id': show_id, 'imdb_id': meta.get('imdb_id'), 'tvdb_id': meta.get('tvdb_id'), 'season': season_no, 'episode': episode_no, 'title': title})
				li = kodi_utils.make_listitem()
				li.setLabel(title)
				li.setArt(kodi_utils.clean_art({'poster': poster, 'icon': thumb, 'thumb': thumb, 'fanart': thumb, 'landscape': thumb,
				                **episode_season_art(meta, ep, season_no, self.poster_main, self.fanart_enabled, poster), **extra_fanart_art(meta, show_fanart, tvshow=True)}))
				cm = [(favourites_context_label(item_fav_type, fav.get('tmdb_id')), run_plugin % fav_params)]
				cm.extend(show_manager_items(self.cm_services, 'episode', show_id, meta.get('imdb_id'), meta.get('tvdb_id')))
				li.addContextMenuItems(cm)
				items.append((url, li, False))
			except: pass
		return items


	def _preserve_single_season_folders(self):
		"""Le mode « si une seule saison » respecte les dossiers supplémentaires.

		Décider à l'ouverture évite un appel aux groupes pour chaque pochette de
		la liste de séries et couvre aussi les anciens raccourcis déjà aplatis.
		"""
		if settings.default_all_episodes() != 1: return False
		meta = tv_meta_function('tmdb_id', self.params['tmdb_id'], self.meta_user_info, self.current_date)
		if int(meta.get('total_seasons') or 0) != 1: return False
		if show_specials() and any(
			int(row.get('season_number', -1)) == 0 and int(row.get('episode_count') or 0) > 0
			for row in meta.get('season_data') or []): return True
		from indexers.tmdb_api import episode_groups
		return bool(episode_groups(meta['tmdb_id'], self.meta_user_info.get('tmdb_api')))

	def run(self):
		__handle__, is_widget = int(sys.argv[1]), kodi_utils.external_browse()
		mode = self.params.get('mode', 'build_season_list')
		action = self.params.get('action')
		if (mode == 'build_episode_list' and self.params.get('season') == 'all'
			and not self.hide_watched_items and not self.params.get('series_view')
			and self._preserve_single_season_folders()):
			mode = self.params['mode'] = 'build_season_list'
			self.params.pop('season', None)
		season_actions = {
			'favourites_seasons': 'season',
			'favourites_seasons_all': 'all_seasons',
			'favourites_seasons_family': 'season_family',
			'favourites_seasons_animation': 'season_animation',
			'favourites_anime_seasons': 'anime_season',
			'favourites_seasons_documentary': 'season_documentary',
			'favourites_seasons_qc': 'season_qc',
			'favourites_seasons_replay': 'season_replay',
			'favourites_custom_seasons': self.params.get('fav_type', 'season')
		}
		episode_actions = {
			'favourites_episodes': 'episode',
			'favourites_episodes_all': 'all_episodes',
			'favourites_episodes_family': 'episode_family',
			'favourites_episodes_animation': 'episode_animation',
			'favourites_anime_episodes': 'anime_episode',
			'favourites_episodes_documentary': 'episode_documentary',
			'favourites_episodes_qc': 'episode_qc',
			'favourites_episodes_replay': 'episode_replay',
			'favourites_custom_episodes': self.params.get('fav_type', 'episode')
		}
		if action in season_actions:
			content_type, view_type, items = 'seasons', 'view.seasons', self.build_favourite_seasons(season_actions[action])
		elif action in episode_actions:
			content_type, view_type, items = 'episodes', 'view.episodes', self.build_favourite_episodes(episode_actions[action])
		elif 'episode' in mode:
			content_type, view_type, items = 'episodes', 'view.episodes', self.build_season_list(self.params)
		else:
			content_type, view_type, items = 'seasons', 'view.seasons', self.build_season_list(self.params)
		kodi_utils.add_items(__handle__, items)
		try:
			if getattr(self, '_favourites_total_pages', 1) > getattr(self, '_favourites_current_page', 1):
				next_params = dict(self.params)
				next_params['new_page'] = string(getattr(self, '_favourites_current_page', 1) + 1)
				next_params['new_letter'] = getattr(self, '_favourites_letter', 'None')
				kodi_utils.add_dir(__handle__, next_params, ls(32799))
		except: pass
		if getattr(self, '_continue_total_pages', 1) > getattr(self, '_continue_current_page', 1):
			next_params = dict(self.params)
			next_params['new_page'] = string(self._continue_current_page + 1)
			kodi_utils.add_dir(__handle__, next_params, ls(32799), special_sort='bottom')
		if getattr(self, '_series_total_pages', 1) > getattr(self, '_series_current_page', 1):
			next_params = dict(self.params, new_page=string(self._series_current_page + 1))
			kodi_utils.add_dir(__handle__, next_params, ls(32799), special_sort='bottom')
		category = self.params.get('show_title')
		if self.params.get('series_view'):
			category = '%s — %s' % (category, 'À suivre' if self.params['series_view'] == 'follow' else self.params.get('subgroup_name') or 'Groupes alternatifs')
		kodi_utils.set_category(__handle__, category)
		# The canonical episode numbers must not reorder an alternative group.
		kodi_utils.set_sort_method(__handle__, 'unsorted' if self.params.get('series_view') == 'group' else content_type)
		kodi_utils.set_content(__handle__, content_type)
		kodi_utils.end_directory(__handle__, False if is_widget else None)
		kodi_utils.set_view_mode(view_type, content_type)

