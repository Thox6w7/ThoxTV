# -*- coding: utf-8 -*-
# plugin.video.alkoflix
# resources/lib/menus/episodes.py

import sys
from threading import Thread
from indexers.metadata import tvshow_meta, cached_tvshow_meta, season_episodes_meta, season_cache_key, tmdb_image_base
from menus.seasons import episode_season_art
from indexers.trakt_api import trakt_fetch_collection_watchlist, trakt_get_hidden_items, trakt_get_my_calendar
from caches.favourites_cache import favourites_context_label, favourite_type_from_context, episode_favourite_type_from_tv
from caches.meta_cache import MetaCache
from caches.watched_cache import get_resumetime, set_resumetime, get_watched_status_episode, get_watched_info_tv, get_bookmarks, get_next_episodes, get_in_progress_episodes, get_dropped_tvshow_ids
from modules.account_menus import show_manager_items
from modules.extra_fanart import item_art as extra_fanart_art
from modules import kodi_utils, settings, user_ratings
from modules.utils import jsondate_to_datetime, adjust_premiered_date, get_datetime, make_day, title_key, date_difference, TaskPool, paginate_list
# logger = kodi_utils.logger  # Décommenter temporairement pour diagnostiquer les listes d'épisodes.

tv_meta_function, cached_tv_meta_function, season_meta_function, default_duration = tvshow_meta, cached_tvshow_meta, season_episodes_meta, 3600
get_watched_status, get_watched_info = get_watched_status_episode, get_watched_info_tv
KODI_VERSION, make_cast_list = kodi_utils.get_kodi_version(), kodi_utils.make_cast_list
string, ls, build_url, get_infolabel = str, kodi_utils.local_string, kodi_utils.build_url, kodi_utils.get_infolabel
remove_meta_keys, dict_removals = kodi_utils.remove_meta_keys, kodi_utils.episode_dict_removals
nextep_content_settings, nextep_display_settings = settings.nextep_content_settings, settings.nextep_display_settings
thumb_fanart_info, date_offset_info, default_all_episodes = settings.thumb_fanart, settings.date_offset, settings.default_all_episodes
single_ep_display_title, ignore_articles = settings.single_ep_display_title, settings.ignore_articles
adjust_premiered_date_function, jsondate_to_datetime_function = adjust_premiered_date, jsondate_to_datetime
date_difference_function, title_key_function, get_datetime_function = date_difference, title_key, get_datetime
run_plugin, container_refresh, container_update = 'RunPlugin(%s)', 'Container.Refresh(%s)', 'Container.Update(%s)'
fanart_empty = ''
poster_empty = kodi_utils.media_path('box_office.png')
item_next = kodi_utils.media_path('item_next.png')
watched_str, unwatched_str, extras_str, options_str = ls(32642), ls(32643), 'Info & Extra', 'Options (alkoFlix)'
trailer_str = 'Bande annonce'
nextpage_str = ls(32799)
clearprog_str, browse_str, browse_seas_str = ls(32651), ls(32652), ls(32544)

