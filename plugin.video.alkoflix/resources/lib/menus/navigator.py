import sys
import json
import time
try:
	from urllib.parse import parse_qs, urlsplit
except ImportError:
	from urlparse import parse_qs, urlsplit
from caches.navigator_cache import navigator_cache as nc, menu_item_key
from caches.favourites_cache import COLLECTION_FAVOURITE_TYPES, custom_favourite_types, custom_favourite_type, get_custom_folder_name, favourites_cache, favourites_context_label
from modules import kodi_utils as ku, settings as ks, parental_control
from modules.utils import paginate_directory_items, next_page_params
# logger = ku.logger

media_path, ls, build_url, notification, list_dirs = ku.media_path, ku.local_string, ku.build_url, ku.notification, ku.list_dirs
make_listitem, add_item, add_dir, end_directory, add_items = ku.make_listitem, ku.add_item, ku.add_dir, ku.end_directory, ku.add_items
set_content, set_view_mode, set_sort_method, set_category = ku.set_content, ku.set_view_mode, ku.set_sort_method, ku.set_category
_in_str, mov_str, tv_str, edit_str = ls(32484), ls(32028), ls(32029), ls(32705)
browse_str, add_menu_str, s_folder_str = ls(32706), ls(32730), ls(32731)


ALKOPASTE_PARENT_CALENDARS = {
	'animation_series': 'animation_series',
	'documentary_series|replay': 'documentary_series|replay',
	'qc_series': 'qc_series_main|qc_tv',
}


def _square_network_logo(icon):
	try:
		from modules.artwork_utils import square_logo
		return square_logo(icon, 'network') or icon
	except Exception:
		return icon