class Episodes:
	def __init__(self, params):
		self.params = params
		self.cm_services = settings.context_menu_services()
		self.list_type = self.params.get('id_type', '')
		self.list = self.params.get('list', [])
		self.items = []
		self.new_page = {}
		self.append = self.items.append
		self.current_date = get_datetime_function()
		self.adjust_hours = date_offset_info()
		self.meta_user_info = settings.metadata_user_info()
		try: self.watched_indicators = int(self.params.get('watched_indicators', settings.watched_indicators()))
		except: self.watched_indicators = settings.watched_indicators()
		self.watched_info = get_watched_info(self.watched_indicators)
		self.bookmarks = get_bookmarks(self.watched_indicators, 'episode')
		self.show_unaired = settings.show_unaired()
		self.all_episodes = default_all_episodes()
		self.show_all_episodes = self.all_episodes in (1, 2)
		self.thumb_fanart = thumb_fanart_info()
		self.display_title = single_ep_display_title()
		self.fanart_enabled = self.meta_user_info['extra_fanart_enabled']
		self.is_widget = kodi_utils.external_browse()
		self.widget_hide_watched = self.is_widget and self.meta_user_info['widget_hide_watched']
		self.menu_hide_watched = (not self.is_widget) and self.meta_user_info.get('menu_hide_watched', False) and self.params.get('ignore_menu_hide_watched') != 'true'
		self.watched_title = ('alkoFlix', 'Trakt', 'MDBList')[self.watched_indicators]
		self.poster_main, self.poster_backup, self.fanart_main, self.fanart_backup = settings.get_art_provider()
		self.catalogue_id = self.params.get('catalogue_id') or self.params.get('catalog_id') or ''
		self.container_update = 'ActivateWindow(Videos,%s,return)' if self.is_widget else 'Container.Update(%s)'
		self.user_ratings = user_ratings.get_active_ratings_index()

	def build_episode_content(self, _position, ep_data, _cached_meta=None):
		try:
			ep_data_get = ep_data.get
			meta = _cached_meta if _cached_meta is not None else tv_meta_function('trakt_dict', ep_data_get('media_ids'), self.meta_user_info, self.current_date)
			meta_get = meta.get
			if not meta or meta_get('blank_entry', False): return
			# Pour « Prochain épisode », le contexte TMDb doit être vérifié sur la
			# métadonnée que l'on vient déjà de charger. En 2.1.64 ce filtrage était
			# effectué en amont dans watched_cache, ce qui pouvait vider les listes
			# MDBList avant même la construction des épisodes.
			if self.list_type.startswith('next_episode'):
				progress_group = self.params.get('progress_group', '')
				if progress_group:
					try:
						from caches.watched_cache import _progress_matches_context
						if not _progress_matches_context('tvshow', meta, progress_group): return
					except Exception: pass
				props = {'alkoflix_last_played': ep_data_get('last_played', self.resinsert)}
			elif self.list_type == 'trakt_calendar':
				# Le filtre Anime s’applique après résolution TMDb.
				calendar_group = self.params.get('calendar_group', '')
				if not calendar_group and 'anime_calendar' in self.params.get('mode', ''):
					calendar_group = 'anime_series'
				if calendar_group:
					try:
						from caches.watched_cache import _progress_matches_context
						if not _progress_matches_context('tvshow', meta, calendar_group): return
					except Exception: pass
				props = {'alkoflix_sort_order': string(ep_data_get('sort', _position))}
			else: props = {'alkoflix_sort_order': string(ep_data_get('sort', _position))}
			cm = []
			cm_append = cm.append
			tmdb_id, tvdb_id, imdb_id = meta_get('tmdb_id'), meta_get('tvdb_id'), meta_get('imdb_id')
			title, year, rootname, show_status = meta_get('title'), meta_get('year'), meta_get('rootname'), meta_get('status')
			show_poster = settings.resolve_poster_art(meta, poster_empty)
			show_fanart = settings.resolve_fanart_art(meta, self.fanart_main, self.fanart_backup) or fanart_empty
			clearlogo = settings.resolve_logo_art(meta)
			if self.fanart_enabled: banner, clearart, landscape = meta_get('banner'), meta_get('clearart'), settings.resolve_landscape_art(meta, show_fanart or show_poster)
			else: banner, clearart, landscape = '', '', ''
			cast, mpaa, duration, tvshow_plot = meta_get('cast', []), meta_get('mpaa'), meta_get('duration'), meta_get('plot')
			trailer, genre, studio = string(meta_get('trailer')), meta_get('genre'), meta_get('studio')
			orig_season, orig_episode = ep_data_get('season'), ep_data_get('episode')
			curr_season_data = next((i for i in meta_get('season_data') if i['season_number'] == orig_season), {})
			if self.list_type.startswith('next_episode'):
				if ep_data_get('exact_episode'):
					# MDBList /upnext fournit déjà l'épisode cible exact.
					new_season = False
				elif orig_episode >= curr_season_data['episode_count']: orig_season, orig_episode, new_season = orig_season + 1, 1, True
				else: orig_episode, new_season = orig_episode + 1, False
			episodes_data = season_meta_function(orig_season, meta, self.meta_user_info)
			try: item = [i for i in episodes_data if i['episode'] == orig_episode][0]
			except: return
			account_calendar_episode = 'account_air_date' in ep_data
			day_folder_episode = account_calendar_episode and self.list_type != 'flat_account_calendar'
			if account_calendar_episode: item = item.copy()
			item_get = item.get
			season, episode, ep_name = item_get('season'), item_get('episode'), item_get('title')
			user_rating = user_ratings.get_user_rating(self.user_ratings, 'episode', tmdb_id=tmdb_id, imdb_id=imdb_id, tvdb_id=tvdb_id, season=season, episode=episode)
			if user_rating: item['userrating'] = user_rating
			str_season_zfill2, str_episode_zfill2 = string(season).zfill(1), string(episode).zfill(2)
			orig_premiered = ep_data_get('account_air_date') or item_get('premiered')
			episode_date, premiered = adjust_premiered_date_function(orig_premiered, self.adjust_hours)
			playcount, overlay = get_watched_status(self.watched_info, string(tmdb_id), season, episode)
			resumetime, progress = get_resumetime(self.bookmarks, tmdb_id, season, episode)
			has_resume = progress != '0' or resumetime != '0'
			if not episode_date or self.current_date < episode_date:
				if not has_resume:
					if self.list_type.startswith('next_episode'):
						if not self.nextep_include_unaired: return
						if episode_date and new_season and not date_difference_function(self.current_date, episode_date, 7): return
					elif not self.show_unaired and not day_folder_episode: return
				unaired = True
			else: unaired = False
			if not day_folder_episode and (self.widget_hide_watched or self.menu_hide_watched) and playcount and not unaired and not has_resume: return
			if self.display_title == 0: title_string = ''.join([title, ': '])
			else: title_string = ''
			if self.display_title in (0, 1): seas_ep = ''.join([str_season_zfill2, 'x', str_episode_zfill2, ' - '])
			else: seas_ep = ''
			if self.list_type.startswith('next_episode'):
				unwatched = ep_data_get('unwatched', False)
				# Une liste de prochains épisodes n'est pas un calendrier :
				# aucun préfixe de date devant le titre.
				airdate = ''
				highlight_color = self.nextep_unaired_color if unaired else self.nextep_unwatched_color if unwatched else ''
				italics_open, italics_close = ('', '') if highlight_color else ('', '')
				if highlight_color: episode_info = ''.join([seas_ep, italics_open, '[COLOR', highlight_color, ']', ep_name, '[/COLOR]', italics_close])
				else: episode_info = ''.join([seas_ep, italics_open, ep_name, italics_close])
				display = ''.join([airdate, title_string.upper(), episode_info])
			elif self.list_type == 'flat_account_calendar':
				day = make_day(self.current_date, episode_date, self.date_format) if episode_date else ''
				date_label = '[%s]' % day if day else ''
				if unaired and date_label: date_label = '[COLOR cyan]%s[/COLOR]' % date_label
				display = '%s %s%s%s' % (date_label, title_string.upper(), seas_ep, ep_name)
			else:
				color_tags = ('[COLOR cyan]', '[/COLOR]') if unaired else ('', '')
				display = ''.join([title_string.upper(), seas_ep, color_tags[0], ep_name, color_tags[1]])
			thumb = item_get('thumb') or show_fanart
			if self.thumb_fanart: background = thumb
			else: background = show_fanart
			item.update({
				'trailer': trailer, 'tvshowtitle': title, 'premiered': premiered, 'genre': genre,
				'mpaa': mpaa, 'studio': studio, 'playcount': playcount, 'overlay': overlay, 'title': display,
				'duration': item_get('duration') or duration or default_duration
			})
			options_data = {'mode': 'options_menu_choice', 'content': 'episode', 'tmdb_id': tmdb_id, 'season': season, 'episode': episode, 'is_widget': self.is_widget}
			trailer_params = build_url({'mode': 'play_trailer_choice', 'media_type': 'tvshow', 'tmdb_id': tmdb_id})
			info_extra_params = build_url({'mode': 'info_extra_choice', 'media_type': 'episode', 'tmdb_id': tmdb_id, 'season': season, 'episode': episode})
			url_data = {'mode': 'play_media', 'media_type': 'episode', 'tmdb_id': tmdb_id, 'season': season, 'episode': episode}
			if self.catalogue_id:
				options_data['catalogue_id'] = self.catalogue_id
				url_data['catalogue_id'] = self.catalogue_id
			options_params = build_url(options_data)
			if self.show_all_episodes:
				if self.all_episodes == 1 and meta_get('total_seasons') > 1:
					browse_data = {'mode': 'build_season_list', 'tmdb_id': tmdb_id}
				else:
					browse_data = {'mode': 'build_episode_list', 'tmdb_id': tmdb_id, 'season': 'all'}
			else:
				browse_data = {'mode': 'build_season_list', 'tmdb_id': tmdb_id}
			browse_seas_data = {'mode': 'build_episode_list', 'tmdb_id': tmdb_id, 'season': season}
			if self.catalogue_id:
				browse_data['catalogue_id'] = self.catalogue_id
				browse_seas_data['catalogue_id'] = self.catalogue_id
			browse_params = build_url(browse_data)
			browse_seas_params = build_url(browse_seas_data)
			rating_params = build_url({'mode': 'rating_choice', 'media_type': 'episode', 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id, 'season': season, 'episode': episode, 'title': title})
			fav_id = '%s:%s:%s' % (tmdb_id, season, episode)
			parent_fav_type = self.params.get('parent_fav_type') or self.params.get('series_fav_type') or self.params.get('tv_fav_type') or favourite_type_from_context('tvshow', self.params, self.params.get('action'), meta)
			if parent_fav_type: url_data['parent_fav_type'] = parent_fav_type
			if 'anime' in str(parent_fav_type or '').lower(): url_data['anime_context'] = 'true'
			play_params = build_url(url_data)
			url_params = play_params
			episode_fav_type = episode_favourite_type_from_tv(parent_fav_type)
			fav_params = build_url({'mode': 'favourites_choice', 'media_type': 'episode', 'fav_type': episode_fav_type, 'parent_fav_type': parent_fav_type, 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id, 'season': season, 'episode': episode, 'title': '%s - S%sE%s - %s' % (title, string(season).zfill(1), string(episode).zfill(2), ep_name)})
			cm_append((options_str, run_plugin % options_params))
			cm_append((trailer_str, run_plugin % trailer_params))
			cm_append((extras_str, run_plugin % info_extra_params))
			if settings.context_favourites_enabled(): cm_append((favourites_context_label(episode_fav_type, fav_id), run_plugin % fav_params))
			if settings.context_rating_enabled('episode'): cm_append((ls(33137), run_plugin % rating_params))
			cm_append((browse_str, self.container_update % browse_params))
			cm_append((browse_seas_str, self.container_update % browse_seas_params))
			clearprog_params, unwatched_params, watched_params = '', '', ''
			# Le cyan signale une date, pas une interdiction de modifier le suivi.
			if has_resume: cm_append((clearprog_str, run_plugin % build_url({
				'mode': 'watched_unwatched_erase_bookmark', 'media_type': 'episode',
				'tmdb_id': tmdb_id, 'season': season, 'episode': episode, 'refresh': 'true'
				})))
			if playcount: cm_append((unwatched_str % self.watched_title, run_plugin % build_url({
				'mode': 'mark_as_watched_unwatched_episode', 'action': 'mark_as_unwatched', 'year': year,
				'tmdb_id': tmdb_id, 'tvdb_id': tvdb_id, 'season': season, 'episode': episode, 'title': title
				})))
			else: cm_append((watched_str % self.watched_title, run_plugin % build_url({
				'mode': 'mark_as_watched_unwatched_episode', 'action': 'mark_as_watched', 'year': year,
				'tmdb_id': tmdb_id, 'tvdb_id': tvdb_id, 'season': season, 'episode': episode, 'title': title
				})))
			cm.extend(show_manager_items(self.cm_services, 'episode', tmdb_id, imdb_id, tvdb_id))
			if self.watched_indicators == 0: cm_append(('Basculer l’état « Abandonné » (alkoFlix)...', run_plugin % build_url({
				'mode': 'toggle_local_dropped', 'media_type': 'tvshow', 'tmdb_id': tmdb_id, 'title': title
			})))
			props['episode_type'] = item_get('episode_type')
			props['alkoflix_unaired'] = 'true' if unaired else 'false'
			props['alkoflix_name'] = '%s - %sx%s' % (title, str_season_zfill2, str_episode_zfill2)
			props['alkoflix_first_aired'] = premiered
			listitem = kodi_utils.make_listitem()
			listitem.addContextMenuItems(cm)
			# Les champs TMDb facultatifs (type, date) peuvent être None. Les
			# propriétés Kodi attendent du texte, sans changer les filtres de dates.
			listitem.setProperties({key: kodi_utils.kodi_text(value) for key, value in props.items()})
			listitem.setLabel(display)
#			listitem.setContentLookup(False)  # Désactive la recherche automatique Kodi si réactivé.
			# Le poster_path brut de TMDb n'a pas de langue connue : il ne doit pas
			# contourner la sélection des affiches, notamment hors Québec.
			season_art = episode_season_art(meta, item, season, self.poster_main, self.fanart_enabled, show_poster)
			listitem.setArt(kodi_utils.clean_art({'poster': show_poster, 'fanart': background, 'thumb': thumb, 'icon': thumb, 'banner': banner, 'clearart': clearart, 'clearlogo': clearlogo, 'landscape': thumb,
							**season_art, 'tvshow.poster': show_poster, 'tvshow.clearart': clearart, 'tvshow.clearlogo': clearlogo, 'tvshow.landscape': thumb, 'tvshow.banner': banner, **extra_fanart_art(meta, show_fanart, tvshow=True)}))
			if KODI_VERSION < 20:
				listitem.setCast(cast + item_get('guest_stars', []))
				listitem.setUniqueIDs(kodi_utils.clean_unique_ids({'imdb': imdb_id, 'tmdb': string(tmdb_id), 'tvdb': string(tvdb_id)}))
				listitem.setInfo('video', remove_meta_keys(item, dict_removals))
				listitem.setProperty('resumetime', resumetime)
			else:
				videoinfo = listitem.getVideoInfoTag(offscreen=True)
				videoinfo.setCast(make_cast_list(cast + item_get('guest_stars', [])))
				videoinfo.setUniqueIDs(kodi_utils.clean_unique_ids({'imdb': imdb_id, 'tmdb': string(tmdb_id), 'tvdb': string(tvdb_id)}))
				videoinfo.setDirectors(kodi_utils.kodi_string_list(item_get('director')))
				videoinfo.setDuration(int(item_get('duration') or default_duration))
				videoinfo.setEpisode(episode)
				videoinfo.setFirstAired(kodi_utils.kodi_text(item_get('premiered')))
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
				videoinfo.setTvShowTitle(kodi_utils.kodi_text(title))
				videoinfo.setVotes(item_get('votes'))
				videoinfo.setWriters(kodi_utils.kodi_string_list(item_get('writer')))
				videoinfo.setYear(int(year))
				if int(progress):
					listitem.setProperty('watchedprogress', progress)
					videoinfo.setResumePoint(*set_resumetime(resumetime, progress, videoinfo.getDuration()))
			self.append((url_params, listitem, False))
		except: pass

	def worker(self):
		if self.list_type.startswith('next_episode'):
			nextep_settings, nextep_disp_settings = nextep_content_settings(), nextep_display_settings()
			self.nextep_unaired_color, self.nextep_unwatched_color = nextep_disp_settings['unaired_color'], nextep_disp_settings['unwatched_color']
			self.nextep_include_airdate, self.nextep_include_unaired = nextep_disp_settings['include_airdate'], nextep_settings['include_unaired']
			try:
				hidden_data = get_dropped_tvshow_ids(self.watched_indicators)
				self.list = [i for i in self.list if str(i.get('media_ids', {}).get('tmdb')) not in hidden_data]
			except: pass
			if self.watched_indicators == 1:
				resformat, self.resinsert = '%Y-%m-%dT%H:%M:%S.%fZ', '2000-01-01T00:00:00.000Z'
			elif self.watched_indicators == 2:
				resformat, self.resinsert = '%Y-%m-%dT%H:%M:%SZ', '2000-01-01T00:00:00Z'
			else: resformat, self.resinsert = '%Y-%m-%d %H:%M:%S', '2000-01-01 00:00:00'