class Navigator:
	def __init__(self, params):
		params['handle'] = int(sys.argv[1])
		# Les menus de navigation ne doivent pas imposer le fanart alkoFlix.
		# On laisse le skin appliquer son fond naturel quand l'item n'a pas
		# de vraie image de fond.
		params['fanart'] = ''
		self.params = params
		self.params_get = self.params.get
		self.list_name = self.params_get('action', 'RootList')

	def downloads(self):
		dl_str, pr_str, im_str = ls(32107), ls(32485), ls(32798)
		mov_path, ep_path = ks.download_directory('movie'), ks.download_directory('episode')
		prem_path, im_path = ks.download_directory('premium'), ks.download_directory('image')
		n_ins = _in_str % (dl_str.upper(), '')
		self._add_item({'mode': 'navigator.folder_navigator', 'folder_path': mov_path , 'name': mov_str}, 'movies.png' , n_ins)
		self._add_item({'mode': 'navigator.folder_navigator', 'folder_path': ep_path  , 'name': tv_str }, 'tv.png'     , n_ins)
		self._add_item({'mode': 'navigator.folder_navigator', 'folder_path': prem_path, 'name': pr_str }, 'premium.png', n_ins)
		self._add_item({'mode': 'browser_image', 'folder_path': im_path, 'name': im_str }, 'pictures.png' , n_ins, False)
		self._end_directory()

	def discover_main(self):
		discover_str, his_str, help_str = ls(32451), ls(32486), ls(32487)
		movh_str, tvh_str = '%s %s' % (mov_str, his_str), '%s %s' % (tv_str, his_str)
		n_ins = _in_str % (discover_str.upper(), '')
		self._add_item({'mode': 'discover.movie', 'media_type': 'movie',    'name': mov_str }, 'movies.png', n_ins)
		self._add_item({'mode': 'discover.tvshow', 'media_type': 'tvshow',  'name': tv_str  }, 'tv.png', n_ins)
		self._add_item({'mode': 'discover.history', 'media_type': 'movie',  'name': movh_str}, 'recent.png', n_ins)
		self._add_item({'mode': 'discover.history', 'media_type': 'tvshow', 'name': tvh_str }, 'recent.png', n_ins)
		self._add_item({'mode': 'discover.help', 'name': help_str}, 'information.png', n_ins, False)
		self._end_directory()

	def premium(self):
		from modules.debrid import debrid_enabled
		debrids = debrid_enabled()
		if 'alldebrid' in debrids: self.alldebrid()
		if 'real-debrid' in debrids: self.real_debrid()
		if 'torbox' in debrids: self.torbox()
		self._end_directory()

	def easynews(self):
		easy_str, se_str, acc_str = ls(32070), ls(32450), ls(32494)
		n_ins = _in_str % (easy_str.upper(), '')
		self._add_item({'mode': 'search_history', 'action': 'easynews_video', 'name': se_str }, 'search.png'  , n_ins)
		self._add_item({'mode': 'easynews.account_info', 'name': acc_str}, 'easynews.png', n_ins, False)

	def real_debrid(self):
		rd_str, acc_str, his_str, cloud_str = ls(32054), ls(32494), ls(32486), ls(32496)
		clca_str, n_ins = ls(32497) % rd_str, _in_str % (rd_str.upper(), '')
		self._add_item({'mode': 'real_debrid.rd_torrent_cloud',     'name': cloud_str}, 'cloud.png', n_ins)
		self._add_item({'mode': 'real_debrid.show_account_info',    'name': acc_str  }, 'information.png', n_ins, False)
		self._add_item({'mode': 'clear_cache', 'cache': 'rd_cloud', 'name': clca_str }, 'broom-ball.png', n_ins, False)

	def premiumize(self):
		notification('Premiumize n’est plus supporté par alkoFlix')
		self._end_directory()

	def alldebrid(self):
		ad_str, acc_str = ls(32063), ls(32494)
		magnet_str, links_str, history_str = 'Magnets', 'Liens', 'Historique'
		clca_str, n_ins = ls(32497) % ad_str, _in_str % (ad_str.upper(), '')
		self._add_item({'mode': 'alldebrid.ad_torrent_cloud',       'name': magnet_str }, 'aimant.png', n_ins)
		self._add_item({'mode': 'alldebrid.ad_links',               'name': links_str  }, 'download.png', n_ins)
		self._add_item({'mode': 'alldebrid.ad_downloads',           'name': history_str}, 'recent.png', n_ins)
		self._add_item({'mode': 'alldebrid.show_account_info',      'name': acc_str    }, 'information.png', n_ins, False)
		self._add_item({'mode': 'clear_cache', 'cache': 'ad_cloud', 'name': clca_str   }, 'broom-ball.png', n_ins, False)

	def torbox(self):
		tor_str, usenet_str, web_str = 'Torrent', 'Usenet', ls(33150)
		tb_str, cloud_str, ai_str = 'TorBox', ls(32496), ls(32494)
		clca_str, n_ins = ls(32497) % tb_str, _in_str % (tb_str.upper(), '')
		self._add_item({'mode': 'torbox.tb_torrent_cloud', 'media_type': 'torent', 'name': tor_str   }, 'magnet.png', n_ins)
		self._add_item({'mode': 'torbox.tb_torrent_cloud', 'media_type': 'usenet', 'name': usenet_str}, 'cloud.png', n_ins)
		self._add_item({'mode': 'torbox.show_account_info', 'name': ai_str    }, 'information.png', n_ins, False)
		self._add_item({'mode': 'clear_cache', 'cache': 'tb_cloud', 'name': clca_str  }, 'broom-ball.png', n_ins, False)

	def offcloud(self):
		notification('Offcloud n’est plus supporté par alkoFlix')
		self._end_directory()

	def easydebrid(self):
		notification('EasyDebrid n’est plus supporté par alkoFlix')
		self._end_directory()

	def _fav_has(self, favourite_types):
		try:
			from caches.favourites_cache import has_favourites_types
			return has_favourites_types(favourite_types)
		except: return False

	def _fav_add_if(self, favourite_types, url_params, iconImage='favourites.png', prefix='', isFolder=True):
		if not self._fav_has(favourite_types): return False
		self._add_item(url_params, iconImage, prefix, isFolder)
		return True

	def tmdb_catalogue_progress(self):
		"""Sommaire des suivis correspondant aux grandes sections du Catalogue TMDb.

		Chaque entrée réutilise exactement le même progress_group que le raccourci
		"Vos suivis de lecture" présent dans la section concernée. Ce dossier ne
		constitue donc pas un nouveau filtre : il regroupe simplement les six portes
		d'entrée du Catalogue TMDb au même endroit, comme le fait alkoPaste.
		"""
		name = 'Vos suivis de lecture'
		n_ins = _in_str % (name.upper(), '')
		items = (
			({'mode': 'navigator.viewing_movies', 'progress_group': 'movie_root', 'name': 'Films'}, 'movies.png'),
			({'mode': 'navigator.viewing_tvshows', 'progress_group': 'tv_root', 'name': 'Séries'}, 'tv.png'),
			({'mode': 'navigator.viewing_combined', 'progress_group': 'documentary', 'name': 'Docus & Télé'}, 'genre_documentary.png'),
			({'mode': 'navigator.viewing_combined', 'progress_group': 'family', 'name': 'Famille'}, 'genre_family.png'),
			({'mode': 'navigator.viewing_combined', 'progress_group': 'animation', 'name': 'Dessins animés'}, 'genre_animation.png'),
			({'mode': 'navigator.viewing_combined', 'progress_group': 'anime', 'name': 'Animés japonais'}, 'anime.png')
		)
		# Calendrier global TMDb : toutes les séries suivies, sans découpage de genres.
		self._add_item({'mode': 'navigator.viewing_tvshows_calendar',
			'name': 'Calendrier', 'progress_group': 'all'}, 'calendar.png', n_ins)
		for params, icon in items:
			self._add_item(params, icon, n_ins)
		self._end_directory()

	def in_progress(self):
		# Racine globale : ce raccourci doit refléter tout l'historique de lecture,
		# sans reprendre les découpages éditoriaux des menus TMDb Films/Séries.
		# Les suivis placés à l'intérieur des sous-menus conservent, eux, leur
		# progress_group contextuel (movie_root, tv_root, animation, docus, etc.).
		name = 'Vos suivis de lecture'
		n_ins = _in_str % (name.upper(), '')
		self._add_item({'mode': 'navigator.viewing_watchlist_combined', 'progress_group': 'all', 'name': 'Watchlist'}, 'thumbtack.png', n_ins)
		# Raccourci supplémentaire, sans remplacer les calendriers par catégorie.
		self._add_item({'mode': 'navigator.viewing_tvshows_calendar',
			'name': 'Calendrier', 'progress_group': 'all'}, 'calendar.png', n_ins)
		self._add_item({'mode': 'navigator.viewing_movies', 'progress_group': 'all', 'name': 'Films'}, 'movies.png', n_ins)
		self._add_item({'mode': 'navigator.viewing_tvshows', 'progress_group': 'all', 'name': 'Séries'}, 'tv.png', n_ins)
		self._add_item({'mode': 'navigator.in_progress_combined', 'progress_group': 'all', 'name': 'Suivi combiné'}, 'watched.png', n_ins)
		self._add_item({'mode': 'navigator.recommendations_combined', 'menu_type': 'combined',
			'recommendation_group': 'all', 'name': 'Recommandations combiné'}, 'announce.png', n_ins)
		self._end_directory()

	def _viewing_forward_context(self, params, media_type):
		# Transmet uniquement le contexte déjà compris par les listes 2.1.54.
		# Aucun nouveau moteur de liste n'est créé ici.
		for key in ('watched_indicators', 'progress_group'):
			value = self.params_get(key, '')
			if value not in ('', None): params[key] = value
		section_key = 'progress_movie_catalogue_section' if media_type == 'movie' else 'progress_tv_catalogue_section'
		section = self.params_get('progress_catalogue_section', '') or self.params_get(section_key, '')
		if section:
			params['progress_catalogue_section'] = section
			params['catalogue_section'] = section
		return params

	def _add_viewing_recommendations(self, media_type, prefix, progress_section=''):
		params = {
			'mode': 'navigator.because_you_watched', 'name': ls(33280), 'menu_type': media_type,
			'recommendation_group': self.params_get('progress_group', 'all'), 'latest_only': 'true'
		}
		section = self.params_get('progress_recommendation_section', '') or progress_section
		if section: params['recommendation_catalogue_section'] = section
		forced = self.params_get('watched_indicators', '')
		if forced not in ('', None): params['watched_indicators'] = forced
		self._add_item(params, 'announce.png', prefix)

	def viewing_movies(self):
		name = self.params_get('name', 'Vos suivis de lecture')
		n_ins = _in_str % (str(name).upper(), '')
		watchlist = self._viewing_forward_context({'mode': 'build_movie_list', 'action': 'active_watchlist_movies', 'name': 'Watchlist'}, 'movie')
		resume = self._viewing_forward_context({'mode': 'build_movie_list', 'action': 'in_progress_movies', 'name': 'Continuer à regarder'}, 'movie')
		history = self._viewing_forward_context({'mode': 'build_movie_list', 'action': 'watched_movies', 'name': 'Films terminés'}, 'movie')
		self._add_item(watchlist, 'thumbtack.png', n_ins)
		self._add_item(resume, 'player.png', n_ins)
		self._add_item(history, 'recent.png', n_ins)
		self._add_viewing_recommendations('movie', n_ins, history.get('progress_catalogue_section', ''))
		self._end_directory()

	def viewing_tvshows(self):
		# Les séries récentes et la reprise partagent la liste de suivi. La reprise
		# masque également les épisodes déjà vus à l'ouverture d'une série.
		name = self.params_get('name', 'Vos suivis de lecture')
		n_ins = _in_str % (str(name).upper(), '')
		watchlist = self._viewing_forward_context({'mode': 'build_tvshow_list', 'action': 'active_watchlist_tvshows', 'name': 'Watchlist'}, 'tvshow')
		series = self._viewing_forward_context({'mode': 'build_tvshow_list', 'action': 'trakt_in_progress_tvshows', 'name': 'Séries vues récemment'}, 'tvshow')
		resume = self._viewing_forward_context({'mode': 'build_tvshow_list', 'action': 'trakt_in_progress_tvshows', 'hide_watched_items': 'true', 'name': 'Continuer à regarder'}, 'tvshow')
		episodes = self._viewing_forward_context({'mode': 'build_in_progress_episode', 'name': 'Épisodes en cours'}, 'tvshow')
		next_ep = self._viewing_forward_context({'mode': 'build_next_episode', 'name': 'Prochain épisode'}, 'tvshow')
		history = self._viewing_forward_context({'mode': 'build_tvshow_list', 'action': 'watched_tvshows', 'name': 'Séries terminées'}, 'tvshow')
		self._add_item(watchlist, 'thumbtack.png', n_ins)
		self._add_item(series, 'tv.png', n_ins)
		self._add_item(resume, 'watched.png', n_ins)
		self._add_item(episodes, 'player.png', n_ins)
		self._add_item(next_ep, 'telecommande.png', n_ins)
		self._add_item(history, 'recent.png', n_ins)

		try:
			forced = self.params_get('watched_indicators', '')
			provider = int(forced) if forced not in ('', None) else int(ks.watched_indicators())
		except (TypeError, ValueError): provider = 0
		drop_action = {0: 'local_droplist', 1: 'trakt_droplist', 2: 'mdblist_droplist'}.get(provider)
		if drop_action:
			dropped = self._viewing_forward_context({'mode': 'build_tvshow_list', 'action': drop_action, 'name': ls(33149)}, 'tvshow')
			dropped['watched_indicators'] = str(provider)
			self._add_item(dropped, 'eye-slash.png', n_ins)

		calendar = self._viewing_forward_context({'mode': 'navigator.viewing_tvshows_calendar', 'name': 'Calendrier'}, 'tvshow')
		self._add_item(calendar, 'calendar.png', n_ins)
		self._add_viewing_recommendations('tvshow', n_ins, history.get('progress_catalogue_section', ''))
		self._end_directory()

	def viewing_tvshows_calendar(self):
		"""Calendrier contextuel de toutes les séries suivies, par jour local."""
		from menus.following_calendar import add_calendar_day_folders, calendar_dates, calendar_folder_days, in_calendar_widget, visible_calendar_days

		# Les raccourcis parents enregistrés avant piers.65 ne portent que
		# progress_catalogue_section. Les calendriers individuels portent les deux clés.
		section = ALKOPASTE_PARENT_CALENDARS.get(self.params_get('progress_catalogue_section'))
		if section and not self.params_get('catalogue_section'):
			from menus.following_calendar import render_provider_calendar
			params = dict(self.params, mode='navigator.catalogue_calendar', catalogue_section=section)
			return render_provider_calendar(params, params['handle'], params.get('name', 'Calendrier'))

		name = self.params_get('name', 'Calendrier')
		n_ins = _in_str % (str(name).upper(), '')
		context = self._viewing_forward_context({'mode': 'navigator.viewing_tvshows_calendar_day'}, 'tvshow')
		widget = in_calendar_widget(self.params)
		ku.logger('calendrier dossiers de suivi', 'phase=début | widget=%s' % widget)
		if widget:
			context['calendar_widget'] = 'true'
			days = calendar_folder_days(calendar_dates())
		else:
			days = visible_calendar_days(context)
		ku.logger('calendrier dossiers de suivi', 'phase=liste prête | jours=%s' % len(days))
		add_calendar_day_folders(self, context, days, n_ins)
		ku.logger('calendrier dossiers de suivi', 'phase=dossiers publiés')

	def viewing_tvshows_calendar_day(self):
		from menus.following_calendar import render_calendar_day
		render_calendar_day(self.params)

	def catalogue_calendar(self):
		from menus.following_calendar import render_provider_calendar
		render_provider_calendar(self.params, self.params_get('handle'), self.params_get('name', 'Calendrier'))

	def viewing_movie_catalogue_pair(self):
		"""Dossier de suivi pour deux sections alkoPaste de type film.

		La Watchlist précède les suivis Concerts, Spectacles et Suivi combiné.
		"""
		name = self.params_get('name', 'Vos suivis de lecture')
		n_ins = _in_str % (str(name).upper(), '')
		group = self.params_get('progress_group', 'all')
		first_section = self.params_get('progress_first_catalogue_section', '')
		second_section = self.params_get('progress_second_catalogue_section', '')
		first_name = self.params_get('progress_first_name', 'Concerts')
		second_name = self.params_get('progress_second_name', 'Spectacles')
		forced = self.params_get('watched_indicators', '')
		watchlist_params = {
			'mode': 'navigator.viewing_watchlist_movie_catalogue_pair', 'name': 'Watchlist',
			'progress_group': group,
			'progress_first_catalogue_section': first_section, 'progress_first_name': first_name,
			'progress_second_catalogue_section': second_section, 'progress_second_name': second_name
		}
		if forced not in ('', None): watchlist_params['watched_indicators'] = forced
		self._add_item(watchlist_params, 'thumbtack.png', n_ins)

		def _params(label, section):
			params = {'mode': 'navigator.viewing_movies', 'name': label, 'progress_group': group}
			if section: params['progress_catalogue_section'] = section
			if forced not in ('', None): params['watched_indicators'] = forced
			return params
		if first_section:
			self._add_item(_params(first_name, first_section), 'genre_music.png', n_ins)
		if second_section:
			self._add_item(_params(second_name, second_section), 'in_theatres.png', n_ins)
		combined_section = '|'.join(i for i in (first_section, second_section) if i)
		if combined_section:
			self._add_item(_params('Suivi combiné', combined_section), 'watched.png', n_ins)
			recommendations = {'mode': 'navigator.recommendations_combined', 'menu_type': 'movie',
				'name': 'Recommandations combiné', 'recommendation_group': group,
				'recommendation_catalogue_section': combined_section}
			if forced not in ('', None): recommendations['watched_indicators'] = forced
			self._add_item(recommendations, 'announce.png', n_ins)
		self._end_directory()

	def viewing_watchlist_movie_catalogue_pair(self):
		"""Watchlists de deux sections film, plus leur vue combinée."""
		name = self.params_get('name', 'Watchlist')
		n_ins = _in_str % (str(name).upper(), '')
		group = self.params_get('progress_group', 'all')
		first_section = self.params_get('progress_first_catalogue_section', '')
		second_section = self.params_get('progress_second_catalogue_section', '')
		first_name = self.params_get('progress_first_name', 'Concerts')
		second_name = self.params_get('progress_second_name', 'Spectacles')
		forced = self.params_get('watched_indicators', '')
		def _watchlist(label, section):
			params = {'mode': 'build_movie_list', 'action': 'active_watchlist_movies', 'name': label, 'progress_group': group}
			if section: params['progress_catalogue_section'] = section
			if forced not in ('', None): params['watched_indicators'] = forced
			return params
		if first_section:
			self._add_item(_watchlist(first_name, first_section), 'genre_music.png', n_ins)
		if second_section:
			self._add_item(_watchlist(second_name, second_section), 'in_theatres.png', n_ins)
		combined_section = '|'.join(i for i in (first_section, second_section) if i)
		if combined_section:
			self._add_item(_watchlist('Watchlist combiné', combined_section), 'thumbtack.png', n_ins)
		self._end_directory()

	def viewing_combined(self):
		# La Watchlist commune donne accès aux deux types à la racine du suivi mixte.
		name = self.params_get('name', 'Vos suivis de lecture')
		n_ins = _in_str % (str(name).upper(), '')
		common = {'progress_group': self.params_get('progress_group', 'all')}
		movie_section = self.params_get('progress_movie_catalogue_section', '')
		tv_section = self.params_get('progress_tv_catalogue_section', '')
		forced = self.params_get('watched_indicators', '')
		watchlist_params = {'mode': 'navigator.viewing_watchlist_combined', 'name': 'Watchlist', **common}
		movie_params = {'mode': 'navigator.viewing_movies', 'name': 'Films', **common}
		tv_params = {'mode': 'navigator.viewing_tvshows', 'name': 'Séries', **common}
		combined_params = {'mode': 'navigator.in_progress_combined', 'name': 'Suivi combiné', **common}
		recommendation_params = {'mode': 'navigator.recommendations_combined', 'menu_type': 'combined',
			'name': 'Recommandations combiné', 'recommendation_group': common['progress_group']}
		if forced not in ('', None):
			watchlist_params['watched_indicators'] = forced
			movie_params['watched_indicators'] = forced
			tv_params['watched_indicators'] = forced
			combined_params['watched_indicators'] = forced
			recommendation_params['watched_indicators'] = forced
		if movie_section:
			watchlist_params['progress_movie_catalogue_section'] = movie_section
			movie_params['progress_catalogue_section'] = movie_section
			combined_params['progress_movie_catalogue_section'] = movie_section
			recommendation_params['recommendation_movie_catalogue_section'] = movie_section
		if tv_section:
			watchlist_params['progress_tv_catalogue_section'] = tv_section
			tv_params['progress_catalogue_section'] = tv_section
			combined_params['progress_tv_catalogue_section'] = tv_section
			recommendation_params['recommendation_tv_catalogue_section'] = tv_section
		self._add_item(watchlist_params, 'thumbtack.png', n_ins)
		# Calendrier à la racine du suivi mixte : toutes les séries de ce
		# tiroir, sans passer par le sous-menu « Séries ».
		calendar_params = {'mode': 'navigator.viewing_tvshows_calendar',
			'name': 'Calendrier', 'progress_group': common['progress_group']}
		if tv_section:
			# Ces trois parents réunissent les calendriers publics de leurs branches.
			# Les raccourcis des sous-menus continuent de porter leur propre section.
			calendar_sections = ALKOPASTE_PARENT_CALENDARS.get(tv_section)
			if calendar_sections:
				calendar_params = {'mode': 'navigator.catalogue_calendar', 'name': 'Calendrier',
					'catalogue_section': calendar_sections}
			else:
				calendar_params['progress_catalogue_section'] = tv_section
		if forced not in ('', None): calendar_params['watched_indicators'] = forced
		self._add_item(calendar_params, 'calendar.png', n_ins)
		self._add_item(movie_params, 'movies.png', n_ins)
		self._add_item(tv_params, 'tv.png', n_ins)
		self._add_item(combined_params, 'watched.png', n_ins)
		self._add_item(recommendation_params, 'announce.png', n_ins)
		self._end_directory()

	def viewing_watchlist_combined(self):
		"""Sous-menu Watchlist des suivis mixtes, sans modifier les fournisseurs."""
		name = self.params_get('name', 'Watchlist')
		n_ins = _in_str % (str(name).upper(), '')
		group = self.params_get('progress_group', 'all')
		movie_section = self.params_get('progress_movie_catalogue_section', '')
		tv_section = self.params_get('progress_tv_catalogue_section', '')
		forced = self.params_get('watched_indicators', '')
		movie_params = {'mode': 'build_movie_list', 'action': 'active_watchlist_movies', 'name': 'Films', 'progress_group': group}
		tv_params = {'mode': 'build_tvshow_list', 'action': 'active_watchlist_tvshows', 'name': 'Séries', 'progress_group': group}
		combined_params = {'mode': 'navigator.watchlist_combined', 'name': 'Watchlist combiné', 'progress_group': group}
		if movie_section:
			movie_params['progress_catalogue_section'] = movie_section
			combined_params['progress_movie_catalogue_section'] = movie_section
		if tv_section:
			tv_params['progress_catalogue_section'] = tv_section
			combined_params['progress_tv_catalogue_section'] = tv_section
		if forced not in ('', None):
			movie_params['watched_indicators'] = forced
			tv_params['watched_indicators'] = forced
			combined_params['watched_indicators'] = forced
		self._add_item(movie_params, 'movies.png', n_ins)
		self._add_item(tv_params, 'tv.png', n_ins)
		self._add_item(combined_params, 'thumbtack.png', n_ins)
		self._end_directory()

	@staticmethod
	def _progress_item_tmdb_id(item):
		try:
			url = item[0]
			values = parse_qs(urlsplit(str(url)).query).get('tmdb_id') or []
			return str(values[0]) if values else ''
		except: return ''

	@staticmethod
	def _progress_fav_type(media_type, progress_group='', catalogue_section=''):
		section = str(catalogue_section or '').strip().lower()
		group = str(progress_group or '').strip().lower()
		if media_type == 'movie':
			mapping = {'animation_movie': 'movie_animation', 'documentary_movie': 'movie_documentary', 'anime_movie': 'anime_movie', 'qc_movie': 'movie_qc'}
			if section in mapping: return mapping[section]
			return {'animation': 'movie_animation', 'movie_animation': 'movie_animation', 'documentary': 'movie_documentary', 'movie_documentary': 'movie_documentary', 'movie_tv_movie': 'movie_tv_movie', 'anime': 'anime_movie', 'anime_movie': 'anime_movie', 'family': 'movie_family', 'movie_family': 'movie_family'}.get(group, '')
		mapping = {'animation_series': 'tv_animation', 'documentary_series': 'tv_documentary', 'anime_series': 'anime_tv', 'qc_series': 'tv_qc'}
		if section in mapping: return mapping[section]
		return {'animation': 'tv_animation', 'series_animation': 'tv_animation', 'documentary': 'tv_documentary', 'series_documentary': 'tv_documentary', 'series_reality': 'tv_reality', 'series_talkshow': 'tv_talkshow', 'series_news': 'tv_news', 'anime': 'anime_tv', 'anime_series': 'anime_tv', 'family': 'tv_family', 'series_family': 'tv_family'}.get(group, '')

	def watchlist_combined(self):
		"""Fusionne uniquement l'affichage des Watchlists Films + Séries.

		Les sources restent celles du fournisseur actif (Local/Trakt/MDBList) et
		l'ajout/retrait/synchronisation n'est jamais modifié ici.
		"""
		handle = self.params_get('handle')
		name = self.params_get('name', 'Watchlist combiné')
		try: page_no = int(self.params_get('new_page', '1'))
		except: page_no = 1
		letter = self.params_get('new_letter', 'None')
		progress_group = self.params_get('progress_group', 'all')
		movie_section = self.params_get('progress_movie_catalogue_section', '')
		tv_section = self.params_get('progress_tv_catalogue_section', '')
		forced = self.params_get('watched_indicators', '')
		list_sort = self.params_get('list_sort', '') or ks.default_list_sort('watchlist')
		list_random_seed = self.params_get('list_random_seed', '')
		try:
			from modules.list_sorting import normalise_list_sort_key, apply_simple_context_sort
			sort_key = normalise_list_sort_key(list_sort)
		except:
			sort_key = str(list_sort or '').strip().lower()
		if sort_key == 'random':
			if page_no == 1:
				try: list_random_seed = str(time.time_ns())
				except: list_random_seed = '%.6f' % time.time()
			list_random_seed = ku.ensure_random_seed('watchlist_combined', page_no, list_random_seed)

		def _collect(media_type, section):
			kwargs = {
				'paginate': False,
				'list_sort': 'original',
				'list_random_seed': list_random_seed,
				'progress_group': progress_group,
				'catalogue_section': section
			}
			if forced not in ('', None): kwargs['watched_indicators'] = forced
			try:
				from caches.watched_cache import get_active_watchlist_items
				rows, _ = get_active_watchlist_items(media_type, 1, letter, **kwargs)
				return list(rows or [])
			except Exception as e:
				try: ku.logger('combined watchlist source error', '%s: %s' % (media_type, e))
				except: pass
				return []

		combined_data = []
		for row in _collect('movie', movie_section):
			item = dict(row); item['media_type'] = 'movie'; combined_data.append(item)
		for row in _collect('tvshow', tv_section):
			item = dict(row); item['media_type'] = 'tvshow'; combined_data.append(item)

		# Le tri « date de sortie » exige une date commune aux deux types. On ne
		# charge cette métadonnée que pour ce tri; les autres restent légers.
		if sort_key.startswith('date') and combined_data:
			try:
				from indexers.metadata import movie_meta, tvshow_meta
				from modules.utils import get_datetime
				user_info, current_date = ks.metadata_user_info(), get_datetime()
				for row in combined_data:
					try:
						if row.get('media_type') == 'movie': meta = movie_meta('tmdb_id', row.get('media_id'), user_info, current_date) or {}
						else: meta = tvshow_meta('tmdb_id', row.get('media_id'), user_info, current_date) or {}
						row['premiered'] = meta.get('premiered') or meta.get('aired') or ''
					except: row['premiered'] = ''
			except: pass
		try:
			combined_data = apply_simple_context_sort(
				combined_data,
				{'list_sort': sort_key, 'list_random_seed': list_random_seed},
				title_key='title', date_key='premiered', added_key='added_at', watched_key='added_at'
			)
		except Exception as e:
			try: ku.logger('combined watchlist sort error', str(e))
			except: pass

		if ks.paginate():
			try: limit = max(1, int(ks.page_limit()))
			except: limit = 20
			total_pages = max(1, (len(combined_data) + limit - 1) // limit)
			start = (page_no - 1) * limit
			page_data = combined_data[start:start + limit]
		else:
			total_pages, page_data = 1, combined_data

		movie_ids = [i.get('media_id') for i in page_data if i.get('media_type') == 'movie' and i.get('media_id')]
		tv_ids = [i.get('media_id') for i in page_data if i.get('media_type') == 'tvshow' and i.get('media_id')]
		movie_params = {'action': 'active_watchlist_movies', 'list': movie_ids, 'name': name, 'progress_group': progress_group}
		tv_params = {'action': 'active_watchlist_tvshows', 'list': tv_ids, 'name': name, 'progress_group': progress_group}
		if forced not in ('', None):
			movie_params['watched_indicators'] = forced
			tv_params['watched_indicators'] = forced
		if movie_section:
			movie_params['catalogue_section'] = movie_section
			movie_params['progress_catalogue_section'] = movie_section
		if tv_section:
			tv_params['catalogue_section'] = tv_section
			tv_params['progress_catalogue_section'] = tv_section
		movie_fav = self._progress_fav_type('movie', progress_group, movie_section)
		tv_fav = self._progress_fav_type('tvshow', progress_group, tv_section)
		if movie_fav: movie_params['fav_type'] = movie_fav
		if tv_fav: tv_params['fav_type'] = tv_fav

		movie_items, tv_items = [], []
		try:
			if movie_ids:
				from menus.movies import Movies
				movie_items = Movies(movie_params).worker()
		except Exception as e:
			try: ku.logger('combined watchlist movie worker error', str(e))
			except: pass
		try:
			if tv_ids:
				from menus.tvshows import TVShows
				tv_items = TVShows(tv_params).worker()
		except Exception as e:
			try: ku.logger('combined watchlist tv worker error', str(e))
			except: pass

		item_map = {}
		for item in movie_items:
			tmdb_id = self._progress_item_tmdb_id(item)
			if tmdb_id: item_map[('movie', tmdb_id)] = item
		for item in tv_items:
			tmdb_id = self._progress_item_tmdb_id(item)
			if tmdb_id: item_map[('tvshow', tmdb_id)] = item
		combined_items = []
		for row in page_data:
			item = item_map.get((row.get('media_type'), str(row.get('media_id') or '')))
			if item: combined_items.append(item)
		if combined_items: add_items(handle, combined_items)

		if total_pages > page_no:
			next_params = {
				'mode': 'navigator.watchlist_combined', 'name': name,
				'new_page': str(page_no + 1), 'new_letter': letter,
				'progress_group': progress_group, 'list_sort': sort_key
			}
			for key, value in (
				('progress_movie_catalogue_section', movie_section),
				('progress_tv_catalogue_section', tv_section),
				('watched_indicators', forced), ('list_random_seed', list_random_seed)
			):
				if value not in ('', None): next_params[key] = value
			add_dir(handle, next_params, ls(32799), media_path('item_next.png'))
		set_category(handle, name)
		set_sort_method(handle, 'tvshows')
		set_content(handle, 'tvshows')
		end_directory(handle, False if ku.external_browse() else None)
		set_view_mode('view.tvshows', 'tvshows')


	def recommendations_combined(self):
		from menus.viewing_recommendations import render
		render(self.params)

	def in_progress_combined(self):
		# « Combiné » reprend strictement les deux dossiers existants :
		#   - Films en cours       -> action in_progress_movies
		#   - Continuer à regarder -> action trakt_in_progress_tvshows + hide_watched_items=true
		# Il ne modifie jamais leur logique. La seule opération propre à « Combiné »
		# est de fusionner leurs résultats selon la dernière activité (last_played),
		# afin que films et séries restent réellement entremêlés chronologiquement.
		handle = self.params_get('handle')
		name = self.params_get('name', 'Vos suivis de lecture')
		try: page_no = int(self.params_get('new_page', '1'))
		except: page_no = 1
		letter = self.params_get('new_letter', 'None')
		progress_group = self.params_get('progress_group', 'all')
		movie_section = self.params_get('progress_movie_catalogue_section', '')
		tv_section = self.params_get('progress_tv_catalogue_section', '')
		list_sort = self.params_get('list_sort', '')
		list_random_seed = self.params_get('list_random_seed', '')
		forced = self.params_get('watched_indicators', '')

		def _collect_source(function, media_type, kwargs):
			try:
				rows, _ = function(media_type, 1, letter, paginate=False, **kwargs)
				# Respecter les anciens raccourcis avec saut alphabétique.
				if rows and letter != 'None' and ks.paginate():
					from modules.utils import paginate_list
					rows, _ = paginate_list(rows, 1, letter, len(rows))
				return rows or []
			except Exception as exc:
				ku.logger('combined source error', str(exc))
				return []

		movie_kwargs = {
			'list_sort': list_sort,
			'list_random_seed': list_random_seed,
			'progress_group': progress_group,
			'catalogue_section': movie_section
		}
		tv_kwargs = {
			'list_sort': list_sort,
			'list_random_seed': list_random_seed,
			'progress_group': progress_group,
			'catalogue_section': tv_section,
			'continue_watching': True
		}
		if forced not in ('', None):
			movie_kwargs['watched_indicators'] = forced
			tv_kwargs['watched_indicators'] = forced

		try:
			from caches.watched_cache import get_in_progress_movies, get_in_progress_unwatched_tvshows
			movie_data = _collect_source(get_in_progress_movies, 'movie', movie_kwargs)
			tv_data = _collect_source(get_in_progress_unwatched_tvshows, 'tvshow', tv_kwargs)
		except Exception as e:
			try: ku.logger('combined sources import error', str(e))
			except: pass
			movie_data, tv_data = [], []

		combined_data = []
		for row in movie_data:
			item = dict(row); item['media_type'] = 'movie'; combined_data.append(item)
		for row in tv_data:
			item = dict(row); item['media_type'] = 'tvshow'; combined_data.append(item)
		combined_data.sort(key=lambda x: x.get('last_played') or '', reverse=True)

		if ks.paginate():
			limit = ks.page_limit()
			try: limit = max(1, int(limit))
			except: limit = 20
			total_pages = max(1, (len(combined_data) + limit - 1) // limit)
			start = (page_no - 1) * limit
			page_data = combined_data[start:start + limit]
		else:
			total_pages = 1
			page_data = combined_data

		movie_ids = [i.get('media_id') for i in page_data if i.get('media_type') == 'movie' and i.get('media_id')]
		tv_ids = [i.get('media_id') for i in page_data if i.get('media_type') == 'tvshow' and i.get('media_id')]
		movie_params = {'action': 'in_progress_movies', 'list': movie_ids, 'name': name, 'progress_group': progress_group}
		tv_params = {'action': 'trakt_in_progress_tvshows', 'list': tv_ids, 'name': name, 'progress_group': progress_group, 'hide_watched_items': 'true'}
		if forced not in ('', None):
			movie_params['watched_indicators'] = forced
			tv_params['watched_indicators'] = forced
		if movie_section:
			movie_params['catalogue_section'] = movie_section
			movie_params['progress_catalogue_section'] = movie_section
		if tv_section:
			tv_params['catalogue_section'] = tv_section
			tv_params['progress_catalogue_section'] = tv_section
		movie_fav = self._progress_fav_type('movie', progress_group, movie_section)
		tv_fav = self._progress_fav_type('tvshow', progress_group, tv_section)
		if movie_fav: movie_params['fav_type'] = movie_fav
		if tv_fav: tv_params['fav_type'] = tv_fav

		movie_items, tv_items = [], []
		try:
			if movie_ids:
				from menus.movies import Movies
				movie_items = Movies(movie_params).worker()
		except Exception as e:
			try: ku.logger('combined movie worker error', str(e))
			except: pass
		try:
			if tv_ids:
				from menus.tvshows import TVShows
				tv_items = TVShows(tv_params).worker()
		except Exception as e:
			try: ku.logger('combined tv worker error', str(e))
			except: pass

		# Les workers Films/Séries construisent les ListItems comme dans leurs dossiers
		# d'origine. On ne fait ensuite que les remettre dans l'ordre de page_data.
		item_map = {}
		for item in movie_items:
			tmdb_id = self._progress_item_tmdb_id(item)
			if tmdb_id: item_map[('movie', tmdb_id)] = item
		for item in tv_items:
			tmdb_id = self._progress_item_tmdb_id(item)
			if tmdb_id: item_map[('tvshow', tmdb_id)] = item
		combined_items = []
		for row in page_data:
			item = item_map.get((row.get('media_type'), str(row.get('media_id') or '')))
			if item: combined_items.append(item)
		if combined_items: add_items(handle, combined_items)

		if total_pages > page_no:
			next_params = {
				'mode': 'navigator.in_progress_combined', 'name': name,
				'new_page': str(page_no + 1), 'new_letter': letter,
				'progress_group': progress_group
			}
			for key, value in (
				('progress_movie_catalogue_section', movie_section),
				('progress_tv_catalogue_section', tv_section),
				('watched_indicators', forced),
				('list_sort', list_sort), ('list_random_seed', list_random_seed)
			):
				if value not in ('', None): next_params[key] = value
			add_dir(handle, next_params, ls(32799), media_path('item_next.png'))
		set_category(handle, ls(name))
		set_sort_method(handle, 'tvshows')
		set_content(handle, 'tvshows')
		end_directory(handle, False if ku.external_browse() else None)
		set_view_mode('view.tvshows', 'tvshows')

	def favourites(self):
		# Racine Favoris : dossiers directs, sans cascade de sous-dossiers thématiques.
		fav_str = 'Favoris (alkoFlix)'
		clear_fav_str = 'Vider les favoris'
		n_ins, c_n_ins = _in_str % (fav_str.upper(), ''), _in_str % (ls(32524).upper(), '')
		has_any = False
		has_any = self._fav_add_if(('movie', 'movie_family', 'movie_animation', 'movie_documentary', 'movie_tv_movie', 'movie_concert', 'movie_spectacle', 'movie_qc'), {'mode': 'build_movie_list', 'action': 'favourites_movies_all', 'name': 'Favoris (Films)', 'fav_type': 'movie'}, 'favourites.png', n_ins) or has_any
		has_any = self._fav_add_if(('tvshow', 'tv_family', 'tv_animation', 'tv_documentary', 'tv_reality', 'tv_talkshow', 'tv_news', 'tv_qc', 'tv_replay'), {'mode': 'build_tvshow_list', 'action': 'favourites_tvshows_all', 'name': 'Favoris (Séries)', 'fav_type': 'tvshow'}, 'favourites.png', n_ins) or has_any
		has_any = self._fav_add_if(('season', 'season_family', 'season_animation', 'season_documentary', 'season_qc', 'season_replay'), {'mode': 'build_season_list', 'action': 'favourites_seasons_all', 'name': 'Favoris (Saisons)', 'parent_fav_type': 'tvshow'}, 'favourites.png', n_ins) or has_any
		has_any = self._fav_add_if(('episode', 'episode_family', 'episode_animation', 'episode_documentary', 'episode_qc', 'episode_replay'), {'mode': 'build_season_list', 'action': 'favourites_episodes_all', 'name': 'Favoris (Épisodes)', 'parent_fav_type': 'tvshow'}, 'favourites.png', n_ins) or has_any
		has_any = self._fav_add_if(('anime_movie', 'anime_tv', 'anime_season', 'anime_episode'), {'mode': 'navigator.favourites_anime', 'name': 'Animés japonais'}, 'favourites.png', n_ins) or has_any
		has_any = self._fav_add_if(COLLECTION_FAVOURITE_TYPES, {'mode': 'catalogue.sagas_favourites', 'name': 'Sagas'}, 'favourites.png', n_ins) or has_any
		has_any = self._fav_add_if(('person',), {'mode': 'people.favourites', 'name': 'Personnes'}, 'favourites.png', n_ins) or has_any
		has_any = self._fav_add_if(('list',), {'mode': 'navigator.favourites_lists', 'name': 'Listes'}, 'favourites.png', n_ins) or has_any
		if has_any and not ku.external_browse():
			self._add_item({'mode': 'favourites_choice', 'cache': 'clear_favourites', 'fav_group': 'all', 'name': clear_fav_str}, 'broom-ball.png', c_n_ins, False)
		self._end_directory()


	def _custom_favourites_movie_items(self, folder_id, folder_name):
		items = []
		try:
			fav_type = custom_favourite_type(folder_id, 'movie')
			media_ids = [i.get('tmdb_id') for i in favourites_cache.get_favourites(fav_type) or [] if i.get('tmdb_id')]
			if media_ids:
				from menus.movies import Movies
				menu = Movies({'action': 'favourites_custom_movies', 'id_type': 'tmdb_id', 'fav_type': fav_type, 'name': folder_name})
				menu.list = media_ids
				items.extend(menu.worker() or [])
		except Exception as e:
			ku.logger('custom favourites movies error', '%s: %s' % (type(e).__name__, e))
		return items

	def _custom_favourites_tv_items(self, folder_id, folder_name):
		items = []
		try:
			fav_type = custom_favourite_type(folder_id, 'tvshow')
			media_ids = [i.get('tmdb_id') for i in favourites_cache.get_favourites(fav_type) or [] if i.get('tmdb_id')]
			if media_ids:
				from menus.tvshows import TVShows
				menu = TVShows({'action': 'favourites_custom_tvshows', 'id_type': 'tmdb_id', 'fav_type': fav_type, 'name': folder_name})
				menu.list = media_ids
				items.extend(menu.worker() or [])
		except Exception as e:
			ku.logger('custom favourites tv error', '%s: %s' % (type(e).__name__, e))
		return items

	def _custom_favourites_season_episode_items(self, folder_id, folder_name):
		items = []
		try:
			from menus.seasons import Seasons
			menu = Seasons({'action': 'favourites_custom', 'name': folder_name})
			season_type = custom_favourite_type(folder_id, 'season')
			episode_type = custom_favourite_type(folder_id, 'episode')
			items.extend(menu.build_favourite_seasons(season_type) or [])
			items.extend(menu.build_favourite_episodes(episode_type) or [])
		except Exception as e:
			ku.logger('custom favourites season episode error', '%s: %s' % (type(e).__name__, e))
		return items

	def _custom_favourites_collection_items(self, folder_id):
		items = []
		try:
			from indexers import tmdb_api
			image_resolution = ks.get_resolution()
			fav_type = custom_favourite_type(folder_id, 'collection')
			for favourite in favourites_cache.get_favourites(fav_type) or []:
				collection_id = favourite.get('tmdb_id')
				if not collection_id: continue
				name = favourite.get('title') or 'Saga'
				poster, fanart, landscape, plot = media_path('sets.png'), media_path('transparent.png'), '', ''
				try:
					data = tmdb_api.tmdb_movies_collection(collection_id) or {}
					name = data.get('name') or name
					plot = data.get('overview') or ''
					if data.get('poster_path'): poster = tmdb_api.tmdb_image_base % (image_resolution.get('poster', 'w780'), data.get('poster_path'))
					if data.get('neutral_backdrop_path'): fanart = tmdb_api.tmdb_image_base % (image_resolution.get('fanart', 'w1280'), data.get('neutral_backdrop_path'))
					landscape_path = data.get('landscape_backdrop_path') or data.get('backdrop_path')
					if landscape_path: landscape = tmdb_api.tmdb_image_base % (image_resolution.get('fanart', 'w1280'), landscape_path)
				except Exception: pass
				url = build_url({'mode': 'build_movie_list', 'action': 'tmdb_movies_collection', 'collection_id': collection_id, 'name': name, 'fav_type': fav_type})
				listitem = make_listitem()
				listitem.setLabel(name)
				try: ku.set_listitem_video_info(listitem, {'plot': plot, 'mediatype': 'set', 'title': name})
				except: pass
				from modules import custom_art
				listitem.setArt(custom_art.apply_art({'icon': poster, 'poster': poster, 'thumb': landscape or poster, 'fanart': fanart, 'landscape': landscape or poster, 'banner': poster}, 'collection', collection_id))
				try:
					context = [('Options (alkoFlix)', 'RunPlugin(%s)' % build_url({'mode': 'options_menu_choice', 'content': 'collection', 'tmdb_id': collection_id, 'is_widget': ku.external_browse()}))]
					if ks.context_favourites_enabled():
						context.append((favourites_context_label(fav_type, collection_id), 'RunPlugin(%s)' % build_url({'mode': 'favourites_choice', 'media_type': 'collection', 'fav_type': fav_type, 'tmdb_id': collection_id, 'title': name})))
					listitem.addContextMenuItems(context, replaceItems=False)
				except: pass
				items.append((url, listitem, True))
		except Exception as e:
			ku.logger('custom favourites collections error', '%s: %s' % (type(e).__name__, e))
		return items

	def _custom_favourites_people_items(self, folder_id):
		items = []
		try:
			from indexers.tmdb_api import tmdb_people_full_info, tmdb_image_base
			fav_type = custom_favourite_type(folder_id, 'person')
			poster_empty = media_path('people.png')
			for favourite in favourites_cache.get_favourites(fav_type) or []:
				person_id = favourite.get('tmdb_id')
				if not person_id: continue
				name = favourite.get('title') or 'Personne'
				try: person = tmdb_people_full_info(person_id) or {}
				except Exception: person = {}
				name = person.get('name') or name
				profile = person.get('profile_path') or ''
				poster = tmdb_image_base % ('w185', profile) if profile else poster_empty
				image = tmdb_image_base % ('h632', profile) if profile else poster_empty
				url = build_url({'mode': 'person_data_dialog', 'actor_name': name, 'actor_id': person_id, 'actor_image': image})
				listitem = make_listitem()
				listitem.setLabel(name)
				listitem.setArt({'icon': poster, 'poster': poster, 'thumb': poster, 'fanart': self.params_get('fanart'), 'banner': poster})
				try:
					listitem.addContextMenuItems([(favourites_context_label(fav_type, person_id), 'RunPlugin(%s)' % build_url({'mode': 'favourites_choice', 'media_type': 'person', 'fav_type': fav_type, 'tmdb_id': person_id, 'title': name}))], replaceItems=False)
				except: pass
				items.append((url, listitem, False))
		except Exception as e:
			ku.logger('custom favourites people error', '%s: %s' % (type(e).__name__, e))
		return items

	def _custom_favourites_list_items(self, folder_id):
		items = []
		try:
			fav_type = custom_favourite_type(folder_id, 'list')
			icon = media_path('favourites.png')
			for fav in favourites_cache.get_favourites(fav_type) or []:
				try: payload = json.loads(fav.get('tmdb_id') or '{}')
				except Exception: payload = {}
				mode = payload.get('mode')
				if mode not in ('build_trakt_list', 'build_tmdb_list', 'build_mdb_list'): continue
				name = fav.get('title') or 'Liste'
				url_params = {'mode': mode, 'name': name}
				for key in ('user', 'slug', 'list_id', 'list_type', 'media_filter'):
					value = payload.get(key)
					if value not in ('', None): url_params[key] = value
				url = build_url(url_params)
				listitem = make_listitem()
				listitem.setLabel(name)
				listitem.setArt({'icon': icon, 'poster': icon, 'thumb': icon, 'fanart': self.params_get('fanart'), 'banner': icon, 'landscape': icon})
				try:
					fav_params = dict(url_params)
					fav_params['target_mode'] = fav_params.get('mode')
					fav_params.update({'mode': 'favourites_choice', 'media_type': 'list', 'fav_type': fav_type, 'list_service': payload.get('service', ''), 'title': name, 'name': name})
					cm = ku.menu_editor_context(url_params, name, icon, True)
					cm.append(('Favoris (alkoFlix)', 'RunPlugin(%s)' % build_url(fav_params)))
					listitem.addContextMenuItems(cm, replaceItems=False)
				except Exception: pass
				items.append((url, listitem, True))
		except Exception as e:
			ku.logger('custom favourites lists error', '%s: %s' % (type(e).__name__, e))
		return items

	def favourites_custom(self):
		folder_id = self.params_get('folder_id')
		folder_name = get_custom_folder_name(folder_id, self.params_get('name', 'Dossier personnalisé'))
		n_ins = _in_str % (folder_name.upper(), '')
		items = []
		items.extend(self._custom_favourites_movie_items(folder_id, folder_name))
		items.extend(self._custom_favourites_tv_items(folder_id, folder_name))
		items.extend(self._custom_favourites_season_episode_items(folder_id, folder_name))
		items.extend(self._custom_favourites_collection_items(folder_id))
		items.extend(self._custom_favourites_people_items(folder_id))
		items.extend(self._custom_favourites_list_items(folder_id))
		if items:
			page_items, total_pages, current_page = paginate_directory_items(items, self.params)
			add_items(self.params_get('handle'), page_items)
			if total_pages > current_page:
				add_dir(self.params_get('handle'), next_page_params(self.params, current_page), ls(32799))
			if not ku.external_browse():
				self._add_item({'mode': 'favourites_choice', 'cache': 'clear_favourites', 'fav_group': 'custom', 'fav_types': '|'.join(custom_favourite_types(folder_id)), 'name': 'Vider ce dossier'}, 'broom-ball.png', n_ins, False)
		self._end_directory()

	def favourites_lists(self):
		# Favoris de listes : un seul dossier racine, peu importe le service.
		try:
			from caches.favourites_cache import favourites_cache
			items = favourites_cache.get_favourites(self.params_get('fav_type', 'list')) or []
		except Exception:
			items = []
		n_ins = _in_str % ('LISTES', '')
		rendered_items = []
		for fav in items:
			try:
				payload = json.loads(fav.get('tmdb_id') or '{}')
			except Exception:
				payload = {}
			mode = payload.get('mode')
			if mode not in ('build_trakt_list', 'build_tmdb_list', 'build_mdb_list'):
				continue
			name = fav.get('title') or 'Liste'
			url_params = {'mode': mode, 'name': name}
			for key in ('user', 'slug', 'list_id', 'list_type', 'media_filter'):
				value = payload.get(key)
				if value not in ('', None): url_params[key] = value
			icon = media_path('favourites.png')
			url_params['iconImage'] = icon
			url = build_url(url_params)
			listitem = make_listitem()
			listitem.setLabel(name)
			listitem.setArt({'icon': icon, 'poster': icon, 'thumb': icon, 'fanart': self.params_get('fanart'), 'banner': icon, 'landscape': icon})
			try:
				fav_params = dict(url_params)
				fav_params['target_mode'] = fav_params.get('mode')
				fav_params.update({'mode': 'favourites_choice', 'media_type': 'list', 'fav_type': 'list', 'list_service': payload.get('service', ''), 'title': name, 'name': name})
				cm = ku.menu_editor_context(url_params, name, icon, True)
				cm.append(('Favoris (alkoFlix)', 'RunPlugin(%s)' % build_url(fav_params)))
				listitem.addContextMenuItems(cm, replaceItems=False)
			except Exception:
				pass
			rendered_items.append((url, listitem, True))
		page_items, total_pages, current_page = paginate_directory_items(rendered_items, self.params)
		if page_items: add_items(self.params_get('handle'), page_items)
		if total_pages > current_page:
			add_dir(self.params_get('handle'), next_page_params(self.params, current_page), ls(32799))
		self._end_directory()

	def favourites_series(self):
		# Conservé pour le menu racine Séries, qui garde ses sous-dossiers propres.
		fav_str = ls(32453)
		n_ins = _in_str % (fav_str.upper(), '')
		group = self.params_get('fav_group', 'root')
		mapping = {
			'root': ('favourites_tvshows', 'favourites_seasons', 'favourites_episodes', 'tvshow', 'season', 'episode', 'series_root'),
			'family': ('favourites_tv_family', 'favourites_seasons_family', 'favourites_episodes_family', 'tv_family', 'season_family', 'episode_family', 'series_family'),
			'animation': ('favourites_tv_animation', 'favourites_seasons_animation', 'favourites_episodes_animation', 'tv_animation', 'season_animation', 'episode_animation', 'series_animation'),
			'anime': ('favourites_anime_tv', 'favourites_anime_seasons', 'favourites_anime_episodes', 'anime_tv', 'anime_season', 'anime_episode', 'series_anime'),
			'documentary': ('favourites_tv_documentary', 'favourites_seasons_documentary', 'favourites_episodes_documentary', 'tv_documentary', 'season_documentary', 'episode_documentary', 'series_documentary'),
			'qc': ('favourites_tv_qc', 'favourites_seasons_qc', 'favourites_episodes_qc', 'tv_qc', 'season_qc', 'episode_qc', 'series_qc'),
			'replay': ('favourites_tv_replay', 'favourites_seasons_replay', 'favourites_episodes_replay', 'tv_replay', 'season_replay', 'episode_replay', 'series_replay')
		}
		tv_action, season_action, episode_action, tv_fav_type, season_fav_type, episode_fav_type, clear_group = mapping.get(group, mapping['root'])
		has_any = False
		# Le dossier Séries reste visible même vide, comme en navigation dédiée.
		section = self.params_get('catalogue_section', '')
		scope = {'catalogue_section': section} if section else {}
		self._add_item({'mode': 'build_tvshow_list', 'action': tv_action, 'name': 'Séries', 'fav_type': tv_fav_type, **scope}, 'favourites.png', n_ins)
		has_any = True
		has_any = self._fav_add_if((season_fav_type,), {'mode': 'build_season_list', 'action': season_action, 'name': 'Saisons', 'parent_fav_type': tv_fav_type, **scope}, 'favourites.png', n_ins) or has_any
		has_any = self._fav_add_if((episode_fav_type,), {'mode': 'build_season_list', 'action': episode_action, 'name': 'Épisodes', 'parent_fav_type': tv_fav_type, **scope}, 'favourites.png', n_ins) or has_any
		self._end_directory()

	def _favourites_contextual(self, movie_action, movie_type, tv_action, season_action, episode_action, tv_type, season_type, episode_type, include_sagas=False, saga_fav_type='collection', saga_type=''):
		# Favoris contextuels : tout est listé directement dans le dossier Favoris du menu.
		# Les paramètres de contexte sont volontairement répétés dans les URL : ils
		# empêchent Kodi de retomber sur les favoris globaux quand une entrée provient
		# d'un ancien cache navigateur.
		fav_str = ls(32453)
		n_ins = _in_str % (fav_str.upper(), '')
		has_any = False
		movie_params = {'mode': 'build_movie_list', 'action': movie_action, 'name': 'Favoris (Films)', 'fav_type': movie_type}
		tv_params = {'mode': 'build_tvshow_list', 'action': tv_action, 'name': 'Favoris (Séries)', 'fav_type': tv_type}
		season_params = {'mode': 'build_season_list', 'action': season_action, 'name': 'Favoris (Saisons)', 'parent_fav_type': tv_type}
		episode_params = {'mode': 'build_season_list', 'action': episode_action, 'name': 'Favoris (Épisodes)', 'parent_fav_type': tv_type}
		if movie_type == 'movie_family': movie_params['family_type'] = 'movie_family'
		if tv_type == 'tv_family':
			tv_params['family_type'] = 'series_family'
			tv_params['fav_group'] = 'series_family'
			season_params['parent_fav_type'] = 'tv_family'
			season_params['fav_group'] = 'series_family'
			episode_params['parent_fav_type'] = 'tv_family'
			episode_params['fav_group'] = 'series_family'
		# Les deux sous-dossiers principaux doivent rester visibles dans le dossier
		# Favoris du menu dédié, même s'ils sont vides. C'est le comportement attendu
		# par les utilisateurs et cela rend immédiatement visible où ajouter/transférer.
		self._add_item(movie_params, 'favourites.png', n_ins)
		self._add_item(tv_params, 'favourites.png', n_ins)
		has_any = True
		has_any = self._fav_add_if((season_type,), season_params, 'favourites.png', n_ins) or has_any
		has_any = self._fav_add_if((episode_type,), episode_params, 'favourites.png', n_ins) or has_any
		if include_sagas:
			has_any = self._fav_add_if((saga_fav_type,), {'mode': 'catalogue.sagas_favourites', 'name': 'Favoris (Sagas)', 'fav_type': saga_fav_type, 'saga_type': saga_type}, 'favourites.png', n_ins) or has_any
		self._end_directory()

	def favourites_family(self):
		self._favourites_contextual('favourites_movie_family', 'movie_family', 'favourites_tv_family', 'favourites_seasons_family', 'favourites_episodes_family', 'tv_family', 'season_family', 'episode_family', True, 'collection_family', 'family')

	def favourites_animation(self):
		self._favourites_contextual('favourites_movie_animation', 'movie_animation', 'favourites_tv_animation', 'favourites_seasons_animation', 'favourites_episodes_animation', 'tv_animation', 'season_animation', 'episode_animation', True, 'collection_animation', 'animation')

	def favourites_anime(self):
		self._favourites_contextual('favourites_anime_movie', 'anime_movie', 'favourites_anime_tv', 'favourites_anime_seasons', 'favourites_anime_episodes', 'anime_tv', 'anime_season', 'anime_episode', True, 'collection_anime', 'anime')

	def favourites_documentary(self):
		self._favourites_contextual('favourites_movie_documentary', 'movie_documentary', 'favourites_tv_documentary', 'favourites_seasons_documentary', 'favourites_episodes_documentary', 'tv_documentary', 'season_documentary', 'episode_documentary')

	def favourites_concerts(self):
		fav_str = ls(32453)
		n_ins = _in_str % (fav_str.upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'favourites_movie_concerts', 'name': 'Favoris Concerts', 'fav_type': 'movie_concert'}, 'favourites.png', n_ins)
		self._end_directory()

	def favourites_spectacles(self):
		fav_str = ls(32453)
		n_ins = _in_str % (fav_str.upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'favourites_movie_spectacles', 'name': 'Favoris Spectacles', 'fav_type': 'movie_spectacle'}, 'favourites.png', n_ins)
		self._end_directory()

	def favourites_qc(self):
		fav_str = ls(32453)
		n_ins = _in_str % (fav_str.upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'favourites_movie_qc', 'name': 'Films QC', 'fav_type': 'movie_qc'}, 'favourites.png', n_ins)
		self._add_item({'mode': 'navigator.favourites_series', 'name': 'Séries QC', 'fav_group': 'qc'}, 'favourites.png', n_ins)
		self._end_directory()

	def _my_content_statuses(self):
		trakt_status = ku.get_setting('trakt_user') not in ('', None)
		tmdb_status = ku.get_setting('tmdb.account_id') not in ('', None)
		mdblist_status = ku.get_setting('mdblist.access_token') not in ('', None) or ku.get_setting('mdblist.token') not in ('', None)
		return trakt_status, tmdb_status, mdblist_status

	def my_content(self):
		trakt_status, tmdb_status, mdblist_status = self._my_content_statuses()
		active_services = []
		if trakt_status: active_services.append(('navigator.my_content_trakt', 'Trakt', 'trakt.png'))
		if mdblist_status: active_services.append(('navigator.my_content_mdblist', 'MDBList', 'mdblist.png'))
		if tmdb_status: active_services.append(('navigator.my_content_tmdb', 'TMDb', 'tmdb_small.png'))

		if len(active_services) > 1:
			n_ins = _in_str % ('SERVICE(S)', '')
			for mode, name, icon in active_services:
				self._add_item({'mode': mode, 'name': name, 'exclude_external': 'true'}, icon, n_ins)
			self._end_directory()
			return

		if trakt_status: self._add_my_content_trakt()
		elif mdblist_status: self._add_my_content_mdblist()
		elif tmdb_status: self._add_my_content_tmdb()
		else: self._add_my_content_trakt(include_personal=False)
		self._end_directory()

	def my_content_trakt(self):
		self._add_my_content_trakt()
		self._end_directory()

	def my_content_mdblist(self):
		self._add_my_content_mdblist()
		self._end_directory()

	def my_content_tmdb(self):
		self._add_my_content_tmdb()
		self._end_directory()

	def _add_my_content_trakt(self, include_personal=True):
		trakt_str, coll_str, wlist_str, fav_str, ls_str = ls(32037), ls(32499), ls(32500), ls(32453), ls(32501)
		t_n_ins = _in_str % (trakt_str.upper(), '')
		ai_str, cal_str, drp_str = ls(32494), ls(33277), ls(33149)
		if include_personal:
			# Racine Trakt : fonctions de compte, calendrier et dossier de suivi.
			# Le calendrier reste volontairement au premier niveau ; seuls les éléments
			# de progression/historique sont regroupés dans « Historique de visionnage ».
			self._add_item({'mode': 'navigator.trakt_watchlists' , 'name': wlist_str}, 'thumbtack.png', t_n_ins)
			self._add_item({'mode': 'navigator.trakt_favorites'  , 'name': fav_str  }, 'favourites.png', t_n_ins)
			self._add_item({'mode': 'navigator.trakt_collections', 'name': coll_str }, 'database.png', t_n_ins)
			self._add_item({'mode': 'navigator.trakt_lists'      , 'name': ls_str   }, 'trakt.png', t_n_ins)
			self._add_item({'mode': 'navigator.trakt_recommendations', 'name': 'Recommandations'}, 'announce.png', t_n_ins)
			self._add_item({'mode': 'build_my_calendar', 'account_calendar': 'true', 'name': cal_str}, 'calendar.png', t_n_ins)
			self._add_item({'mode': 'navigator.trakt_watch_history', 'name': 'Historique de visionnage'}, 'recent.png', t_n_ins)
			self._add_item({'mode': 'trakt.trakt_account_info'   , 'name': ai_str   }, 'information.png', t_n_ins, False)
		else:
			# Sans compte Trakt connecté, on garde l'accès public aux listes Trakt.
			self._add_item({'mode': 'navigator.trakt_lists', 'name': ls_str}, 'trakt.png', t_n_ins)

	def _add_my_content_mdblist(self):
		# Même architecture que Trakt : fonctions de compte à la racine, puis
		# les listes et le suivi regroupés dans leurs propres dossiers.
		coll_str, wlist_str, fav_str, lists_str = ls(32499), ls(32500), ls(32453), ls(32501)
		ai_str = ls(32494)
		m_n_ins = _in_str % ('MDBList'.upper(), '')
		self._add_item({'mode': 'navigator.mdblist_watchlists' , 'name': wlist_str}, 'thumbtack.png', m_n_ins)
		self._add_item({'mode': 'navigator.mdblist_favorites'  , 'name': fav_str  }, 'favourites.png', m_n_ins)
		self._add_item({'mode': 'navigator.mdblist_collections', 'name': coll_str }, 'database.png', m_n_ins)
		self._add_item({'mode': 'navigator.mdblist_lists'      , 'name': lists_str}, 'mdblist.png', m_n_ins)
		self._add_item({'mode': 'build_mdbl_calendar', 'account_calendar': 'true', 'watched_indicators': '2', 'name': ls(33277)}, 'calendar.png', m_n_ins)
		self._add_item({'mode': 'navigator.mdblist_watch_history', 'name': 'Historique de visionnage'}, 'recent.png', m_n_ins)
		self._add_item({'mode': 'mdblist.mdbl_account_info', 'name': ai_str}, 'information.png', m_n_ins, False)


	def connected_lists(self):
		media_type = self.params_get('menu_type', 'movie')
		media_label = mov_str if media_type == 'movie' else tv_str
		list_ins = _in_str % (('%s - %s' % (ls(32501), media_label)).upper(), '')
		trakt_status, tmdb_status, mdblist_status = self._my_content_statuses()
		active_services = []
		if trakt_status: active_services.append(('navigator.connected_lists_trakt', 'Trakt', 'trakt.png'))
		if mdblist_status: active_services.append(('navigator.connected_lists_mdblist', 'MDBList', 'mdblist.png'))
		if tmdb_status: active_services.append(('navigator.connected_lists_tmdb', 'TMDb', 'tmdb_small.png'))

		# Films > Listes et Séries > Listes suivent la même logique que le menu Listes racine :
		# un seul service connecté = arborescence dépliée directement; plusieurs services = dossiers par service.
		if len(active_services) == 1:
			mode = active_services[0][0]
			if mode == 'navigator.connected_lists_trakt': return self.connected_lists_trakt()
			if mode == 'navigator.connected_lists_mdblist': return self.connected_lists_mdblist()
			if mode == 'navigator.connected_lists_tmdb': return self.connected_lists_tmdb()

		if len(active_services) > 1:
			for mode, name, icon in active_services:
				self._add_item({'mode': mode, 'menu_type': media_type, 'name': name, 'exclude_external': 'true'}, icon, list_ins)
		else:
			self._add_item({'mode': 'open_settings', 'query': '4.0', 'exclude_external': 'true', 'name': 'Aucun service de listes connecté'}, 'information.png', list_ins, False)
		self._end_directory()

	def _media_list_mode_action(self, action):
		media_type = self.params_get('menu_type', 'movie')
		return ('build_movie_list', action, mov_str) if media_type == 'movie' else ('build_tvshow_list', action, tv_str)

	def connected_lists_trakt(self):
		media_type = self.params_get('menu_type', 'movie')
		mode, _, media_label = self._media_list_mode_action('')
		n_ins = _in_str % (('TRAKT - %s' % media_label).upper(), '')
		self._add_item({'mode': mode, 'action': 'trakt_watchlist', 'name': ls(32500)}, 'thumbtack.png', n_ins)
		self._add_item({'mode': mode, 'action': 'trakt_favorites', 'name': ls(32453)}, 'favourites.png', n_ins)
		self._add_item({'mode': mode, 'action': 'trakt_collection', 'name': ls(32499)}, 'sets.png', n_ins)
		self._add_item({'mode': 'build_trakt_list.get_trakt_lists', 'list_type': 'my_lists', 'media_filter': media_type, 'name': ls(32454)}, 'user.png', n_ins)
		self._add_item({'mode': 'build_trakt_list.get_trakt_lists', 'list_type': 'liked_lists', 'media_filter': media_type, 'name': ls(32502)}, 'favourites.png', n_ins)
		self._add_item({'mode': 'build_trakt_list.get_trakt_trending_popular_lists', 'list_type': 'trending', 'media_filter': media_type, 'name': 'Listes tendances'}, 'rocket.png', n_ins)
		self._add_item({'mode': 'build_trakt_list.get_trakt_trending_popular_lists', 'list_type': 'popular', 'media_filter': media_type, 'name': 'Listes populaires'}, 'popular.png', n_ins)
		self._add_item({'mode': 'build_trakt_list.search_trakt_lists', 'media_filter': media_type, 'name': 'Recherche de listes'}, 'search.png', n_ins)
		self._end_directory()

	def connected_lists_mdblist(self):
		media_type = self.params_get('menu_type', 'movie')
		mode, _, media_label = self._media_list_mode_action('')
		n_ins = _in_str % (('MDBLIST - %s' % media_label).upper(), '')
		self._add_item({'mode': mode, 'action': 'mdblist_watchlist', 'name': ls(32500)}, 'thumbtack.png', n_ins)
		self._add_item({'mode': mode, 'action': 'mdblist_favorites', 'name': ls(32453)}, 'favourites.png', n_ins)
		self._add_item({'mode': mode, 'action': 'mdblist_collection', 'name': ls(32499)}, 'sets.png', n_ins)
		self._add_item({'mode': 'build_mdb_list.get_mdbl_lists', 'list_type': 'my_lists', 'media_filter': media_type, 'name': ls(32454)}, 'mdblist.png', n_ins)
		self._add_item({'mode': 'build_mdb_list.get_mdbl_lists', 'list_type': 'liked_lists', 'media_filter': media_type, 'name': ls(32502)}, 'favourites.png', n_ins)
		self._add_item({'mode': 'build_mdb_list.get_mdbl_toplists', 'media_filter': media_type, 'name': 'Listes populaires'}, 'popular.png', n_ins)
		self._add_item({'mode': 'build_mdb_list.search_mdbl_lists', 'media_filter': media_type, 'name': 'Recherche de listes'}, 'search.png', n_ins)
		self._end_directory()

	def connected_lists_tmdb(self):
		media_type = self.params_get('menu_type', 'movie')
		mode, _, media_label = self._media_list_mode_action('')
		n_ins = _in_str % (('TMDB - %s' % media_label).upper(), '')
		self._add_item({'mode': mode, 'action': 'tmdb_watchlist', 'name': ls(32500)}, 'thumbtack.png', n_ins)
		self._add_item({'mode': mode, 'action': 'tmdb_favorite', 'name': ls(32453)}, 'favourites.png', n_ins)
		self._add_item({'mode': mode, 'action': 'tmdb_recommendations', 'name': ls(32503)}, 'announce.png', n_ins)
		self._add_item({'mode': 'build_tmdb_list.get_tmdb_lists', 'media_filter': media_type, 'name': ls(32454)}, 'user.png', n_ins)
		self._end_directory()

	def mdblist_watchlists(self):
		wlist_str = ls(32500)
		n_ins = _in_str % (('MDBList %s' % wlist_str).upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'mdblist_watchlist', 'name': mov_str}, 'thumbtack.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'mdblist_watchlist', 'name': tv_str}, 'thumbtack.png', n_ins)
		self._end_directory()

	def mdblist_favorites(self):
		fav_str = ls(32453)
		n_ins = _in_str % (('MDBList %s' % fav_str).upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'mdblist_favorites', 'name': mov_str}, 'favourites.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'mdblist_favorites', 'name': tv_str}, 'favourites.png', n_ins)
		self._end_directory()

	def mdblist_collections(self):
		coll_str = ls(32499)
		n_ins = _in_str % (('MDBList %s' % coll_str).upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'mdblist_collection', 'name': mov_str}, 'sets.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'mdblist_collection', 'name': tv_str}, 'sets.png', n_ins)
		self._end_directory()

	def mdblist_lists(self):
		# MDBList ne possède pas l'équivalent natif des recommandations Trakt ;
		# on regroupe uniquement les fonctions de listes réellement disponibles.
		n_ins = _in_str % ('MDBLIST'.upper(), '')
		self._add_item({'mode': 'build_mdb_list.get_mdbl_lists', 'list_type': 'my_lists', 'name': 'Mes listes'}, 'user.png', n_ins)
		self._add_item({'mode': 'build_mdb_list.get_mdbl_lists', 'list_type': 'liked_lists', 'name': 'Listes aimées'}, 'favourites.png', n_ins)
		self._add_item({'mode': 'build_mdb_list.get_mdbl_toplists', 'name': 'Listes populaires'}, 'popular.png', n_ins)
		self._add_item({'mode': 'build_mdb_list.search_mdbl_lists', 'name': 'Recherche de listes'}, 'search.png', n_ins)
		self._end_directory()

	def mdblist_watch_history(self):
		n_ins = _in_str % ('HISTORIQUE DE VISIONNAGE', '')
		self._add_item({'mode': 'navigator.mdblist_watch_history_movies', 'name': mov_str}, 'film.png', n_ins)
		self._add_item({'mode': 'navigator.mdblist_watch_history_tvshows', 'name': tv_str}, 'tv.png', n_ins)
		self._end_directory()

	def mdblist_watch_history_movies(self):
		n_ins = _in_str % (('MDBLIST - %s' % mov_str).upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'in_progress_movies', 'watched_indicators': '2', 'name': 'Films en cours'}, 'player.png', n_ins)
		self._add_item({'mode': 'build_movie_list', 'action': 'watched_movies', 'watched_indicators': '2', 'name': 'Films vus récemment'}, 'recent.png', n_ins)
		self._end_directory()

	def mdblist_watch_history_tvshows(self):
		n_ins = _in_str % (('MDBLIST - %s' % tv_str).upper(), '')
		self._add_item({'mode': 'build_tvshow_list', 'action': 'trakt_in_progress_tvshows', 'watched_indicators': '2', 'hide_watched_items': 'true', 'name': 'Continuer à regarder'}, 'watched.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'trakt_in_progress_tvshows', 'watched_indicators': '2', 'name': 'Séries vues récemment'}, 'recent.png', n_ins)
		self._add_item({'mode': 'build_in_progress_episode', 'watched_indicators': '2', 'name': 'Épisodes en cours'}, 'player.png', n_ins)
		self._add_item({'mode': 'build_next_episode', 'watched_indicators': '2', 'name': ls(32483)}, 'telecommande.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'mdblist_droplist', 'watched_indicators': '2', 'name': ls(33149)}, 'eye-slash.png', n_ins)
		self._end_directory()

	def _add_my_content_tmdb(self):
		# Même principe de navigation que Trakt/MDBList : la racine TMDb ne
		# mélange plus Films et Séries. Chaque fonction ouvre son propre dossier.
		wlist_str, fav_str, rec_str, lists_str = ls(32500), ls(32453), ls(32503), ls(32501)
		tmdb_n_ins = _in_str % ('TMDb'.upper(), '')
		self._add_item({'mode': 'navigator.tmdb_watchlists', 'name': wlist_str}, 'thumbtack.png', tmdb_n_ins)
		self._add_item({'mode': 'navigator.tmdb_favorites', 'name': fav_str}, 'favourites.png', tmdb_n_ins)
		self._add_item({'mode': 'navigator.tmdb_lists', 'name': lists_str}, 'user.png', tmdb_n_ins)
		self._add_item({'mode': 'navigator.tmdb_recommendations', 'name': rec_str}, 'announce.png', tmdb_n_ins)

	def tmdb_watchlists(self):
		wlist_str = ls(32500)
		n_ins = _in_str % (('TMDb %s' % wlist_str).upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'tmdb_watchlist', 'name': mov_str}, 'thumbtack.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'tmdb_watchlist', 'name': tv_str}, 'thumbtack.png', n_ins)
		self._end_directory()

	def tmdb_favorites(self):
		fav_str = ls(32453)
		n_ins = _in_str % (('TMDb %s' % fav_str).upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'tmdb_favorite',  'name': mov_str}, 'favourites.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'tmdb_favorite', 'name': tv_str }, 'favourites.png', n_ins)
		self._end_directory()

	def tmdb_lists(self):
		# TMDb expose les listes personnelles du compte ; on garde donc un dossier
		# dédié comme pour les autres services, sans inventer des types inexistants.
		n_ins = _in_str % ('TMDB'.upper(), '')
		self._add_item({'mode': 'build_tmdb_list.get_tmdb_lists', 'name': 'Mes listes'}, 'user.png', n_ins)
		self._end_directory()

	def tmdb_recommendations(self):
		rec_str = ls(32503)
		n_ins = _in_str % (('TMDb %s' % rec_str).upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'tmdb_recommendations', 'name': mov_str}, 'announce.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'tmdb_recommendations', 'name': tv_str}, 'announce.png', n_ins)
		self._end_directory()

	def trakt_collections(self):
		col_str = ls(32499)
		n_ins = _in_str % (col_str.upper(), '')
		self._add_item({'mode': 'navigator.trakt_collections_movies', 'name': mov_str}, 'film.png', n_ins)
		self._add_item({'mode': 'navigator.trakt_collections_tvshows', 'name': tv_str}, 'tv.png', n_ins)
		self._end_directory()

	def trakt_collections_movies(self):
		col_str = ls(32499)
		n_ins = _in_str % (('TRAKT - %s - %s' % (col_str, mov_str)).upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'trakt_collection', 'name': col_str}, 'database.png', n_ins)
		self._add_item({'mode': 'build_movie_list', 'action': 'trakt_collection_lists', 'new_page': 'random', 'name': 'Aléatoire'}, 'shuffle.png', n_ins)
		self._add_item({'mode': 'build_movie_list', 'action': 'trakt_collection_lists', 'new_page': 'recent', 'name': 'Ajouts récents'}, 'recent.png', n_ins)
		self._end_directory()

	def trakt_collections_tvshows(self):
		col_str = ls(32499)
		n_ins = _in_str % (('TRAKT - %s - %s' % (col_str, tv_str)).upper(), '')
		self._add_item({'mode': 'build_tvshow_list', 'action': 'trakt_collection', 'name': col_str}, 'database.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'trakt_collection_lists', 'new_page': 'random', 'name': 'Aléatoire'}, 'shuffle.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'trakt_collection_lists', 'new_page': 'recent', 'name': 'Ajouts récents'}, 'recent.png', n_ins)
		self._add_item({'mode': 'build_my_calendar', 'recently_aired': 'true', 'name': 'Épisodes diffusés récemment'}, 'on_the_air.png', n_ins)
		self._end_directory()

	def trakt_watchlists(self):
		t_str, watchlist_str = ls(32037), ls(32500)
		trakt_watchlist_str = '%s %s' % (t_str, watchlist_str)
		n_ins = _in_str % (trakt_watchlist_str.upper(), '')
		tmdb_status = ku.get_setting('tmdb.account_id') not in ('', None)
		self._add_item({'mode': 'build_movie_list', 'action': 'trakt_watchlist',  'name': mov_str}, 'thumbtack.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'trakt_watchlist', 'name': tv_str }, 'thumbtack.png', n_ins)
		self._add_item({'mode': 'tmdb.import_trakt_watchlist',                    'name': ls(33147)}, 'arrow-up-right-from-square.png', n_ins, False) if tmdb_status else None
		self._end_directory()


	def trakt_favorites(self):
		t_str, fav_str = ls(32037), ls(32453)
		trakt_favorites_str = '%s %s' % (t_str, fav_str)
		n_ins = _in_str % (trakt_favorites_str.upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'trakt_favorites',  'name': mov_str}, 'favourites.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'trakt_favorites', 'name': tv_str }, 'favourites.png', n_ins)
		self._end_directory()

	def trakt_lists(self):
		t_str, ll_str = ls(32037), ls(32502)
		tu_str, pu_str, sea_str = 'Listes tendances', 'Listes populaires', 'Recherche de listes'
		n_ins = _in_str % (t_str.upper(), '')
		self._add_item({'mode': 'build_trakt_list.get_trakt_lists', 'list_type': 'my_lists'   , 'name': 'Mes listes' }, 'user.png', n_ins)
		self._add_item({'mode': 'build_trakt_list.get_trakt_lists', 'list_type': 'liked_lists', 'name': ll_str      }, 'favourites.png', n_ins)
		self._add_item({'mode': 'build_trakt_list.get_trakt_trending_popular_lists', 'list_type': 'trending', 'name': tu_str}, 'rocket.png', n_ins)
		self._add_item({'mode': 'build_trakt_list.get_trakt_trending_popular_lists', 'list_type': 'popular' , 'name': pu_str}, 'popular.png', n_ins)
		self._add_item({'mode': 'build_trakt_list.search_trakt_lists'                                       , 'name': sea_str}, 'search.png', n_ins)
		self._end_directory()

	def trakt_recommendations(self):
		rec_str = ls(32503)
		n_ins = _in_str % (rec_str.upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'trakt_recommendations',  'name': mov_str}, 'announce.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'trakt_recommendations', 'name': tv_str }, 'announce.png', n_ins)
		self._end_directory()

	def trakt_watch_history(self):
		n_ins = _in_str % ('HISTORIQUE DE VISIONNAGE', '')
		self._add_item({'mode': 'navigator.trakt_watch_history_movies', 'name': mov_str}, 'film.png', n_ins)
		self._add_item({'mode': 'navigator.trakt_watch_history_tvshows', 'name': tv_str}, 'tv.png', n_ins)
		self._end_directory()

	def trakt_watch_history_movies(self):
		n_ins = _in_str % (('TRAKT - %s' % mov_str).upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'in_progress_movies', 'watched_indicators': '1', 'name': 'Films en cours'}, 'player.png', n_ins)
		self._add_item({'mode': 'build_movie_list', 'action': 'watched_movies', 'watched_indicators': '1', 'name': 'Films vus récemment'}, 'recent.png', n_ins)
		self._end_directory()

	def trakt_watch_history_tvshows(self):
		n_ins = _in_str % (('TRAKT - %s' % tv_str).upper(), '')
		self._add_item({'mode': 'build_tvshow_list', 'action': 'trakt_in_progress_tvshows', 'watched_indicators': '1', 'hide_watched_items': 'true', 'name': 'Continuer à regarder'}, 'watched.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'trakt_in_progress_tvshows', 'watched_indicators': '1', 'name': 'Séries vues récemment'}, 'recent.png', n_ins)
		self._add_item({'mode': 'build_in_progress_episode', 'watched_indicators': '1', 'name': 'Épisodes en cours'}, 'player.png', n_ins)
		self._add_item({'mode': 'build_next_episode', 'watched_indicators': '1', 'name': ls(32483)}, 'telecommande.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'trakt_droplist', 'name': ls(33149)}, 'eye-slash.png', n_ins)
		self._end_directory()

	def imdb_watchlists(self):
		imdb_str, watchlist_str = ls(32064), ls(32500)
		imdb_watchlist_str = '%s %s' % (imdb_str, watchlist_str)
		n_ins = _in_str % (imdb_watchlist_str.upper(), '')
		self._add_item({'mode': 'build_movie_list', 'action': 'imdb_watchlist',  'name': mov_str}, 'thumbtack.png', n_ins)
		self._add_item({'mode': 'build_tvshow_list', 'action': 'imdb_watchlist', 'name': tv_str }, 'thumbtack.png', n_ins)
		self._end_directory()

	def imdb_lists(self):
		imdb_str, lists_str = ls(32064), ls(32501)
		imdb_lists_str = '%s %s' % (imdb_str, lists_str)
		n_ins = _in_str % (imdb_lists_str.upper(), '')
		self._add_item({'mode': 'imdb_build_user_lists', 'media_type': 'movie',  'name': mov_str}, 'film.png', n_ins)
		self._add_item({'mode': 'imdb_build_user_lists', 'media_type': 'tvshow', 'name': tv_str }, 'tv.png', n_ins)
		self._end_directory()

	def search(self):
		# Menu Recherche volontairement simple : les recherches Films et Séries
		# sont regroupées par média, tandis que Personnes et Sagas restent des
		# recherches directes. La suppression des historiques possède son propre
		# dossier afin d'éviter l'ancienne fenêtre de sélection surchargée.
		n_ins = _in_str % (ls(32450).upper(), '')
		self._add_item({'mode': 'navigator.search_movies', 'name': 'Films'}, 'film.png', n_ins)
		self._add_item({'mode': 'navigator.search_tvshows', 'name': 'Séries'}, 'tv.png', n_ins)
		self._add_item({'mode': 'search_history', 'action': 'people', 'name': 'Personnes'}, 'people.png', n_ins)
		self._add_item({'mode': 'search_history', 'action': 'tmdb_collections', 'name': 'Sagas'}, 'collection.png', n_ins)
		self._add_item({'mode': 'navigator.search_clear', 'name': 'Supprimer'}, 'broom-ball.png', n_ins)
		self._end_directory()

	def search_movies(self):
		n_ins = _in_str % ('RECHERCHE - FILMS', '')
		self._add_item({'mode': 'search_history', 'action': 'movie', 'name': 'Titre'}, 'search_movie.png', n_ins)
		self._add_item({'mode': 'search_history', 'action': 'tmdb_id_movie', 'name': 'ID TMDb'}, 'tmdb_small.png', n_ins)
		self._add_item({'mode': 'search_history', 'action': 'tmdb_keyword_movie', 'name': 'Mot Clé'}, 'tag.png', n_ins)
		self._add_item({'mode': 'tmdb_keyword_help', 'name': 'Aide', 'exclude_external': 'true'}, 'information.png', n_ins, False)
		self._end_directory()

	def search_tvshows(self):
		n_ins = _in_str % ('RECHERCHE - SÉRIES', '')
		self._add_item({'mode': 'search_history', 'action': 'tvshow', 'name': 'Titre'}, 'search_tv.png', n_ins)
		self._add_item({'mode': 'search_history', 'action': 'tmdb_id_tvshow', 'name': 'ID TMDb'}, 'tmdb_small.png', n_ins)
		self._add_item({'mode': 'search_history', 'action': 'tmdb_keyword_tvshow', 'name': 'Mot Clé'}, 'tag.png', n_ins)
		self._add_item({'mode': 'tmdb_keyword_help', 'name': 'Aide', 'exclude_external': 'true'}, 'information.png', n_ins, False)
		self._end_directory()

	def search_clear(self):
		# Les catégories vides sont masquées. « Tout supprimer » reste toujours en
		# tête et efface également les historiques de recherche utilisés ailleurs
		# dans l'addon (Trakt, MDBList, Easynews, etc.).
		from caches.main_cache import MainCache
		cache = MainCache()
		n_ins = _in_str % ('SUPPRIMER - RECHERCHE', '')
		self._add_item({'mode': 'clear_search_history_direct', 'setting_id': 'all', 'name': 'Tout supprimer', 'exclude_external': 'true'}, 'broom-ball.png', n_ins, False)
		entries = (
			('movie_queries', 'Films — Titre', 'search_movie.png'),
			('tmdb_id_movie_queries', 'Films — ID TMDb', 'tmdb_small.png'),
			('tmdb_keyword_movie_queries', 'Films — Mot Clé', 'tag.png'),
			('tvshow_queries', 'Séries — Titre', 'search_tv.png'),
			('tmdb_id_tvshow_queries', 'Séries — ID TMDb', 'tmdb_small.png'),
			('tmdb_keyword_tvshow_queries', 'Séries — Mot Clé', 'tag.png'),
			('people_queries', 'Personnes', 'people.png'),
			('tmdb_collections_queries', 'Sagas', 'collection.png')
		)
		for setting_id, label, icon in entries:
			try: has_history = bool(cache.get(setting_id))
			except: has_history = False
			if not has_history: continue
			self._add_item({'mode': 'clear_search_history_direct', 'setting_id': setting_id, 'name': label, 'exclude_external': 'true'}, icon, n_ins, False)
		self._end_directory()

	def settings(self):
		changelog_str, log_utils, views_str, ms_str = ls(32508), ls(32777), ls(32510), ls(32455)
		settings_str, changelog_log_viewer_str = ls(32456), log_utils
		alkoflix_settings_str = 'Réglages alkoFlix'
		shortcut_manager_str = 'Gestion des dossiers perso'
		n_ins = _in_str % (settings_str.upper(), '')
		self._add_item({'mode': 'open_settings',                 'query': '0.0', 'exclude_external': 'true', 'name': alkoflix_settings_str}, 'settings.png', n_ins, False)
		self._add_item({'mode': 'myservices',                    'name': ms_str                  }, 'user.png', n_ins, False)
		self._add_item({'mode': 'navigator.log_utils',           'name': changelog_log_viewer_str}, 'file-circle-exclamation.png', n_ins)
		self._add_item({'mode': 'navigator.set_view_modes',      'name': views_str               }, 'brush.png', n_ins)
		self._add_item({'mode': 'navigator.shortcut_folders',    'name': shortcut_manager_str    }, 'myfolder.png', n_ins)
		self._end_directory()

	def set_view_modes(self):
		set_views_str, lists_str, root_str, movies_str = ls(32510), ls(32501), ls(32457), ls(32028)
		tvshows_str, season_str, episode_str = ls(32029), ls(32537), ls(32506)
		premium_files_str, ep_lists_str = ls(32485), 'Listes d\'épisodes'
		n_ins, reset_str = _in_str % (set_views_str.upper(), ''), 'Réinitialiser toutes les vues'
		self._add_item({'mode': 'choose_view', 'view_type': 'view.main', 'content': '', 'exclude_external': 'true'                  , 'name': root_str         }, 'alkoflix.png', n_ins)
		self._add_item({'mode': 'choose_view', 'view_type': 'view.movies', 'content': 'movies', 'exclude_external': 'true'          , 'name': movies_str       }, 'movies.png', n_ins)
		self._add_item({'mode': 'choose_view', 'view_type': 'view.tvshows', 'content': 'tvshows', 'exclude_external': 'true'        , 'name': tvshows_str      }, 'tv.png', n_ins)
		self._add_item({'mode': 'choose_view', 'view_type': 'view.seasons', 'content': 'seasons', 'exclude_external': 'true'        , 'name': season_str       }, 'myfolder.png', n_ins)
		self._add_item({'mode': 'choose_view', 'view_type': 'view.episodes', 'content': 'episodes', 'exclude_external': 'true'      , 'name': episode_str      }, 'on_the_air.png', n_ins)
		self._add_item({'mode': 'choose_view', 'view_type': 'view.episodes_lists', 'content': 'episodes', 'exclude_external': 'true', 'name': ep_lists_str     }, 'lists.png', n_ins)
		self._add_item({'mode': 'choose_view', 'view_type': 'view.premium', 'content': 'files', 'exclude_external': 'true'          , 'name': premium_files_str}, 'premium.png', n_ins)
		self._add_item({'mode': 'clear_view', 'view_type': 'all'                                                                    , 'name': reset_str        }, 'arrow-rotate-right.png', n_ins, False)
		self._end_directory()

	def log_utils(self):
		alkoflix_vstr, log_path = ku.get_addoninfo('version'), 'special://home/addons/%s/changelog.txt'
		kl_loc, mt_str = 'special://logpath/kodi.log', log_path % 'plugin.video.alkoflix'
		alkoflix_str, cl_str, lut_str, k_str, lv_str = ls(32036), ls(32508), ls(32777), ls(32538), ls(32509)
		mh_str, klv_h, klu_h = '%s  (v.%s)' % (alkoflix_str, alkoflix_vstr), '%s %s' % (k_str, lv_str), ls(32853)
		cl_n_ins, lu_n_ins = _in_str % (cl_str.upper(), ''), _in_str % (lut_str.upper(), '')
		self._add_item({'mode': 'show_text', 'heading': mh_str, 'file': mt_str, 'exclude_external': 'true',                    'name': mh_str}, 'file-circle-exclamation.png', cl_n_ins, False)
		self._add_item({'mode': 'show_text', 'heading': klv_h, 'file': kl_loc, 'kodi_log': 'true', 'exclude_external': 'true', 'name': klv_h }, 'kodi.png', lu_n_ins, False)
		self._add_item({'mode': 'upload_logfile', 'exclude_external': 'true',                                                  'name': klu_h }, 'file-import.png', lu_n_ins, False)
		self._end_directory()

	def years(self):
		from modules.meta_lists import years
		menu_type = self.params_get('menu_type')
		mode = 'build_movie_list' if menu_type == 'movie' else 'build_tvshow_list'
		action = 'tmdb_movies_year' if menu_type == 'movie' else 'tmdb_tv_year'
		lst_ins = self.make_list_name(menu_type)
		for i in years():
			list_name = '%s: %s %s' % (lst_ins.upper(), str(i), ls(32460))
			self._add_item({'mode': mode, 'action': action, 'year': str(i), 'name': str(i)}, 'calendar.png', list_name=list_name)
		self._end_directory(menu_kind='years')

	def anime_years(self):
		from modules.meta_lists import years
		menu_type = self.params_get('menu_type')
		mode = 'build_movie_list' if menu_type == 'movie' else 'build_tvshow_list'
		action = 'tmdb_moviesanime_year' if menu_type == 'movie' else 'tmdb_tvanime_year'
		lst_ins = self.make_list_name(menu_type)
		for i in years():
			list_name = 'ANIME %s: %s %s' % (lst_ins.upper(), str(i), ls(32460))
			self._add_item({'mode': mode, 'action': action, 'year': str(i), 'name': str(i)}, 'calendar.png', list_name=list_name)
		self._end_directory(menu_kind='years')

	def genres(self):
		import json
		menu_type = self.params_get('menu_type')
		if menu_type == 'movie':
			from modules.meta_lists import movie_genres as genre_list
			mode, action = 'build_movie_list', 'tmdb_movies_genres'
		else:
			from modules.meta_lists import tvshow_genres as genre_list
			mode, action = 'build_tvshow_list', 'tmdb_tv_genres'
		# Les genres isolés dans des menus dédiés sont retirés des menus généraux
		# pour éviter les doublons dans Films/Séries.
		excluded_genres = {'16'}
		if menu_type == 'movie':
			excluded_genres.update(('99', '10770'))
		else:
			excluded_genres.update(('99', '10763', '10764', '10767'))
		genre_list = {genre: value for genre, value in genre_list.items() if str(value[0]) not in excluded_genres}
		lst_ins = self.make_list_name(menu_type)
		context_items = ku.multigenre_context({'mode': 'navigator.multiselect_genres', 'genre_list': json.dumps(genre_list), 'menu_type': menu_type, 'exclude_external': 'true', 'name': ls(32789)})
		for genre, value in sorted(genre_list.items()):
			if str(value[0]) == '16': continue
			list_name = '%s: %s %s' % (lst_ins.upper(), genre, ls(32470))
			self._add_item({'mode': mode, 'action': action, 'genre_id': value[0], 'name': genre}, value[1], list_name=list_name, context_items=context_items)
		self._end_directory(menu_kind='genres')

	def anime_genres(self):
		menu_type = self.params_get('menu_type')
		if menu_type == 'movie':
			from modules.meta_lists import movie_genres as genre_list
			mode, action = 'build_movie_list', 'tmdb_moviesanime_genres'
		else:
			from modules.meta_lists import tvshow_genres as genre_list
			mode, action = 'build_tvshow_list', 'tmdb_tvanime_genres'
		lst_ins = self.make_list_name(menu_type)
		for genre, value in sorted(genre_list.items()):
			list_name = 'ANIME %s: %s %s' % (lst_ins.upper(), genre, ls(32470))
			self._add_item({'mode': mode, 'action': action, 'genre_id': value[0], 'name': genre}, value[1], list_name=list_name)
		self._end_directory(menu_kind='genres')

	def multiselect_genres(self):
		import json
		def _builder():
			for genre, value in genre_list.items():
				function_list_append(value[0])
				yield {'line1': genre, 'icon': '%s%s' % (icon_path, value[1])}
		menu_type, genre_list, icon_path = self.params['menu_type'], self.params['genre_list'], media_path()
		function_list = []
		function_list_append = function_list.append
		genre_list = dict(sorted(json.loads(genre_list).items()))
		list_items = list(_builder())
		kwargs = {'items': json.dumps(list_items), 'heading': ls(32847), 'enumerate': 'false', 'multi_choice': 'true', 'multi_line': 'false'}
		genre_ids = ku.select_dialog(function_list, **kwargs)
		if not genre_ids: return
		genre_id = ','.join(genre_ids)
		if menu_type == 'movie': url = {'mode': 'build_movie_list', 'action': 'tmdb_movies_genres', 'genre_id': genre_id}
		else: url = {'mode': 'build_tvshow_list', 'action': 'tmdb_tv_genres', 'genre_id': genre_id}
		return ku.execute_builtin('Container.Update(%s)' % build_url(url))

	def networks(self):
		from modules.meta_lists import networks
		lst_ins = self.make_list_name(self.params_get('menu_type'))
		for item in sorted(networks, key=lambda k: k['name']):
			list_name = '%s: %s %s' % (lst_ins.upper(), item['name'], ls(32480))
			self._add_item({'mode': 'build_tvshow_list', 'action': 'tmdb_tv_networks', 'network_id': item['id'], 'name': item['name']}, _square_network_logo(item['logo']), list_name=list_name)
		self._end_directory(menu_kind='studios')

	def because_you_watched_movie_catalogue_pair(self):
		"""Recommandations pour deux sections alkoPaste de type film."""
		name = self.params_get('name', ls(32474))
		n_ins = _in_str % (str(name).upper(), '')
		group = self.params_get('recommendation_group', 'all')
		first_section = self.params_get('recommendation_first_catalogue_section', '')
		second_section = self.params_get('recommendation_second_catalogue_section', '')
		first_name = self.params_get('recommendation_first_name', 'Concerts')
		second_name = self.params_get('recommendation_second_name', 'Spectacles')
		forced = self.params_get('watched_indicators', '')
		def _params(label, section):
			params = {
				'mode': 'navigator.because_you_watched', 'menu_type': 'movie',
				'name': label, 'recommendation_group': group
			}
			if section: params['recommendation_catalogue_section'] = section
			if forced not in ('', None): params['watched_indicators'] = forced
			return params
		entries = []
		if first_section:
			entries.append((_params(first_name, first_section), 'genre_music.png', n_ins))
		if second_section:
			entries.append((_params(second_name, second_section), 'in_theatres.png', n_ins))
		combined_section = '|'.join(i for i in (first_section, second_section) if i)
		if combined_section:
			entries.append((_params('Combiné', combined_section), 'because_you_watched.png', n_ins))
		self._add_paginated_list_folders(entries)

	def because_you_watched_combined(self):
		# Même présentation que « Vos suivis de lecture » pour les tiroirs mixtes :
		# Films, Séries, puis une vue Combiné triée par dernier visionnage.
		name = self.params_get('name', ls(32474))
		n_ins = _in_str % (str(name).upper(), '')
		group = self.params_get('recommendation_group', 'all')
		movie_section = self.params_get('recommendation_movie_catalogue_section', '')
		tv_section = self.params_get('recommendation_tv_catalogue_section', '')
		forced = self.params_get('watched_indicators', '')
		common = {'recommendation_group': group}
		movie_params = {'mode': 'navigator.because_you_watched', 'menu_type': 'movie', 'name': 'Films', **common}
		tv_params = {'mode': 'navigator.because_you_watched', 'menu_type': 'tvshow', 'name': 'Séries', **common}
		combined_params = {'mode': 'navigator.because_you_watched', 'menu_type': 'combined', 'name': 'Combiné', **common}
		if forced not in ('', None):
			movie_params['watched_indicators'] = forced
			tv_params['watched_indicators'] = forced
			combined_params['watched_indicators'] = forced
		if movie_section:
			movie_params['recommendation_catalogue_section'] = movie_section
			combined_params['recommendation_movie_catalogue_section'] = movie_section
		if tv_section:
			tv_params['recommendation_catalogue_section'] = tv_section
			combined_params['recommendation_tv_catalogue_section'] = tv_section
		self._add_paginated_list_folders([
			(movie_params, 'movies.png', n_ins),
			(tv_params, 'tv.png', n_ins),
			(combined_params, 'because_you_watched.png', n_ins)
		])

	def because_you_watched(self):
		if self.params_get('latest_only') == 'true':
			from menus.viewing_recommendations import render
			return render(self.params)
		from caches.watched_cache import (
			get_watched_info_movie, get_watched_info_tv,
			_progress_catalogue_ids, _progress_filter_rows_by_meta
		)
		def _convert_alkoflix_watched_episodes_info(watched_indicators):
			seen = set()
			_watched = get_watched_info_tv(watched_indicators)
			_watched.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
			return [(i[0], i[3], i[4], [(i[1], i[2])]) for i in _watched if not (i[0] in seen or seen.add(i[0]))]

		try:
			forced = self.params_get('watched_indicators', '')
			watched_indicators = int(forced) if forced not in ('', None) else int(ks.watched_indicators())
		except: watched_indicators = ks.watched_indicators()
		media_type = self.params_get('menu_type')
		group = self.params_get('recommendation_group', '')


		def _watched_at(row):
			return str(row[2] or '')

		def _recent(kind, section=''):
			if kind == 'movie': rows = list(get_watched_info_movie(watched_indicators) or [])
			else: rows = list(_convert_alkoflix_watched_episodes_info(watched_indicators) or [])
			allowed_ids = _progress_catalogue_ids(kind, section)
			if allowed_ids is not None:
				rows = [i for i in rows if str(i[0]) in allowed_ids]
			if group in ('', 'all', 'global', 'combined'): return rows

			return _progress_filter_rows_by_meta(kind, rows, group, id_getter=lambda i: i[0])

		if media_type == 'combined':
			movie_section = self.params_get('recommendation_movie_catalogue_section', '')
			tv_section = self.params_get('recommendation_tv_catalogue_section', '')
			recently_watched = [('movie', i, movie_section) for i in _recent('movie', movie_section)]
			recently_watched += [('tvshow', i, tv_section) for i in _recent('tvshow', tv_section)]
		else:
			section = self.params_get('recommendation_catalogue_section', '')
			recently_watched = [(media_type, i, section) for i in _recent(media_type, section)]

		recently_watched.sort(key=lambda entry: _watched_at(entry[1]), reverse=True)

		def _recommendation_params(kind, item, section, name):
			mode = 'build_movie_list' if kind == 'movie' else 'build_tvshow_list'
			action = 'tmdb_movies_recommendations' if kind == 'movie' else 'tmdb_tv_recommendations'
			params = {
				'mode': mode, 'action': action, 'tmdb_id': item[0],
				'exclude_external': 'true', 'because_you_watched': 'true',
				'discover_hide_watched': 'true', 'name': name
			}
			if group: params['recommendation_group'] = group
			if section:
				params['recommendation_catalogue_section'] = section
				params['catalogue_section'] = section
			if section.startswith('qc_'):
				params['action'] = 'alkopaste_qc_recommendations'
				params['fav_type'] = 'movie_qc' if kind == 'movie' else 'tv_qc'
			return params

		# Trakt/MDBList peuvent conserver le titre d'origine (souvent anglais) dans
		# le cache de visionnage. Le libellé « Parce que vous avez regardé… » doit,
		# lui, suivre la langue de métadonnées d'alkoFlix. Tous les visuels et les
		# informations du skin partagent cette même fiche, sans second chargement.
		# Sans fiche, conserver le titre du service et l'icône de secours.
		meta_user_info = ks.metadata_user_info()
		try:
			from indexers.metadata import movie_meta as _movie_meta, tvshow_meta as _tvshow_meta
			from modules.utils import get_datetime as _get_datetime
			meta_current_date = _get_datetime()
		except Exception:
			_movie_meta = _tvshow_meta = None
			meta_current_date = None

		def _localized_seed(kind, tmdb_id, fallback):
			try:
				if kind == 'movie' and _movie_meta:
					meta = _movie_meta('tmdb_id', tmdb_id, meta_user_info, meta_current_date)
				elif _tvshow_meta:
					meta = _tvshow_meta('tmdb_id', tmdb_id, meta_user_info, meta_current_date)
				else: meta = None
				if meta and not meta.get('blank_entry', False):
					name = meta.get('title') or meta.get('rootname') or fallback
					return name, meta
			except Exception: pass
			return fallback, {}

		# Résoudre seulement les fiches de la page visible.
		page_items, total_pages, current_page = paginate_directory_items(recently_watched, self.params)
		for kind, item, section in page_items:
			name, meta = _localized_seed(kind, item[0], item[1])
			poster = ks.resolve_poster_art(meta, 'because_you_watched.png')
			self._add_item(_recommendation_params(kind, item, section, name), poster, media_meta=meta, media_type=kind)
		if current_page < total_pages:
			add_dir(self.params_get('handle'), next_page_params(self.params, current_page), ls(32799), special_sort='bottom')
		self._end_directory(menu_kind='lists')

	def folder_navigator(self):
		import os
		from modules.utils import clean_file_name, normalize
		def _process():
			for item, isFolder in items:
				try:
					url = os.path.join(folder_path, item)
					listitem = make_listitem()
					listitem.setLabel(clean_file_name(normalize(item)))
					listitem.setArt({'fanart': fanart})
					yield (url, listitem, isFolder)
				except: pass
		handle, fanart = self.params_get('handle'), self.params_get('fanart')
		folder_path = self.params_get('folder_path')
		sources_folders = self.params_get('sources_folders')
		dirs, files = list_dirs(folder_path)
		items = [(i, True) for i in dirs] + [(i, False) for i in files]
		add_items(handle, list(_process()))
		set_sort_method(handle, 'files')
		self._end_directory()

	def sources_folders(self):
		name_str = '%s (%s): %s\n     %s'
		for source in ('folder1', 'folder2', 'folder3', 'folder4', 'folder5'):
			for media_type in ('movie', 'tvshow'):
				folder_path = ks.source_folders_directory(media_type, source)
				if not folder_path: continue
				name = name_str % (source.upper(), self.make_list_name(media_type).upper(), ku.get_setting('%s.display_name' % source).upper(), folder_path)
				self._add_item({'mode': 'navigator.folder_navigator','sources_folders': 'True', 'folder_path': folder_path, 'name': name}, 'myfolder.png')
		self._end_directory()

	def shortcut_folders(self):
		def _builder():
			for i in folders:
				try:
					cm = []
					cm_append = cm.append
					contents = eval(i[1])
					name = i[0]
					folder_icon = nc.get_shortcut_folder_icon(name)
					icon = ku.resolve_icon_path(folder_icon) if '://' in str(folder_icon) else '%s%s' % (icon_path, folder_icon)
					display_name = name
					url_params = {'name': name, 'iconImage': folder_icon, 'external_list_item': 'True'}
					url = build_url({'mode': 'navigator.build_shortcut_folder_list', 'shortcut_folder': 'True', **url_params})
					cm_append((rename_str, 'RunPlugin(%s)'% build_url({'mode': 'menu_editor.shortcut_folder_rename', 'list_name': name})))
					cm_append((choose_icon_str, 'RunPlugin(%s)'% build_url({'mode': 'menu_editor.shortcut_folder_choose_icon', 'list_name': name})))
					if folder_icon != 'myfolder.png':
						cm_append((reset_icon_str, 'RunPlugin(%s)'% build_url({'mode': 'menu_editor.shortcut_folder_reset_icon', 'list_name': name})))
					cm_append((delete_str, 'RunPlugin(%s)'% build_url({'mode': 'menu_editor.shortcut_folder_delete', 'list_name': name})))
					listitem = make_listitem()
					listitem.setLabel(display_name)
					listitem.addContextMenuItems(cm)
					listitem.setArt({'icon': icon, 'poster': icon, 'thumb': icon, 'fanart': fanart, 'banner': icon})
					yield (url, listitem, True)
				except: pass
		handle, fanart, icon_path = self.params_get('handle'), self.params_get('fanart'), media_path()
		short_str, delete_str, new_folder_str = ls(32514), ls(32703), ls(32702)
		rename_str, choose_icon_str, reset_icon_str = 'Renommer ce dossier', 'Choisir une icône', 'Réinitialiser l’icône'
		add_dir(handle, {'mode': 'menu_editor.shortcut_folder_make'}, new_folder_str, media_path('folder-plus.png'), isFolder=False)
		folders = nc.get_shortcut_folders()
		if folders: add_items(handle, list(_builder()))
		self._end_directory()

	def build_shortcut_folder_list(self):
		def _item_icon_path(icon_name):
			if icon_name in ('', 'None', None): return media_path('myfolder.png')
			if icon_name == 'alkoflix.png': return ku.get_addoninfo('icon')
			if '://' in str(icon_name): return ku.resolve_icon_path(icon_name)
			return '%s%s' % (icon_path, icon_name)

		def _process():
			for item_position, item in enumerate(contents):
				try:
					item = dict(item)
					cm = []
					cm_append = cm.append
					item_get = item.get
					mode_check = item_get('mode', '')
					if mode_check == 'navigator.downloads' or mode_check == 'downloader' or '_downloads' in mode_check: continue
					display_name = item_get('name', 'Error: No Name')
					# Les dossiers perso imbriqués gardent un dossier cible séparé du titre/alias
					# affiché. On peut donc renommer l'entrée sans casser l'ouverture du vrai dossier.
					if mode_check == 'navigator.build_shortcut_folder_list':
						folder_name = item_get('shortcut_folder_name') or item_get('folder_name') or item_get('list_name') or display_name
						item['shortcut_folder'] = 'True'
						item['shortcut_folder_name'] = folder_name
						if not item_get('custom_icon'):
							item['iconImage'] = nc.get_shortcut_folder_icon(folder_name)
						url_item = dict(item)
						url_item['name'] = folder_name
						url = build_url(url_item)
					else:
						url = build_url(item)
					item_get = item.get
					icon = _item_icon_path(item_get('iconImage'))
					isFolder = False if item_get('isFolder', '') == 'false' else True
					edit_params = {'mode': 'menu_editor.edit_menu_shortcut_folder', 'active_list': list_name, 'position': item_position, 'menu_item': json.dumps(item, ensure_ascii=False)}
					item_action_params = {'active_list': list_name, 'position': item_position, 'menu_item': json.dumps(item, ensure_ascii=False)}
					cm_append(('Renommer cette entrée', 'RunPlugin(%s)' % build_url(dict(item_action_params, mode='menu_editor.shortcut_folder_item_rename'))))
					cm_append(('Choisir une icône pour cette entrée', 'RunPlugin(%s)' % build_url(dict(item_action_params, mode='menu_editor.shortcut_folder_item_choose_icon'))))
					if item_get('original_name'):
						cm_append(('Réinitialiser le nom de cette entrée', 'RunPlugin(%s)' % build_url(dict(item_action_params, mode='menu_editor.shortcut_folder_item_reset_name'))))
					if item_get('original_iconImage'):
						cm_append(('Réinitialiser l’icône de cette entrée', 'RunPlugin(%s)' % build_url(dict(item_action_params, mode='menu_editor.shortcut_folder_item_reset_icon'))))
					if mode_check == 'navigator.build_shortcut_folder_list':
						folder_name = item_get('shortcut_folder_name') or display_name
						folder_icon = nc.get_shortcut_folder_icon(folder_name)
						cm_append(('Renommer le dossier source', 'RunPlugin(%s)' % build_url({'mode': 'menu_editor.shortcut_folder_rename', 'list_name': folder_name})))
						cm_append(('Choisir une icône pour le dossier source', 'RunPlugin(%s)' % build_url({'mode': 'menu_editor.shortcut_folder_choose_icon', 'list_name': folder_name})))
						if folder_icon != 'myfolder.png':
							cm_append(('Réinitialiser l’icône du dossier source', 'RunPlugin(%s)' % build_url({'mode': 'menu_editor.shortcut_folder_reset_icon', 'list_name': folder_name})))
					cm_append((edit_str,'RunPlugin(%s)' % build_url(edit_params)))
					try:
						if isFolder:
							cm += ku.tmdb_genre_sort_context(item, display_name, item_get('iconImage', ''), isFolder)
							cm += ku.list_sort_context(item, display_name, item_get('iconImage', ''), isFolder)
					except: pass
					listitem = make_listitem()
					listitem.setLabel(display_name)
					if cm: listitem.addContextMenuItems(cm)
					listitem.setArt({'icon': icon, 'poster': icon, 'thumb': icon, 'fanart': fanart, 'banner': icon})
					yield (url, listitem, isFolder)
				except: pass
		handle, fanart, icon_path = self.params_get('handle'), self.params_get('fanart'), media_path()
		list_name = self.params_get('name')
		contents = nc.get_shortcut_folder_contents(list_name)
		add_items(handle, list(_process()))
		self._end_directory()

	def main(self):
		def build_main_lists():
			for item_position, item in enumerate(contents):
				try:
					cm = []
					cm_append = cm.append
					item_get = item.get
					mode_check = item_get('mode', '')
					if mode_check == 'navigator.downloads' or mode_check == 'downloader' or '_downloads' in mode_check: continue
					if mode_check == 'navigator.build_shortcut_folder_list':
						folder_name = item_get('shortcut_folder_name') or item_get('name', '')
						item['shortcut_folder'] = 'True'
						item['shortcut_folder_name'] = folder_name
						if not item_get('custom_icon'):
							item['iconImage'] = nc.get_shortcut_folder_icon(folder_name)
						item_get = item.get
					if item_get('iconImage') in ('', 'None', None, 'myfolder.png'): icon = media_path('myfolder.png')
					elif item_get('iconImage') == 'alkoflix.png': icon = ku.get_addoninfo('icon')
					elif item_get('network_id', '') != '': icon = item_get('iconImage')
					elif '://' in str(item_get('iconImage', '')): icon = ku.resolve_icon_path(item_get('iconImage'))
					else: icon = '%s%s' % (icon_path, item_get('iconImage'))
					isFolder = False if item_get('isFolder') == 'false' else True
					cm_append((edit_str, 'RunPlugin(%s)' % build_url({'mode': 'menu_editor.edit_menu', 'active_list': self.list_name, 'position': item_position})))
					cm_append((browse_str, 'RunPlugin(%s)' % build_url({'mode': 'menu_editor.browse', 'active_list': self.list_name})))
					try:
						if isFolder:
							cm += ku.tmdb_genre_sort_context(item, ls(item_get('name', '')), item_get('iconImage', ''), isFolder)
							cm += ku.list_sort_context(item, ls(item_get('name', '')), item_get('iconImage', ''), isFolder)
					except: pass
					listitem = make_listitem()
					listitem.setLabel(ls(item_get('name', '')))
					if cm: listitem.addContextMenuItems(cm)
					listitem.setArt({'icon': icon, 'poster': icon, 'thumb': icon, 'fanart': fanart, 'banner': icon})
					url_item = dict(item)
					if mode_check == 'navigator.build_shortcut_folder_list':
						url_item['name'] = item_get('shortcut_folder_name') or item_get('name', '')
					yield (build_url(url_item), listitem, isFolder)
				except: pass
		handle, fanart, icon_path = self.params_get('handle'), self.params_get('fanart'), media_path()
		contents = nc.currently_used_list(self.list_name)
		# Normalise d'abord les anciennes routes déjà déplacées par l'utilisateur.
		# Sinon la migration d'une mise à jour peut croire qu'il manque un nouveau
		# menu et créer un doublon à l'emplacement par défaut.
		contents = self._normalize_editable_menu_routes(contents)
		# Migration v2.1.32 : regroupe les six anciens dossiers TMDb sans casser
		# leurs routes historiques ni les raccourcis créés par l'utilisateur.
		contents = self._migrate_root_to_tmdb_catalogue(contents)
		# Regroupe les anciennes entrées de suivi natives AVANT la synchro du nouveau
		# défaut, afin d'éviter tout doublon sur les installations déjà existantes.
		contents = self._migrate_viewing_folder_entries(contents)
		# Même principe pour tous les sous-menus TMDb : corriger d'abord une ancienne
		# route de suivi afin que la synchro du défaut reconnaisse ensuite la même entrée
		# au lieu d'en ajouter une seconde à l'emplacement par défaut.
		contents = self._normalize_tmdb_viewing_routes(contents)
		# Respecte les menus personnalisés de l'utilisateur. Les nouvelles entrées
		# par défaut sont synchronisées avec le cache seulement quand la définition
		# embarquée a changé, sans écraser les déplacements/ajouts existants.
		contents = self._sync_default_menu_updates(contents)
		contents = self._sync_tmdb_catalogue_connected_accounts(contents)
		contents = self._remove_deprecated_tmdb_connected_lists(contents)
		contents = self._remove_deprecated_animation_amazon_channels(contents)
		contents = self._normalize_series_menu_updates(contents)
		contents = self._normalize_sagas_favourites_routes(contents)
		contents = self._normalize_contextual_favourites_routes(contents)
		# v2.1.60 : renomme aussi les dossiers natifs déjà enregistrés dans le cache
		# utilisateur, sans toucher aux libellés personnalisés.
		for item in contents:
			if (item.get('mode') in ('navigator.in_progress', 'navigator.viewing_movies', 'navigator.viewing_tvshows', 'navigator.viewing_combined', 'navigator.in_progress_combined')
				and str(item.get('name', '')) in ('Vos visionnages en cours', '33122')):
				item['name'] = 'Vos suivis de lecture'
		# Corrige les anciens libellés/icônes déjà stockés dans le cache utilisateur.
		# Cela évite de demander une reconstruction manuelle du menu après la mise à jour.
		if self.list_name in ('RootList', 'TMDbCatalogueList', 'MovieList', 'TVShowList', 'DocumentaryList', 'FamilyList', 'AnimeList', 'AnimationList', 'AnimationMovieList', 'AnimeMovieList', 'AnimeSeriesList'):
			contents = list(contents)
			anime_name_map = {
				('build_anime_calendar', '', ''): 33155,
				('build_tvshow_list', 'trakt_tvanime_trending', ''): 33156,
				('build_tvshow_list', 'trakt_tvanime_most_watched', ''): 33157,
				('build_tvshow_list', 'tmdb_tvanime_popular', ''): 33158,
				('build_tvshow_list', 'tmdb_tvanime_premieres', ''): 33159,
				('navigator.anime_genres', '', 'tvshow'): 33160,
				('navigator.anime_years', '', 'tvshow'): 33161,
				('build_movie_list', 'trakt_moviesanime_trending', ''): 33162,
				('build_movie_list', 'trakt_moviesanime_most_watched', ''): 33163,
				('build_movie_list', 'tmdb_moviesanime_popular', ''): 33164,
				('build_movie_list', 'tmdb_moviesanime_latest_releases', ''): 33165,
				('navigator.anime_genres', '', 'movie'): 33166,
				('navigator.anime_years', '', 'movie'): 33167
			}
			for item in contents:
				# Force les libellés favoris de premier niveau, même si l'ancien menu
				# est déjà stocké dans le cache navigateur ou dans une liste éditée.
				# Sans cette normalisation, Kodi peut continuer d'afficher « Favoris »
				# ou « Séries » malgré la définition corrigée dans menu_lists.py.
				if self.list_name == 'MovieList' and item.get('action') == 'favourites_movies':
					item['name'] = 'Favoris (Films)'
				if self.list_name == 'TVShowList' and (
					(item.get('mode') == 'navigator.favourites_series' and item.get('fav_group', 'root') == 'root')
					or item.get('action') == 'favourites_tvshows'
				):
					item['name'] = 'Favoris (Séries)'
				if item.get('action') in ('watched_movies', 'watched_tvshows'):
					item['name'] = 32475
				if item.get('action') == 'in_progress_tvshows':
					item['iconImage'] = 'recent.png'
				if self.list_name == 'MovieList' and item.get('action') == 'in_progress_movies':
					item['name'] = 33122
					item['progress_group'] = 'movie_root'
				if self.list_name == 'TVShowList' and item.get('action') == 'trakt_in_progress_tvshows':
					item['progress_group'] = 'tv_root'
				if self.list_name == 'TVShowList' and item.get('action') == 'favourites_tvshows':
					item['mode'] = 'navigator.favourites_series'
					item['fav_group'] = 'root'
					item.pop('action', None)
					item['name'] = 'Favoris (Séries)'
				if self.list_name == 'TVShowList' and item.get('action') == 'tmdb_tv_premieres':
					item['iconImage'] = 'dvd.png'
				if self.list_name == 'TVShowList' and item.get('action') == 'trakt_in_progress_tvshows':
					# Dans le menu Séries racine, « Vos suivis de lecture » doit suivre le suivi actif
					# de l'utilisateur : local alkoFlix, Trakt ou MDBList.
					item.pop('watched_indicators', None)
					item['hide_watched_items'] = 'true'
					item['name'] = 33122
					item['iconImage'] = 'watched.png'
				if self.list_name == 'TMDbCatalogueList':
					# v2.1.89 : la racine TMDb doit ouvrir le sommaire filtré de ses
					# six sections, et non l'ancien suivi global Films/Séries/Combiné.
					# On migre l'entrée native déjà enregistrée par la 2.1.88 sans
					# modifier les raccourcis personnalisés de l'utilisateur.
					if (item.get('mode') == 'navigator.in_progress'
						and str(item.get('name', '')) == 'Vos suivis de lecture'
						and str(item.get('external_list_item', 'False')).lower() != 'true'
						and str(item.get('shortcut_folder', 'False')).lower() != 'true'):
						item['mode'] = 'navigator.tmdb_catalogue_progress'
					tmdb_root_updates = {
						'MovieList': (32028, 'movies.png'),
						'TVShowList': (32029, 'tv.png'),
						'DocumentaryList': ('Docus & Télé', 'genre_documentary.png'),
						'FamilyList': ('Famille', 'genre_family.png'),
						'AnimationList': ('Dessins animés', 'genre_animation.png'),
						'AnimeList': ('Animés japonais', 'anime.png')
					}
					update = tmdb_root_updates.get(item.get('action'))
					if update and item.get('mode') == 'navigator.main' and str(item.get('external_list_item', 'False')).lower() != 'true':
						item['name'], item['iconImage'] = update
				if self.list_name == 'RootList':
					if (item.get('action') == 'TMDbCatalogueList'
						and item.get('mode') == 'navigator.main'
						and str(item.get('external_list_item', 'False')).lower() != 'true'
						and str(item.get('shortcut_folder', 'False')).lower() != 'true'):
						item['name'] = 'Catalogue TMDb'
						item['iconImage'] = 'special://home/addons/plugin.video.alkoflix/resources/skins/Default/Icones de menu/tmdb.png'
					if (item.get('action') == 'TraktCatalogueList'
						and item.get('mode') == 'navigator.main'
						and str(item.get('external_list_item', 'False')).lower() != 'true'
						and str(item.get('shortcut_folder', 'False')).lower() != 'true'):
						item['name'] = 'Catalogue Trakt'
						item['iconImage'] = 'special://home/addons/plugin.video.alkoflix/resources/skins/Default/Icones de menu/trakt.png'
					if item.get('mode') == 'navigator.my_content':
						item['name'] = 'Service(s)'
						item['iconImage'] = 'cle.png'
					if item.get('mode') == 'navigator.premium':
						item['name'] = 'Débrideur(s)'
					if item.get('action') == 'DocumentaryList':
						item['name'] = 'Docus & Télé'
						item['iconImage'] = 'genre_documentary.png'
					if item.get('action') == 'FamilyList':
						item['name'] = 'Famille'
						item['iconImage'] = 'genre_family.png'
					if item.get('mode') == 'catalogue.family_animation_root' or item.get('action') == 'AnimationList':
						item['name'] = 'Dessins animés'
						item['iconImage'] = 'genre_animation.png'
						item['mode'] = 'navigator.main'
						item['action'] = 'AnimationList'
				if self.list_name == 'AnimeList':
					# Les libellés du nouveau menu animé sont définis directement dans menu_lists.
					# L'ancien remappage ne doit plus écraser ces noms. On restaure toutefois
					# les icônes des entrées déjà présentes dans le cache utilisateur.
					if item.get('mode') == 'catalogue.native_anime':
						if item.get('native_type') == 'anime_series':
							item['iconImage'] = 'tv.png'
						elif item.get('native_type') == 'anime_movie':
							item['iconImage'] = 'movies.png'
				if self.list_name == 'AnimationMovieList':
					if item.get('action') == 'tmdb_movies_company' and str(item.get('company_id', '')) == '3':
						item['iconImage'] = 'pixar.png'
				if self.list_name == 'AnimeMovieList':
					if item.get('action') == 'tmdb_movies_company' and str(item.get('company_id', '')) == '10342':
						item['iconImage'] = 'ghibli.png'

				if self.list_name in ('AnimeSeriesList', 'AnimeMovieList'):
					anime_menu_updates = {
						('AnimeSeriesList', 'build_anime_calendar', '', ''): ('Calendrier', 'calender.png'),
						('AnimeSeriesList', 'build_tvshow_list', 'trakt_tvanime_trending', ''): ('Tendances', 'trending.png'),
						('AnimeSeriesList', 'build_tvshow_list', 'trakt_tvanime_most_watched', ''): ('Les plus vues', 'watched.png'),
						('AnimeSeriesList', 'build_tvshow_list', 'tmdb_tvanime_popular', ''): ('Populaire', 'popular.png'),
						('AnimeSeriesList', 'build_tvshow_list', 'tmdb_tvanime_random', ''): ('Aléatoires', 'shuffle.png'),
						('AnimeSeriesList', 'build_tvshow_list', 'tmdb_tvanime_premieres', ''): ('Nouveautés', 'fresh.png'),
						('AnimeSeriesList', 'catalogue.native_genres', '', 'anime_series'): ('Genres', 'genres.png'),
						('AnimeSeriesList', 'catalogue.native_years', '', 'anime_series'): ('Années', 'calender.png'),
						('AnimeMovieList', 'build_movie_list', 'trakt_moviesanime_trending', ''): ('Tendances', 'trending.png'),
						('AnimeMovieList', 'build_movie_list', 'trakt_moviesanime_most_watched', ''): ('Les plus vus', 'watched.png'),
						('AnimeMovieList', 'build_movie_list', 'tmdb_moviesanime_popular', ''): ('Populaire', 'popular.png'),
						('AnimeMovieList', 'build_movie_list', 'tmdb_moviesanime_random', ''): ('Aléatoires', 'shuffle.png'),
						('AnimeMovieList', 'build_movie_list', 'tmdb_moviesanime_latest_releases', ''): ('Nouveautés', 'dvd.png'),
						('AnimeMovieList', 'catalogue.native_genres', '', 'anime_movie'): ('Genres', 'genres.png'),
						('AnimeMovieList', 'catalogue.native_years', '', 'anime_movie'): ('Années', 'calender.png')
					}
					update_key = (self.list_name, item.get('mode', ''), item.get('action', ''), item.get('native_type', ''))
					if update_key in anime_menu_updates:
						item['name'], item['iconImage'] = anime_menu_updates[update_key]


		# Les favoris font maintenant partie des définitions de menus synchronisées.
		# Ils ne sont plus réinjectés dynamiquement ici, afin que l'éditeur de menus
		# puisse réellement les déplacer, retirer et restaurer comme les autres entrées.
		if self.list_name == 'AnimationMovieList':
			# Retire aussi les anciennes entrées Disney déjà gardées dans le cache/menu édité.
			# La liste TMDb publique utilisée restait vide côté addon malgré plusieurs routes.
			def _is_deprecated_disney_classics(item):
				action = str(item.get('action', ''))
				if action == 'tmdb_movies_disney_classics':
					return True
				if action == 'tmdb_movies_public_list' and str(item.get('list_id', '')) in ('338', '4768'):
					return True
				label = str(item.get('name', '')).lower()
				return 'disney' in label and ('classique' in label or 'classics' in label)

			contents = [i for i in contents if not _is_deprecated_disney_classics(i)]


		# Les favoris contextuels ne doivent vivre qu'à la racine du menu thématique.
		# Les anciens caches pouvaient garder des dossiers Favoris dans les sous-arborescences.
		contextual_submenus = (
			'DocumentaryMovieRootList', 'DocumentarySeriesRootList',
			'DocumentaryMovieDocumentaryList', 'DocumentaryTvMovieList',
			'DocumentarySeriesDocumentaryList', 'DocumentarySeriesRealityList',
			'DocumentarySeriesTalkshowList', 'DocumentarySeriesNewsList',
			'FamilyMovieList', 'FamilySeriesList',
			'AnimationMovieList', 'AnimationSeriesList',
			'AnimeMovieList', 'AnimeSeriesList'
		)
		if self.list_name in contextual_submenus:
			contents = [i for i in contents if not str(i.get('mode', '')).startswith('navigator.favourites_')]

		if self.list_name == 'FamilySeriesList':
			# Les anciennes entrées du sous-menu Séries familiales peuvent ne pas
			# contenir fav_type/family_type. Dans ce cas, le menu contextuel retombe
			# sur tvshow et inscrit le favori dans le panier global.
			normalized_contents = []
			for item in contents:
				item = dict(item)
				mode, action = str(item.get('mode', '')), str(item.get('action', ''))
				if mode == 'build_tvshow_list' and (action.startswith('tmdb_tv_family_') or action == 'tmdb_tv_networks'):
					item.setdefault('family_type', 'series_family')
					item.setdefault('fav_type', 'tv_family')
				elif mode.startswith('catalogue.family_'):
					item.setdefault('family_type', 'series_family')
				normalized_contents.append(item)
			contents = normalized_contents

		if self.list_name == 'FamilyList':
			# La racine Famille doit rester une porte d'entrée simple. Les anciens
			# raccourcis directs sont retirés des menus déjà en cache : ils vivent
			# maintenant dans Films familiaux ou Séries familiales.
			legacy_family_root_modes = (
				'catalogue.family_animation_root',
				'catalogue.family_genre_groups',
				'catalogue.family_provider_groups',
				'catalogue.family_amazon_channel_groups',
				'catalogue.family_kids_networks'
			)
			contents = [i for i in contents if i.get('mode') not in legacy_family_root_modes]


		if self.list_name in ('MovieList', 'TVShowList'):
			# Les anciens raccourcis « À venir » peuvent rester dans le cache utilisateur
			# après une mise à jour. Ils sont retirés sans toucher aux autres entrées.
			legacy_upcoming_actions = ('tmdb_movies_upcoming', 'tmdb_tv_upcoming')
			contents = [i for i in contents if i.get('action') not in legacy_upcoming_actions]

		if self.list_name == 'AnimeList':
			# Depuis la v1.3.6, la racine Animés japonais sert uniquement de porte d'entrée.
			# Les accès séries/films restent disponibles dans leurs sous-dossiers dédiés.
			def _is_legacy_anime_root_item(item):
				mode = item.get('mode', '')
				action = item.get('action', '')
				if mode in ('build_anime_calendar', 'catalogue.native_anime_groups', 'catalogue.native_anime_year_groups', 'catalogue.native_anime_provider_groups'):
					return True
				if mode in ('navigator.anime_genres', 'navigator.anime_years'):
					return True
				if mode == 'build_tvshow_list' and action.startswith(('tmdb_tvanime_', 'trakt_tvanime_')):
					return True
				if mode == 'build_movie_list' and action.startswith(('tmdb_moviesanime_', 'trakt_moviesanime_')):
					return True
				return False
			contents = [i for i in contents if not _is_legacy_anime_root_item(i)]

		# Le catalogue oersonnalisé est optionnel : il apparaît au menu racine uniquement
		# si un manifest personnalisé est configuré dans les réglages.
		if self.list_name == 'RootList':
			contents = list(contents)
			normalized = []
			has_family_menu = False
			has_family_animation_menu = False
			for item in contents:
				if item.get('mode') == 'navigator.discover_main':
					continue
				if item.get('action') == 'DocumentaryList':
					item['name'] = 'Docus & Télé'
					item['iconImage'] = 'genre_documentary.png'
				if item.get('action') == 'FamilyList':
					if has_family_menu: continue
					item['name'] = 'Famille'
					item['iconImage'] = 'genre_family.png'
					has_family_menu = True
				if item.get('mode') == 'catalogue.family_animation_root' or item.get('action') == 'AnimationList':
					if has_family_animation_menu: continue
					item['name'] = 'Dessins animés'
					item['iconImage'] = 'genre_animation.png'
					item['mode'] = 'navigator.main'
					item['action'] = 'AnimationList'
					has_family_animation_menu = True
				normalized.append(item)
			contents = normalized
			# Ne pas réinjecter automatiquement le menu Dessins animés s'il a été retiré
			# depuis l'éditeur de menus. La restauration doit rester contrôlée par
			# l'éditeur, afin de respecter les menus personnalisés de l'utilisateur.
			if parental_control.hide_anime_menu():
				contents = [i for i in contents if i.get('action') != 'AnimeList']
			# Le Catalogue personnalisé est géré par _sync_default_menu_updates().
			# Il ne doit pas être injecté à l'affichage seulement, sinon l'éditeur de menus
			# reçoit une position qui n'existe pas dans la liste sauvegardée.
			# Résultat : impossible de le déplacer/retirer proprement.
			if not self._custom_catalogue_enabled():
				contents = [i for i in contents if i.get('mode') != 'catalogue.root']
			if not self._alkopaste_catalogue_enabled():
				contents = [i for i in contents if i.get('mode') != 'catalogue.alkopaste_root']
		if self.list_name == 'TMDbCatalogueList' and parental_control.hide_anime_menu():
			contents = [i for i in contents if i.get('action') != 'AnimeList']
		contents = self._ensure_required_favourites_shortcuts(contents)
		add_items(handle, list(build_main_lists()))
		self._end_directory()

	def _ensure_required_favourites_shortcuts(self, contents):
		# Correctif de sécurité v1.4.17 : certains dossiers sont structurels.
		# Ils doivent rester visibles même si une ancienne liste utilisateur/cache
		# ne contient plus l'entrée par défaut. On couvre aussi Personnes et les
		# quatre familles de Sagas, pas seulement Films/Séries/Famille/Docus/Anime.
		required_map = {
			'MovieList': [
				{'name': 'Sagas', 'iconImage': 'sets.png', 'mode': 'navigator.main', 'action': 'SagasMovieList'},
				{'name': 'Favoris (Films)', 'iconImage': 'favourites.png', 'mode': 'build_movie_list', 'action': 'favourites_movies', 'fav_type': 'movie'}
			],
			'TVShowList': [
				{'name': 'Favoris (Séries)', 'iconImage': 'favourites.png', 'mode': 'navigator.favourites_series', 'fav_group': 'root'}
			],
			'DocumentaryList': [
				{'name': 'Favoris', 'iconImage': 'favourites.png', 'mode': 'navigator.favourites_documentary'}
			],
			'FamilyList': [
				{'name': 'Favoris', 'iconImage': 'favourites.png', 'mode': 'navigator.favourites_family'}
			],
			'AnimationList': [
				{'name': 'Favoris', 'iconImage': 'favourites.png', 'mode': 'navigator.favourites_animation'}
			],
			'AnimeList': [
				{'name': 'Favoris', 'iconImage': 'favourites.png', 'mode': 'navigator.favourites_anime'}
			],
			'PeopleList': [
				{'name': 'Favoris', 'iconImage': 'favourites.png', 'mode': 'people.favourites'}
			],
			'FamilyMovieList': [
				{'name': 'Sagas', 'iconImage': 'sets.png', 'mode': 'navigator.main', 'action': 'SagasFamilyList'}
			],
			'AnimationMovieList': [
				{'name': 'Sagas', 'iconImage': 'sets.png', 'mode': 'navigator.main', 'action': 'SagasAnimationList'}
			],
			'AnimeMovieList': [
				{'name': 'Sagas', 'iconImage': 'sets.png', 'mode': 'navigator.main', 'action': 'SagasAnimeList'}
			],
			'SagasMovieList': [
				{'name': 'Favoris', 'iconImage': 'favourites.png', 'mode': 'catalogue.sagas_favourites', 'saga_type': 'movie', 'fav_type': 'collection'}
			],
			'SagasFamilyList': [
				{'name': 'Favoris', 'iconImage': 'favourites.png', 'mode': 'catalogue.sagas_favourites', 'saga_type': 'family', 'fav_type': 'collection_family'}
			],
			'SagasAnimationList': [
				{'name': 'Favoris', 'iconImage': 'favourites.png', 'mode': 'catalogue.sagas_favourites', 'saga_type': 'animation', 'fav_type': 'collection_animation'}
			],
			'SagasAnimeList': [
				{'name': 'Favoris', 'iconImage': 'favourites.png', 'mode': 'catalogue.sagas_favourites', 'saga_type': 'anime', 'fav_type': 'collection_anime'}
			]
		}
		required_items = required_map.get(self.list_name)
		if not required_items: return contents
		contents = [dict(i) for i in contents]
		removed_keys = nc.get_removed_keys(self.list_name)
		try:
			default_contents, edited_contents = nc.get_main_lists(self.list_name)
			inferred_removed = nc.infer_removed_keys(default_contents, edited_contents)
			if inferred_removed:
				removed_keys.update(inferred_removed)
				nc.set_removed_keys(self.list_name, removed_keys)
		except Exception:
			pass
		if removed_keys:
			contents = [i for i in contents if self._menu_item_key(i) not in removed_keys]
		changed = False
		for required in required_items:
			req_key = self._menu_item_key(required)
			if req_key in removed_keys: continue
			found = False
			for item in contents:
				if self._menu_item_key(item) == req_key or (item.get('mode') == required.get('mode') and item.get('action', '') == required.get('action', '')):
					# On répare l'entrée existante au lieu d'en créer une deuxième.
					if item != dict(item, **required):
						item.update(required)
						changed = True
					found = True
					break
			if found: continue
			# Insertion douce : après l'entrée précédente dans le menu par défaut, sinon à la fin.
			insert_at = len(contents)
			try:
				from modules.menu_lists import main_menus
				defaults = list(main_menus.get(self.list_name) or [])
				default_keys = [self._menu_item_key(i) for i in defaults]
				if req_key in default_keys:
					idx = default_keys.index(req_key)
					content_keys = [self._menu_item_key(i) for i in contents]
					for previous in reversed(defaults[:idx]):
						prev_key = self._menu_item_key(previous)
						if prev_key in content_keys:
							insert_at = content_keys.index(prev_key) + 1
							break
			except Exception:
				pass
			contents.insert(insert_at, dict(required))
			changed = True
		if changed:
			try:
				default_contents, edited_contents = nc.get_main_lists(self.list_name)
				if edited_contents: nc.set_list(self.list_name, 'edited', contents)
			except Exception:
				pass
		return contents

	def _menu_item_key(self, item):
		return menu_item_key(item)

	def _custom_catalogue_enabled(self):
		try:
			from catalogue.catalogs import has_custom_manifest
			return bool(has_custom_manifest())
		except:
			return False

	def _custom_catalogue_item(self):
		try:
			from catalogue.catalogs import custom_manifest_label, custom_manifest_icon
			return {'name': custom_manifest_label(), 'iconImage': custom_manifest_icon(), 'mode': 'catalogue.root'}
		except:
			return {'name': 'Catalogue personnalisé', 'iconImage': 'folder.png', 'mode': 'catalogue.root'}

	def _alkopaste_catalogue_enabled(self):
		# v2.1.77 : le Catalogue alkoPaste fait désormais partie du catalogue natif
		# d'alkoFlix. Il est toujours disponible et n'a plus d'interrupteur utilisateur.
		return True

	def _alkopaste_catalogue_item(self):
		return {'name': 'Catalogue alkoPaste', 'iconImage': 'marque-page.png', 'mode': 'catalogue.alkopaste_root'}

	def _normalize_series_menu_updates(self, contents):
		# Nettoie les listes Séries déjà sauvegardées dans navigator.db/cache.
		# Le menu « Diffusées aujourd’hui » a été retiré du menu Séries racine,
		# et « Nouveautés » doit partager l’icône des nouveautés du menu Films.
		if self.list_name != 'TVShowList':
			return contents
		new_contents = []
		changed = False
		for item in contents:
			item = dict(item)
			if item.get('action') == 'tmdb_tv_airing_today':
				changed = True
				continue
			if item.get('action') == 'tmdb_tv_premieres' and item.get('iconImage') != 'dvd.png':
				item['iconImage'] = 'dvd.png'
				changed = True
			new_contents.append(item)
		if changed:
			try:
				default, edited = nc.get_main_lists(self.list_name)
				if edited:
					nc.set_list(self.list_name, 'edited', new_contents)
			except Exception:
				pass
		return new_contents

	def _normalize_tmdb_viewing_routes(self, contents):
		"""Aligne tous les dossiers natifs « Vos suivis de lecture » du Catalogue TMDb.

		Le Catalogue alkoPaste transporte une section de catalogue en plus du groupe
		éditorial. Le Catalogue TMDb, lui, repose uniquement sur ``progress_group``.
		Cette normalisation corrige donc les anciennes entrées déjà présentes dans le
		cache navigateur sans toucher aux raccourcis ajoutés/personnalisés.
		"""
		mapping = {
			'TMDbCatalogueList': ('navigator.tmdb_catalogue_progress', None),
			'MovieList': ('navigator.viewing_movies', 'movie_root'),
			'TVShowList': ('navigator.viewing_tvshows', 'tv_root'),
			'DocumentaryList': ('navigator.viewing_combined', 'documentary'),
			'FamilyList': ('navigator.viewing_combined', 'family'),
			'AnimationList': ('navigator.viewing_combined', 'animation'),
			'AnimeList': ('navigator.viewing_combined', 'anime'),
			'FamilyMovieList': ('navigator.viewing_movies', 'movie_family'),
			'FamilySeriesList': ('navigator.viewing_tvshows', 'series_family'),
			'AnimationMovieList': ('navigator.viewing_movies', 'movie_animation'),
			'AnimationSeriesList': ('navigator.viewing_tvshows', 'series_animation'),
			'AnimeMovieList': ('navigator.viewing_movies', 'anime_movie'),
			'AnimeSeriesList': ('navigator.viewing_tvshows', 'anime_series'),
			'DocumentaryMovieRootList': ('navigator.viewing_movies', 'documentary'),
			'DocumentarySeriesRootList': ('navigator.viewing_tvshows', 'documentary'),
			'DocumentaryMovieDocumentaryList': ('navigator.viewing_movies', 'movie_documentary'),
			'DocumentaryTvMovieList': ('navigator.viewing_movies', 'movie_tv_movie'),
			'DocumentarySeriesDocumentaryList': ('navigator.viewing_tvshows', 'series_documentary'),
			'DocumentarySeriesRealityList': ('navigator.viewing_tvshows', 'series_reality'),
			'DocumentarySeriesTalkshowList': ('navigator.viewing_tvshows', 'series_talkshow'),
			'DocumentarySeriesNewsList': ('navigator.viewing_tvshows', 'series_news')
		}
		target = mapping.get(self.list_name)
		if not target: return contents
		mode, progress_group = target
		viewing_modes = {
			'navigator.in_progress', 'navigator.tmdb_catalogue_progress',
			'navigator.viewing_movies', 'navigator.viewing_tvshows',
			'navigator.viewing_combined', 'navigator.in_progress_combined'
		}
		changed = False
		result = []
		seen_native_viewing = False
		for source_item in contents:
			item = dict(source_item)
			native = (str(item.get('external_list_item', 'False')).lower() != 'true'
				and str(item.get('shortcut_folder', 'False')).lower() != 'true')
			is_viewing_entry = item.get('mode') in viewing_modes
			if native and is_viewing_entry:
				# Un menu TMDb natif ne possède qu'une porte « Vos suivis de lecture ».
				# Si une ancienne migration en a laissé deux, conserver la première et
				# laisser les raccourcis explicitement ajoutés (external_list_item) intacts.
				if seen_native_viewing:
					changed = True
					continue
				seen_native_viewing = True
				before = dict(item)
				item['mode'] = mode
				if progress_group is None:
					item.pop('progress_group', None)
				else:
					item['progress_group'] = progress_group
				# Une route TMDb native ne doit jamais hériter d'un filtre d'IDs alkoPaste.
				for key in ('progress_catalogue_section', 'progress_movie_catalogue_section', 'progress_tv_catalogue_section'):
					item.pop(key, None)
				if str(item.get('name', '')) in ('Vos visionnages en cours', '33122'):
					item['name'] = 'Vos suivis de lecture'
				if item != before: changed = True
			result.append(item)
		if changed:
			try:
				_, edited_contents = nc.get_main_lists(self.list_name)
				if edited_contents is not None: nc.set_list(self.list_name, 'edited', result)
			except Exception:
				pass
		return result

	def _tmdb_catalogue_connected_accounts(self):
		# Utilise les mêmes marqueurs de connexion robustes que le Catalogue alkoPaste
		# afin qu'un compte restauré/ancien apparaisse de façon identique dans les deux catalogues.
		try:
			from catalogue.catalogs import _alkopaste_account_connected as account_connected
		except Exception:
			trakt_status, tmdb_status, mdblist_status = self._my_content_statuses()
			account_connected = lambda service: {'trakt': trakt_status, 'tmdb': tmdb_status, 'mdblist': mdblist_status}.get(service, False)
		accounts = []
		if account_connected('trakt'):
			accounts.append({'name': 'Trakt', 'iconImage': 'trakt.png', 'mode': 'catalogue.tmdb_account', 'action': 'tmdb_account_trakt', 'catalogue_account': 'trakt'})
		if account_connected('mdblist'):
			accounts.append({'name': 'MDBList', 'iconImage': 'mdblist.png', 'mode': 'catalogue.tmdb_account', 'action': 'tmdb_account_mdblist', 'catalogue_account': 'mdblist'})
		if account_connected('tmdb'):
			accounts.append({'name': 'TMDb', 'iconImage': 'tmdb_small.png', 'mode': 'catalogue.tmdb_account', 'action': 'tmdb_account_tmdb', 'catalogue_account': 'tmdb'})
		return accounts

	def _sync_tmdb_catalogue_connected_accounts(self, contents):
		"""Expose les comptes connectés directement à la racine Catalogue TMDb.

		Les dossiers sont dynamiques : ils apparaissent à la connexion et disparaissent
		à la déconnexion. Chaque compte ouvre ensuite Films / Séries. Les raccourcis
		externes ajoutés par l'utilisateur ne sont jamais touchés.
		"""
		if self.list_name != 'TMDbCatalogueList':
			return contents
		try:
			contents = [dict(i) for i in (contents or [])]
			accounts = self._tmdb_catalogue_connected_accounts()
			active_keys = set(self._menu_item_key(i) for i in accounts)
			removed_keys = nc.get_removed_keys(self.list_name)
			changed = False
			filtered = []
			for item in contents:
				is_custom = (str(item.get('external_list_item', 'False')).lower() == 'true'
					or str(item.get('shortcut_folder', 'False')).lower() == 'true')
				if not is_custom and item.get('mode') == 'catalogue.tmdb_account':
					key = self._menu_item_key(item)
					if key not in active_keys:
						changed = True
						continue
				filtered.append(item)
			contents = filtered
			keys = [self._menu_item_key(i) for i in contents]
			# Même logique visuelle qu'alkoPaste : les comptes arrivent après Personnes
			# et avant Recherche / Favoris / Vos suivis de lecture.
			insert_at = len(contents)
			for idx, item in enumerate(contents):
				if item.get('mode') in ('navigator.search', 'navigator.favourites', 'navigator.tmdb_catalogue_progress'):
					insert_at = idx
					break
			for account in accounts:
				key = self._menu_item_key(account)
				if key in keys or key in removed_keys:
					continue
				contents.insert(insert_at, dict(account))
				keys.insert(insert_at, key)
				insert_at += 1
				changed = True
			if changed:
				_, edited = nc.get_main_lists(self.list_name)
				if edited is not None:
					nc.set_list(self.list_name, 'edited', contents)
			return contents
		except Exception as e:
			try: ku.logger('TMDb catalogue account sync error', str(e))
			except: pass
			return contents

	def _remove_deprecated_tmdb_connected_lists(self, contents):
		"""Retire l'ancien dossier natif « Listes » de Films et Séries TMDb.

		Les services connectés et leurs listes restent disponibles depuis Service(s).
		On ne supprime pas un raccourci explicitement ajouté/personnalisé par l'utilisateur.
		"""
		if self.list_name not in ('MovieList', 'TVShowList'):
			return contents
		expected_type = 'movie' if self.list_name == 'MovieList' else 'tvshow'
		result = []
		changed = False
		for source_item in contents:
			item = dict(source_item)
			is_native = (str(item.get('external_list_item', 'False')).lower() != 'true'
				and str(item.get('shortcut_folder', 'False')).lower() != 'true')
			if (is_native and item.get('mode') == 'navigator.connected_lists'
				and item.get('menu_type', expected_type) == expected_type):
				changed = True
				continue
			result.append(item)
		if changed:
			try:
				_, edited_contents = nc.get_main_lists(self.list_name)
				if edited_contents is not None:
					nc.set_list(self.list_name, 'edited', result)
			except Exception:
				pass
		return result

	def _remove_deprecated_animation_amazon_channels(self, contents):
		# Retire les anciens raccourcis Amazon Channels déjà présents dans les menus
		# édités/cache utilisateur des sous-sections Dessins animés. Le changement de
		# menu_lists.py empêche les nouvelles installations de les recevoir, mais les
		# listes déjà sauvegardées doivent être nettoyées à l'affichage.
		if self.list_name not in ('AnimationMovieList', 'AnimationSeriesList'):
			return contents
		deprecated_family_type = 'movie_animation' if self.list_name == 'AnimationMovieList' else 'series_animation'
		new_contents = []
		changed = False
		for item in contents:
			mode = str(item.get('mode', '') or '')
			name = str(item.get('name', '') or '').lower()
			family_type = str(item.get('family_type', '') or '')
			is_deprecated = (
				mode == 'catalogue.family_amazon_channels'
				and (family_type in ('', deprecated_family_type) or 'amazon channels' in name)
			)
			if is_deprecated:
				changed = True
				continue
			new_contents.append(item)
		if changed:
			try:
				default, edited = nc.get_main_lists(self.list_name)
				if edited:
					nc.set_list(self.list_name, 'edited', new_contents)
			except Exception:
				pass
		return new_contents

	def _normalize_contextual_favourites_routes(self, contents):
		# Corrige les menus thématiques déjà en cache qui pointaient encore vers
		# les favoris globaux. Le dossier Favoris de Famille/Docus/Animation/Anime
		# doit ouvrir son panier spécialisé, sinon les favoris se mélangent.
		context = {
			'DocumentaryList': 'navigator.favourites_documentary',
			'FamilyList': 'navigator.favourites_family',
			'AnimationList': 'navigator.favourites_animation',
			'AnimeList': 'navigator.favourites_anime'
		}.get(self.list_name)
		if not context: return contents
		new_contents, found = [], False
		for item in contents:
			item = dict(item)
			mode = str(item.get('mode') or '')
			name = str(item.get('name') or '').strip().lower()
			icon = str(item.get('iconImage') or '')
			is_favourites_item = (
				mode == 'navigator.favourites'
				or mode.startswith('navigator.favourites_')
				or (name in ('favoris', '32453') and 'favourites' in icon)
			)
			if is_favourites_item:
				if found: continue
				item.update({'name': 'Favoris', 'iconImage': 'favourites.png', 'mode': context})
				for key in ('action', 'fav_group', 'group', 'fav_type', 'family_type', 'documentary_type', 'native_type', 'saga_type'):
					item.pop(key, None)
				found = True
			new_contents.append(item)
		return new_contents

	def _normalize_sagas_favourites_routes(self, contents):
		# Les anciennes listes Sagas déjà en cache ouvraient toujours le dossier
		# Favoris global. On réinjecte ici le contexte du menu parent sans écraser
		# les déplacements faits dans l'éditeur de menus.
		saga_context = {
			'SagasMovieList': ('movie', 'collection'),
			'SagasFamilyList': ('family', 'collection_family'),
			'SagasAnimationList': ('animation', 'collection_animation'),
			'SagasAnimeList': ('anime', 'collection_anime')
		}.get(self.list_name)
		if not saga_context: return contents
		saga_type, fav_type = saga_context
		normalized = []
		for item in contents:
			item = dict(item)
			if item.get('mode') == 'catalogue.sagas_favourites':
				item['saga_type'] = saga_type
				item['fav_type'] = fav_type
			elif item.get('mode') == 'build_movie_list' and item.get('action') == 'tmdb_movies_curated_collections':
				item['saga_type'] = saga_type
				item['fav_type'] = fav_type
			elif item.get('mode') == 'search_history' and item.get('action') == 'tmdb_collections':
				item['saga_type'] = saga_type
				item['fav_type'] = fav_type
			normalized.append(item)
		return normalized

	def _migrate_root_to_tmdb_catalogue(self, contents):
		"""Migration douce de l'ancienne racine vers Catalogue TMDb.

		Les six actions historiques ne sont jamais renommées : MovieList,
		TVShowList, DocumentaryList, FamilyList, AnimationList et AnimeList restent
		des destinations publiques valides pour les widgets Kodi et raccourcis.
		Seules leurs entrées natives de l'ancienne RootList sont déplacées visuellement.
		"""
		if self.list_name != 'RootList': return contents
		legacy_actions = ('MovieList', 'TVShowList', 'DocumentaryList', 'FamilyList', 'AnimationList', 'AnimeList')

		def _is_legacy_native(item):
			try:
				return (
					item.get('mode') == 'navigator.main'
					and item.get('action') in legacy_actions
					and str(item.get('external_list_item', 'False')).lower() != 'true'
					and str(item.get('shortcut_folder', 'False')).lower() != 'true'
				)
			except Exception:
				return False

		try:
			from modules.menu_lists import main_menus
			tmdb_defaults = [dict(i) for i in (main_menus.get('TMDbCatalogueList') or [])]
			defaults_by_action = {i.get('action'): i for i in tmdb_defaults if i.get('action') in legacy_actions}
			root_default, root_edited = nc.get_main_lists('RootList')

			# Si l'ancienne racine avait été personnalisée, on transpose l'ordre et
			# les retraits de ces six dossiers vers la nouvelle liste. On ne touche pas
			# à une TMDbCatalogueList déjà personnalisée : après la migration, elle
			# appartient entièrement à l'utilisateur.
			tmdb_edited = nc.get_list('TMDbCatalogueList', 'edited')
			tmdb_removed = nc.get_removed_keys('TMDbCatalogueList')
			root_removed = nc.get_removed_keys('RootList')
			tmdb_root_key = self._menu_item_key({'name': 'Catalogue TMDb', 'iconImage': 'special://home/addons/plugin.video.alkoflix/resources/skins/Default/Icones de menu/tmdb.png', 'mode': 'navigator.main', 'action': 'TMDbCatalogueList'})
			root_has_tmdb = any(i.get('mode') == 'navigator.main' and i.get('action') == 'TMDbCatalogueList' for i in (root_edited or []))
			legacy_default = any(_is_legacy_native(i) for i in (root_default or []))
			legacy_edited = any(_is_legacy_native(i) for i in (root_edited or []))
			should_migrate_custom = (
				root_edited is not None
				and tmdb_edited is None
				and not tmdb_removed
				and tmdb_root_key not in root_removed
				and not root_has_tmdb
				and (legacy_default or legacy_edited or any(i.get('action') == 'TMDbCatalogueList' for i in (root_default or [])))
			)
			tmdb_insert_at = None
			if should_migrate_custom:
				seen_actions = []
				legacy_positions = []
				for position, item in enumerate(root_edited):
					if not _is_legacy_native(item): continue
					legacy_positions.append(position)
					action = item.get('action')
					if action not in seen_actions: seen_actions.append(action)
				# Le nouveau dossier prend l'emplacement du premier ancien dossier TMDb.
				# Si les six avaient été retirés, on le place au début plutôt que de le
				# laisser apparaître arbitrairement à la fin d'une racine personnalisée.
				tmdb_insert_at = min(legacy_positions) if legacy_positions else 0
				# Une ancienne racine où les six dossiers avaient tous été retirés ne
				# doit pas produire un nouveau Catalogue TMDb impossible à restaurer.
				# Dans ce cas extrême, on repart simplement du nouveau contenu par défaut.
				if seen_actions:
					migrated = [dict(defaults_by_action[a]) for a in seen_actions if a in defaults_by_action]
					missing = [dict(defaults_by_action[a]) for a in legacy_actions if a not in seen_actions and a in defaults_by_action]
					if missing: nc.mark_removed_items('TMDbCatalogueList', missing)
					if migrated and (missing or tuple(seen_actions) != legacy_actions):
						nc.set_list('TMDbCatalogueList', 'edited', migrated)

			# Retire uniquement les six entrées natives de l'ancienne racine. Une copie
			# ajoutée volontairement via l'éditeur porte external_list_item=True et est
			# donc conservée exactement à sa place.
			if root_edited is None:
				# Racine jamais personnalisée : ne vider la liste qu'une seule fois,
				# uniquement lorsque le cache par défaut contient encore l'ancienne
				# structure avec les six dossiers TMDb à la racine. La synchro qui suit
				# reconstruit alors le nouveau défaut dans le bon ordre.
				#
				# Important : une fois le cache déjà migré, renvoyer [] ici vidait la
				# racine à chaque nouvelle ouverture puisque _sync_default_menu_updates()
				# constatait ensuite que le défaut était déjà à jour et ne reconstruisait
				# plus rien.
				if legacy_default:
					return []
				return contents
			cleaned = [dict(i) for i in contents if not _is_legacy_native(i)]
			if tmdb_insert_at is not None and not any(i.get('mode') == 'navigator.main' and i.get('action') == 'TMDbCatalogueList' for i in cleaned):
				tmdb_root_item = {'name': 'Catalogue TMDb', 'iconImage': 'special://home/addons/plugin.video.alkoflix/resources/skins/Default/Icones de menu/tmdb.png', 'mode': 'navigator.main', 'action': 'TMDbCatalogueList'}
				cleaned.insert(min(max(int(tmdb_insert_at), 0), len(cleaned)), tmdb_root_item)
			if cleaned != list(contents):
				nc.set_list('RootList', 'edited', cleaned)
			return cleaned
		except Exception as e:
			try: ku.logger('TMDb root menu migration error', '%s' % e)
			except: pass
			return [dict(i) for i in contents if not _is_legacy_native(i)]

	def _migrate_viewing_folder_entries(self, contents):
		# v2.1.55 : remplace seulement les anciennes entrées NATIVES de suivi par le
		# nouveau dossier. Les raccourcis externes/personnalisés sont laissés intacts.
		try:
			if self.list_name not in ('MovieList', 'TVShowList'):
				return contents
			def native(item):
				return str(item.get('external_list_item', 'False')).lower() != 'true' and str(item.get('shortcut_folder', 'False')).lower() != 'true'
			if self.list_name == 'MovieList':
				is_old = lambda i: native(i) and i.get('action') in ('watched_movies', 'in_progress_movies')
				folder = {'name': 'Vos suivis de lecture', 'iconImage': 'watched.png', 'mode': 'navigator.viewing_movies', 'progress_group': 'movie_root'}
			elif self.list_name == 'TVShowList':
				is_old = lambda i: native(i) and (i.get('action') in ('watched_tvshows', 'in_progress_tvshows', 'trakt_in_progress_tvshows') or i.get('mode') in ('build_in_progress_episode', 'build_next_episode'))
				folder = {'name': 'Vos suivis de lecture', 'iconImage': 'watched.png', 'mode': 'navigator.viewing_tvshows', 'progress_group': 'tv_root'}
			positions = [idx for idx, item in enumerate(contents) if is_old(item)]
			if not positions: return contents
			insert_at = min(positions)
			result = [dict(item) for item in contents if not is_old(item)]
			if not any(native(i) and i.get('mode') == folder['mode'] for i in result):
				result.insert(min(insert_at, len(result)), folder)
			_, edited = nc.get_main_lists(self.list_name)
			if edited is not None: nc.set_list(self.list_name, 'edited', result)
			return result
		except Exception as e:
			try: ku.logger('viewing folder migration error', '%s | %s' % (self.list_name, e))
			except: pass
			return contents

	def _sync_default_menu_updates(self, contents):
		try:
			from modules.menu_lists import main_menus
			if self.list_name not in main_menus: return contents
			default_contents, edited_contents = nc.get_main_lists(self.list_name)
			removed_keys = nc.get_removed_keys(self.list_name)
			# Compatibilité avec les menus déjà personnalisés avant ce correctif :
			# si une entrée existait dans l'ancien menu par défaut mais pas dans la liste
			# éditée, on la considère comme supprimée volontairement.
			inferred_removed = nc.infer_removed_keys(default_contents, edited_contents)
			if inferred_removed:
				removed_keys.update(inferred_removed)
				nc.set_removed_keys(self.list_name, removed_keys)
			new_defaults = list(main_menus[self.list_name])
			if self.list_name == 'TraktCatalogueList':
				from modules.menu_lists import trakt_catalogue_categories
				legacy_modes = {item['mode'] for item in trakt_catalogue_categories}
				contents = [item for item in contents if item.get('mode') not in legacy_modes
					or str(item.get('external_list_item', '')).lower() == 'true'
					or str(item.get('shortcut_folder', '')).lower() == 'true']
			if self.list_name in (
				'TVShowList', 'FamilySeriesList', 'AnimationSeriesList', 'AnimeSeriesList',
				'DocumentarySeriesRootList', 'DocumentarySeriesDocumentaryList',
				'DocumentarySeriesRealityList', 'DocumentarySeriesTalkshowList', 'DocumentarySeriesNewsList',
			):
				def retired_calendar(item):
					mode = item.get('mode')
					is_tmdb_calendar = mode == 'navigator.catalogue_calendar' and not item.get('catalogue_section')
					is_old_anime_calendar = self.list_name == 'AnimeSeriesList' and mode == 'build_anime_calendar'
					return ((is_tmdb_calendar or is_old_anime_calendar)
						and str(item.get('external_list_item', '')).lower() != 'true'
						and str(item.get('shortcut_folder', '')).lower() != 'true')
				contents = [item for item in contents if not retired_calendar(item)]
				if edited_contents is not None:
					pruned = [item for item in edited_contents if not retired_calendar(item)]
					if pruned != edited_contents:
						nc.set_list(self.list_name, 'edited', pruned)
						edited_contents = pruned
			if self.list_name in ('TMDbCatalogueList', 'AlkoPasteCatalogueList'):
				# v2.3.2 : harmonise uniquement les entrées Discover natives déjà enregistrées.
				# Les raccourcis externes, dossiers personnels et noms personnalisés restent intacts.
				discover_mode = 'discover.catalogue'
				discover_name = {
					'TMDbCatalogueList': 'Découvrir TMDb',
					'AlkoPasteCatalogueList': 'Découvrir alkoPaste'
				}[self.list_name]
				legacy_names = ('Discover', 'Discover TMDb', 'Discover Trakt', 'Découvrir TMDb')
				updated_discover = []
				for discover_item in contents:
					discover_item = dict(discover_item)
					is_native = (str(discover_item.get('external_list_item', 'False')).lower() != 'true'
						and str(discover_item.get('shortcut_folder', 'False')).lower() != 'true')
					if (discover_item.get('mode') == discover_mode and is_native
						and str(discover_item.get('name') or '') in legacy_names):
						discover_item['name'] = discover_name
					updated_discover.append(discover_item)
				contents = updated_discover
			if self.list_name == 'RootList':
				# v2.1.34 : Catalogue TMDb doit utiliser l'icône de menu afin que
				# resource.images.alkodicons.coal puisse substituer sa variante Coal.
				# Les v2.1.32/33 ont pu enregistrer 'tmdb.png' (media) dans RootList ;
				# on corrige uniquement cette entrée native, sans toucher aux raccourcis
				# personnalisés ajoutés par l'utilisateur.
				tmdb_menu_icon = 'special://home/addons/plugin.video.alkoflix/resources/skins/Default/Icones de menu/tmdb.png'
				updated_root = []
				search_menu_icon = 'special://home/addons/plugin.video.alkoflix/resources/skins/Default/Icones de menu/recherche.png'
				for root_item in contents:
					root_item = dict(root_item)
					is_native = (str(root_item.get('external_list_item', 'False')).lower() != 'true'
						and str(root_item.get('shortcut_folder', 'False')).lower() != 'true')
					if (root_item.get('mode') == 'navigator.main'
						and root_item.get('action') == 'TMDbCatalogueList' and is_native):
						root_item['iconImage'] = tmdb_menu_icon
					elif (root_item.get('mode') == 'navigator.search' and is_native
						and str(root_item.get('iconImage') or '') in ('', 'search.png', search_menu_icon)):
						root_item['iconImage'] = search_menu_icon
					updated_root.append(root_item)
				contents = updated_root
				# Les catalogues sont regroupés au début de la racine : TMDb, Trakt,
				# alkoPaste puis manifest externe. Les utilisateurs qui les ont déjà
				# déplacés dans un menu édité conservent toutefois leur propre position.
				catalogue_insert_at = 1
				for idx, root_default_item in enumerate(new_defaults):
					if root_default_item.get('action') == 'TraktCatalogueList':
						catalogue_insert_at = idx + 1
						break
				alkopaste_item = self._alkopaste_catalogue_item()
				alkopaste_key = self._menu_item_key(alkopaste_item)
				if self._alkopaste_catalogue_enabled():
					if not any(self._menu_item_key(i) == alkopaste_key for i in new_defaults):
						new_defaults.insert(min(catalogue_insert_at, len(new_defaults)), alkopaste_item)
					catalogue_insert_at += 1
					updated_contents = []
					for item in contents:
						if self._menu_item_key(item) == alkopaste_key:
							item = dict(item)
							if str(item.get('name') or '') in ('Catalogue des alKODIques', 'Catalogue alkoPastes', 'Catalogue alkoPaste'):
								item['name'] = alkopaste_item.get('name', item.get('name'))
							item['iconImage'] = alkopaste_item.get('iconImage', item.get('iconImage'))
						updated_contents.append(item)
					contents = updated_contents
				else:
					contents = [i for i in contents if self._menu_item_key(i) != alkopaste_key]
				custom_item = self._custom_catalogue_item()
				custom_key = self._menu_item_key(custom_item)
				if self._custom_catalogue_enabled():
					if not any(self._menu_item_key(i) == custom_key for i in new_defaults):
						new_defaults.insert(min(catalogue_insert_at, len(new_defaults)), custom_item)
					# Met à jour l'icône du catalogue personnalisé même si l'utilisateur a
					# déplacé ou renommé le dossier. Le nom n'est forcé que pour l'entrée
					# générique, afin de respecter l'éditeur de menus.
					updated_contents = []
					for item in contents:
						if self._menu_item_key(item) == custom_key:
							item = dict(item)
							if str(item.get('name') or '') in ('Catalogue personnalisé', 'French Stream'):
								item['name'] = custom_item.get('name', item.get('name'))
							item['iconImage'] = custom_item.get('iconImage', item.get('iconImage'))
						updated_contents.append(item)
					contents = updated_contents
				else:
					# Si le manifest personnalisé est retiré, on masque le dossier même si
					# une ancienne liste éditée le contenait encore.
					contents = [i for i in contents if self._menu_item_key(i) != custom_key]
			if removed_keys:
				contents = [i for i in contents if self._menu_item_key(i) not in removed_keys]
			# Filet de sécurité : une liste non personnalisée ne doit jamais rester
			# vide à cause d'un état de cache intermédiaire. C'est particulièrement
			# important pour RootList après la migration vers Catalogue TMDb. On
			# reconstruit à partir du défaut courant tout en respectant les retraits
			# explicitement mémorisés.
			if not contents and edited_contents is None:
				contents = [dict(i) for i in new_defaults if self._menu_item_key(i) not in removed_keys]
			# Si le cache par défaut est déjà aligné, on ne force rien. Cela permet
			# à l'utilisateur de retirer/déplacer les menus ensuite sans qu'ils reviennent.
			if default_contents == new_defaults: return contents
			merged = list(contents)
			merged_keys = [self._menu_item_key(i) for i in merged]
			for item in new_defaults:
				item_key = self._menu_item_key(item)
				if item_key in merged_keys: continue
				if item_key in removed_keys: continue
				default_index = new_defaults.index(item)
				insert_at = 0 if self.list_name == 'TraktCatalogueList' else len(merged)
				# Insère après le plus proche élément précédent déjà présent, selon l'ordre
				# du menu par défaut. L'ordre personnalisé global reste donc respecté autant
				# que possible.
				for previous in reversed(new_defaults[:default_index]):
					previous_key = self._menu_item_key(previous)
					if previous_key in merged_keys:
						insert_at = merged_keys.index(previous_key) + 1
						break
				merged.insert(insert_at, dict(item))
				merged_keys.insert(insert_at, item_key)
			if merged != contents:
				if edited_contents: nc.set_list(self.list_name, 'edited', merged)
				contents = merged
			# Met à jour la référence par défaut pour que la migration ne se répète pas.
			nc.set_list(self.list_name, 'default', new_defaults)
		except Exception as e:
			try: ku.logger('menu default sync error', '%s | %s' % (self.list_name, e))
			except: pass
		return contents

	def _normalize_editable_menu_routes(self, contents):
		# Plusieurs anciens dossiers étaient affichés via des routes catalogue directes.
		# Ils sont convertis ici vers de vraies listes éditables (navigator.main), afin
		# d'obtenir partout les mêmes options : déplacer, retirer, restaurer.
		try:
			saga_map = {'movie': 'SagasMovieList', 'family': 'SagasFamilyList', 'animation': 'SagasAnimationList', 'anime': 'SagasAnimeList'}
			family_map = {
				'movie_family': ('FamilyMovieList', 'Films familiaux', 'movies.png'),
				'series_family': ('FamilySeriesList', 'Séries familiales', 'tv.png'),
				'movie_animation': ('AnimationMovieList', 'Films d’animation', 'movies.png'),
				'series_animation': ('AnimationSeriesList', 'Séries d’animation', 'tv.png')
			}
			anime_map = {
				'anime_series': ('AnimeSeriesList', 'Séries animées japonaises', 'tv.png'),
				'anime_movie': ('AnimeMovieList', 'Films animés japonais', 'movies.png')
			}
			documentary_root_map = {
				'catalogue.documentary_movie_root': ('DocumentaryMovieRootList', 'Films', 'movies.png'),
				'catalogue.documentary_series_root': ('DocumentarySeriesRootList', 'Séries', 'tv.png')
			}
			documentary_section_map = {
				'movie_documentary': ('DocumentaryMovieDocumentaryList', 'Films documentaires', 'genre_documentary.png'),
				'movie_tv_movie': ('DocumentaryTvMovieList', 'Téléfilms', 'genre_tv.png'),
				'series_documentary': ('DocumentarySeriesDocumentaryList', 'Séries documentaires', 'genre_documentary.png'),
				'series_reality': ('DocumentarySeriesRealityList', 'Téléréalité', 'genre_reality.png'),
				'series_talkshow': ('DocumentarySeriesTalkshowList', 'Talk-shows', 'genre_talk.png'),
				'series_news': ('DocumentarySeriesNewsList', 'Actualités', 'genre_news.png')
			}
			new_contents = []
			changed = False
			for item in contents:
				item = dict(item)
				mode = item.get('mode', '')
				if mode == 'people.root':
					item.update({'mode': 'navigator.main', 'action': 'PeopleList', 'name': 'Personnes', 'iconImage': 'user.png'})
					changed = True
				elif mode == 'catalogue.sagas_root':
					action = saga_map.get(item.get('saga_type', 'movie'), 'SagasMovieList')
					item.update({'mode': 'navigator.main', 'action': action, 'name': item.get('name') or 'Sagas', 'iconImage': 'sets.png'})
					item.pop('saga_type', None)
					changed = True
				elif mode in documentary_root_map:
					action, name, icon = documentary_root_map[mode]
					item.update({'mode': 'navigator.main', 'action': action, 'name': name, 'iconImage': icon})
					changed = True
				elif mode == 'catalogue.documentary_section':
					info = documentary_section_map.get(item.get('documentary_type'))
					if info:
						action, name, icon = info
						item.update({'mode': 'navigator.main', 'action': action, 'name': name, 'iconImage': icon})
						item.pop('documentary_type', None)
						changed = True
				elif mode == 'catalogue.family_section':
					info = family_map.get(item.get('family_type'))
					if info:
						action, name, icon = info
						item.update({'mode': 'navigator.main', 'action': action, 'name': name, 'iconImage': icon})
						item.pop('family_type', None)
						changed = True
				elif mode == 'catalogue.native_anime':
					info = anime_map.get(item.get('native_type'))
					if info:
						action, name, icon = info
						item.update({'mode': 'navigator.main', 'action': action, 'name': name, 'iconImage': icon})
						item.pop('native_type', None)
						changed = True
				new_contents.append(item)
			if changed:
				try:
					default, edited = nc.get_main_lists(self.list_name)
					if edited:
						nc.set_list(self.list_name, 'edited', new_contents)
				except: pass
			return new_contents
		except Exception as e:
			try: ku.logger('menu editable route normalization error', '%s | %s' % (self.list_name, e))
			except: pass
			return contents

	def make_list_name(self, menu_type):
		return menu_type.replace('tvshow', tv_str).replace('movie', mov_str)

	def _add_item(self, url_params, iconImage='', prefix='', isFolder=True, list_name='', context_items=None, display_name=None, media_meta=None, media_type=''):
		handle, fanart = self.params_get('handle'), self.params_get('fanart')
		if not isFolder: url_params['isFolder'] = 'false'
		if iconImage in ('', 'None', None, 'myfolder.png'): icon = media_path('myfolder.png')
		elif iconImage == 'alkoflix.png': icon = ku.get_addoninfo('icon')
		elif 'network_id' in url_params: icon = _square_network_logo(iconImage)
		elif '://' in str(iconImage): icon = ku.resolve_icon_path(iconImage)
		else: icon = media_path(iconImage)
		url_params['iconImage'] = icon
		url = build_url(url_params)
		listitem = make_listitem()
		label = url_params['name'] if display_name is None else display_name
		listitem.setLabel(label)
		if media_meta is not None:
			from modules.recommendation_folders import set_media_details
			set_media_details(listitem, media_meta, media_type, label, icon, url_params.get('tmdb_id'))
		else:
			from modules.arctic_backgrounds import styled_menu_art
			styled_fanart, styled_landscape = styled_menu_art(url_params, label, fanart, icon, isFolder)
			listitem.setArt({'icon': icon, 'poster': icon, 'thumb': icon, 'fanart': styled_fanart, 'banner': icon, 'landscape': styled_landscape})
		try:
			if isFolder and not str(url_params.get('mode', '')).startswith('menu_editor.'):
				cm = ku.menu_editor_context(url_params, url_params.get('name', ''), url_params.get('iconImage', ''), isFolder)
				cm += ku.tmdb_genre_sort_context(url_params, url_params.get('name', ''), url_params.get('iconImage', ''), isFolder)
				cm += ku.list_sort_context(url_params, url_params.get('name', ''), url_params.get('iconImage', ''), isFolder)
				if cm: listitem.addContextMenuItems(cm, replaceItems=False)
		except: pass
		if context_items: listitem.addContextMenuItems(context_items, replaceItems=False)
		add_item(handle, url, listitem, isFolder)

	def _add_paginated_list_folders(self, entries):
		page_items, total_pages, current_page = paginate_directory_items(entries, self.params)
		for params, icon, prefix in page_items:
			self._add_item(params, icon, prefix)
		if current_page < total_pages:
			add_dir(self.params_get('handle'), next_page_params(self.params, current_page), ls(32799), special_sort='bottom')
		self._end_directory()

	def _end_directory(self, menu_kind=''):
		handle, fanart = self.params_get('handle'), self.params_get('fanart')
		set_category(handle, ls(self.params_get('name')))
		ku.set_menu_content(handle, menu_kind)
		# Le menu racine dépend de certains réglages dynamiques, notamment l'URL
		# du catalogue personnalisé. On évite donc le cache disque Kodi pour que
		# l'ajout/retrait du dossier soit visible sans redémarrage.
		if self.list_name == 'RootList': end_directory(handle, cacheToDisc=False)
		else: end_directory(handle)
		if not menu_kind: set_view_mode('view.main', '')