#		threads = list(make_thread_list_enumerate(self.build_episode_content, self.list, Thread))  # Ancienne méthode de threading.
		# Cache-first pour les widgets/listes d'épisodes. Une entrée est considérée
		# chaude seulement si la fiche série ET la saison cible sont déjà en cache ;
		# sinon on conserve exactement le chemin multi-threadé historique.
		cache = MetaCache()
		misses = []
		for position, ep_data in enumerate(self.list, 1):
			meta = cached_tv_meta_function('trakt_dict', ep_data.get('media_ids'), self.meta_user_info, cache)
			season_cached = False
			if meta is not None:
				try:
					target_season = int(ep_data.get('season'))
					target_episode = int(ep_data.get('episode'))
					if self.list_type.startswith('next_episode') and not ep_data.get('exact_episode'):
						curr = next((i for i in meta.get('season_data', []) if i.get('season_number') == target_season), {})
						if curr and target_episode >= int(curr.get('episode_count') or 0): target_season += 1
					season_key = season_cache_key(meta.get('tmdb_id'), target_season, self.meta_user_info)
					season_cached = cache.get('season', 'tmdb_id', season_key) is not None
				except:
					season_cached = False
			if meta is not None and season_cached:
				self.build_episode_content(position, ep_data, meta)
			else:
				misses.append((position, ep_data))
		kodi_utils.xbmc.log('>> alkoFlix cache-first <<: Épisodes | total=%s | hits=%s | misses=%s' % (len(self.list), len(self.list) - len(misses), len(misses)), kodi_utils.xbmc.LOGDEBUG)
		try: cache.dbcon.close()
		except: pass
		for i in TaskPool().tasks(self.build_episode_content, misses, Thread): i.join()
		if self.list_type.startswith('next_episode'):
			def func(function):
				if sort_key == 'alkoflix_name': return title_key_function(function, ignore_articles())
				elif sort_key == 'alkoflix_last_played': return jsondate_to_datetime_function(function, resformat)
				else: return function
			sort_key, sort_direction = nextep_settings['sort_key'], nextep_settings['sort_direction']
			self.items.sort(key=lambda k: func(k[1].getProperty(sort_key)), reverse=sort_direction)
			self.items.sort(key=lambda k: k[1].getProperty('alkoflix_unaired') == 'true', reverse=False)
			if nextep_settings['sort_airing_today_to_top']:
				first_aired = lambda i: jsondate_to_datetime_function(i[1].getProperty('alkoflix_first_aired'), '%Y-%m-%d').date()
				self.items.sort(key=lambda k: date_difference_function(self.current_date, first_aired(k), 0), reverse=True)
		elif self.list_type == 'trakt_recently_aired':
			self.items.sort(key=lambda k: int(k[1].getProperty('alkoflix_sort_order')))
			self.items.sort(key=lambda k: k[1].getProperty('alkoflix_first_aired'), reverse=True)
		else: self.items.sort(key=lambda k: int(k[1].getProperty('alkoflix_sort_order')))
		return self.items

class Menu(Episodes):
	def run(self):
		try:
			params_get = self.params.get
			__handle__ = int(sys.argv[1])
			view_type, content_type = 'view.episodes_lists', 'episodes'
			sort_type, category = 'unsorted', ls(params_get('name'))
			mode = params_get('mode')
			if kodi_utils.is_provider_calendar(self.params):
				from menus.following_calendar import render_provider_calendar
				return render_provider_calendar(self.params, __handle__, category, menu=self)
			try: page_no = int(params_get('new_page', '1'))
			except ValueError: page_no = 1
			letter = params_get('new_letter', 'None')
			paginate_after_build, pagination_reason = False, ''
			list_sort, list_random_seed = params_get('list_sort', ''), params_get('list_random_seed', '')
			def _paginate_rendered_items(items, reason):
				if not settings.paginate():
					try: kodi_utils.logger('episode menu pagination', 'DISABLED | %s | rendered=%s' % (reason, len(items)))
					except: pass
					return items, 1
				limit = settings.page_limit()
				try: original_count = len(items)
				except: original_count = 0
				if not items: return [], 1
				try: page = max(1, int(page_no))
				except: page = 1
				total_pages = int((original_count + limit - 1) / limit) or 1
				start, end = (page - 1) * limit, page * limit
				page_items = items[start:end]
				try: kodi_utils.logger('episode menu pagination', '%s | candidates=%s | rendered=%s | page_items=%s | page=%s/%s' % (reason, len(self.list), original_count, len(page_items), page, total_pages))
				except: pass
				return page_items, total_pages
			if   'in_progress' in mode:
				self.list_type = 'in_progress'
				self.list = get_in_progress_episodes(list_sort, list_random_seed, self.watched_indicators, params_get('progress_catalogue_section', ''), params_get('progress_group', ''))
				paginate_after_build, pagination_reason = True, 'in_progress'
			elif 'next_episode' in mode:
				watched_info = get_watched_info_tv(self.watched_indicators)
				self.list_type = 'next_episode_alkoflix'
				self.list = get_next_episodes(watched_info, self.watched_indicators, params_get('progress_catalogue_section', ''), params_get('progress_group', ''))
				paginate_after_build, pagination_reason = True, 'next_episode'
			elif 'my_calendar' in mode:
				self.list = trakt_get_my_calendar(params_get('recently_aired'), get_datetime())[:20]
				self.list_type = 'trakt_recently_aired'
			items = self.worker()
			if paginate_after_build:
				items, total_pages = _paginate_rendered_items(items, pagination_reason)
				if total_pages > page_no:
					self.new_page = {'new_page': string(page_no + 1), 'new_letter': letter}
					if params_get('watched_indicators') not in (None, ''): self.new_page['watched_indicators'] = params_get('watched_indicators')
					if params_get('progress_group') not in (None, ''): self.new_page['progress_group'] = params_get('progress_group')
					if params_get('progress_catalogue_section') not in (None, ''): self.new_page['progress_catalogue_section'] = params_get('progress_catalogue_section')
					if 'in_progress' in mode:
						if list_sort: self.new_page['list_sort'] = list_sort
						if list_random_seed: self.new_page['list_random_seed'] = list_random_seed
			kodi_utils.add_items(__handle__, items)
			if getattr(self, 'new_page', None):
				self.new_page.update({'mode': mode, 'name': params_get('name')})
				kodi_utils.add_dir(__handle__, self.new_page, nextpage_str, item_next)
		except: pass
		kodi_utils.set_category(__handle__, category)
		kodi_utils.set_sort_method(__handle__, sort_type)
		kodi_utils.set_content(__handle__, content_type)
		kodi_utils.end_directory(__handle__, False)
		kodi_utils.set_view_mode(view_type, content_type)

