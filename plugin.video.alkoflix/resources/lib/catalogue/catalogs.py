# -*- coding: utf-8 -*-
# plugin.video.alkoflix
# resources/lib/catalogue/catalogs.py

import json
import hashlib
import re
import unicodedata
import time
from urllib.parse import quote

import xbmcgui
from datetime import timedelta

from alko import client
from modules import kodi_utils as ku, user_ratings
from modules import settings as ks
from modules.account_menus import manager_entries
from indexers import tmdb_api
from caches.main_cache import MainCache
from caches.navigator_cache import navigator_cache, menu_item_key
from caches.favourites_cache import favourites_context_label, episode_favourite_type_from_tv, collection_favourite_type_from_saga_type, COLLECTION_FAVOURITE_TYPES
from modules.utils import paginate_list, paginate_directory_items, next_page_params
from catalogue import french_stream

# Aucun catalogue externe n'est activé par défaut.
# L'utilisateur choisit son manifest via le réglage "Catalogue personnalisé".
# Le manifest local French Stream reste seulement une référence embarquée,
# jamais un fallback automatique sur un autre catalogue personnalisé.
CATALOGUE_PAGE_SIZE = 20
LOCAL_MANIFEST = 'special://home/addons/plugin.video.alkoflix/resources/data/catalogues/french_stream_public.json'

build_url, make_listitem, add_item, add_items, add_dir = ku.build_url, ku.make_listitem, ku.add_item, ku.add_items, ku.add_dir
end_directory, set_content, set_category, set_view_mode = ku.end_directory, ku.set_content, ku.set_category, ku.set_view_mode
media_path, notification, logger = ku.media_path, ku.notification, ku.logger

CACHE_PREFIX = 'alkoflix_catalogue_1940_'


def _cache_get(key):
	try: return MainCache().get(CACHE_PREFIX + key)
	except: return None


def _cache_set(key, data, hours=24):
	try: MainCache().set(CACHE_PREFIX + key, data, expiration=timedelta(hours=hours))
	except: pass
	return data


def _translate(path):
	try: return ku.translate_path(path)
	except: return path


def _read_json_file(path):
	try:
		with open(_translate(path), 'r', encoding='utf-8') as fh:
			return json.load(fh)
	except Exception as e:
		logger('catalogues local manifest error', e)
		return {}


def _json_request(url, cache_hours=6):
	# Les catalogues externes peuvent être lents. On garde une petite mise en cache
	# pour éviter de recharger le manifest et la même page à chaque ouverture de menu.
	cache_key = 'json_%s' % url
	cached = _cache_get(cache_key)
	if cached is not None: return cached
	try:
		result = client.request(url, headers={'Accept': 'application/json'}, timeout='20')
		data = json.loads(result) if result else {}
		# Certains endpoints de catalogue peuvent répondre JSON null.
		# On normalise en dictionnaire vide pour éviter les .get() sur None.
		if data is None:
			data = {}
		return _cache_set(cache_key, data, hours=cache_hours)
	except Exception as e:
		logger('catalogues request error', e)
		return {}


def _manifest_url():
	# Le catalogue Stremio n'est plus utilisé comme catalogue intégré.
	# Il reste disponible uniquement si l'utilisateur configure un manifest personnalisé.
	try: custom_url = ku.get_setting('catalogue.custom.manifest_url', '')
	except: custom_url = ''
	if not custom_url:
		try: custom_url = ku.get_setting('catalogue.french_stream_public.manifest_url', '')
		except: custom_url = ''
	return (custom_url or '').strip()


def has_custom_manifest():
	return bool(_manifest_url())


def custom_manifest_label():
	try:
		manifest = _manifest()
		return french_stream.manifest_label(manifest)
	except:
		return 'Catalogue personnalisé'


def custom_manifest_icon():
	try:
		manifest = _manifest()
		return french_stream.manifest_icon(manifest)
	except:
		return 'folder.png'


def clear_catalogue_cache():
	# Les menus et pages de catalogues externes sont mis en cache dans MainCache.
	# Lorsqu'un manifest personnalisé est changé ou supprimé, ces entrées doivent
	# être vidées afin que le menu racine reflète immédiatement le nouvel état.
	try:
		cache = MainCache()
		cache.dbcur.execute("SELECT id FROM maincache WHERE id LIKE ?", (CACHE_PREFIX + '%',))
		remove_list = [str(i[0]) for i in cache.dbcur.fetchall()]
		if remove_list:
			cache.dbcur.execute("DELETE FROM maincache WHERE id LIKE ?", (CACHE_PREFIX + '%',))
			cache.dbcur.execute("VACUUM")
			for item in remove_list: cache.delete_memory_cache(item)
		return True
	except Exception as e:
		logger('catalogues clear cache error', e)
		return False


def _base_url(manifest_url=''):
	manifest_url = (manifest_url or _manifest_url()).strip()
	if not manifest_url: return ''
	if manifest_url.endswith('/manifest.json'): return manifest_url[:-14].rstrip('/')
	return manifest_url.rsplit('/', 1)[0].rstrip('/')


def _fold(value):
	value = str(value or '').strip()
	try:
		value = ''.join(char for char in unicodedata.normalize('NFD', value) if unicodedata.category(char) != 'Mn')
	except:
		pass
	return value.lower()


def _catalogue_media_type(catalog_type='', catalog_id='', catalog_name=''):
	# Certains manifests personnalisés utilisent des types d'affichage non standards
	# (ex. "Films" / "Séries") dans les catalogues, alors que le reste d'alkoFlix
	# attend les types Stremio/Kodi internes movie/series.
	ctype = _fold(catalog_type)
	cid = _fold(catalog_id)
	cname = _fold(catalog_name)
	if ctype in ('series', 'serie', 'series tv', 'tvshow', 'tvshows', 'anime.series'):
		return 'series'
	if ctype in ('series', 'serie') or ctype.startswith('serie'):
		return 'series'
	if ctype in ('movie', 'movies', 'film', 'films', 'anime.movie'):
		return 'movie'
	if ctype == 'anime':
		# AIOMetadata expose plusieurs catalogues MAL sous le type générique "anime".
		# Quand le nom/ID indique explicitement "movies", on garde une navigation film;
		# le reste reste côté séries/fiche meta, ce qui couvre les saisons/épisodes.
		if 'movie' in cid or 'movies' in cname or 'films' in cname:
			return 'movie'
		return 'series'
	if 'series' in cid or '.series' in cid or '_series' in cid or 'shows' in cname:
		return 'series'
	if 'movie' in cid or '.movie' in cid or '_movie' in cid or 'movies' in cname:
		return 'movie'
	return 'movie'


def _catalogue_type_label(catalog_type='', catalog_id='', catalog_name=''):
	return 'Séries' if _catalogue_media_type(catalog_type, catalog_id, catalog_name) == 'series' else 'Films'


def _catalogue_page_size(cat=None):
	try:
		return max(1, min(int((cat or {}).get('pageSize') or CATALOGUE_PAGE_SIZE), CATALOGUE_PAGE_SIZE))
	except:
		return CATALOGUE_PAGE_SIZE


def _catalogue_allows_options_folder(cat):
	# Certains manifests Stremio/AIO exposent un extra "genre" optionnel sur presque
	# tous les catalogues. Si on transforme automatiquement cet extra en dossier,
	# chaque liste/plateforme devient inutilement un sous-menu de genres.
	# On ne garde donc les dossiers d'options que pour les catalogues qui sont
	# explicitement des catalogues de filtres (genres, années, langues, studios, etc.).
	if not isinstance(cat, dict):
		return False
	text = ' '.join(str(cat.get(k) or '') for k in ('id', 'name', 'type', 'source')).lower()
	try:
		metadata = cat.get('metadata') or {}
		if isinstance(metadata, dict):
			text = '%s %s' % (text, ' '.join(str(metadata.get(k) or '') for k in ('description', 'url')).lower())
	except:
		pass
	keywords = (
		'genre', 'genres', 'by genre', 'par genre',
		'year', 'years', 'by year', 'par année', 'annee', 'année',
		'language', 'languages', 'by language', 'par langue',
		'studio', 'studios', 'by studio',
		'season', 'seasons', 'decade', 'decades',
		'collection', 'collections'
	)
	return any(keyword in text for keyword in keywords)


def _catalogue_options_extra(cat):
	allow_options_folder = _catalogue_allows_options_folder(cat)
	for extra in (cat or {}).get('extra', []) or []:
		if not isinstance(extra, dict):
			continue
		name = str(extra.get('name') or '').strip()
		if not name or name == 'skip' or name == 'search':
			continue
		options = extra.get('options') or []
		if isinstance(options, list) and options and allow_options_folder:
			return extra
	return {}


def _catalogue_has_unsupported_required_extra(cat):
	# Les extras requis sans options statiques (ex. calendarVideosIds) ne peuvent pas
	# être peuplés proprement depuis un simple menu Kodi. On les masque plutôt que
	# d'afficher des dossiers condamnés à rester vides.
	for extra in (cat or {}).get('extra', []) or []:
		if not isinstance(extra, dict):
			continue
		name = str(extra.get('name') or '').strip()
		if name in ('skip', 'search'):
			continue
		if extra.get('isRequired') and not extra.get('options') and not extra.get('default'):
			return True
	return False


def _catalogue_has_required_search(cat):
	return any(isinstance(extra, dict) and extra.get('name') == 'search' and extra.get('isRequired') for extra in (cat or {}).get('extra', []) or [])


def _catalogue_route_params(cat, name, mode='catalogue.catalog'):
	catalog_type = cat.get('type', 'movie')
	catalog_id = cat.get('id')
	raw_name = cat.get('name') or catalog_id
	params = {
		'mode': mode,
		'catalog_type': catalog_type,
		'catalog_media_type': _catalogue_media_type(catalog_type, catalog_id, raw_name),
		'catalog_id': catalog_id,
		'name': name,
		'iconImage': french_stream.icon_for_catalog(cat)
	}
	return french_stream.patch_route_params(cat, params)




CATALOGUE_GROUPS = (
	('movie', 'Films'),
	('series', 'Séries'),
	('anime', 'Animés japonais'),
	('lists', 'Listes')
)


NATIVE_MOVIE_GENRES = (
	('28', 'Action'), ('12', 'Aventure'), ('16', 'Animation'), ('35', 'Comédie'), ('80', 'Crime'),
	('99', 'Documentaire'), ('18', 'Drame'), ('10751', 'Famille'), ('14', 'Fantastique'), ('36', 'Histoire'),
	('27', 'Horreur'), ('10402', 'Musique'), ('9648', 'Mystère'), ('10749', 'Romance'), ('878', 'Science-fiction'),
	('10770', 'Téléfilm'), ('53', 'Thriller'), ('10752', 'Guerre'), ('37', 'Western')
)

NATIVE_SERIES_GENRES = (
	('10759', 'Action et aventure'), ('16', 'Animation'), ('35', 'Comédie'), ('80', 'Crime'),
	('18', 'Drame'), ('10751', 'Famille'), ('10762', 'Jeunesse'), ('9648', 'Mystère'),
	('10765', 'Science-fiction et fantastique'), ('10766', 'Soap'),
	('10768', 'Guerre et politique'), ('37', 'Western')
)

NATIVE_LANGUAGES = (
	('fr', 'Français'), ('en', 'Anglais'), ('ja', 'Japonais'), ('ko', 'Coréen'), ('es', 'Espagnol'),
	('it', 'Italien'), ('de', 'Allemand'), ('pt', 'Portugais'), ('zh', 'Chinois'), ('hi', 'Hindi'),
	('ar', 'Arabe'), ('ru', 'Russe'), ('tr', 'Turc'), ('pl', 'Polonais'), ('nl', 'Néerlandais')
)

# Chaque entrée peut définir une région TMDb précise.
# Les plateformes mondiales ne forcent pas de région afin de respecter le pays
# configuré par l'utilisateur. Les services vraiment locaux gardent leur région.
NATIVE_PROVIDERS = (
	# Plateformes populaires / mondiales
	('8', 'Netflix'), ('119', 'Amazon Prime Video'), ('337', 'Disney+'),
	('1899', 'Max / HBO Max'), ('350', 'Apple TV+'), ('531', 'Paramount Plus'),
	('3', 'Google Play Films'), ('2', 'Apple TV Store'), ('192', 'YouTube'),
	('300', 'Pluto TV'), ('538', 'Plex'), ('559', 'Filmzie'), ('701', 'FilmBox+'),

	# Plateformes surtout américaines
	# Région forcée à US afin d'éviter des dossiers vides chez les utilisateurs FR/CA.
	('15', 'Hulu', 'US'), ('386', 'Peacock', 'US'), ('43', 'STARZ', 'US'),
	('34', 'MGM+', 'US'), ('528', 'AMC+', 'US'),
	('99', 'Shudder', 'US'), ('73', 'Tubi', 'US'), ('207', 'The Roku Channel', 'US'),
	('87', 'Acorn TV', 'US'), ('151', 'BritBox', 'US'), ('524', 'Discovery+', 'US'),

	# Plateformes québécoises / canadiennes
	('230', 'Crave', 'CA'), ('469', 'Club illico', 'CA'),

	# Plateformes françaises / francophones
	('234', 'Arte', 'FR'), ('2671', 'ARTE Boutique', 'FR'), ('147', 'M6+', 'FR'),
	('1754', 'TF1+', 'FR'), ('58', 'Canal VOD', 'FR'), ('61', 'Orange VOD', 'FR'),
	('1967', 'Molotov TV', 'FR'), ('2601', 'Pathé Home', 'FR'), ('310', 'LaCinetek', 'FR'),
	('415', 'Animation Digital Network', 'FR'), ('513', 'Shadowz', 'FR'), ('692', 'Cultpix', 'FR'),
	('550', 'Tenk', 'FR'), ('324', 'Cinémas à la Demande', 'FR'), ('475', 'DOCSVILLE', 'FR'),
	('569', 'DocAlliance Films', 'FR'), ('2286', 'VIVA by videofutur', 'FR'), ('1860', 'Univer Video', 'FR'),
	('567', 'True Story', 'FR'), ('1875', 'Runtime', 'FR')
)

NATIVE_ANIME_PROVIDERS = (
	('283', 'Crunchyroll'), ('415', 'Animation Digital Network', 'FR'), ('8', 'Netflix'),
	('119', 'Amazon Prime Video'), ('337', 'Disney+')
)


# Chaînes disponibles via Prime Video Channels / Amazon Channels.
# Les chaînes US forcent la région US, car elles sont souvent absentes en région FR/CA.
# Lionsgate+ Amazon Channels est conservé en région FR, car AIOMetadata l'expose dans son manifest francophone.
NATIVE_AMAZON_CHANNELS = (
	('196', 'Acorn TV Amazon Channel', 'US'),
	('197', 'BritBox Amazon Channel', 'US'),
	('199', 'Fandor Amazon Channel', 'US'),
	('201', 'MUBI Amazon Channel', 'US'),
	('204', 'Shudder Amazon Channel', 'US'),
	('205', 'Sundance Now Amazon Channel', 'US'),
	('528', 'AMC+ Amazon Channel', 'US'),
	('582', 'Paramount+ Amazon Channel', 'US'),
	('583', 'MGM+ Amazon Channel', 'US'),
	('584', 'Discovery+ Amazon Channel', 'US'),
	('1794', 'STARZ Amazon Channel', 'US'),
	('1825', 'Max / HBO Max Amazon Channel', 'US'),
	('2358', 'Lionsgate+ Amazon Channels', 'FR')
)


# Diffuseurs TV : utilisés uniquement pour les séries via le filtre TMDb with_networks.
# Contrairement aux plateformes, ces entrées représentent des chaînes/réseaux de diffusion.
# Les entrées ci-dessous sont affichées dans une seule liste pour simplifier la navigation.
NATIVE_BROADCASTER_GROUPS = (
	('ca_qc', 'Diffuseurs québécois'),
	('fr', 'Diffuseurs français'),
	('us', 'Diffuseurs américains / internationaux')
)

NATIVE_BROADCASTERS = {
	'us': (
		('2', 'ABC'), ('16', 'CBS'), ('6', 'NBC'), ('19', 'FOX'), ('71', 'The CW'),
		('49', 'HBO'), ('174', 'AMC'), ('88', 'FX'), ('77', 'Syfy'), ('129', 'A&E'),
		('80', 'Adult Swim'), ('64', 'Discovery'), ('43', 'National Geographic'), ('13', 'Nickelodeon'),
		('67', 'Showtime'), ('318', 'Starz'), ('3353', 'Peacock'), ('453', 'Hulu'),
		('4330', 'Paramount+'), ('213', 'Netflix'), ('1024', 'Prime Video'), ('2552', 'Apple TV+'),
		('2739', 'Disney+'), ('4', 'BBC One'), ('21', 'Warner Bros')
	),
	'ca_qc': (
		('141', 'ICI Radio-Canada Télé'), ('302', 'TVA'), ('4161', 'Noovo'),
		('1131', 'Télé-Québec'), ('1312', 'ICI TOU.TV'), ('3529', 'ICI TOU.TV - EXTRA'),
		('1290', 'Club Illico'), ('7846', 'illico+'), ('1344', 'Crave'), ('5071', 'Vrai')
	),
	'fr': (
		('290', 'TF1'), ('361', 'France 2'), ('249', 'France 3'), ('255', 'France 5'),
		('285', 'Canal+'), ('712', 'M6'), ('1628', 'ARTE'), ('2638', 'Gulli'), ('1133', 'TMC'),
		('1899', 'OCS Max'), ('2058', '13e rue')
	)
}


# Plateformes pertinentes pour le menu « Enfants & Famille ».
# Les services mondiaux suivent la région utilisateur; les services locaux gardent
# leur région afin de limiter les dossiers vides et les résultats hors zone.
NATIVE_FAMILY_PROVIDERS = (
	# Plateformes mondiales / familiales
	('337', 'Disney+'), ('175', 'Netflix Kids'), ('8', 'Netflix'), ('119', 'Amazon Prime Video'),
	('350', 'Apple TV+'), ('531', 'Paramount Plus'), ('1899', 'Max / HBO Max'),
	('192', 'YouTube'), ('300', 'Pluto TV'), ('538', 'Plex'), ('73', 'Tubi', 'US'),

	# Plateformes québécoises / canadiennes
	('230', 'Crave', 'CA'), ('469', 'Club illico', 'CA'),

	# Plateformes françaises / francophones
	('234', 'Arte', 'FR'), ('147', 'M6+', 'FR'), ('1754', 'TF1+', 'FR'),
	('415', 'Animation Digital Network', 'FR'), ('1967', 'Molotov TV', 'FR')
)

# Chaînes Prime Video/Amazon Channels à tendance jeunesse ou familiale.
# Les chaînes US forcent US; elles seront donc clairement isolées dans leur tiroir.
NATIVE_FAMILY_AMAZON_CHANNELS = (
	('582', 'Paramount+ Amazon Channel', 'US'),
	('584', 'Discovery+ Amazon Channel', 'US'),
	('1825', 'Max / HBO Max Amazon Channel', 'US')
)

# Réseaux jeunesse : utilisés pour les séries TV seulement via le filtre TMDb with_networks.
# Ce sont des réseaux de diffusion/production, pas des plateformes de streaming.
NATIVE_FAMILY_KIDS_NETWORKS = (
	('56', 'Cartoon Network'),
	('13', 'Nickelodeon'),
	('35', 'Nick Jr.'),
	('54', 'Disney Channel'),
	('44', 'Disney XD'),
	('281', 'Disney Junior'),
	('14', 'PBS Kids'),
	('523', 'Boomerang'),
	('2638', 'Gulli'),
	('83', 'Télétoon')
)


FAMILY_TYPE_LABELS = {
	'movie_family': 'Films familiaux',
	'series_family': 'Séries familiales',
	'movie_family_kids': 'Films',
	'series_family_kids': 'Séries',
	'movie_animation': 'Films d’animation',
	'series_animation': 'Séries d’animation'
}

FAMILY_ACTIONS = {
	'movie_family': {
		'mode': 'build_movie_list', 'popular': 'tmdb_movies_family_popular', 'random': 'tmdb_movies_family_random',
		'latest': 'tmdb_movies_family_latest_releases', 'year': 'tmdb_movies_family_year',
		'provider': 'tmdb_movies_family_watch_provider', 'genre': 'tmdb_movies_family_genres'
	},
	'series_family': {
		'mode': 'build_tvshow_list', 'popular': 'tmdb_tv_family_popular', 'random': 'tmdb_tv_family_random',
		'latest': 'tmdb_tv_family_airing_this_week', 'year': 'tmdb_tv_family_year',
		'provider': 'tmdb_tv_family_watch_provider', 'genre': 'tmdb_tv_family_genres'
	},
	'movie_family_kids': {
		'mode': 'build_movie_list', 'provider': 'tmdb_movies_family_kids_watch_provider'
	},
	'series_family_kids': {
		'mode': 'build_tvshow_list', 'provider': 'tmdb_tv_family_kids_watch_provider'
	},
	'movie_animation': {
		'mode': 'build_movie_list', 'popular': 'tmdb_movies_family_animation_popular', 'random': 'tmdb_movies_family_animation_random',
		'latest': 'tmdb_movies_family_animation_latest_releases', 'year': 'tmdb_movies_family_animation_year',
		'provider': 'tmdb_movies_family_animation_watch_provider', 'genre': 'tmdb_movies_family_animation_genres'
	},
	'series_animation': {
		'mode': 'build_tvshow_list', 'popular': 'tmdb_tv_family_animation_popular', 'random': 'tmdb_tv_family_animation_random',
		'latest': 'tmdb_tv_family_animation_airing_this_week', 'year': 'tmdb_tv_family_animation_year',
		'provider': 'tmdb_tv_family_animation_watch_provider', 'genre': 'tmdb_tv_family_animation_genres'
	}
}


FAMILY_MOVIE_GENRES = (
	('10751', 'Famille'), ('16', 'Animation'), ('12', 'Aventure'), ('35', 'Comédie'),
	('14', 'Fantastique'), ('10402', 'Musique'), ('878', 'Science-fiction'),
	('99', 'Documentaire'), ('10770', 'Téléfilm')
)

FAMILY_SERIES_GENRES = (
	('10751', 'Famille'), ('10762', 'Jeunesse'), ('16', 'Animation'),
	('35', 'Comédie'), ('99', 'Documentaire'), ('10759', 'Action et aventure'),
	('10765', 'Science-fiction et fantastique')
)

FAMILY_ANIMATION_MOVIE_GENRES = (
	('16', 'Animation'), ('10751', 'Famille'), ('12', 'Aventure'), ('35', 'Comédie'),
	('14', 'Fantastique'), ('10402', 'Musique'), ('878', 'Science-fiction'),
	('99', 'Documentaire')
)

FAMILY_ANIMATION_SERIES_GENRES = (
	('16', 'Animation'), ('10762', 'Jeunesse'), ('10751', 'Famille'),
	('35', 'Comédie'), ('10759', 'Action et aventure'), ('10765', 'Science-fiction et fantastique'),
	('99', 'Documentaire')
)


def _family_genres_for_type(family_type):
	if family_type == 'movie_animation': return FAMILY_ANIMATION_MOVIE_GENRES
	if family_type == 'series_animation': return FAMILY_ANIMATION_SERIES_GENRES
	if family_type == 'series_family': return FAMILY_SERIES_GENRES
	return FAMILY_MOVIE_GENRES


DOCUMENTARY_TYPE_LABELS = {
	'movie_documentary': 'Films documentaires',
	'movie_tv_movie': 'Téléfilms',
	'series_documentary': 'Séries documentaires',
	'series_reality': 'Téléréalité',
	'series_talkshow': 'Talk-shows',
	'series_news': 'Actualités'
}

DOCUMENTARY_GENRES = {
	'movie_documentary': ('99', 'genre_documentary.png'),
	'movie_tv_movie': ('10770', 'genre_tv.png'),
	'series_documentary': ('99', 'genre_documentary.png'),
	'series_reality': ('10764', 'genre_reality.png'),
	'series_talkshow': ('10767', 'genre_talk.png'),
	'series_news': ('10763', 'genre_news.png')
}

DOCUMENTARY_MOVIE_GENRES = (
	('28', 'Action'), ('12', 'Aventure'), ('16', 'Animation'), ('35', 'Comédie'), ('80', 'Crime'),
	('18', 'Drame'), ('10751', 'Famille'), ('14', 'Fantastique'), ('36', 'Histoire'),
	('27', 'Horreur'), ('10402', 'Musique'), ('9648', 'Mystère'), ('10749', 'Romance'),
	('878', 'Science-fiction'), ('53', 'Thriller'), ('10752', 'Guerre'), ('37', 'Western')
)

DOCUMENTARY_TV_MOVIE_GENRES = (
	('28', 'Action'), ('12', 'Aventure'), ('16', 'Animation'), ('35', 'Comédie'), ('80', 'Crime'),
	('99', 'Documentaire'), ('18', 'Drame'), ('10751', 'Famille'), ('14', 'Fantastique'), ('36', 'Histoire'),
	('27', 'Horreur'), ('10402', 'Musique'), ('9648', 'Mystère'), ('10749', 'Romance'),
	('878', 'Science-fiction'), ('53', 'Thriller'), ('10752', 'Guerre'), ('37', 'Western')
)

DOCUMENTARY_SERIES_GENRES = (
	('10759', 'Action et aventure'), ('16', 'Animation'), ('35', 'Comédie'), ('80', 'Crime'),
	('18', 'Drame'), ('10751', 'Famille'), ('10762', 'Jeunesse'), ('9648', 'Mystère'),
	('10765', 'Science-fiction et fantastique'), ('10766', 'Soap'), ('10768', 'Guerre et politique'), ('37', 'Western')
)

DOCUMENTARY_REALITY_GENRES = (
	('99', 'Documentaire'), ('10759', 'Action et aventure'), ('16', 'Animation'), ('35', 'Comédie'),
	('80', 'Crime'), ('18', 'Drame'), ('10751', 'Famille'), ('10762', 'Jeunesse'),
	('9648', 'Mystère'), ('10765', 'Science-fiction et fantastique'), ('10766', 'Soap'),
	('10768', 'Guerre et politique'), ('37', 'Western')
)


def _documentary_genres_for_type(documentary_type):
	if documentary_type == 'movie_tv_movie': return DOCUMENTARY_TV_MOVIE_GENRES
	if documentary_type == 'movie_documentary': return DOCUMENTARY_MOVIE_GENRES
	if documentary_type in ('series_reality', 'series_talkshow', 'series_news'): return DOCUMENTARY_REALITY_GENRES
	return DOCUMENTARY_SERIES_GENRES


DOCUMENTARY_ACTIONS = {
	'movie_documentary': {
		'mode': 'build_movie_list', 'popular': 'tmdb_movies_documentary_popular', 'random': 'tmdb_movies_documentary_random',
		'trending': 'tmdb_movies_documentary_trending', 'year': 'tmdb_movies_documentary_year',
		'language': 'tmdb_movies_documentary_language', 'provider': 'tmdb_movies_documentary_watch_provider', 'genre': 'tmdb_movies_documentary_genres'
	},
	'movie_tv_movie': {
		'mode': 'build_movie_list', 'popular': 'tmdb_movies_tv_movie_popular', 'random': 'tmdb_movies_tv_movie_random',
		'trending': 'tmdb_movies_tv_movie_trending', 'year': 'tmdb_movies_tv_movie_year',
		'language': 'tmdb_movies_tv_movie_language', 'provider': 'tmdb_movies_tv_movie_watch_provider', 'genre': 'tmdb_movies_tv_movie_genres'
	},
	'series_documentary': {
		'mode': 'build_tvshow_list', 'popular': 'tmdb_tv_documentary_popular', 'random': 'tmdb_tv_documentary_random',
		'trending': 'tmdb_tv_documentary_trending', 'airing_week': 'tmdb_tv_documentary_airing_this_week', 'year': 'tmdb_tv_documentary_year',
		'language': 'tmdb_tv_documentary_language', 'provider': 'tmdb_tv_documentary_watch_provider', 'network': 'tmdb_tv_documentary_networks', 'genre': 'tmdb_tv_documentary_genres'
	},
	'series_reality': {
		'mode': 'build_tvshow_list', 'popular': 'tmdb_tv_reality_popular', 'random': 'tmdb_tv_reality_random',
		'trending': 'tmdb_tv_reality_trending', 'airing_week': 'tmdb_tv_reality_airing_this_week', 'year': 'tmdb_tv_reality_year',
		'language': 'tmdb_tv_reality_language', 'provider': 'tmdb_tv_reality_watch_provider', 'network': 'tmdb_tv_reality_networks', 'genre': 'tmdb_tv_reality_genres'
	},
	'series_talkshow': {
		'mode': 'build_tvshow_list', 'popular': 'tmdb_tv_talkshow_popular', 'random': 'tmdb_tv_talkshow_random',
		'trending': 'tmdb_tv_talkshow_trending', 'airing_week': 'tmdb_tv_talkshow_airing_this_week', 'year': 'tmdb_tv_talkshow_year',
		'language': 'tmdb_tv_talkshow_language', 'provider': 'tmdb_tv_talkshow_watch_provider', 'network': 'tmdb_tv_talkshow_networks', 'genre': 'tmdb_tv_talkshow_genres'
	},
	'series_news': {
		'mode': 'build_tvshow_list', 'popular': 'tmdb_tv_news_popular', 'random': 'tmdb_tv_news_random',
		'trending': 'tmdb_tv_news_trending', 'airing_week': 'tmdb_tv_news_airing_this_week', 'year': 'tmdb_tv_news_year',
		'language': 'tmdb_tv_news_language', 'provider': 'tmdb_tv_news_watch_provider', 'network': 'tmdb_tv_news_networks', 'genre': 'tmdb_tv_news_genres'
	}
}


def _media_kind_from_documentary_type(documentary_type):
	return 'tv' if str(documentary_type or '').startswith('series') else 'movie'


def _documentary_content_params(documentary_type, action_key, label=''):
	documentary_type = str(documentary_type or '').strip()
	config = DOCUMENTARY_ACTIONS.get(documentary_type, {})
	action = config.get(action_key)
	if not action: return {}
	params = {'mode': config.get('mode'), 'action': action, 'name': label, 'documentary_type': documentary_type}
	if action_key in ('provider', 'network'):
		params['genre_sort'] = 'date'
	return params


def _native_years():
	try: current_year = __import__('datetime').datetime.now().year
	except: current_year = 2026
	return [str(year) for year in range(current_year, 1899, -1)]


def _native_content_params(native_type, item_id='', label=''):
	native_type = str(native_type or '').strip()
	params = {}
	if native_type == 'movie':
		params = {'mode': 'build_movie_list', 'action': 'tmdb_movies_%s' % item_id, 'name': label}
	elif native_type == 'series':
		params = {'mode': 'build_tvshow_list', 'action': 'tmdb_tv_%s' % item_id, 'name': label}
	elif native_type == 'anime_movie':
		params = {'mode': 'build_movie_list', 'action': 'tmdb_moviesanime_%s' % item_id, 'name': label, 'native_type': native_type, 'fav_type': 'anime_movie'}
	elif native_type == 'anime_series':
		params = {'mode': 'build_tvshow_list', 'action': 'tmdb_tvanime_%s' % item_id, 'name': label, 'native_type': native_type, 'fav_type': 'anime_tv'}
	if params and item_id == 'watch_provider':
		params['genre_sort'] = 'date'
	return params


def _family_content_params(family_type, action_key, label=''):
	family_type = str(family_type or '').strip()
	config = FAMILY_ACTIONS.get(family_type, {})
	action = config.get(action_key)
	if not action: return {}
	params = {'mode': config.get('mode'), 'action': action, 'name': label, 'family_type': family_type, 'fav_type': {'movie_family': 'movie_family', 'movie_family_kids': 'movie_family', 'series_family': 'tv_family', 'series_family_kids': 'tv_family', 'movie_animation': 'movie_animation', 'series_animation': 'tv_animation'}.get(family_type, '')}
	if action_key == 'provider':
		params['genre_sort'] = 'date'
	return params



def _media_kind_from_native_type(native_type):
	return 'tv' if str(native_type or '') in ('series', 'anime_series') else 'movie'


def _media_kind_from_family_type(family_type):
	return 'tv' if str(family_type or '').startswith('series') else 'movie'


def _provider_results(media_kind='movie', region=''):
	media_kind = 'tv' if str(media_kind or '') in ('tv', 'series', 'tvshow') else 'movie'
	region = str(region or '').strip().upper()
	if not region:
		try: region = ks.certification_country()
		except: region = 'FR'
	cache_key = 'provider_results_%s_%s' % (media_kind, region)
	cached = _cache_get(cache_key)
	if cached is not None: return cached or []
	try:
		url = '%s/watch/providers/%s?api_key=%s&watch_region=%s' % (tmdb_api.base_url, media_kind, tmdb_api.tmdb_api_key(), region)
		data = tmdb_api.get_tmdb(url, errors=False) or {}
		results = data.get('results', []) or []
		return _cache_set(cache_key, results, hours=168) or []
	except Exception as e:
		logger('catalogue provider results error', 'media=%s | region=%s | error=%s' % (media_kind, region, e))
		_cache_set(cache_key, [], hours=24)
	return []


def _provider_logo(provider_id, media_kind='movie', region=''):
	# Logo officiel TMDb des plateformes de streaming / providers.
	# Si TMDb ne retourne rien pour la région courante, on tente quelques régions
	# de secours avant de revenir à l'icône locale générique.
	provider_id = str(provider_id or '').strip()
	if not provider_id: return 'networks.png'
	media_kind = 'tv' if str(media_kind or '') in ('tv', 'series', 'tvshow') else 'movie'
	regions = []
	region = str(region or '').strip().upper()
	if region: regions.append(region)
	try:
		current_region = ks.certification_country()
	except:
		current_region = 'FR'
	for item in (current_region, 'FR', 'US', 'CA', 'GB'):
		item = str(item or '').strip().upper()
		if item and item not in regions: regions.append(item)
	for lookup_media in (media_kind, 'movie' if media_kind == 'tv' else 'tv'):
		for candidate_region in regions:
			cache_key = 'provider_logo_%s_%s_%s' % (lookup_media, candidate_region, provider_id)
			cached = _cache_get(cache_key)
			if cached:
				return cached
			if cached == '':
				continue
			try:
				for provider in _provider_results(lookup_media, candidate_region):
					if str(provider.get('provider_id')) == provider_id:
						logo_path = provider.get('logo_path') or ''
						logo = tmdb_api.tmdb_image_base % ('w185', logo_path) if logo_path else ''
						return _cache_set(cache_key, logo, hours=168) or 'networks.png'
			except Exception as e:
				logger('catalogue provider logo error', 'provider_id=%s | region=%s | error=%s' % (provider_id, candidate_region, e))
			_cache_set(cache_key, '', hours=24)
	return 'networks.png'


def _network_logo(network_id):
	# Logo officiel TMDb des réseaux TV, utilisé notamment pour Chaînes jeunesse.
	network_id = str(network_id or '').strip()
	if not network_id: return 'networks.png'
	cache_key = 'network_logo_%s' % network_id
	cached = _cache_get(cache_key)
	if cached is not None: return cached or 'networks.png'
	try:
		url = '%s/network/%s?api_key=%s' % (tmdb_api.base_url, network_id, tmdb_api.tmdb_api_key())
		data = tmdb_api.get_tmdb(url, errors=False) or {}
		logo_path = data.get('logo_path') or ''
		logo = tmdb_api.tmdb_image_base % ('w185', logo_path) if logo_path else ''
		return _cache_set(cache_key, logo, hours=168) or _network_logo_fallback(network_id)
	except Exception as e:
		logger('catalogue network logo error', 'network_id=%s | error=%s' % (network_id, e))
		_cache_set(cache_key, '', hours=24)
	return _network_logo_fallback(network_id)


def _network_logo_fallback(network_id):
	try:
		from modules.meta_lists import networks
		for item in networks:
			if str(item.get('id')) == str(network_id) and item.get('logo'):
				return item.get('logo')
	except:
		pass
	return 'networks.png'



def _square_menu_logo(icon, cache_group='logo'):
	try:
		from modules.artwork_utils import square_logo
		return square_logo(icon, cache_group) or icon
	except Exception as e:
		try: logger('catalogue square menu logo error', e)
		except: pass
		return icon


def _network_menu_logo(network_id):
	return _square_menu_logo(_network_logo(network_id), 'network')


def _provider_menu_logo(provider_id, media_kind='movie', region=''):
	return _square_menu_logo(_provider_logo(provider_id, media_kind, region), 'provider')

def _genre_icon(media_kind='movie', genre_id=''):
	# Réutilise les icônes locales déjà maintenues dans meta_lists.py.
	genre_id = str(genre_id or '').strip()
	try:
		from modules.meta_lists import movie_genres, tvshow_genres
		genre_list = tvshow_genres if str(media_kind or '') in ('tv', 'series', 'tvshow') else movie_genres
		for value in genre_list.values():
			if str(value[0]) == genre_id:
				return value[1]
	except:
		pass
	return 'genres.png'

CATALOGUE_NAME_TRANSLATIONS = {
	'TMDB Popular': 'Populaires',
	'TMDB Trending': 'Tendances',
	'TMDB Top Rated': 'Les mieux notés',
	'TMDB Airing Today': 'Diffusées aujourd’hui',
	'TMDB By Year': 'Par année',
	'TMDB By Language': 'Par langue',
	'TVDB Trending': 'Tendances TVDB',
	'TVDB Genres': 'Genres TVDB',
	'TVDB Collections': 'Collections TVDB',
	'TVmaze Daily Schedule': 'Programmation du jour TVmaze',
	'Movies Search': 'Recherche films',
	'Series Search': 'Recherche séries',
	'Anime Movies Search': 'Recherche films animés',
	'Anime Series Search': 'Recherche séries animées',
	'MAL Airing Now': 'En cours de diffusion',
	'MAL Upcoming Season': 'Prochaine saison',
	'MAL Airing Schedule': 'Calendrier de diffusion',
	'MAL Seasons': 'Par saison',
	'MAL Best of 80s': 'Meilleurs des années 80',
	'MAL Best of 90s': 'Meilleurs des années 90',
	'MAL Best of 2000s': 'Meilleurs des années 2000',
	'MAL Best of 2010s': 'Meilleurs des années 2010',
	'MAL Best of 2020s': 'Meilleurs des années 2020',
	'MAL Genres': 'Par genre',
	'MAL By Studio': 'Par studio',
	'MAL Top Movies': 'Meilleurs films animés',
	'MAL Top Series': 'Meilleures séries animées',
	'MAL Most Favorites': 'Les plus ajoutés aux favoris',
	'MAL Most Popular': 'Les plus populaires',
	'MAL Top Anime': 'Les mieux notés',
	'Airing Today': 'Diffusées aujourd’hui',
}

OPTION_TRANSLATIONS = {
	'None': 'Tous',
	'Day': 'Jour', 'Week': 'Semaine',
	'Monday': 'Lundi', 'Tuesday': 'Mardi', 'Wednesday': 'Mercredi', 'Thursday': 'Jeudi', 'Friday': 'Vendredi', 'Saturday': 'Samedi', 'Sunday': 'Dimanche',
	'Winter': 'Hiver', 'Spring': 'Printemps', 'Summer': 'Été', 'Fall': 'Automne',
	'English': 'Anglais', 'French': 'Français', 'Spanish': 'Espagnol', 'Italian': 'Italien', 'German': 'Allemand', 'Portuguese': 'Portugais',
	'Japanese': 'Japonais', 'Korean': 'Coréen', 'Mandarin': 'Mandarin', 'Arabic': 'Arabe', 'Russian': 'Russe', 'Hindi': 'Hindi',
	'Dutch': 'Néerlandais', 'Danish': 'Danois', 'Swedish': 'Suédois', 'Norwegian': 'Norvégien', 'Finnish': 'Finnois', 'Polish': 'Polonais',
	'Turkish': 'Turc', 'Ukrainian': 'Ukrainien', 'Greek': 'Grec', 'Hebrew': 'Hébreu', 'Hungarian': 'Hongrois', 'Romanian': 'Roumain',
	'Czech': 'Tchèque', 'Slovak': 'Slovaque', 'Slovenian': 'Slovène', 'Croatian': 'Croate', 'Serbian': 'Serbe', 'Bulgarian': 'Bulgare',
	'Action': 'Action', 'Adventure': 'Aventure', 'Action & Adventure': 'Action et aventure', 'Animation': 'Animation', 'Anime': 'Anime',
	'Comedy': 'Comédie', 'Crime': 'Crime', 'Documentary': 'Documentaire', 'Drama': 'Drame', 'Family': 'Famille', 'Fantasy': 'Fantastique',
	'History': 'Histoire', 'Horror': 'Horreur', 'Music': 'Musique', 'Mystery': 'Mystère', 'Romance': 'Romance', 'Science Fiction': 'Science-fiction',
	'TV Movie': 'Téléfilm', 'Thriller': 'Thriller', 'War': 'Guerre', 'Western': 'Western', 'Kids': 'Jeunesse', 'News': 'Actualités',
	'Reality': 'Téléréalité', 'Sci-Fi & Fantasy': 'Science-fiction et fantastique', 'Soap': 'Soap', 'Talk': 'Talk-show', 'War & Politics': 'Guerre et politique',
	'Children': 'Enfants', 'Food': 'Cuisine', 'Home and Garden': 'Maison et jardin', 'Indie': 'Indépendant', 'Martial Arts': 'Arts martiaux',
	'Mini-Series': 'Mini-série', 'Musical': 'Comédie musicale', 'Sport': 'Sport', 'Suspense': 'Suspense', 'Talk Show': 'Talk-show', 'Travel': 'Voyage',
	'Adult Cast': 'Distribution adulte', 'Anthropomorphic': 'Anthropomorphe', 'Avant Garde': 'Avant-garde', 'Award Winning': 'Primés',
	'Boys Love': 'Boys Love', 'Girls Love': 'Girls Love', 'CGDCT': 'Tranches de vie moe', 'Childcare': 'Garde d’enfants',
	'Combat Sports': 'Sports de combat', 'Crossdressing': 'Travestissement', 'Delinquents': 'Délinquants', 'Detective': 'Détective',
	'Ecchi': 'Ecchi', 'Educational': 'Éducatif', 'Erotica': 'Érotique', 'Gag Humor': 'Humour absurde', 'Gore': 'Gore', 'Gourmet': 'Gastronomie',
	'Harem': 'Harem', 'High Stakes Game': 'Jeux à enjeux élevés', 'Historical': 'Historique', 'Idols (Female)': 'Idols féminines',
	'Idols (Male)': 'Idols masculines', 'Isekai': 'Isekai', 'Iyashikei': 'Iyashikei', 'Josei': 'Josei', 'Love Polygon': 'Triangle amoureux',
	'Love Status Quo': 'Romance au point mort', 'Magical Sex Shift': 'Changement de genre magique', 'Mahou Shoujo': 'Mahou shoujo',
	'Mecha': 'Mecha', 'Medical': 'Médical', 'Military': 'Militaire', 'Mythology': 'Mythologie', 'Organized Crime': 'Crime organisé',
	'Otaku Culture': 'Culture otaku', 'Parody': 'Parodie', 'Performing Arts': 'Arts de la scène', 'Pets': 'Animaux', 'Psychological': 'Psychologique',
	'Racing': 'Course', 'Reincarnation': 'Réincarnation', 'Reverse Harem': 'Harem inversé', 'Samurai': 'Samouraï', 'School': 'École',
	'Sci-Fi': 'Science-fiction', 'Seinen': 'Seinen', 'Shoujo': 'Shoujo', 'Shounen': 'Shounen', 'Showbiz': 'Showbiz',
	'Slice of Life': 'Tranche de vie', 'Space': 'Espace', 'Sports': 'Sports', 'Strategy Game': 'Jeu de stratégie', 'Super Power': 'Super-pouvoirs',
	'Supernatural': 'Surnaturel', 'Survival': 'Survie', 'Team Sports': 'Sports d’équipe', 'Time Travel': 'Voyage dans le temps',
	'Urban Fantasy': 'Fantastique urbain', 'Vampire': 'Vampire', 'Video Game': 'Jeu vidéo', 'Villainess': 'Méchant(e)', 'Visual Arts': 'Arts visuels',
	'Workplace': 'Milieu professionnel',
	'AU': 'Australie', 'BR': 'Brésil', 'CA': 'Canada', 'DE': 'Allemagne', 'FR': 'France', 'GB': 'Royaume-Uni', 'IN': 'Inde',
	'NL': 'Pays-Bas', 'PL': 'Pologne', 'PT': 'Portugal', 'SE': 'Suède', 'US': 'États-Unis', 'ES': 'Espagne'
}

GENERIC_TITLE_REPLACEMENTS = (
	('Today\'s Most Popular Movies', 'Films les plus populaires aujourd’hui'),
	('Today\'s Most Popular Shows', 'Séries les plus populaires aujourd’hui'),
	('Trakt\'s Trending Movies', 'Films tendance sur Trakt'),
	('Trakt\'s Trending Shows', 'Séries tendance sur Trakt'),
	('Trending Kids Movies', 'Films jeunesse tendance'),
	('Trending Anime Movies', 'Films animés tendance'),
	('Trending Anime Shows', 'Séries animées tendance'),
	('Upcoming Movies (Theaters)', 'Films à venir au cinéma'),
	('Latest Streaming Movies', 'Derniers films en streaming'),
	('Latest Miniseries', 'Dernières mini-séries'),
	('Latest Shows', 'Dernières séries'),
	('Most Popular Movies', 'Films les plus populaires'),
	('Most Popular Shows', 'Séries les plus populaires'),
	('Must-See Modern Horror', 'Horreur moderne incontournable'),
	('Top 250 Movies (iMDB)', 'Top 250 films IMDb'),
	('Top 250 Shows (iMDB)', 'Top 250 séries IMDb'),
	('Top 100 Movies (JustWatch)', 'Top 100 films JustWatch'),
	('All Pyjama films in one place', 'Tous les films Pyjama'),
	('MCU Movies', 'Films MCU'),
	('MCU Shows', 'Séries MCU'),
)

GENERIC_WORD_REPLACEMENTS = (
	(r'\bMovies\b', 'Films'), (r'\bMovie\b', 'Film'),
	(r'\bShows\b', 'Séries'), (r'\bShow\b', 'Série'),
	(r'\bLatest\b', 'Derniers'), (r'\bPopular\b', 'Populaires'),
	(r'\bTop\b', 'Top'), (r'\bTrending\b', 'Tendances'),
	(r'\bAnimated\b', 'animation'), (r'\bAnimation/Anime\b', 'animation/anime'),
	(r'\bAction\b', 'action'), (r'\bComedy\b', 'comédie'), (r'\bDrama\b', 'drame'),
	(r'\bDocumentary\b', 'documentaire'), (r'\bHorror\b', 'horreur'), (r'\bRomance\b', 'romance'),
	(r'\bSci-Fi\b', 'science-fiction'), (r'\bThriller\b', 'thriller'), (r'\bCrime\b', 'crime'),
	(r'\bMiniseries\b', 'mini-séries'), (r'\bReality\b', 'téléréalité'),
	(r'\bin the US\b', 'aux États-Unis'), (r'\bin Canada\b', 'au Canada'), (r'\bIn Canada\b', 'au Canada'),
	(r'\bon iMDB\b', 'sur IMDb'), (r'\bOn Rotten Tomatoes\b', 'sur Rotten Tomatoes'), (r'\bon Rotten Tomatoes\b', 'sur Rotten Tomatoes'),
)


def _catalogue_visible(cat):
	if not isinstance(cat, dict): return False
	if french_stream.is_search_catalog(cat):
		return bool(cat.get('id') and (cat.get('name') or cat.get('id')))
	if _catalogue_has_required_search(cat) or _catalogue_has_unsupported_required_extra(cat):
		return False
	return bool(cat.get('id') and (cat.get('name') or cat.get('id')))


def _is_list_catalogue(cat):
	cid = _fold((cat or {}).get('id', ''))
	ctype = _fold((cat or {}).get('type', ''))
	cname = _fold((cat or {}).get('name', ''))
	return cid.startswith('mdblist.') or cid.startswith('trakt.') or ctype in ('trakt', 'collection') or 'mdblist' in cid or 'watchlist' in cname


def _is_anime_catalogue(cat):
	cid = _fold((cat or {}).get('id', ''))
	ctype = _fold((cat or {}).get('type', ''))
	cname = _fold((cat or {}).get('name', ''))
	return ctype.startswith('anime') or cid.startswith('mal.') or cname.startswith('mal ')


def _catalogue_group(cat):
	if _is_list_catalogue(cat): return 'lists'
	if _is_anime_catalogue(cat): return 'anime'
	return _catalogue_media_type(cat.get('type', 'movie'), cat.get('id', ''), cat.get('name', ''))


def _catalogue_list_subgroup(cat):
	return _catalogue_media_type(cat.get('type', 'movie'), cat.get('id', ''), cat.get('name', ''))


def _catalogues_for_group(catalogs, group='', subgroup=''):
	results = []
	for cat in catalogs or []:
		if not _catalogue_visible(cat): continue
		cat_group = _catalogue_group(cat)
		if group and cat_group != group: continue
		if group == 'lists' and subgroup and _catalogue_list_subgroup(cat) != subgroup: continue
		results.append(cat)
	return results


def _translate_option_label(value):
	value = str(value or '').strip()
	if not value: return value
	season_match = re.match(r'^(Winter|Spring|Summer|Fall)\s+(\d{4})$', value, flags=re.I)
	if season_match:
		return '%s %s' % (OPTION_TRANSLATIONS.get(season_match.group(1).title(), season_match.group(1)), season_match.group(2))
	return OPTION_TRANSLATIONS.get(value, value)


def _translate_catalogue_name(name, group='', cat=None):
	original = str(name or '').strip()
	if not original: return original
	translated = CATALOGUE_NAME_TRANSLATIONS.get(original)
	if translated: return translated
	translated = original
	for source, target in GENERIC_TITLE_REPLACEMENTS:
		if translated == source:
			return target
	if translated.startswith('Latest ') and translated.endswith(' Movies'):
		return 'Derniers films %s' % translated[len('Latest '):-len(' Movies')]
	if translated.startswith('Latest ') and translated.endswith(' Shows'):
		return 'Dernières séries %s' % translated[len('Latest '):-len(' Shows')]
	if translated.startswith('Top 10 ') and translated.endswith(' Movies in Canada'):
		return 'Top 10 films %s au Canada' % translated[len('Top 10 '):-len(' Movies in Canada')]
	if translated.startswith('Top 10 ') and translated.endswith(' Shows in Canada'):
		return 'Top 10 séries %s au Canada' % translated[len('Top 10 '):-len(' Shows in Canada')]
	if translated.startswith('Top ') and translated.endswith(' Movies'):
		return 'Top films %s' % translated[len('Top '):-len(' Movies')]
	if translated.startswith('Top ') and translated.endswith(' Shows'):
		return 'Top séries %s' % translated[len('Top '):-len(' Shows')]
	if translated.startswith('Popular ') and translated.endswith(' Movies'):
		return 'Films %s populaires' % translated[len('Popular '):-len(' Movies')].lower()
	if translated.startswith('Popular ') and translated.endswith(' Shows'):
		return 'Séries %s populaires' % translated[len('Popular '):-len(' Shows')].lower()
	for pattern, replacement in GENERIC_WORD_REPLACEMENTS:
		translated = re.sub(pattern, replacement, translated)
	return translated


def _display_catalogue_name(name, group='', cat=None):
	# Nettoie et traduit uniquement l’affichage des entrées du menu Catalogue.
	# Les identifiants internes du manifest restent inchangés.
	name = str(name or '').strip()
	for prefix in ('FS - ', 'FS- ', 'FS – ', 'FS– '):
		if name.startswith(prefix):
			name = name[len(prefix):].strip()
			break
	return _translate_catalogue_name(name, group, cat)



def _clean_catalogue_title_suffix(title):
	# Certains catalogues ajoutent une info de navigation à la fin du titre
	# (ex. "Saison" / "Saison 1"). Cette info ne fait pas partie du vrai
	# titre TMDb/IMDb et peut empêcher la résolution exacte avant le scrape.
	title = str(title or '').strip()
	if not title: return title
	patterns = (
		r'\s*[-–—:]\s*saison\s*\d*\s*$',
		r'\s+saison\s*\d*\s*$',
		r'\s*\(\s*saison\s*\d*\s*\)\s*$',
		r'\s+season\s*\d*\s*$',
		r'\s*\(\s*season\s*\d*\s*\)\s*$',
	)
	for pattern in patterns:
		title = re.sub(pattern, '', title, flags=re.I).strip()
	return title

def _folder_icon():
	return media_path('folder.png')



CATALOGUE_MENU_PARENT_FIELDS = (
	'mode', 'catalogue_folder', 'catalogue_section', 'catalogue_media_type',
	'catalogue_value_type', 'catalogue_group1', 'catalogue_group2',
	'catalogue_group', 'catalogue_subgroup', 'name'
)
CATALOGUE_MENU_VOLATILE_FIELDS = set(('handle', 'new_page', 'new_letter', 'list_random_seed', 'tmdb_full_skip', 'catalogue_full_skip', 'page_start', 'mixed_movie_pages', 'mixed_tv_pages', 'catalogue_menu_kind', 'progress_recommendation_section'))
CATALOGUE_HIDDEN_LIST_PREFIX = 'AlkoPasteCatalogueHidden:'
CATALOGUE_HIDDEN_MARKER_MODE = 'catalogue.hidden.item'


def _catalogue_signature(data):
	try:
		payload = json.dumps(data or {}, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
		return hashlib.sha1(payload.encode('utf-8')).hexdigest()
	except Exception:
		return ''


def _catalogue_hidden_list_name(parent_params):
	try:
		parent_params = dict(parent_params or {})
		data = {}
		for field in CATALOGUE_MENU_PARENT_FIELDS:
			value = parent_params.get(field)
			if value not in ('', None): data[field] = str(value)
		if not data.get('mode'): return ''
		digest = _catalogue_signature(data)
		return '%s%s' % (CATALOGUE_HIDDEN_LIST_PREFIX, digest) if digest else ''
	except Exception:
		return ''


def _catalogue_hidden_marker(params, name='', icon_name='folder.png', is_folder=True):
	try:
		data = {}
		for key, value in sorted((params or {}).items()):
			if key in CATALOGUE_MENU_VOLATILE_FIELDS: continue
			if value in ('', None): continue
			data[str(key)] = str(value)
		data['name'] = str(name or data.get('name') or '')
		data['iconImage'] = str(icon_name or data.get('iconImage') or '')
		data['isFolder'] = 'true' if is_folder else 'false'
		digest = _catalogue_signature(data)
		return {'mode': CATALOGUE_HIDDEN_MARKER_MODE, 'action': digest} if digest else {}
	except Exception:
		return {}


def _catalogue_hidden_item_key(params, name='', icon_name='folder.png', is_folder=True):
	marker = _catalogue_hidden_marker(params, name, icon_name, is_folder)
	return menu_item_key(marker) if marker else None


def _catalogue_is_hidden(parent_params, params, name='', icon_name='folder.png', is_folder=True):
	try:
		list_name = _catalogue_hidden_list_name(parent_params)
		if not list_name: return False
		key = _catalogue_hidden_item_key(params, name, icon_name, is_folder)
		return bool(key and key in navigator_cache.get_removed_keys(list_name))
	except Exception:
		return False


def _catalogue_hidden_context(params, name='', icon_name='folder.png', is_folder=True, parent_params=None):
	try:
		# Même principe que les menus natifs éditables : chaque entrée visible d'un
		# menu catalogue doit pouvoir être retirée localement depuis le menu contextuel.
		# On masque par signature de route, sans modifier la base catalogue ni les pastes.
		if not parent_params: return []
		mode = str((params or {}).get('mode') or '')
		if mode in ('catalogue.hide_menu_item', 'catalogue.restore_hidden_menu_items', 'catalogue.restore_all_hidden_menu_items'): return []
		if ku._is_numeric_page((params or {}).get('new_page')): return []
		list_name = _catalogue_hidden_list_name(parent_params)
		marker = _catalogue_hidden_marker(params, name, icon_name, is_folder)
		if not list_name or not marker: return []
		cm = [('Retirer de ce menu', 'RunPlugin(%s)' % build_url({'mode': 'catalogue.hide_menu_item', 'catalogue_hidden_list': list_name, 'catalogue_hidden_child': marker.get('action'), 'name': name}))]
		return cm
	except Exception:
		return []


def _catalogue_folder_context(params, name, icon_name='folder.png', is_folder=True, parent_params=None):
	return (
		ku.menu_editor_context(params, name, icon_name, is_folder) +
		_catalogue_hidden_context(params, name, icon_name, is_folder, parent_params) +
		ku.tmdb_genre_sort_context(params, name, icon_name, is_folder) +
		ku.list_sort_context(params, name, icon_name, is_folder)
	)



def _catalogue_label(value):
	try:
		if isinstance(value, int) or str(value or '').strip().isdigit():
			return ku.local_string(value)
	except:
		pass
	try:
		return str(value or '').strip()
	except:
		return ''


def _add_catalogue_dir(handle, params, name, icon_name='folder.png', fanart=None, is_folder=True, parent_params=None, context_items=None):
	# Variante locale de add_dir(), avec les context menus attendus sur les dossiers.
	params = dict(params or {})
	name = _catalogue_label(name)
	icon_name = _catalogue_label(icon_name) or 'folder.png'
	params['name'] = name
	params['iconImage'] = icon_name
	icon = media_path(icon_name) if icon_name and '://' not in icon_name else ku.resolve_icon_path(icon_name)
	url = build_url(params)
	display_name = name
	try:
		if ku._is_numeric_page(params.get('new_page')): display_name = '%s > %s' % (name, params.get('new_page'))
	except: pass
	listitem = make_listitem()
	listitem.setLabel(display_name)
	try:
		neutral_fanart = '' if ku._is_numeric_page(params.get('new_page')) else (fanart or '')
	except:
		neutral_fanart = fanart or ''
	from modules.arctic_backgrounds import styled_menu_art
	styled_fanart, styled_landscape = styled_menu_art(params, name, neutral_fanart, icon, is_folder)
	listitem.setArt(ku.clean_art({'icon': icon, 'poster': icon, 'thumb': icon, 'fanart': styled_fanart, 'banner': icon, 'landscape': styled_landscape}))
	try:
		cm = list(_catalogue_folder_context(params, name, icon_name, is_folder, parent_params)) + ku.next_page_context(params)
		if cm: listitem.addContextMenuItems(cm, replaceItems=False)
	except: pass
	if context_items: listitem.addContextMenuItems(context_items, replaceItems=False)
	add_item(handle, url, listitem, is_folder)


def _add_editable_catalogue_dir(handle, list_name, position, params, name, icon_name='folder.png', fanart=None, is_folder=True):
	# Entrées de la racine éditable du Catalogue alkoPaste. On garde l'éditeur
	# complet, mais on ajoute aussi un retrait direct, comme dans les sous-menus
	# dynamiques du catalogue.
	params = dict(params or {})
	name = _catalogue_label(name or params.get('name'))
	icon_name = _catalogue_label(icon_name or params.get('iconImage')) or 'folder.png'
	params['name'] = name
	params['iconImage'] = icon_name
	if not is_folder: params['isFolder'] = 'false'
	icon = media_path(icon_name) if icon_name and '://' not in icon_name else ku.resolve_icon_path(icon_name)
	url = build_url(params)
	listitem = make_listitem()
	listitem.setLabel(name)
	from modules.arctic_backgrounds import styled_menu_art
	styled_fanart, styled_landscape = styled_menu_art(params, name, fanart or '', icon, is_folder)
	listitem.setArt(ku.clean_art({'icon': icon, 'poster': icon, 'thumb': icon, 'fanart': styled_fanart, 'banner': icon, 'landscape': styled_landscape}))
	try:
		menu_item = dict(params)
		menu_item_json = json.dumps(menu_item, ensure_ascii=False)
		cm = [
			('Retirer de ce menu', 'RunPlugin(%s)' % build_url({'mode': 'menu_editor.remove', 'active_list': list_name, 'position': position, 'menu_name': name, 'menu_item': menu_item_json})),
			(ku.local_string(32705), 'RunPlugin(%s)' % build_url({'mode': 'menu_editor.edit_menu', 'active_list': list_name, 'position': position, 'menu_item': menu_item_json})),
			(ku.local_string(32706), 'RunPlugin(%s)' % build_url({'mode': 'menu_editor.browse', 'active_list': list_name}))
		]
		# Ici il n'y a pas de parent dynamique : la racine est gérée par l'éditeur
		# de menus via AlkoPasteCatalogueList.
		cm += list(_catalogue_folder_context(params, name, icon_name, is_folder, None))
		cm += ku.next_page_context(params)
		if cm: listitem.addContextMenuItems(cm, replaceItems=False)
	except: pass
	add_item(handle, url, listitem, is_folder)



def _setting_has_value(key):
	try:
		value = ku.get_setting(key)
		return value not in ('', None, 'None', 'none', 'null')
	except:
		return False


def _alkopaste_account_connected(service):
	service = str(service or '').strip().lower()
	# Même principe que le menu natif Service(s) : on se base sur les vrais
	# marqueurs de connexion enregistrés par chaque service, pas sur une entrée
	# décorative du menu. Les fallbacks gardent la compatibilité avec d'anciens
	# settings restaurés depuis une sauvegarde.
	try:
		if service == 'trakt':
			return bool(_setting_has_value('trakt_user') or ks.service_active('trakt'))
		if service == 'mdblist':
			return bool(_setting_has_value('mdblist.access_token') or _setting_has_value('mdblist.token') or _setting_has_value('mdblist_user') or ks.service_active('mdblist'))
		if service == 'tmdb':
			return bool(_setting_has_value('tmdb.token') or _setting_has_value('tmdb.account_id') or _setting_has_value('tmdb.session_account_id') or _setting_has_value('tmdb.session_id') or _setting_has_value('tmdb.username') or ks.service_active('tmdb') or ks.service_active('tmdblist'))
	except Exception:
		pass
	return False


def _alkopaste_connected_accounts():
	accounts = []
	if _alkopaste_account_connected('trakt'):
		accounts.append({'name': 'Trakt', 'iconImage': 'trakt.png', 'mode': 'catalogue.alkopaste_account', 'action': 'alkopaste_account_trakt', 'catalogue_account': 'trakt'})
	if _alkopaste_account_connected('mdblist'):
		accounts.append({'name': 'MDBList', 'iconImage': 'mdblist.png', 'mode': 'catalogue.alkopaste_account', 'action': 'alkopaste_account_mdblist', 'catalogue_account': 'mdblist'})
	if _alkopaste_account_connected('tmdb'):
		accounts.append({'name': 'TMDb', 'iconImage': 'tmdb_small.png', 'mode': 'catalogue.alkopaste_account', 'action': 'alkopaste_account_tmdb', 'catalogue_account': 'tmdb'})
	return accounts


def _alkopaste_account_root_shortcuts():
	# Chaque service connecté vit désormais directement à la racine du catalogue.
	# On conserve les mêmes dossiers de compte et leur structure Films / Séries ;
	# seul le niveau intermédiaire « Service(s) » disparaît.
	return _alkopaste_connected_accounts()


def _alkopaste_root_tail_shortcuts():
	items = [
		{'name': 'Sagas', 'iconImage': 'sets.png', 'mode': 'navigator.main', 'action': 'SagasMovieList'},
		{'name': 'Personnes', 'iconImage': 'user.png', 'mode': 'navigator.main', 'action': 'PeopleList'},
		{'name': 'Découvrir alkoPaste', 'iconImage': 'special://home/addons/plugin.video.alkoflix/resources/skins/Default/Icones de menu/recherche-avancee.png', 'mode': 'discover.catalogue', 'catalogue_only': 'true'}
	]
	# Les services restent juste avant les portes d'entrée globales du catalogue.
	# Suivis, recommandations et favoris réutilisent les moteurs existants, avec
	# le contexte alkoPaste nécessaire pour ne jamais déborder vers TMDb général.
	items.extend(_alkopaste_account_root_shortcuts())
	movie_sections, tv_sections = _alkopaste_global_catalogue_sections()
	because_params = {
		'name': ku.local_string(32474), 'iconImage': 'because_you_watched.png',
		'mode': 'navigator.because_you_watched_combined', 'recommendation_group': 'all'
	}
	if movie_sections: because_params['recommendation_movie_catalogue_section'] = movie_sections
	if tv_sections: because_params['recommendation_tv_catalogue_section'] = tv_sections
	items.extend((
		{'name': 'Vos suivis de lecture', 'iconImage': 'watched.png', 'mode': 'catalogue.alkopaste_global_progress'},
		because_params,
		{'name': 'Favoris', 'iconImage': 'favourites.png', 'mode': 'catalogue.alkopaste_global_favourites'}
	))
	items.append({'name': 'Recherche', 'iconImage': 'search.png', 'mode': 'navigator.search'})
	return items


def _alkopaste_item_key(item):
	return menu_item_key(item)


def _ensure_alkopaste_root_tail_shortcuts(contents, list_name='AlkoPasteCatalogueList'):
	# Les raccourcis de fin de racine sont ajoutés seulement s'ils n'ont pas été
	# retirés volontairement avec l'éditeur de menus.
	removed_keys = navigator_cache.get_removed_keys(list_name)
	try:
		from modules.menu_lists import main_menus
		default_contents, edited_contents = navigator_cache.get_main_lists(list_name)
		inferred_removed = navigator_cache.infer_removed_keys(default_contents, edited_contents)
		if inferred_removed:
			removed_keys.update(inferred_removed)
			navigator_cache.set_removed_keys(list_name, removed_keys)
		new_default = list(main_menus.get(list_name) or [])
		if default_contents != new_default:
			navigator_cache.set_list(list_name, 'default', new_default)
			if not edited_contents:
				contents = list(new_default)
	except Exception as e:
		try: logger('Catalogue alkoPaste default tail sync error', e)
		except: pass
	try:
		contents = [dict(i) for i in (contents or [])]
		changed = False
		if removed_keys:
			contents = [i for i in contents if _alkopaste_item_key(i) not in removed_keys]
		# Migrations de structure alkoPaste. On ne touche qu'aux routes natives :
		# - Replay reste rangé dans Docus & Télé (v2.1.67) ;
		# - Concerts et Spectacles deviennent un seul dossier parent (v2.1.68).
		# Les raccourcis externes/personnalisés restent intacts.
		migrated = []
		concerts_spectacles_inserted = False
		for existing in contents:
			item = dict(existing or {})
			is_custom = str(item.get('external_list_item', 'False')).lower() == 'true' or str(item.get('shortcut_folder', 'False')).lower() == 'true'
			if not is_custom and item.get('mode') == 'catalogue.alkopaste_folder' and item.get('catalogue_folder') == 'documentaries':
				if item.get('name') != 'Docus & Télé' or item.get('iconImage') != 'genre_documentary.png': changed = True
				item['name'] = 'Docus & Télé'
				item['iconImage'] = 'genre_documentary.png'
			if not is_custom and item.get('mode') == 'catalogue.alkopaste_section' and item.get('catalogue_section') == 'replay':
				changed = True
				continue
			if not is_custom and item.get('mode') == 'catalogue.alkopaste_section' and item.get('catalogue_section') in ('concerts', 'spectacles'):
				changed = True
				if not concerts_spectacles_inserted:
					migrated.append({'name': 'Concerts & Spectacles', 'iconImage': 'in_theatres.png', 'mode': 'catalogue.alkopaste_folder', 'catalogue_folder': 'concerts_spectacles'})
					concerts_spectacles_inserted = True
				continue
			if not is_custom and item.get('mode') == 'catalogue.alkopaste_folder' and item.get('catalogue_folder') == 'concerts_spectacles':
				concerts_spectacles_inserted = True
				if item.get('name') != 'Concerts & Spectacles' or item.get('iconImage') != 'in_theatres.png': changed = True
				item['name'] = 'Concerts & Spectacles'
				item['iconImage'] = 'in_theatres.png'
			migrated.append(item)
		contents = migrated
		active_account_keys = set(_alkopaste_item_key(i) for i in _alkopaste_account_root_shortcuts())
		account_modes = ('catalogue.alkopaste_account', 'catalogue.alkopaste_accounts')
		before_count = len(contents)
		contents = [i for i in contents if str((i or {}).get('mode') or '') not in account_modes or _alkopaste_item_key(i) in active_account_keys]
		changed = changed or len(contents) != before_count
		required = _alkopaste_root_tail_shortcuts()
		keys = [_alkopaste_item_key(i) for i in contents]
		def _search_index():
			for idx, existing in enumerate(contents):
				if str((existing or {}).get('mode') or '') == 'navigator.search': return idx
			return -1
		for required_index, item in enumerate(required):
			key = _alkopaste_item_key(item)
			if key in removed_keys: continue
			if key in keys:
				# v2.3.3 : corrige aussi le libellé d'une entrée Discover alkoPaste
				# déjà mise en cache par une version précédente. On ne touche qu'à
				# cette route native et on conserve sa position personnalisée.
				if str(item.get('mode') or '') == 'discover.catalogue' and str(item.get('catalogue_only') or '').lower() == 'true':
					idx = keys.index(key)
					existing = dict(contents[idx] or {})
					is_custom = str(existing.get('external_list_item', 'False')).lower() == 'true' or str(existing.get('shortcut_folder', 'False')).lower() == 'true'
					if (not is_custom and existing.get('name') in ('Discover', 'Discover TMDb', 'Découvrir TMDb')
						and existing.get('name') != item.get('name')):
						existing['name'] = item.get('name')
						contents[idx] = existing
						changed = True
				# Si l'entrée existe déjà, on respecte sa position actuelle : l'utilisateur
				# a peut-être déjà personnalisé son menu avec l'éditeur.
				continue
			# Pour une nouvelle entrée native, on la place selon l'ordre logique de la
			# queue par défaut. Ainsi « Parce que vous avez regardé… » arrive bien entre
			# « Vos suivis de lecture » et « Favoris » sur les installations existantes.
			insert_at = -1
			for following in required[required_index + 1:]:
				following_key = _alkopaste_item_key(following)
				if following_key in keys:
					insert_at = keys.index(following_key)
					break
			if insert_at < 0 and str(item.get('mode') or '') != 'navigator.search':
				insert_at = _search_index()
			if insert_at >= 0:
				contents.insert(insert_at, dict(item))
				keys.insert(insert_at, key)
			else:
				contents.append(dict(item))
				keys.append(key)
			changed = True
		if changed:
			try:
				default_contents, edited_contents = navigator_cache.get_main_lists(list_name)
				if edited_contents: navigator_cache.set_list(list_name, 'edited', contents)
			except Exception as e:
				try: logger('Catalogue alkoPaste edited tail sync error', e)
				except: pass
		return contents
	except Exception:
		return contents


def _manifest():
	remote = _manifest_url()
	if not remote:
		return {}
	data = _json_request(remote)
	if isinstance(data, dict):
		return data
	return {}


def _catalog_url(catalog_type, catalog_id, page_no=1, search='', extra_name='', extra_value='', page_size=CATALOGUE_PAGE_SIZE):
	base = _base_url()
	if not base: return ''
	extra = []
	try:
		page_no = int(page_no)
	except: page_no = 1
	try:
		page_size = max(1, min(int(page_size or CATALOGUE_PAGE_SIZE), CATALOGUE_PAGE_SIZE))
	except:
		page_size = CATALOGUE_PAGE_SIZE
	if extra_name and _valid_param(extra_value):
		extra.append('%s=%s' % (quote(str(extra_name), safe=''), quote(str(extra_value), safe='')))
	if search:
		extra.append('search=%s' % quote(search.encode('utf-8') if False else search, safe=''))
	if page_no > 1:
		extra.append('skip=%s' % ((page_no - 1) * page_size))
	catalog_type = quote(str(catalog_type or 'movie'), safe='')
	catalog_id = quote(str(catalog_id or ''), safe='')
	if extra:
		return '%s/catalog/%s/%s/%s.json' % (base, catalog_type, catalog_id, '&'.join(extra))
	return '%s/catalog/%s/%s.json' % (base, catalog_type, catalog_id)


def _meta_url(item_type, item_id):
	base = _base_url()
	if not base: return ''
	return '%s/meta/%s/%s.json' % (base, quote(str(item_type or 'series'), safe=''), quote(str(item_id or ''), safe=':'))


def _safe_title(item):
	raw_title = item.get('name') or item.get('title') or item.get('id') or 'Sans titre'
	return _clean_catalogue_title_suffix(raw_title)


def _year(item):
	try: return str(item.get('releaseInfo') or item.get('year') or '')[:4]
	except: return ''


def _catalogue_id_parts(item_id):
	item_id = str(item_id or '')
	fs_tmdb_id, fs_imdb_id = french_stream.id_parts(item_id)
	if fs_tmdb_id or fs_imdb_id:
		return fs_tmdb_id, fs_imdb_id
	if item_id.startswith('tmdb:'):
		for part in item_id.split(':')[1:]:
			if str(part).isdigit():
				return str(part), ''
		return item_id.replace('tmdb:', '', 1).split(':')[0], ''
	# Certains catalogues retournent des identifiants enrichis du type
	# tt1234567:1:2 ou fs:... avec l'IMDb inclus ailleurs dans la chaîne.
	# Pour le scrape, on conserve uniquement l'identifiant IMDb pur.
	match = re.search(r'(tt\d+)', item_id)
	if match: return '', match.group(1)
	return '', ''


def _custom_meta(item, media_type='movie'):
	title = _safe_title(item)
	year = _year(item)
	poster = item.get('poster') or item.get('posterShape') or ''
	fanart = item.get('background') or ''
	tmdb_id, imdb_id = _catalogue_id_parts(item.get('id'))
	meta = {
		'title': title,
		'rootname': '%s (%s)' % (title, year) if year else title,
		'original_title': title,
		'year': year or '0',
		'premiered': item.get('released') or '',
		'plot': item.get('description') or item.get('overview') or '',
		'genre': ', '.join(item.get('genres', [])) if isinstance(item.get('genres'), list) else item.get('genres', ''),
		'poster': poster,
		'fanart': fanart,
		'landscape': item.get('background') or poster,
		'banner': '',
		'clearart': '',
		'clearlogo': '',
		'tmdblogo': '',
		'discart': '',
		'imdb_id': imdb_id,
		'tmdb_id': tmdb_id or '0',
		'tvdb_id': '',
		'mediatype': media_type,
		'cast': [],
		'country': [],
		'director': '',
		'duration': 5400,
		'mpaa': '',
		'rating': item.get('imdbRating') or 0,
		'studio': '',
		'tagline': '',
		'trailer': '',
		'votes': '',
		'writer': '',
		'alternative_titles': [],
		'country_codes': [],
		'extra_info': {}
	}
	return meta




def _clean_search_title(title):
	# Nettoie seulement les préfixes d'affichage fréquents avant une recherche TMDb.
	# Le titre original reste transmis aux scrapers si aucun identifiant TMDb n'est trouvé.
	title = str(title or '').strip()
	for prefix in ('FS - ', 'FS- ', 'FS – ', 'FS– '):
		if title.startswith(prefix):
			title = title[len(prefix):].strip()
	return _clean_catalogue_title_suffix(title)


def _best_tmdb_match(results, title, year=''):
	if not results: return ''
	wanted = _clean_search_title(title).lower()
	year = str(year or '')[:4]
	first_id = ''
	for item in results:
		try:
			if not first_id and item.get('id'): first_id = str(item.get('id'))
			item_title = (item.get('title') or item.get('name') or item.get('original_title') or item.get('original_name') or '').lower()
			item_year = str(item.get('release_date') or item.get('first_air_date') or '')[:4]
			if item_title == wanted and (not year or item_year == year):
				return str(item.get('id'))
		except: pass
	return first_id


def _search_tmdb_id(item, media_type='movie'):
	# Les catalogues publics peuvent retourner des IDs internes (fs:...).
	# Dans ce cas, on tente de retrouver la fiche TMDb pour garder l'affichage uniforme avec alkoFlix.
	title = _clean_search_title(_safe_title(item))
	year = _year(item)
	if not title: return ''
	cache_key = 'tmdb_%s_%s_%s' % (media_type, title.lower(), year)
	cached = _cache_get(cache_key)
	if cached is not None: return cached
	try:
		query = quote(title.encode('utf-8') if False else title, safe='')
		if media_type == 'series': data = tmdb_api.tmdb_tv_search(query, 1) or {}
		else: data = tmdb_api.tmdb_movies_search(query, 1) or {}
		result = _best_tmdb_match(data.get('results', []), title, year)
		return _cache_set(cache_key, result, hours=168)
	except Exception as e:
		logger('catalogues tmdb search error', e)
		return ''


def _item_imdb_id(item):
	# IMDb est prioritaire pour le scrape, car les catalogues externes le fournissent
	# souvent directement et les scrapers externes le comprennent très bien.
	for key in ('imdb_id', 'imdbId', 'imdb', 'imdbID'):
		value = item.get(key)
		if value:
			match = re.search(r'(tt\d+)', str(value))
			if match: return match.group(1)
	_, imdb_id = _catalogue_id_parts(item.get('id', ''))
	return imdb_id


def _resolve_media_id(item, media_type='movie'):
	catalogue_id = item.get('id', '')
	tmdb_id, imdb_id = _catalogue_id_parts(catalogue_id)
	# Pour les catalogues, IMDb passe avant TMDb afin de transmettre aux scrapers
	# l'identifiant le plus précis possible. TMDb reste utilisé pour l'affichage.
	imdb_id = _item_imdb_id(item) or imdb_id
	if imdb_id: return 'imdb_id', imdb_id
	if item.get('imdb_id') or item.get('imdbId'):
		return 'imdb_id', str(item.get('imdb_id') or item.get('imdbId'))
	if item.get('tmdb_id') or item.get('tmdbId'):
		return 'tmdb_id', str(item.get('tmdb_id') or item.get('tmdbId'))
	if tmdb_id: return 'tmdb_id', tmdb_id
	tmdb_id = _search_tmdb_id(item, media_type)
	if tmdb_id: return 'tmdb_id', tmdb_id
	return '', ''

def _item_art(item):
	poster = item.get('poster') or media_path('movies.png')
	fanart = item.get('background') or ''
	return {'icon': poster, 'poster': poster, 'thumb': poster, 'fanart': fanart, 'landscape': item.get('background') or poster, 'banner': poster}


def _valid_param(value):
	if value is None: return ''
	value = str(value).strip()
	if not value or value.lower() in ('none', 'null', 'false', '0'): return ''
	return value


def _append_param_to_url(url, key, value):
	value = _valid_param(value)
	if not value or ('%s=' % key) in str(url): return url
	separator = '&' if '?' in str(url) else '?'
	return '%s%s%s=%s' % (url, separator, key, quote(str(value), safe=':'))


def _append_catalogue_context_to_items(items, imdb_id='', catalogue_id='', catalogue_base_url=''):
	# Les items construits par les builders natifs gardent l'affichage TMDb,
	# mais les scrapeurs doivent aussi recevoir l'identifiant brut du catalogue.
	# Certains catalogues publics utilisent des IDs internes (fs:...) qui sont
	# nécessaires pour retrouver les liens, même quand TMDb affiche la bonne fiche.
	if not imdb_id and not catalogue_id and not catalogue_base_url: return items
	patched = []
	for item in items:
		try:
			url, listitem, is_folder = item[:3]
			url = _append_param_to_url(url, 'imdb_id', imdb_id)
			url = _append_param_to_url(url, 'catalogue_id', catalogue_id)
			url = _append_param_to_url(url, 'catalogue_base_url', catalogue_base_url)
			patched.append((url, listitem, is_folder))
		except:
			patched.append(item)
	return patched



def _media_click_info_url(media_type, tmdb_id='', season='', episode=''):
	params = {'mode': 'info_extra_choice', 'media_type': media_type, 'tmdb_id': tmdb_id or '0'}
	try:
		if ku.external_browse(): params['is_widget'] = 'true'
	except Exception: pass
	if season not in ('', None): params['season'] = season
	if episode not in ('', None): params['episode'] = episode
	return build_url(params)


def _media_click_url(play_url, media_type, tmdb_id='', season='', episode=''):
	# Le réglage concerne les fiches principales (films/séries).
	# Les épisodes doivent toujours lancer la recherche de liens.
	try:
		if media_type in ('movie', 'tvshow', 'series') and ks.media_click_opens_info():
			return _media_click_info_url('tvshow' if media_type == 'series' else media_type, tmdb_id, season, episode)
	except: pass
	return play_url


def _context_menu(media_type='movie', tmdb_id='', imdb_id='', tvdb_id='', title='', year='', catalogue_id='', is_widget=False, fav_type='', season='', episode=''):
	# Menu contextuel minimal utilisé seulement par les items Catalogue construits
	# en fallback. Quand le builder natif alkoFlix est disponible, son menu complet
	# reste prioritaire.
	cm = []
	tmdb_id = _valid_param(tmdb_id)
	imdb_id = _valid_param(imdb_id)
	tvdb_id = _valid_param(tvdb_id)
	title = str(title or '')
	media_type = 'tvshow' if media_type in ('series', 'tvshow') else media_type
	if not fav_type: fav_type = 'tvshow' if media_type == 'tvshow' else 'movie' if media_type == 'movie' else fav_type
	run_plugin = 'RunPlugin(%s)'
	container_update = 'Container.Update(%s)'
	try: cm_sort = ks.context_menu_sort()
	except: cm_sort = {'options': 10, 'extras': 20, 'watchlist': 29, 'mark': 30, 'trakt': 40, 'mdblist': 50, 'tmdblist': 60, 'rating': 70, 'favourites': 21, 'exit': 100}
	try: cm_services = ks.context_menu_services()
	except: cm_services = {'trakt': False, 'mdblist': False, 'tmdblist': False}
	def _add(sort_key, label, command):
		try: priority = cm_sort.get(sort_key, 0)
		except: priority = 0
		if priority and command: cm.append((priority, label, command))
	def _add_favourites(label, command):
		try: enabled = ks.context_favourites_enabled()
		except: enabled = True
		if enabled: _add('favourites', label, command)

	for key, manager_label, command in manager_entries(cm_services, media_type, tmdb_id, imdb_id, tvdb_id):
		_add(key, manager_label, command)

	if media_type == 'episode':
		if tmdb_id:
			_add('options', 'Options (alkoFlix)', run_plugin % build_url({'mode': 'options_menu_choice', 'content': 'episode', 'tmdb_id': tmdb_id, 'is_widget': is_widget}))
			_add('options', 'Bande annonce', run_plugin % build_url({'mode': 'play_trailer_choice', 'media_type': 'tvshow', 'tmdb_id': tmdb_id}))
			_add('extras', 'Info & Extra', run_plugin % build_url({'mode': 'info_extra_choice', 'media_type': media_type, 'tmdb_id': tmdb_id}))
			try:
				if int(ks.watched_indicators()) == 0:
					_add('mark', 'Basculer l’état « Abandonné » (alkoFlix)...', run_plugin % build_url({'mode': 'toggle_local_dropped', 'media_type': 'tvshow', 'tmdb_id': tmdb_id, 'title': title}))
			except: pass
			if season not in ('', None) and episode not in ('', None):
				fav_id = '%s:%s:%s' % (tmdb_id, season, episode)
				episode_fav_type = episode_favourite_type_from_tv(fav_type)
				_add_favourites(favourites_context_label(episode_fav_type, fav_id), run_plugin % build_url({'mode': 'favourites_choice', 'media_type': 'episode', 'fav_type': episode_fav_type, 'parent_fav_type': fav_type, 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id, 'season': season, 'episode': episode, 'title': title}))
	elif media_type == 'tvshow':
		if tmdb_id:
			_add('options', 'Options (alkoFlix)', run_plugin % build_url({'mode': 'options_menu_choice', 'content': 'tvshow', 'tmdb_id': tmdb_id, 'is_widget': is_widget}))
			_add('options', 'Bande annonce', run_plugin % build_url({'mode': 'play_trailer_choice', 'media_type': 'tvshow', 'tmdb_id': tmdb_id}))
			_add('extras', 'Info & Extra', run_plugin % build_url({'mode': 'info_extra_choice', 'media_type': media_type, 'tmdb_id': tmdb_id}))
			_add('extras', 'Parcourir...', container_update % build_url({'mode': 'build_season_list', 'tmdb_id': tmdb_id, 'parent_fav_type': fav_type}))
			_add('watchlist', ks.watchlist_context_label(), run_plugin % build_url({'mode': 'watchlist_choice', 'media_type': 'tvshow', 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id, 'title': title}))
			try:
				if int(ks.watched_indicators()) == 0:
					_add('mark', 'Basculer l’état « Abandonné » (alkoFlix)...', run_plugin % build_url({'mode': 'toggle_local_dropped', 'media_type': 'tvshow', 'tmdb_id': tmdb_id, 'title': title}))
			except: pass
			_add_favourites(favourites_context_label(fav_type, tmdb_id), run_plugin % build_url({'mode': 'favourites_choice', 'media_type': 'tvshow', 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id, 'title': title, 'fav_type': fav_type}))
	else:
		play_params = {'mode': 'play_media', 'media_type': 'movie', 'custom_title': title, 'custom_year': year}
		if tmdb_id: play_params['tmdb_id'] = tmdb_id
		if imdb_id: play_params['imdb_id'] = imdb_id
		if catalogue_id: play_params['catalogue_id'] = catalogue_id
		_add('extras', 'Lire...', run_plugin % build_url(play_params))
		if tmdb_id:
			_add('options', 'Options (alkoFlix)', run_plugin % build_url({'mode': 'options_menu_choice', 'content': 'movie', 'tmdb_id': tmdb_id, 'is_widget': is_widget}))
			_add('options', 'Bande annonce', run_plugin % build_url({'mode': 'play_trailer_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id}))
			_add('extras', 'Info & Extra', run_plugin % build_url({'mode': 'info_extra_choice', 'media_type': media_type, 'tmdb_id': tmdb_id}))
			_add('watchlist', ks.watchlist_context_label(), run_plugin % build_url({'mode': 'watchlist_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id or 'None', 'title': title}))
			_add_favourites(favourites_context_label(fav_type, tmdb_id), run_plugin % build_url({'mode': 'favourites_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id or 'None', 'title': title, 'fav_type': fav_type}))
	try:
		cm.sort(key=lambda k: k[0])
		return [v for k, *v in cm if k]
	except:
		return []


# ---------------------------------------------------------------------------
# Catalogue alkoPaste
# ---------------------------------------------------------------------------
ALKOPASTE_CATALOGUE_ROOT = (
	{'section': 'films', 'name': 'Films', 'icon': 'movies.png', 'media_type': 'film'},
	{'section': 'series', 'name': 'Séries', 'icon': 'tv.png', 'media_type': 'serie'},
	{'folder': 'animation', 'name': 'Dessins animés', 'icon': 'genre_animation.png'},
	{'folder': 'documentaries', 'name': 'Docus & Télé', 'icon': 'genre_documentary.png'},
	{'folder': 'concerts_spectacles', 'name': 'Concerts & Spectacles', 'icon': 'in_theatres.png'},
	{'folder': 'qc', 'name': 'Contenu QC', 'icon': 'quebec.png'},
	{'folder': 'anime', 'name': 'Animés japonais', 'icon': 'anime.png'},
	{'native': {'name': 'Sagas', 'iconImage': 'sets.png', 'mode': 'navigator.main', 'action': 'SagasMovieList'}},
	{'native': {'name': 'Personnes', 'iconImage': 'user.png', 'mode': 'navigator.main', 'action': 'PeopleList'}},
	{'native': {'name': 'Recherche', 'iconImage': 'search.png', 'mode': 'navigator.search'}}
)

ALKOPASTE_CATALOGUE_FOLDERS = {
	'animation': {
		'title': 'Dessins animés',
		'children': (
			('animation_movie', 'Films', 'movies.png', 'film'),
			('animation_series', 'Séries', 'tv.png', 'serie')
		)
	},
	'documentaries': {
		'title': 'Docus & Télé',
		'children': (
			('documentary_movie', 'Films', 'movies.png', 'film'),
			('documentary_series', 'Séries', 'tv.png', 'serie'),
			('replay', 'Replay', 'on_the_air.png', 'serie')
		)
	},
	'concerts_spectacles': {
		'title': 'Concerts & Spectacles',
		'children': (
			('concerts', 'Concerts', 'genre_music.png', 'film'),
			('spectacles', 'Spectacles', 'in_theatres.png', 'film')
		)
	},
	'qc': {
		'title': 'Contenu QC',
		'children': (
			('qc_movie_main', 'Films', 'movies.png', 'film'),
			('qc_series_main', 'Séries', 'tv.png', 'serie')
		)
	},
	'qc_documentaries': {
		'title': 'Docus & Télé',
		'children': (
			('qc_documentary_movie', 'Films documentaire', 'movies.png', 'film'),
			('qc_tv', 'Émissions télé', 'on_the_air.png', 'serie')
		)
	},
	'anime': {
		'title': 'Animés japonais',
		'children': (
			('anime_movie', 'Films', 'movies.png', 'film'),
			('anime_series', 'Séries', 'tv.png', 'serie')
		)
	}
}


def _alkopaste_media_mode(media_type):
	return 'build_tvshow_list' if str(media_type or '') == 'serie' else 'build_movie_list'


def _alkopaste_fav_type(section, media_type):
	section = str(section or '')
	media_type = str(media_type or '')
	if section == 'animation_movie': return 'movie_animation'
	if section == 'animation_series': return 'tv_animation'
	if section == 'documentary_movie': return 'movie_documentary'
	if section == 'documentary_series': return 'tv_documentary'
	if section == 'anime_movie': return 'anime_movie'
	if section == 'anime_series': return 'anime_tv'
	if section == 'concerts': return 'movie_concert'
	if section == 'spectacles': return 'movie_spectacle'
	if section in ('qc_movie', 'qc_movie_main', 'qc_documentary_movie', 'qc_spectacles'): return 'movie_qc'
	if section in ('qc_series', 'qc_series_main', 'qc_documentary_series', 'qc_replay', 'qc_tv'): return 'tv_qc'
	if section == 'replay': return 'tv_replay'
	return 'tvshow' if media_type == 'serie' else 'movie'


def _alkopaste_default_filter_sort(value_type=''):
	# Contrairement à Derniers ajouts ou aux listes thématiques, les menus filtrés
	# (Genres, Années, Diffuseurs) n'ont pas d'ordre éditorial à préserver.
	# On peut donc y appliquer le même comportement que les genres TMDb :
	# Nouveautés par défaut, calculé localement depuis la base alkoPaste.
	value_type = str(value_type or '').strip().lower()
	if value_type in ('year', 'classification', 'certification', 'mpaa'):
		# Dans une année donnée ou une classification d'âge, « Nouveautés » peut
		# donner un affichage trop brut. Popularité donne un résultat plus utile.
		return 'popular'
	return 'date' if value_type in ('genre', 'network', 'provider') else 'recent'


def _alkopaste_theme_media_sort(label='', group1=''):
	# Les listes alkoPaste gardent généralement l'ordre éditorial, sauf quand le
	# nom annonce clairement un classement TMDb. Dans ce cas, on choisit le tri
	# local correspondant pour que le libellé ne raconte pas n'importe quoi.
	label_key = _alkopaste_norm_label(label)
	group_key = _alkopaste_norm_label(group1)
	popular_label_keys = (
		'collectioncharliechaplin', 'collectioncharluechaplin', 'charliechaplin', 'charluechaplin',
		'grandsclassiques', 'grandclassiques', 'grandsclassique', 'grandclassique',
	)
	popular_series_theme_keys = (
		'goldenglobes', 'lesgoldenglobes',
		'certifiefreshrottentomatoes', 'certifiedfreshrottentomatoes',
		'meilleuresseriesdhorreurselonrottentomatoes', 'seriesdhorreurselonrottentomatoes',
		'meilleuresseriesdetouslestempsselonrollingstonemagazine', 'meilleuresseriesdetouslestempsselonrollingstone',
		'rollingstonemagazine', 'rollingstone',
		'seriescultes', 'seriecultes',
		'miniseries', 'mini-series',
		'paranormaletsurnaturel',
		'pourlesnostalgiques', 'nostalgiques',
		'souslememetheme',
		'seriescriminelles', 'seriecriminelle',
		'seriesdanthologie', 'seriesanthologie', 'anthologie',
		'seriesdystopiques', 'seriesdystopisques',
		'seriesinspireesdunehistoirevraie', 'seriesinspireeshistoirevraie',
	)
	if label_key in ('seriesendiffusion', 'serieendiffusion'):
		# Liste officielle TMDb /tv/on_the_air préparée dans la base alkoPaste.
		# Elle doit respecter l'ordre réel TMDb, peu importe le menu série où elle apparaît.
		return 'tmdb_order'
	if (
		group_key in ('listesentousgenres', 'listeentousgenres', 'selectionsdelacommunaute', 'selectiondelacommunaute')
		or any(key and (key in label_key or key in group_key) for key in popular_series_theme_keys)
		or any(key and (key in label_key or key in group_key) for key in popular_label_keys)
		or 'grindhouse' in label_key or 'grindhouse' in group_key
		or label_key.startswith('gcdb') or group_key.startswith('gcdb')
		or 'halloween' in label_key or 'halloween' in group_key
	):
		# Ces sélections sont éditoriales mais très larges : Popularité donne un
		# affichage plus agréable que l'ordre brut/date. Cela couvre aussi les copies
		# à la racine et les sous-listes ouvertes depuis « Listes thématiques ».
		return 'popular'
	if _alkopaste_is_provider_theme_group(group1) or any(token in group_key for token in ('plateforme', 'diffuseur', 'amazonchannel', 'amazonchannels')):
		return 'date'
	if any(token in label_key for token in ('mieuxnotes', 'toprated', 'top250', 'imdbtop')):
		return 'rated'
	if group_key == 'listestmdb' and any(token in label_key for token in ('toprated', 'mieuxnotes')):
		return 'rated'
	if label_key in (
		'tendancesdelasemaine', 'tendancedelasemaine',
		'tendancescettesemaine', 'tendancecettesemaine',
		'seriestendancescettesemaine', 'seriestendancecettesemaine',
		'seriestendancesdelasemaine', 'seriestendancedelasemaine',
		'filmstendancescettesemaine', 'filmstendancecettesemaine',
		'filmstendancesdelasemaine', 'filmstendancedelasemaine'
	):
		# Liste officielle TMDb /trending/{movie|tv}/week. Le catalogue doit
		# conserver l'ordre TMDb réel, puis filtrer aux IDs présents dans alkoPaste.
		return 'tmdb_trending'
	if any(token in label_key for token in ('populaire', 'populaires', 'popular', 'moment', 'diffusion')):
		return 'popular'
	return 'date'


def _alkopaste_catalogue_params(section, media_type, name, sort_mode='recent', filter_type='', filter_value='', group1='', group2=None):
	params = {
		'mode': _alkopaste_media_mode(media_type),
		'action': 'alkopaste_catalogue',
		'catalogue_section': str(section or ''),
		'catalogue_sort': str(sort_mode or 'recent'),
		'fav_type': _alkopaste_fav_type(section, media_type),
		'name': name
	}
	if filter_type: params['catalogue_filter_type'] = str(filter_type)
	if filter_value: params['catalogue_filter_value'] = str(filter_value)
	if group1: params['catalogue_group1'] = str(group1)
	if group2 is not None: params['catalogue_group2'] = str(group2)
	if str(sort_mode or '').strip() == 'random':
		try: params['list_random_seed'] = str(time.time_ns())
		except:
			try: params['list_random_seed'] = '%.6f' % time.time()
			except: pass
	return params




def _alkopaste_global_catalogue_sections():
	"""Retourne toutes les sections films/séries du Catalogue alkoPaste.

	La racine « Parce que vous avez regardé… » doit couvrir tout le catalogue
	alkoPaste, sans déborder vers le Catalogue TMDb général. Les sections des
	dossiers parents sont donc aplaties et transmises avec le séparateur « | »,
	déjà compris par le filtre de suivi/recommandation.
	"""
	movie_sections, tv_sections = [], []
	def _append(section, media_type):
		section = str(section or '').strip()
		if not section: return
		target = movie_sections if str(media_type or '').lower() in ('film', 'movie') else tv_sections
		if section not in target: target.append(section)
	for item in ALKOPASTE_CATALOGUE_ROOT:
		if item.get('section'):
			_append(item.get('section'), item.get('media_type'))
		elif item.get('folder'):
			# Le dossier QC visible est maintenant découpé en vues filtrées. Pour les
			# fonctions globales du Catalogue alkoPaste, on garde les deux sections
			# historiques complètes afin de ne perdre aucun média QC.
			if item.get('folder') == 'qc':
				_append('qc_movie', 'film')
				_append('qc_series', 'serie')
				continue
			folder = ALKOPASTE_CATALOGUE_FOLDERS.get(item.get('folder')) or {}
			for child in folder.get('children') or ():
				try: section, _label, _icon, media_type = child
				except Exception: continue
				_append(section, media_type)
	return '|'.join(movie_sections), '|'.join(tv_sections)


def _alkopaste_favourites_entry(section, media_type):
	section = str(section or '')
	media_type = str(media_type or '')
	if section == 'films':
		return ('Favoris', {'mode': 'build_movie_list', 'action': 'favourites_movies', 'name': 'Favoris (Films)', 'fav_type': 'movie'}, 'favourites.png')
	if section == 'series':
		return ('Favoris', {'mode': 'navigator.favourites_series', 'name': 'Favoris (Séries)', 'fav_group': 'root'}, 'favourites.png')
	if section == 'animation_movie':
		return ('Favoris', {'mode': 'build_movie_list', 'action': 'favourites_movie_animation', 'name': 'Favoris films d’animation', 'fav_type': 'movie_animation'}, 'favourites.png')
	if section == 'animation_series':
		return ('Favoris', {'mode': 'navigator.favourites_series', 'name': 'Favoris séries d’animation', 'fav_group': 'animation'}, 'favourites.png')
	if section == 'documentary_movie':
		return ('Favoris', {'mode': 'build_movie_list', 'action': 'favourites_movie_documentary', 'name': 'Favoris films documentaires', 'fav_type': 'movie_documentary'}, 'favourites.png')
	if section == 'documentary_series':
		return ('Favoris', {'mode': 'navigator.favourites_series', 'name': 'Favoris séries documentaires', 'fav_group': 'documentary'}, 'favourites.png')
	if section == 'anime_movie':
		return ('Favoris', {'mode': 'build_movie_list', 'action': 'favourites_anime_movie', 'name': 'Favoris films animés japonais', 'fav_type': 'anime_movie'}, 'favourites.png')
	if section == 'anime_series':
		return ('Favoris', {'mode': 'navigator.favourites_series', 'name': 'Favoris séries animées japonaises', 'fav_group': 'anime'}, 'favourites.png')
	if section == 'concerts':
		return ('Favoris', {'mode': 'build_movie_list', 'action': 'favourites_movie_concerts', 'name': 'Favoris Concerts', 'fav_type': 'movie_concert'}, 'favourites.png')
	if section == 'spectacles':
		return ('Favoris', {'mode': 'build_movie_list', 'action': 'favourites_movie_spectacles', 'name': 'Favoris Spectacles', 'fav_type': 'movie_spectacle'}, 'favourites.png')
	if section in ('qc_movie', 'qc_movie_main'):
		return ('Favoris', {'mode': 'build_movie_list', 'action': 'favourites_movie_qc', 'name': 'Favoris Films QC', 'fav_type': 'movie_qc'}, 'favourites.png')
	if section in ('qc_series', 'qc_series_main'):
		params = {'mode': 'navigator.favourites_series', 'name': 'Favoris Séries QC', 'fav_group': 'qc'}
		if section == 'qc_series_main': params['catalogue_section'] = section
		return ('Favoris', params, 'favourites.png')
	if section == 'qc_tv':
		return ('Favoris', {'mode': 'navigator.favourites_series', 'name': 'Favoris Émissions télé', 'fav_group': 'qc', 'catalogue_section': section}, 'favourites.png')
	if section == 'replay':
		return ('Favoris', {'mode': 'navigator.favourites_series', 'name': 'Favoris Replay', 'fav_group': 'replay'}, 'favourites.png')
	return None


def _alkopaste_folder_favourites_entry(folder_id):
	folder_id = str(folder_id or '')
	if folder_id == 'animation': return ('Favoris', {'mode': 'navigator.favourites_animation', 'name': 'Favoris dessins animés'}, 'favourites.png')
	# Docus & Télé contient maintenant aussi Replay : le dossier Favoris alkoPaste
	# doit donc reprendre les trois tiroirs réels plutôt que l'ancien raccourci
	# documentaire seul.
	if folder_id == 'documentaries': return ('Favoris', {'mode': 'catalogue.alkopaste_favourites_documentaries', 'name': 'Favoris Docus & Télé'}, 'favourites.png')
	if folder_id == 'concerts_spectacles': return ('Favoris', {'mode': 'catalogue.alkopaste_favourites_concerts_spectacles', 'name': 'Favoris Concerts & Spectacles'}, 'favourites.png')
	if folder_id == 'anime': return ('Favoris', {'mode': 'navigator.favourites_anime', 'name': 'Favoris animés japonais'}, 'favourites.png')
	if folder_id == 'qc': return ('Favoris', {'mode': 'navigator.favourites_qc', 'name': 'Favoris Contenu QC'}, 'favourites.png')
	return None


def _alkopaste_section_progress_entry(section, media_type):
	"""Raccourci vers le même menu de suivi que celui de la section alkoPaste."""
	section = str(section or '')
	recommendation_section = section
	media_type = str(media_type or '')
	# Le suivi historique Films QC reste disponible à cet emplacement.
	if section == 'qc_movie_main':
		section = 'qc_movie'
	if media_type == 'film':
		mode = 'navigator.viewing_movies'
		progress_group = 'movie_root' if section == 'films' else 'all'
	elif media_type == 'serie':
		mode = 'navigator.viewing_tvshows'
		progress_group = 'tv_root' if section == 'series' else 'all'
	else:
		return None
	label = 'Vos suivis de lecture'
	params = {'mode': mode, 'name': label, 'progress_group': progress_group, 'progress_catalogue_section': section}
	if recommendation_section != section:
		# Les recommandations QC suivent les branches visibles qui excluent les docus/replays/spectacles.
		params['progress_recommendation_section'] = recommendation_section
	return label, params, 'watched.png'


def _alkopaste_folder_progress_entry(folder_id):
	# Les dossiers parents réutilisent les moteurs de suivi existants. Pour
	# Concerts & Spectacles, les deux sources sont des films : on présente donc
	# Concerts / Spectacles / Combiné, sans inventer une fausse branche Séries.
	folder_id = str(folder_id or '')
	if folder_id == 'concerts_spectacles':
		return ('Vos suivis de lecture', {
			'mode': 'navigator.viewing_movie_catalogue_pair', 'name': 'Vos suivis de lecture',
			'progress_group': 'all',
			'progress_first_catalogue_section': 'concerts', 'progress_first_name': 'Concerts',
			'progress_second_catalogue_section': 'spectacles', 'progress_second_name': 'Spectacles'
		}, 'watched.png')
	mapping = {
		# Ces sections sont déjà séparées à la construction du catalogue alkoPaste.
		# Leur appartenance est donc la source de vérité (pas besoin de refaire un
		# filtrage TMDb susceptible d'écarter un titre si sa méta est incomplète).
		'animation': ('all', 'animation_movie', 'animation_series'),
		'documentaries': ('all', 'documentary_movie', 'documentary_series|replay'),
		'anime': ('all', 'anime_movie', 'anime_series'),
		# Contenu QC ne reçoit volontairement AUCUN filtre de genre : tout média
		# en cours présent dans qc_movie/qc_series doit être regroupé ensemble.
		'qc': ('all', 'qc_movie', 'qc_series')
	}
	try: progress_group, movie_section, tv_section = mapping[folder_id]
	except KeyError: return None
	return ('Vos suivis de lecture', {
		'mode': 'navigator.viewing_combined', 'name': 'Vos suivis de lecture',
		'progress_group': progress_group,
		'progress_movie_catalogue_section': movie_section,
		'progress_tv_catalogue_section': tv_section
	}, 'watched.png')

def _alkopaste_folder_because_entry(folder_id):
	# Même découpage que les suivis. Concerts & Spectacles est un cas films/films :
	# on garde les deux catalogues séparés et on ajoute une vue réellement combinée.
	folder_id = str(folder_id or '')
	if folder_id == 'concerts_spectacles':
		return (ku.local_string(32474), {
			'mode': 'navigator.because_you_watched_movie_catalogue_pair', 'name': ku.local_string(32474),
			'recommendation_group': 'all',
			'recommendation_first_catalogue_section': 'concerts', 'recommendation_first_name': 'Concerts',
			'recommendation_second_catalogue_section': 'spectacles', 'recommendation_second_name': 'Spectacles'
		}, 'because_you_watched.png')
	mapping = {
		'animation': ('all', 'animation_movie', 'animation_series'),
		'documentaries': ('all', 'documentary_movie', 'documentary_series|replay'),
		'anime': ('all', 'anime_movie', 'anime_series'),
		'qc': ('all', 'qc_movie', 'qc_series')
	}
	try: group, movie_section, tv_section = mapping[folder_id]
	except KeyError: return None
	return (ku.local_string(32474), {
		'mode': 'navigator.because_you_watched_combined', 'name': ku.local_string(32474),
		'recommendation_group': group,
		'recommendation_movie_catalogue_section': movie_section,
		'recommendation_tv_catalogue_section': tv_section
	}, 'because_you_watched.png')


def _alkopaste_norm_label(value):
	try:
		import unicodedata, re
		text = str(value or '').strip().lower()
		text = unicodedata.normalize('NFKD', text)
		text = ''.join(ch for ch in text if not unicodedata.combining(ch))
		return re.sub(r'[^a-z0-9]+', '', text)
	except Exception:
		return str(value or '').strip().lower()


def _alkopaste_theme_icon(label, default_icon='lists.png', section='', media_type=''):
	"""Icônes propres aux racines de Listes thématiques alkoPaste."""
	key = _alkopaste_norm_label(label)
	# Listes MDbList / thématiques : icônes dédiées selon le type de classement.
	if 'justwatch' in key:
		return 'justwatch.png'
	if 'moviemeter' in key:
		return 'chart-simple.png'
	if ('plusregarde' in key or 'mostwatched' in key or 'mostviewed' in key):
		if 'semaine' in key or 'week' in key:
			return 'eye2.png'
		if 'annee' in key or 'year' in key:
			return 'calendar2.png'
	if ('pluspopulaire' in key or 'mostpopular' in key or 'popular' in key) and 'listespopulaires' not in key:
		return 'thumbs-up.png'
	if 'tendance' in key or 'trending' in key:
		return 'rocket.png'
	# Collection Il était une fois : icône saga seulement dans les séries animées.
	# Dans les listes thématiques Films, ce libellé ne doit pas hériter de sets.png.
	if section == 'animation_series' and media_type == 'serie' and key in ('collectioniletaitunefois', 'iletaitunefois'):
		return 'sets.png'
	mapping = {
		'goldenglobes': 'oscar_winners.png',
		'lesgoldenglobes': 'oscar_winners.png',
		'meilleuresseriesdhorreurselonrottentomatoes': 'rt.png',
		'miniseries': 'genre_tv.png',
		'paranormaletsurnaturel': 'genre_scifi.png',
		'pourlesnostalgiques': 'drugs_alcohol.png',
		'souslememetheme': 'play_button.png',
		'seriescriminelles': 'genre_crime.png',
		'seriesdanthologie': 'shuffle.png',
		'seriesdystopiques': 'world.png',
		'seriesinspireesdunehistoirevraie': 'watched.png',
		'lestopspardiffuseurs': 'netflix.png',
		'letopspardiffuseurs': 'netflix.png',
		'gcdbgrindhousecinemadatabase': 'database.png',
		'gcdbfrindhousecinemadatabase': 'database.png',
		'grindhousecinemadatabase': 'database.png',
		'frindhousecinemadatabase': 'database.png',
		'gcdb': 'database.png',
		'lestopspardiffuseur': 'netflix.png',
		'lestoppardiffuseur': 'netflix.png',
		'lestoppardiffuseurs': 'netflix.png',
		'letoppardiffuseur': 'netflix.png',
		'letoppardiffuseurs': 'netflix.png',
		'listesentousgenres': 'play_button.png',
		'listestmdb': 'tmdb_small.png',
		'listestrakt': 'trakt.png',
		'listesmdblist': 'mdblist.png',
		'listemdblist': 'mdblist.png',
		'mdblist': 'mdblist.png',
		'certifiefreshrottentomatoes': 'rt.png',
		'certifiedfreshrottentomatoes': 'rt.png',
		'meilleuresseriesdetouslestempsselonrollingstonemagazine': 'most_watched.png',
		'meilleuresseriesdetouslestempsselonrollingstone': 'most_watched.png',
		'rollingstonemagazine': 'most_watched.png',
		'rollingstone': 'most_watched.png',
		'seriescultes': 'fresh.png',
		'seriecultes': 'fresh.png',
		'topseriesrecentes': 'new.png',
		'boxoffice': 'box_office.png',
		'top10boxoffice': 'box_office.png',
		# Dessins animés > Films / Séries : collections exposées dans les listes thématiques.
		'collectionasterixetobelix': 'sets.png',
		'collectionasterixobelix': 'sets.png',
		'asterixetobelix': 'sets.png',
		'asterixobelix': 'sets.png',
		'collectionlooneytunes': 'sets.png',
		'looneytunes': 'sets.png',
		'collectionpixar': 'pixar.png',
		'filmspixar': 'pixar.png',
		'pixar': 'pixar.png',
		'disneyclassique': 'disney.png',
		'disneyclassiques': 'disney.png',
		'classiquesdisney': 'disney.png',
		'disneyclassics': 'disney.png',
		# Listes TMDb locales : icônes cohérentes dans tous les dossiers thématiques.
		'filmsdumoment': 'announce.png',
		'filmspopulaires': 'popular.png',
		'seriespopulaires': 'popular.png',
		'populaires': 'popular.png',
		'filmslespluspopulaires': 'popular.png',
		'serieslespluspopulaires': 'popular.png',
		'tendancesdelasemaine': 'trending.png',
		'tendancedelasemaine': 'trending.png',
		'tendancescettesemaine': 'trending.png',
		'tendancecettesemaine': 'trending.png',
		'seriestendancescettesemaine': 'trending.png',
		'seriestendancecettesemaine': 'trending.png',
		'seriestendancesdelasemaine': 'trending.png',
		'seriestendancedelasemaine': 'trending.png',
		'seriesendiffusion': 'telecommande.png',
		'serieendiffusion': 'telecommande.png',
		'replay': 'on_the_air.png',
		'halloweenenfamille': 'genre_family.png',
		'indexdesenfers': 'crane.png',
		'les100meilleursfilmsdhalloweendetouslestemps': 'fresh.png',
		'les100meilleursfilmshalloweendetouslestemps': 'fresh.png',
		'specialhalloween': 'fantome.png',
		'specialhalloweence': 'fantome.png',
		'specialhalloweens': 'fantome.png',
		'spécialhalloween': 'fantome.png',
		'selectiondelacommunaute': 'martini-glass.png',
		'selectionsdelacommunaute': 'martini-glass.png',
		'lesgrandsclassiques': 'etoile.png',
		'grandsclassiques': 'etoile.png',
		'grandclassiques': 'etoile.png',
		'frandsclassiques': 'etoile.png',
	}
	return mapping.get(key, default_icon)


def _alkopaste_is_provider_theme_group(value):
	key = _alkopaste_norm_label(value)
	if not key:
		return False
	if key in (
		'lestopspardiffuseur', 'lestopspardiffuseurs',
		'letopspardiffuseur', 'letopspardiffuseurs',
		'lestoppardiffuseur', 'lestoppardiffuseurs',
		'letoppardiffuseur', 'letoppardiffuseurs'
	):
		return True
	return ('top' in key and 'diffuseur' in key)



def _alkopaste_is_retired_movie_theme(label, media_type):
	"""Masque uniquement les anciennes listes « Concerts » et « Spectacles ».

	Ces intitulés peuvent subsister dans les facettes de pastes contributeurs
	obsolètes. Il s'agit des listes thématiques Films, pas des vrais dossiers
	Concerts / Spectacles ni de leurs médias.
	"""
	return str(media_type or '').strip().lower() in ('film', 'movie') and _alkopaste_norm_label(label) in ('concerts', 'spectacles')


def _alkopaste_provider_icon(label, media_kind='movie', default_icon='netflix.png'):
	"""Réutilise les logos du menu natif Par plateforme pour certains sous-thèmes alkoPaste.

	Certaines listes alkoPaste utilisent le mot "diffuseur" et contiennent parfois
	des chaînes/réseaux (ex. HBO) plutôt que de vrais watch providers TMDb.
	On tente donc d'abord les plateformes, puis les diffuseurs TV déjà connus.
	"""
	key = _alkopaste_norm_label(label)
	if not key:
		return default_icon
	aliases = {}
	for provider in (list(NATIVE_PROVIDERS) + list(NATIVE_ANIME_PROVIDERS) + list(NATIVE_AMAZON_CHANNELS)):
		provider_id = str(provider[0] or '').strip()
		provider_label = str(provider[1] or '').strip()
		provider_region = provider[2] if len(provider) > 2 else ''
		provider_key = _alkopaste_norm_label(provider_label)
		if provider_key and provider_key not in aliases:
			aliases[provider_key] = (provider_id, provider_region)
		if provider_key.endswith('amazonchannel'):
			short_key = provider_key.replace('amazonchannel', '')
			if short_key and short_key not in aliases:
				aliases[short_key] = (provider_id, provider_region)
	
	common_aliases = {
		'primevideo': ('119', ''),
		'amazonprime': ('119', ''),
		'amazonprimevideo': ('119', ''),
		'disneyplus': ('337', ''),
		'disney': ('337', ''),
		'max': ('1899', ''),
		'hbomax': ('1899', ''),
		'maxhbomax': ('1899', ''),
		'paramountplus': ('531', ''),
		'paramount+': ('531', ''),
		'appletvplus': ('350', ''),
		'appletv': ('350', ''),
		'clubillico': ('469', 'CA'),
		'crave': ('230', 'CA'),
	}
	for alias_key, alias_value in common_aliases.items():
		aliases.setdefault(_alkopaste_norm_label(alias_key), alias_value)

	def _trimmed_keys(value):
		items = []
		label_text = str(value or '')
		items.append(_alkopaste_norm_label(label_text))
		for split_token in ('(', ' - ', ' – ', ':'):
			if split_token in label_text:
				items.append(_alkopaste_norm_label(label_text.split(split_token, 1)[0]))
		return [item for item in items if item]

	provider_data = None
	for candidate_key in _trimmed_keys(label):
		provider_data = aliases.get(candidate_key)
		if provider_data:
			break
	if not provider_data:
		# Dernier filet : si le libellé contient clairement le nom d'une plateforme,
		# on réutilise son provider_id. Ex. "TOP Netflix", "Films Disney+".
		for alias_key, alias_value in aliases.items():
			if alias_key and len(alias_key) >= 3 and (key.startswith(alias_key) or key.endswith(alias_key) or alias_key in key):
				provider_data = alias_value
				break
	if provider_data:
		provider_id, provider_region = provider_data
		try:
			provider_icon = _provider_menu_logo(provider_id, media_kind, provider_region or '')
			if provider_icon and provider_icon not in ('networks.png', 'folder.png'):
				return provider_icon
		except Exception:
			pass

	# Fallback volontaire vers les logos de réseaux/diffuseurs TV déjà utilisés
	# ailleurs dans alkoFlix. C'est ce qui couvre notamment "HBO" (network 49),
	# qui n'est pas toujours un watch provider de films dans TMDb.
	broadcaster_aliases = {'hbo': '49'}
	try:
		for group_id, group_label in NATIVE_BROADCASTER_GROUPS:
			for network_id, network_label in NATIVE_BROADCASTERS.get(group_id, ()): 
				network_key = _alkopaste_norm_label(network_label)
				if network_key and network_key not in broadcaster_aliases:
					broadcaster_aliases[network_key] = str(network_id)
	except Exception:
		pass
	for candidate_key in _trimmed_keys(label):
		network_id = broadcaster_aliases.get(candidate_key)
		if network_id:
			try:
				return _network_menu_logo(network_id)
			except Exception:
				return default_icon
	for alias_key, network_id in broadcaster_aliases.items():
		if alias_key and len(alias_key) >= 3 and (key.startswith(alias_key) or key.endswith(alias_key) or alias_key in key):
			try:
				return _network_menu_logo(network_id)
			except Exception:
				return default_icon
	return default_icon



def _alkopaste_provider_filter_value(provider_id='', provider_region=''):
	provider_id = str(provider_id or '').strip()
	provider_region = str(provider_region or '').strip().upper()
	return '%s:%s' % (provider_id, provider_region) if provider_id and provider_region else provider_id


def _alkopaste_provider_filter_label(label='', provider_region=''):
	label = str(label or '').strip()
	provider_region = str(provider_region or '').strip().upper()
	return '%s (%s)' % (label, provider_region) if label and provider_region else label


def _alkopaste_is_ignored_provider(value='', label=''):
	"""Providers volontairement masqués des menus Par plateforme.

	Plex Channel (FR) est trop peu fourni pour justifier un dossier visible.
	On le retire donc autant des menus natifs que des facettes catalogue locales.
	"""
	value = str(value or '').strip()
	label = str(label or '').strip()
	provider_id = value.split(':', 1)[0].strip() if value else ''
	if provider_id == '2077':
		return True
	key = _alkopaste_norm_label(label)
	value_key = _alkopaste_norm_label(value)
	return ('plexchannel' in key or 'plexchannel' in value_key)


def _alkopaste_is_amazon_channel_provider(value='', label=''):
	"""True si une facette provider du catalogue correspond à Amazon Channels.

	Le catalogue doit rester local : on ne crée aucun provider depuis TMDb.
	Cette fonction sert seulement à séparer les facettes déjà présentes dans
	la base alkoPaste entre « Par plateforme » et « Amazon Channels ».
	"""
	value = str(value or '').strip()
	label = str(label or '').strip()
	provider_id = value.split(':', 1)[0].strip() if value else ''
	amazon_ids = set(str(item[0]) for item in NATIVE_AMAZON_CHANNELS)
	if provider_id in amazon_ids:
		return True
	key = _alkopaste_norm_label(label)
	value_key = _alkopaste_norm_label(value)
	return ('amazonchannel' in key or 'amazonchannels' in key or 'amazonchannel' in value_key or 'amazonchannels' in value_key)


def _alkopaste_catalogue_provider_entries(section, media_type, include_amazon=False):
	"""Plateformes locales réellement présentes dans le Catalogue alkoPaste.

	Règle importante : le Catalogue alkoPaste ne doit jamais inventer/ajouter des
	IDs TMDb depuis les menus natifs. Le dossier « Les TOP - par diffuseur » doit
	uniquement refléter les providers présents dans la base catalogue locale
	(facettes provider générées par le builder).

	Donc :
	- pas de découverte TMDb pour peupler le contenu;
	- pas de liste native NATIVE_PROVIDERS pour créer des dossiers vides;
	- chaque sous-menu provider filtre uniquement les items déjà présents dans
	  la table items/terms du catalogue.
	"""
	section = str(section or '').strip()
	media_type = str(media_type or '').strip()
	if media_type != 'film':
		return []
	try:
		from magneto.alkopaste import alkopaste_catalogue_values
		provider_values = alkopaste_catalogue_values(section, 'provider', media_type)
	except Exception as e:
		try: logger('Catalogue alkoPaste providers locaux error', e)
		except Exception: pass
		provider_values = []
	entries = []
	seen = set()
	for item in provider_values or []:
		value = str(item.get('value') or '').strip()
		label = str(item.get('name') or item.get('label') or value).strip()
		if not value or not label:
			continue
		if _alkopaste_is_ignored_provider(value, label):
			continue
		is_amazon_channel = _alkopaste_is_amazon_channel_provider(value, label)
		if include_amazon:
			if not is_amazon_channel:
				continue
		else:
			if is_amazon_channel:
				continue
		key = value.lower()
		if key in seen:
			continue
		seen.add(key)
		provider_id = ''
		provider_region = ''
		if ':' in value:
			provider_id, provider_region = [part.strip() for part in value.split(':', 1)]
		else:
			provider_id = value.strip()
		display = label
		if provider_region and ('(' + provider_region + ')') not in display.upper():
			display = _alkopaste_provider_filter_label(label, provider_region)
		params = _alkopaste_catalogue_params(section, media_type, display, 'date', filter_type='provider', filter_value=value)
		icon = _provider_menu_logo(provider_id, 'movie', provider_region) if provider_id else 'netflix.png'
		entries.append((display, params, icon))
	return entries


def _alkopaste_tmdblist_shortcut_entries(section, media_type):
	"""Expose les raccourcis TMDb utiles à la racine du catalogue alkoPaste.

	Même quand le libellé correspond à une liste TMDb, le Catalogue alkoPaste doit
		rester dans sa base locale. « Séries en diffusion » utilise la liste officielle
		TMDb /tv/on_the_air préparée par le builder, avec l'ordre TMDb conservé.
	"""
	section = str(section or '').strip()
	media_type = str(media_type or '').strip()
	# Concerts et spectacles gardent une navigation plus simple.
	if section in ('concerts', 'spectacles'):
		return []
	if media_type == 'serie':
		# Le raccourci racine doit être une vraie copie locale de
		# Listes thématiques > Listes TMDb > Séries tendances cette semaine.
		# On conserve l'ordre officiel TMDb, mais uniquement sur les IDs présents
		# dans la base catalogue alkoPaste.
		trending_params = _alkopaste_catalogue_params(
			section, media_type, 'Séries tendances cette semaine',
			_alkopaste_theme_media_sort('Séries tendances cette semaine', 'Listes TMDb'),
			group1='Listes TMDb', group2='Séries tendances cette semaine'
		)
		return [
			('Séries en diffusion', _alkopaste_catalogue_params(section, media_type, 'Séries en diffusion', 'tmdb_order', group1='__any__', group2='Séries en diffusion'), 'telecommande.png'),
			('Populaires', _alkopaste_catalogue_params(section, media_type, 'Populaires', 'popular'), 'popular.png'),
			('Séries tendances cette semaine', trending_params, 'trending.png'),
			('Les mieux notées', _alkopaste_catalogue_params(section, media_type, 'Les mieux notées', 'rated'), 'most_voted.png')
		]
	popular_label = 'Films Populaires' if section == 'anime_movie' else 'Populaires'
	return [
		('Films du moment', _alkopaste_catalogue_params(section, media_type, 'Films du moment', 'date'), 'announce.png'),
		(popular_label, _alkopaste_catalogue_params(section, media_type, popular_label, 'popular'), 'popular.png'),
		('Tendances de la semaine', _alkopaste_catalogue_params(section, media_type, 'Tendances de la semaine', 'tmdb_trending'), 'trending.png'),
		('Les mieux notés', _alkopaste_catalogue_params(section, media_type, 'Les mieux notés', 'rated'), 'most_voted.png')
	]

def _alkopaste_root_theme_shortcut_entries(section, media_type):
	"""Expose certaines listes thématiques alkoPaste directement à la racine."""
	section = str(section or '').strip()
	media_type = str(media_type or '').strip()
	if media_type == 'film':
		root_desired = [
			('Sélections de la communauté', ('Sélections de la communauté', 'Sélection de la communauté'), 'martini-glass.png'),
			('Listes en tous genres', ('Listes en tous genres', 'Liste en tous genres'), 'play_button.png'),
			('Golden Globes', ('Golden Globes', 'Les Golden Globes'), 'oscar_winners.png'),
		]
		child_desired = []
	elif media_type == 'serie':
		root_desired = [
			('Les Golden Globes', ('Les Golden Globes', 'Golden Globes'), 'oscar_winners.png'),
		]
		child_desired = [
			('Certifié FRESH - Rotten Tomatoes', ('Listes Trakt', 'Listes trakt'), ('Certifié FRESH - Rotten Tomatoes', 'Certifié Fresh - Rotten Tomatoes', 'Certified FRESH - Rotten Tomatoes', 'Certified Fresh - Rotten Tomatoes'), 'rt.png'),
			('TOP Séries récentes', ('Listes Trakt', 'Listes trakt'), ('TOP Séries récentes', 'Top Séries récentes', 'TOP Series recentes', 'Top Series recentes'), 'new.png'),
		]
		# Dessins animés > Séries et Documentaires > Séries : ces deux raccourcis
		# Trakt alourdissaient la racine sans apporter grand-chose dans ces sections.
		if section in ('animation_series', 'documentary_series'):
			child_desired = []
	else:
		return []

	# Raccourcis supplémentaires spécifiques à certaines sections du catalogue.
	if section == 'animation_movie':
		box_office_variants = ('Box Office', 'Top 10 Box Office', 'Top Box Office', 'Box-office', 'BoxOffice')
		pixar_variants = ('Collection Pixar', 'Pixar', 'Films Pixar')
		disney_variants = ('Disney Classique', 'Disney Classiques', 'Classiques Disney', 'Disney Classics')
		# Tous les raccourcis du catalogue doivent rester locaux : on récupère ces
		# listes depuis les facettes/listes déjà présentes dans la base alkoPaste.
		root_desired.extend([
			('Box Office', box_office_variants, 'box_office.png'),
			('Collection Pixar', pixar_variants, 'pixar.png'),
			('Disney Classique', disney_variants, 'disney.png'),
		])
		child_desired.extend([
			('Box Office', ('Listes Trakt', 'Listes trakt'), box_office_variants, 'box_office.png'),
			('Collection Pixar', ('Listes thématiques', 'Listes thematiques', 'Listes en tous genres', 'Listes TMDb', 'Listes Trakt', 'Sélections de la communauté'), pixar_variants, 'pixar.png'),
			('Disney Classique', ('Listes thématiques', 'Listes thematiques', 'Listes en tous genres', 'Listes TMDb', 'Listes Trakt', 'Sélections de la communauté'), disney_variants, 'disney.png'),
		])
	elif section == 'animation_series':
		il_etait_une_fois_variants = ('Collection Il était une fois', 'Collection Il etait une fois', 'Il était une fois', 'Il etait une fois')
		animation_series_theme_groups = (
			'Listes thématiques', 'Listes thematiques', 'Listes en tous genres',
			'Listes Trakt', 'Listes trakt', 'Listes TMDb', 'Sélections de la communauté'
		)
		# Le dossier « Listes thématiques » n'est pas exposé ici : cette collection
		# doit donc remonter directement à la racine des séries animées.
		root_desired.append(('Collection Il était une fois', il_etait_une_fois_variants, 'sets.png'))
		child_desired.append(('Collection Il était une fois', animation_series_theme_groups, il_etait_une_fois_variants, 'sets.png'))
	elif section == 'anime_movie':
		ghibli_variants = ('Studio Ghibli', 'Ghibli', 'Films Studio Ghibli', 'Collection Studio Ghibli')
		root_desired.append(('Studio Ghibli', ghibli_variants, 'ghibli.png'))
		child_desired.append(('Studio Ghibli', ('Listes thématiques', 'Listes thematiques', 'Listes en tous genres', 'Listes TMDb', 'Listes Trakt', 'Sélections de la communauté'), ghibli_variants, 'ghibli.png'))
	elif section == 'qc_movie_main':
		qc_theme_groups = (
			'Listes thématiques', 'Listes thematiques', 'Listes en tous genres',
			'Listes Trakt', 'Listes trakt', 'Listes TMDb', 'Sélections de la communauté'
		)
		# Spectacles et humour possède désormais sa propre branche QC : seul le
		# raccourci Collection Contes pour tous reste dans Films.
		root_desired.append(('Collection Contes pour tous', ('Collection Contes pour tous', 'Collection Conte pour tous', 'Collection Cotes pour tous', 'Contes pour tous', 'Conte pour tous', 'Cotes pour tous', 'Les Contes pour tous'), 'sets.png'))
		child_desired.append(('Collection Contes pour tous', qc_theme_groups, ('Collection Contes pour tous', 'Collection Conte pour tous', 'Collection Cotes pour tous', 'Contes pour tous', 'Conte pour tous', 'Cotes pour tous', 'Les Contes pour tous'), 'sets.png'))
	elif section == 'qc_series_main':
		qc_theme_groups = (
			'Listes thématiques', 'Listes thematiques', 'Listes en tous genres',
			'Listes Trakt', 'Listes trakt', 'Listes TMDb', 'Sélections de la communauté'
		)
		# Replay possède désormais sa propre branche sous Docus & Télé QC.
		root_desired.append(('Pour les nostalgiques', ('Pour les nostalgiques', 'Nostalgiques'), 'drugs_alcohol.png'))
		child_desired.append(('Pour les nostalgiques', qc_theme_groups, ('Pour les nostalgiques', 'Nostalgiques'), 'drugs_alcohol.png'))

	entries = []
	seen = set()
	def _append_entry(label, params, icon):
		entry_key = _alkopaste_norm_label(label)
		if entry_key in seen:
			return
		seen.add(entry_key)
		entries.append((label, params, icon))

	if media_type == 'film' and section != 'concerts':
		# On n'affiche ce dossier que s'il existe au moins un provider réellement
		# présent dans la base catalogue. Le Catalogue alkoPaste ne doit pas ajouter
		# des entrées TMDb externes ou des dossiers vides depuis les menus natifs.
		try:
			_provider_entries = _alkopaste_catalogue_provider_entries(section, media_type)
		except Exception:
			_provider_entries = []
		if _provider_entries:
			_append_entry('Plateformes', {'mode': 'catalogue.alkopaste_providers', 'catalogue_section': section, 'catalogue_media_type': media_type, 'name': 'Plateformes'}, 'netflix.png')
		try:
			_amazon_channel_entries = _alkopaste_catalogue_provider_entries(section, media_type, include_amazon=True)
		except Exception:
			_amazon_channel_entries = []
		if _amazon_channel_entries:
			_append_entry('Amazon Channels', {'mode': 'catalogue.alkopaste_amazon_channels', 'catalogue_section': section, 'catalogue_media_type': media_type, 'name': 'Amazon Channels'}, 'amazon.png')

	def _theme_root_params(display, item):
		# Les listes médias du catalogue s'ouvrent en Nouveautés locales.
		# Seul "Derniers ajouts" garde explicitement l'ordre d'arrivée.
		group1 = item.get('value') or display
		if item.get('has_children'):
			return {'mode': 'catalogue.alkopaste_theme_children', 'catalogue_section': section, 'catalogue_media_type': media_type, 'catalogue_group1': group1, 'name': display}
		return _alkopaste_catalogue_params(section, media_type, display, _alkopaste_theme_media_sort(display, group1), group1=group1)

	try:
		from magneto.alkopaste import alkopaste_catalogue_theme_roots, alkopaste_catalogue_theme_children
		roots = alkopaste_catalogue_theme_roots(section, media_type)
	except Exception as e:
		try: logger('Catalogue alkoPaste raccourcis thèmes error', e)
		except Exception: pass
		roots = []
		alkopaste_catalogue_theme_children = None

	root_items = []
	root_by_key = {}
	if roots:
		for item in roots:
			name = item.get('name') or item.get('label') or item.get('value')
			value = item.get('value') or name
			root_items.append(item)
			for key in (_alkopaste_norm_label(name), _alkopaste_norm_label(value)):
				if key and key not in root_by_key:
					root_by_key[key] = item

	for label, expected_values, icon in root_desired:
		item = None
		expected_keys = [_alkopaste_norm_label(expected_value) for expected_value in expected_values]
		for expected_key in expected_keys:
			item = root_by_key.get(expected_key)
			if item:
				break
		if not item:
			# Tolérance pour les variations de nom : accents, esperluette, petits mots retirés, etc.
			for root_key, root_item in root_by_key.items():
				if not root_key:
					continue
				for expected_key in expected_keys:
					if expected_key and (expected_key in root_key or root_key in expected_key):
						item = root_item
						break
				if item:
					break
		if not item:
			continue
		display = item.get('name') or item.get('label') or item.get('value') or label
		_append_entry(display, _theme_root_params(display, item), icon)

	for label, group1, expected_values, icon in child_desired:
		children = []
		group1_value = ''
		group1_candidates = group1 if isinstance(group1, (list, tuple)) else (group1,)
		for group1_candidate in group1_candidates:
			if not alkopaste_catalogue_theme_children:
				break
			try:
				children = alkopaste_catalogue_theme_children(section, group1_candidate, media_type)
			except Exception as e:
				try: logger('Catalogue alkoPaste raccourcis sous-thèmes error', e)
				except Exception: pass
				children = []
			if children:
				group1_value = group1_candidate
				break
		if not children and alkopaste_catalogue_theme_children:
			# Recherche plus tolérante : on parcourt toutes les racines et on tente de trouver le sous-thème demandé.
			preferred_keys = {_alkopaste_norm_label(value) for value in group1_candidates}
			ordered_roots = []
			for root_item in root_items:
				root_name = root_item.get('name') or root_item.get('label') or root_item.get('value')
				root_key = _alkopaste_norm_label(root_name)
				if root_key in preferred_keys:
					ordered_roots.append(root_item)
			for root_item in root_items:
				if root_item not in ordered_roots:
					ordered_roots.append(root_item)
			for root_item in ordered_roots:
				if not root_item.get('has_children'):
					continue
				root_name = root_item.get('value') or root_item.get('name') or root_item.get('label')
				try:
					children = alkopaste_catalogue_theme_children(section, root_name, media_type)
				except Exception:
					children = []
				if not children:
					continue
				by_key = {}
				for item in children:
					name = item.get('name') or item.get('label') or item.get('value')
					value = item.get('value') or name
					for key in (_alkopaste_norm_label(name), _alkopaste_norm_label(value)):
						if key and key not in by_key:
							by_key[key] = item
				match = None
				for expected_value in expected_values:
					match = by_key.get(_alkopaste_norm_label(expected_value))
					if match:
						break
				if match:
					children = [match]
					group1_value = root_name
					break
		if not children:
			continue
		by_key = {}
		for item in children:
			name = item.get('name') or item.get('label') or item.get('value')
			value = item.get('value') or name
			for key in (_alkopaste_norm_label(name), _alkopaste_norm_label(value)):
				if key and key not in by_key:
					by_key[key] = item
		item = None
		for expected_value in expected_values:
			item = by_key.get(_alkopaste_norm_label(expected_value))
			if item:
				break
		if not item:
			continue
		group2 = item.get('value') or item.get('name') or label
		params = _alkopaste_catalogue_params(section, media_type, label, _alkopaste_theme_media_sort(label, group1_value or (group1[0] if isinstance(group1, (list, tuple)) and group1 else group1)), group1=group1_value or (group1[0] if isinstance(group1, (list, tuple)) and group1 else group1), group2=group2)
		_append_entry(label, params, icon)

	return entries


def _alkopaste_film_root_theme_shortcut_entries(section, media_type):
	"""Compatibilité avec l'ancien nom : films et séries sont maintenant gérés ici."""
	return _alkopaste_root_theme_shortcut_entries(section, media_type)


class Catalogues:
	def __init__(self, params):
		params['handle'] = int(__import__('sys').argv[1])
		self.params = params
		self.params_get = params.get
		self.handle = params['handle']
		self.fanart = ''

	def _catalog_definition(self, catalog_type='', catalog_id=''):
		for cat in _manifest().get('catalogs', []) or []:
			if str(cat.get('id', '')) == str(catalog_id) and str(cat.get('type', '')) == str(catalog_type):
				return cat
		return {}

	def _add_native_action(self, params, name, icon_name='folder.png', is_folder=True, context_items=None):
		params = dict(params or {})
		name = _catalogue_label(name)
		icon_name = _catalogue_label(icon_name) or 'folder.png'
		params['name'] = name
		params['iconImage'] = icon_name
		if _catalogue_is_hidden(self.params, params, name, icon_name, is_folder): return
		_add_catalogue_dir(self.handle, params, name, icon_name, self.fanart, is_folder, self.params, context_items=context_items)

	def _add_paginated_native_actions(self, entries):
		# Retirer les entrées masquées avant de compter/découper les pages.
		# Conserver la même normalisation que _add_native_action pour les signatures.
		visible = []
		for name, params, icon in entries:
			name = _catalogue_label(name)
			icon = _catalogue_label(icon) or 'folder.png'
			params = dict(params or {})
			params.update({'name': name, 'iconImage': icon})
			if not _catalogue_is_hidden(self.params, params, name, icon, True):
				visible.append((name, params, icon))
		page_items, total_pages, current_page = paginate_directory_items(visible, self.params)
		for name, params, icon in page_items:
			self._add_native_action(params, name, icon)
		if current_page < total_pages:
			add_dir(self.handle, next_page_params(self.params, current_page), ku.local_string(32799), special_sort='bottom')
		return visible

	def hide_menu_item(self):
		list_name = self.params_get('catalogue_hidden_list', '')
		child_key = self.params_get('catalogue_hidden_child', '')
		if not list_name or not child_key: return notification(32736, 1500)
		if not ku.confirm_dialog(): return notification(32736, 1500)
		marker = {'mode': CATALOGUE_HIDDEN_MARKER_MODE, 'action': child_key}
		navigator_cache.mark_removed_items(list_name, [marker])
		notification(32576, 1500)
		try: ku.container_refresh()
		except: pass

	def restore_hidden_menu_items(self):
		list_name = self.params_get('catalogue_hidden_list', '')
		if not list_name: return notification(32736, 1500)
		if not ku.confirm_dialog(): return notification(32736, 1500)
		navigator_cache.clear_removed_items(list_name)
		notification(32576, 1500)
		try: ku.container_refresh()
		except: pass

	def restore_all_hidden_menu_items(self):
		# Action Maintenance : restaure toutes les entrées retirées dans les menus
		# dynamiques du Catalogue alkoPaste, sans ajouter d'entrée visible dans les menus.
		from modules.maintenance_log import start, record
		started = start()
		action = 'Reafficher les elements masques du Catalogue alkoPaste'
		if not ku.confirm_dialog():
			record(action, 'annule', started)
			return notification(32736, 1500)
		started = start()
		try:
			count = navigator_cache.clear_removed_items_by_prefix(CATALOGUE_HIDDEN_LIST_PREFIX)
			# Inclure aussi les éléments retirés de la racine éditable « Catalogue alkoPaste ».
			try:
				if navigator_cache.clear_removed_items('AlkoPasteCatalogueList'): count += 1
			except Exception: pass
		except Exception as e:
			try: logger('Catalogue hidden restore all failed', e)
			except: pass
			record(action, 'echec', started, erreur=type(e).__name__)
			return notification(32736, 2500)
		try: clear_catalogue_cache()
		except: pass
		try: ku.container_refresh()
		except: pass
		if count:
			notification('Éléments retirés du catalogue restaurés', 2500)
		else:
			notification('Aucun élément du catalogue à restaurer', 2500)
		record(action, 'termine', started, groupes_vises=count)

	def clear_custom_manifest(self):
		# Action appelée depuis les réglages pour supprimer proprement le manifest
		# personnalisé et rafraîchir le menu sans nécessiter un redémarrage de Kodi.
		try: ku.set_setting('catalogue.custom.manifest_url', '')
		except: pass
		try: ku.set_setting('catalogue.french_stream_public.manifest_url', '')
		except: pass
		try:
			ku.clear_property('alkoflix_settings')
			ku.make_settings_dict()
		except: pass
		clear_catalogue_cache()
		try:
			from caches.navigator_cache import navigator_cache, menu_item_key
			navigator_cache.delete_memory_cache('RootList', 'default')
			navigator_cache.delete_memory_cache('RootList', 'edited')
		except: pass
		try: ku.container_refresh()
		except: pass
		notification(33218, 2500)


	def sagas_root(self):
		# Dossier commun pour les collections/sagas de films.
		# Utilisé depuis Films, Films familiaux, Films d’animation et Films animés japonais.
		saga_type = self.params_get('saga_type', 'movie')
		fav_type = collection_favourite_type_from_saga_type(saga_type)
		self._add_native_action({'mode': 'search_history', 'action': 'tmdb_collections', 'name': 'Recherche', 'saga_type': saga_type, 'fav_type': fav_type}, 'Recherche', 'search.png')
		self._add_native_action({'mode': 'build_movie_list', 'action': 'tmdb_movies_curated_collections', 'saga_type': saga_type, 'fav_type': fav_type, 'name': 'Sagas de films'}, 'Sagas de films', 'sets.png')
		self._add_native_action({'mode': 'catalogue.sagas_favourites', 'saga_type': saga_type, 'fav_type': fav_type}, 'Favoris (alkoFlix)', 'favourites.png')
		self._finish('Sagas', content='')


	def sagas_favourites(self):
		from caches.favourites_cache import favourites_cache
		image_resolution = ks.get_resolution()
		fav_type = self.params_get('fav_type') or collection_favourite_type_from_saga_type(self.params_get('saga_type'))
		favourite_types = COLLECTION_FAVOURITE_TYPES if fav_type == 'collection' and not self.params_get('saga_type') else (fav_type,)
		seen = set()
		favourites = []
		for favourite_type in favourite_types:
			for favourite in favourites_cache.get_favourites(favourite_type) or []:
				collection_id = favourite.get('tmdb_id')
				if not collection_id or str(collection_id) in seen: continue
				seen.add(str(collection_id))
				favourites.append(favourite)
		try: page_no = int(self.params_get('new_page', '1') or 1)
		except: page_no = 1
		letter = self.params_get('new_letter', 'None')
		if favourites:
			favourites, total_pages = paginate_list(favourites, page_no, letter, ks.page_limit())
		else:
			total_pages = 1
		for item in favourites:
			collection_id = item.get('tmdb_id')
			name = item.get('title') or 'Saga'
			poster, fanart, landscape, plot = media_path('sets.png'), media_path('transparent.png'), '', ''
			try:
				data = tmdb_api.tmdb_movies_collection(collection_id) or {}
				name = data.get('name') or name
				plot = data.get('overview') or ''
				if data.get('poster_path'): poster = tmdb_api.tmdb_image_base % (image_resolution.get('poster', 'w780'), data.get('poster_path'))
				if data.get('neutral_backdrop_path'): fanart = tmdb_api.tmdb_image_base % (image_resolution.get('fanart', 'w1280'), data.get('neutral_backdrop_path'))
				landscape_path = data.get('landscape_backdrop_path') or data.get('backdrop_path')
				if landscape_path: landscape = tmdb_api.tmdb_image_base % (image_resolution.get('fanart', 'w1280'), landscape_path)
			except Exception as e:
				logger('catalogues sagas favourites art error', e)
			url_params = {'mode': 'build_movie_list', 'action': 'tmdb_movies_collection', 'collection_id': collection_id, 'name': name}
			if self.params_get('saga_type'): url_params['saga_type'] = self.params_get('saga_type')
			if fav_type: url_params['fav_type'] = fav_type
			url = build_url(url_params)
			listitem = make_listitem()
			listitem.setLabel(name)
			try: ku.set_listitem_video_info(listitem, {'plot': plot, 'mediatype': 'set', 'title': name})
			except: pass
			from modules import custom_art
			listitem.setArt(ku.clean_art(custom_art.apply_art({'icon': poster, 'poster': poster, 'thumb': landscape or poster, 'fanart': fanart, 'landscape': landscape or poster, 'banner': poster}, 'collection', collection_id)))
			try:
				context = [('Options (alkoFlix)', 'RunPlugin(%s)' % build_url({'mode': 'options_menu_choice', 'content': 'collection', 'tmdb_id': collection_id, 'is_widget': ku.external_browse()}))]
				if ks.context_favourites_enabled():
					context.append((favourites_context_label(fav_type, collection_id), 'RunPlugin(%s)' % build_url({'mode': 'favourites_choice', 'media_type': 'collection', 'fav_type': fav_type, 'saga_type': self.params_get('saga_type', ''), 'tmdb_id': collection_id, 'title': name})))
				listitem.addContextMenuItems(context)
			except: pass
			add_item(self.handle, url, listitem, True)
		if total_pages > page_no:
			next_params = dict(self.params)
			next_params['new_page'] = str(page_no + 1)
			next_params['new_letter'] = letter
			add_dir(self.handle, next_params, 'Page suivante', media_path('item_next.png'))
		self._finish('Favoris (alkoFlix)', content='sets')

	def family_animation_root(self):
		self._add_native_action({'mode': 'catalogue.family_section', 'family_type': 'movie_animation'}, 'Films d’animation', 'movies.png')
		self._add_native_action({'mode': 'catalogue.family_section', 'family_type': 'series_animation'}, 'Séries d’animation', 'tv.png')
		self._add_native_action({'mode': 'navigator.favourites_animation'}, 'Favoris', 'favourites.png')
		self._finish('Dessins animés', content='')

	def family_genre_groups(self):
		for family_type in ('movie_family', 'series_family', 'movie_animation', 'series_animation'):
			self._add_native_action({'mode': 'catalogue.family_genres', 'family_type': family_type}, FAMILY_TYPE_LABELS.get(family_type, family_type), 'genres.png')
		self._finish('Famille - Par genre', content='')

	def family_provider_groups(self):
		for family_type in ('movie_family', 'series_family', 'movie_animation', 'series_animation'):
			self._add_native_action({'mode': 'catalogue.family_providers', 'family_type': family_type}, FAMILY_TYPE_LABELS.get(family_type, family_type), 'tv.png')
		self._finish('Famille - Par plateforme', content='')

	def family_amazon_channel_groups(self):
		# Menu volontairement simplifié : les Amazon Channels jeunesse/famille
		# sont regroupés par type de média plutôt que séparés en 4 sous-sections.
		self._add_native_action({'mode': 'catalogue.family_amazon_channels', 'family_type': 'movie_family_kids'}, 'Films', 'movies.png')
		self._add_native_action({'mode': 'catalogue.family_amazon_channels', 'family_type': 'series_family_kids'}, 'Séries', 'tv.png')
		self._finish('Amazon Channels famille & Enfants', content='')

	def family_kids_networks(self):
		for network_id, label in NATIVE_FAMILY_KIDS_NETWORKS:
			params = {'mode': 'build_tvshow_list', 'action': 'tmdb_tv_networks', 'network_id': network_id, 'name': label, 'family_type': 'series_family_kids', 'fav_type': 'tv_family', 'genre_sort': 'date'}
			self._add_native_action(params, label, _network_menu_logo(network_id))
		self._finish('Chaînes jeunesse', content='', menu_kind='studios')

	def family_section(self):
		family_type = self.params_get('family_type', 'movie_family')
		label = FAMILY_TYPE_LABELS.get(family_type, 'Famille')
		latest_label = 'Nouveautés récentes' if family_type.startswith('movie') else 'En diffusion cette semaine'
		random_label = 'Films aléatoires' if family_type.startswith('movie') else 'Séries aléatoires'
		entries = [
			('Populaires', 'popular', 'popular.png'),
			(random_label, 'random', 'shuffle.png'),
			('Par genre', 'genres', 'genres.png')
		]
		if family_type not in ('movie_family', 'movie_animation'):
			entries.append((latest_label, 'latest', 'fresh.png' if family_type.startswith('movie') else 'wifi.png'))
		if family_type == 'movie_animation':
			entries.append(('Collection Pixar', 'pixar', 'collection.png'))
		entries.extend((
			('Sagas', 'sagas', 'sets.png'),
			('Par genre', 'genres', 'genres.png'),
			('Par année', 'years', 'calender.png'),
			('Par plateforme', 'providers', 'netflix.png')
		))
		if family_type == 'series_family':
			entries.append(('Chaînes jeunesse', 'kids_networks', 'networks.png'))
		# Les Amazon Channels jeunesse/famille restent disponibles dans Famille,
		# mais sont volontairement masqués dans Dessins animés (films + séries).
		if family_type not in ('movie_animation', 'series_animation'):
			entries.append(('Amazon Channels famille & Enfants', 'amazon_channels', 'amazon.png'))
		for name, action_key, icon in entries:
			if action_key == 'sagas' and not family_type.startswith('movie'):
				continue
			if action_key == 'genres':
				params = {'mode': 'catalogue.family_genres', 'family_type': family_type}
			elif action_key == 'years':
				params = {'mode': 'catalogue.family_years', 'family_type': family_type}
			elif action_key == 'providers':
				params = {'mode': 'catalogue.family_providers', 'family_type': family_type}
			elif action_key == 'kids_networks':
				params = {'mode': 'catalogue.family_kids_networks'}
			elif action_key == 'amazon_channels':
				params = {'mode': 'catalogue.family_amazon_channels', 'family_type': family_type}
			elif action_key == 'sagas':
				params = {'mode': 'catalogue.sagas_root', 'saga_type': 'animation' if family_type == 'movie_animation' else 'family'}
			elif action_key == 'pixar':
				params = {'mode': 'build_movie_list', 'action': 'tmdb_movies_company', 'company_id': '3', 'name': name, 'family_type': 'movie_animation', 'fav_type': 'movie_animation'}
			else:
				params = _family_content_params(family_type, action_key, name)
			self._add_native_action(params, name, icon)
		self._finish(label, content='')

	def family_genres(self):
		family_type = self.params_get('family_type', 'movie_family')
		media_kind = _media_kind_from_family_type(family_type)
		context_items = ku.multigenre_context({'mode': 'catalogue.family_multiselect_genres', 'family_type': family_type})
		for genre_id, label in _family_genres_for_type(family_type):
			params = _family_content_params(family_type, 'genre', label)
			params['genre_id'] = genre_id
			self._add_native_action(params, label, _genre_icon(media_kind, genre_id), context_items=context_items)
		self._finish('%s - Par genre' % FAMILY_TYPE_LABELS.get(family_type, 'Enfants & Famille'), content='', menu_kind='genres')

	def family_multiselect_genres(self):
		family_type = self.params_get('family_type', 'movie_family')
		media_kind = _media_kind_from_family_type(family_type)
		genre_list = _family_genres_for_type(family_type)
		icon_path = media_path()
		function_list = []
		list_items = []
		for genre_id, label in genre_list:
			function_list.append(str(genre_id))
			list_items.append({'line1': label, 'icon': '%s%s' % (icon_path, _genre_icon(media_kind, genre_id))})
		kwargs = {'items': json.dumps(list_items), 'heading': 'Choisir les genres', 'enumerate': 'false', 'multi_choice': 'true', 'multi_line': 'false'}
		genre_ids = ku.select_dialog(function_list, **kwargs)
		if not genre_ids: return
		params = _family_content_params(family_type, 'genre', 'Genres')
		params['genre_id'] = ','.join(genre_ids)
		return ku.execute_builtin('Container.Update(%s)' % build_url(params))

	def family_years(self):
		family_type = self.params_get('family_type', 'movie_family')
		for year in _native_years():
			params = _family_content_params(family_type, 'year', year)
			params['year'] = year
			self._add_native_action(params, year, 'calender.png')
		self._finish('%s - Par année' % FAMILY_TYPE_LABELS.get(family_type, 'Enfants & Famille'), content='', menu_kind='years')

	def family_providers(self):
		family_type = self.params_get('family_type', 'movie_family')
		media_kind = _media_kind_from_family_type(family_type)
		for provider in NATIVE_FAMILY_PROVIDERS:
			provider_id, label = provider[0], provider[1]
			provider_region = provider[2] if len(provider) > 2 else ''
			params = _family_content_params(family_type, 'provider', label)
			params['provider_id'] = provider_id
			if provider_region: params['provider_region'] = provider_region
			icon = _provider_menu_logo(provider_id, media_kind, provider_region)
			self._add_native_action(params, '%s (%s)' % (label, provider_region) if provider_region else label, icon)
		self._finish('%s - Par plateforme' % FAMILY_TYPE_LABELS.get(family_type, 'Enfants & Famille'), content='', menu_kind='providers')

	def family_amazon_channels(self):
		family_type = self.params_get('family_type', 'movie_family')
		media_kind = _media_kind_from_family_type(family_type)
		for provider_id, label, provider_region in NATIVE_FAMILY_AMAZON_CHANNELS:
			params = _family_content_params(family_type, 'provider', label)
			params['provider_id'] = provider_id
			params['provider_region'] = provider_region
			icon = _provider_menu_logo(provider_id, media_kind, provider_region)
			self._add_native_action(params, '%s (%s)' % (label, provider_region), icon)
		self._finish('%s - Amazon Channels famille & Enfants' % FAMILY_TYPE_LABELS.get(family_type, 'Enfants & Famille'), content='', menu_kind='providers')

	def documentary_movie_root(self):
		self._add_native_action({'mode': 'catalogue.documentary_section', 'documentary_type': 'movie_documentary'}, 'Films documentaires', 'genre_documentary.png')
		self._add_native_action({'mode': 'catalogue.documentary_section', 'documentary_type': 'movie_tv_movie'}, 'Téléfilms', 'genre_tv.png')
		self._finish('Documentaires - Films', content='')

	def documentary_series_root(self):
		for documentary_type in ('series_documentary', 'series_reality', 'series_talkshow', 'series_news'):
			label = DOCUMENTARY_TYPE_LABELS.get(documentary_type, documentary_type)
			icon = DOCUMENTARY_GENRES.get(documentary_type, ('', 'genre_documentary.png'))[1]
			self._add_native_action({'mode': 'catalogue.documentary_section', 'documentary_type': documentary_type}, label, icon)
		self._finish('Documentaires - Séries', content='')

	def documentary_section(self):
		documentary_type = self.params_get('documentary_type', 'movie_documentary')
		label = DOCUMENTARY_TYPE_LABELS.get(documentary_type, 'Documentaires')
		is_series = documentary_type.startswith('series')
		random_label = 'Séries aléatoires' if is_series else 'Films aléatoires'
		entries = [
			('Populaires', 'popular', 'popular.png'),
			(random_label, 'random', 'shuffle.png'),
			('Par genre', 'genres', 'genres.png')
		]
		if documentary_type not in ('movie_documentary', 'movie_tv_movie'):
			entries.append(('Tendances', 'trending', 'trending.png'))
		if is_series:
			entries.append(('En diffusion cette semaine', 'airing_week', 'wifi.png'))
		entries.extend((
			('Par année', 'years', 'calender.png'),
			('Par langue', 'languages', 'languages.png'),
			('Par plateforme', 'providers', 'netflix.png'),
			('Diffuseurs', 'networks', 'networks.png'),
			('Amazon Channels', 'amazon_channels', 'amazon.png')
		))
		for name, action_key, icon in entries:
			if action_key == 'networks' and not is_series:
				continue
			if action_key == 'genres':
				params = {'mode': 'catalogue.documentary_genres', 'documentary_type': documentary_type}
			elif action_key == 'years':
				params = {'mode': 'catalogue.documentary_years', 'documentary_type': documentary_type}
			elif action_key == 'languages':
				params = {'mode': 'catalogue.documentary_languages', 'documentary_type': documentary_type}
			elif action_key == 'providers':
				params = {'mode': 'catalogue.documentary_providers', 'documentary_type': documentary_type}
			elif action_key == 'networks':
				params = {'mode': 'catalogue.documentary_broadcasters', 'documentary_type': documentary_type}
			elif action_key == 'amazon_channels':
				params = {'mode': 'catalogue.documentary_amazon_channels', 'documentary_type': documentary_type}
			else:
				params = _documentary_content_params(documentary_type, action_key, name)
			self._add_native_action(params, name, icon)
		self._finish(label, content='')

	def documentary_genres(self):
		documentary_type = self.params_get('documentary_type', 'movie_documentary')
		media_kind = _media_kind_from_documentary_type(documentary_type)
		for genre_id, label in _documentary_genres_for_type(documentary_type):
			params = _documentary_content_params(documentary_type, 'genre', label)
			if not params: continue
			params['genre_id'] = genre_id
			self._add_native_action(params, label, _genre_icon(media_kind, genre_id))
		self._finish('%s - Par genre' % DOCUMENTARY_TYPE_LABELS.get(documentary_type, 'Documentaires'), content='', menu_kind='genres')

	def documentary_years(self):
		documentary_type = self.params_get('documentary_type', 'movie_documentary')
		for year in _native_years():
			params = _documentary_content_params(documentary_type, 'year', year)
			params['year'] = year
			self._add_native_action(params, year, 'calender.png')
		self._finish('%s - Par année' % DOCUMENTARY_TYPE_LABELS.get(documentary_type, 'Documentaires'), content='', menu_kind='years')

	def documentary_languages(self):
		documentary_type = self.params_get('documentary_type', 'movie_documentary')
		for language_code, label in NATIVE_LANGUAGES:
			params = _documentary_content_params(documentary_type, 'language', label)
			params['language_code'] = language_code
			self._add_native_action(params, label, 'languages.png')
		self._finish('%s - Par langue' % DOCUMENTARY_TYPE_LABELS.get(documentary_type, 'Documentaires'), content='')

	def documentary_providers(self):
		documentary_type = self.params_get('documentary_type', 'movie_documentary')
		media_kind = _media_kind_from_documentary_type(documentary_type)
		for provider in NATIVE_PROVIDERS:
			provider_id, label = provider[0], provider[1]
			provider_region = provider[2] if len(provider) > 2 else ''
			params = _documentary_content_params(documentary_type, 'provider', label)
			params['provider_id'] = provider_id
			if provider_region: params['provider_region'] = provider_region
			icon = _provider_menu_logo(provider_id, media_kind, provider_region)
			self._add_native_action(params, '%s (%s)' % (label, provider_region) if provider_region else label, icon)
		self._finish('%s - Par plateforme' % DOCUMENTARY_TYPE_LABELS.get(documentary_type, 'Documentaires'), content='', menu_kind='providers')

	def documentary_amazon_channels(self):
		documentary_type = self.params_get('documentary_type', 'movie_documentary')
		media_kind = _media_kind_from_documentary_type(documentary_type)
		for provider_id, label, provider_region in NATIVE_AMAZON_CHANNELS:
			params = _documentary_content_params(documentary_type, 'provider', label)
			params['provider_id'] = provider_id
			params['provider_region'] = provider_region
			icon = _provider_menu_logo(provider_id, media_kind, provider_region)
			self._add_native_action(params, '%s (%s)' % (label, provider_region), icon)
		self._finish('%s - Amazon Channels' % DOCUMENTARY_TYPE_LABELS.get(documentary_type, 'Documentaires'), content='', menu_kind='providers')

	def documentary_broadcasters(self):
		documentary_type = self.params_get('documentary_type', 'series_documentary')
		action_params = DOCUMENTARY_ACTIONS.get(documentary_type, {})
		action = action_params.get('network')
		if not action:
			return self._finish('%s - Diffuseurs' % DOCUMENTARY_TYPE_LABELS.get(documentary_type, 'Documentaires'), content='', menu_kind='studios')
		seen = set()
		for group_id, group_label in NATIVE_BROADCASTER_GROUPS:
			for network_id, label in NATIVE_BROADCASTERS.get(group_id, ()): 
				if network_id in seen: continue
				seen.add(network_id)
				params = {'mode': 'build_tvshow_list', 'action': action, 'network_id': network_id, 'name': label, 'documentary_type': documentary_type, 'genre_sort': 'date'}
				self._add_native_action(params, label, _network_menu_logo(network_id))
		self._finish('%s - Diffuseurs' % DOCUMENTARY_TYPE_LABELS.get(documentary_type, 'Documentaires'), content='', menu_kind='studios')

	def native_anime(self):
		native_type = self.params_get('native_type', 'anime_series')
		if native_type == 'anime_movie':
			entries = (
				('Les plus vus', {'mode': 'build_movie_list', 'action': 'trakt_moviesanime_most_watched', 'iconImage': 'watched.png'}),
				('Populaire', {'mode': 'build_movie_list', 'action': 'tmdb_moviesanime_popular', 'iconImage': 'popular.png'}),
				('Aléatoires', {'mode': 'build_movie_list', 'action': 'tmdb_moviesanime_random', 'iconImage': 'shuffle.png'}),
				('Nouveautés', {'mode': 'build_movie_list', 'action': 'tmdb_moviesanime_latest_releases', 'iconImage': 'dvd.png'}),
				('Studio Ghibli', {'mode': 'build_movie_list', 'action': 'tmdb_movies_company', 'company_id': '10342', 'native_type': 'anime_movie', 'fav_type': 'anime_movie', 'iconImage': 'ghibli.png'}),
				('Sagas', {'mode': 'catalogue.sagas_root', 'saga_type': 'anime', 'iconImage': 'sets.png'}),
				('Genres', {'mode': 'catalogue.native_genres', 'native_type': 'anime_movie', 'iconImage': 'genres.png'}),
				('Années', {'mode': 'catalogue.native_years', 'native_type': 'anime_movie', 'iconImage': 'calender.png'}),
				('Par langue', {'mode': 'catalogue.native_languages', 'native_type': 'anime_movie', 'iconImage': 'languages.png'}),
				('Par plateforme', {'mode': 'catalogue.native_providers', 'native_type': 'anime_movie', 'iconImage': 'netflix.png'}),
			)
			title = 'Films animés japonais'
		else:
			entries = (
				('Tendances', {'mode': 'build_tvshow_list', 'action': 'trakt_tvanime_trending', 'iconImage': 'trending.png'}),
				('Les plus vues', {'mode': 'build_tvshow_list', 'action': 'trakt_tvanime_most_watched', 'iconImage': 'watched.png'}),
				('Populaire', {'mode': 'build_tvshow_list', 'action': 'tmdb_tvanime_popular', 'iconImage': 'popular.png'}),
				('Aléatoires', {'mode': 'build_tvshow_list', 'action': 'tmdb_tvanime_random', 'iconImage': 'shuffle.png'}),
				('Nouveautés', {'mode': 'build_tvshow_list', 'action': 'tmdb_tvanime_premieres', 'iconImage': 'fresh.png'}),
				('Genres', {'mode': 'catalogue.native_genres', 'native_type': 'anime_series', 'iconImage': 'genres.png'}),
				('Années', {'mode': 'catalogue.native_years', 'native_type': 'anime_series', 'iconImage': 'calender.png'}),
				('Par langue', {'mode': 'catalogue.native_languages', 'native_type': 'anime_series', 'iconImage': 'languages.png'}),
				('Par plateforme', {'mode': 'catalogue.native_providers', 'native_type': 'anime_series', 'iconImage': 'netflix.png'}),
			)
			title = 'Séries animées japonaises'
		for name, params in entries:
			self._add_native_action(params, name, params.get('iconImage', 'folder.png'))
		self._finish(title, content='')

	def native_anime_groups(self):
		for native_type, name in (('anime_series', 'Séries animées japonaises'), ('anime_movie', 'Films animés japonais')):
			self._add_native_action({'mode': 'catalogue.native_genres', 'native_type': native_type}, name, 'genres.png')
		self._finish('Animés japonais - Par genre', content='')

	def native_anime_year_groups(self):
		for native_type, name in (('anime_series', 'Séries animées japonaises'), ('anime_movie', 'Films animés japonais')):
			self._add_native_action({'mode': 'catalogue.native_years', 'native_type': native_type}, name, 'calendar.png')
		self._finish('Animés japonais - Par année', content='')

	def native_anime_provider_groups(self):
		for native_type, name in (('anime_series', 'Séries animées japonaises'), ('anime_movie', 'Films animés japonais')):
			self._add_native_action({'mode': 'catalogue.native_providers', 'native_type': native_type}, name, 'netflix.png')
		self._finish('Animés japonais - Par plateforme', content='')

	def native_genres(self):
		native_type = self.params_get('native_type', 'movie')
		media_kind = _media_kind_from_native_type(native_type)
		genres = NATIVE_SERIES_GENRES if native_type in ('series', 'anime_series') else NATIVE_MOVIE_GENRES
		action = 'genres'
		for genre_id, label in genres:
			params = _native_content_params(native_type, action, label)
			params['genre_id'] = genre_id
			self._add_native_action(params, label, _genre_icon(media_kind, genre_id))
		self._finish(self.params_get('name', 'Par genre'), content='', menu_kind='genres')

	def native_years(self):
		native_type = self.params_get('native_type', 'movie')
		for year in _native_years():
			params = _native_content_params(native_type, 'year', year)
			params['year'] = year
			self._add_native_action(params, year, 'calender.png')
		self._finish(self.params_get('name', 'Par année'), content='', menu_kind='years')

	def native_languages(self):
		native_type = self.params_get('native_type', 'movie')
		for language_code, label in NATIVE_LANGUAGES:
			params = _native_content_params(native_type, 'language', label)
			params['language_code'] = language_code
			self._add_native_action(params, label, 'languages.png')
		self._finish(self.params_get('name', 'Par langue'), content='')

	def native_broadcaster_groups(self):
		# Compatibilité : les anciens raccourcis qui pointent vers le menu groupé
		# affichent maintenant directement la liste unique des diffuseurs.
		self.native_broadcasters()

	def native_broadcasters(self):
		seen = set()
		for group_id, group_label in NATIVE_BROADCASTER_GROUPS:
			for network_id, label in NATIVE_BROADCASTERS.get(group_id, ()): 
				if network_id in seen: continue
				seen.add(network_id)
				params = {'mode': 'build_tvshow_list', 'action': 'tmdb_tv_networks', 'network_id': network_id, 'name': label, 'family_type': 'series_family_kids', 'fav_type': 'tv_family', 'genre_sort': 'date'}
				self._add_native_action(params, label, _network_menu_logo(network_id))
		self._finish('Séries - Diffuseurs', content='', menu_kind='studios')

	def native_providers(self):
		native_type = self.params_get('native_type', 'movie')
		media_kind = _media_kind_from_native_type(native_type)
		providers = NATIVE_ANIME_PROVIDERS if native_type in ('anime_movie', 'anime_series') else NATIVE_PROVIDERS
		for provider in providers:
			provider_id, label = provider[0], provider[1]
			provider_region = provider[2] if len(provider) > 2 else ''
			params = _native_content_params(native_type, 'watch_provider', label)
			params['provider_id'] = provider_id
			if provider_region: params['provider_region'] = provider_region
			icon = _provider_menu_logo(provider_id, media_kind, provider_region)
			self._add_native_action(params, '%s (%s)' % (label, provider_region) if provider_region else label, icon)
		self._finish(self.params_get('name', 'Par plateforme'), content='', menu_kind='providers')


	def amazon_channels(self):
		native_type = self.params_get('native_type', 'movie')
		media_kind = _media_kind_from_native_type(native_type)
		for provider_id, label, provider_region in NATIVE_AMAZON_CHANNELS:
			params = _native_content_params(native_type, 'watch_provider', label)
			params['provider_id'] = provider_id
			params['provider_region'] = provider_region
			icon = _provider_menu_logo(provider_id, media_kind, provider_region)
			self._add_native_action(params, '%s (%s)' % (label, provider_region), icon)
		title = 'Films - Amazon Channels' if native_type == 'movie' else 'Séries - Amazon Channels'
		self._finish(title, content='', menu_kind='providers')


	def alkopaste_root(self):
		ready = False
		try:
			from magneto.alkopaste import _ensure_catalogue_ready
			ready = bool(_ensure_catalogue_ready())
		except Exception as e:
			logger('Catalogue alkoPaste readiness skipped', e)
		if not ready:
			# Ne pas reconstruire automatiquement ici : avec plusieurs milliers d'IDs,
			# ce serait un chargement interminable dans la navigation. On propose plutôt
			# une action claire et volontaire.
			self._add_native_action({'mode': 'update_alkopaste_catalogue_database', 'name': 'Mettre à jour le Catalogue alkoPaste'}, 'Mettre à jour le Catalogue alkoPaste', 'download.png', is_folder=False)
		list_name = 'AlkoPasteCatalogueList'
		try: contents = navigator_cache.currently_used_list(list_name)
		except Exception: contents = []
		if contents:
			contents = _ensure_alkopaste_root_tail_shortcuts(contents, list_name)
		if not contents:
			# Fallback défensif : si le cache navigateur est absent/corrompu, on garde
			# le catalogue complet. Les raccourcis de fin sont reconstruits par le même
			# helper dynamique afin de conserver Service(s) > Suivis > Favoris > Recherche.
			for item in ALKOPASTE_CATALOGUE_ROOT:
				if item.get('native'): continue
				if item.get('folder'):
					params = {'mode': 'catalogue.alkopaste_folder', 'catalogue_folder': item.get('folder'), 'name': item.get('name')}
					self._add_native_action(params, item.get('name'), item.get('icon', 'folder.png'))
				else:
					params = {'mode': 'catalogue.alkopaste_section', 'catalogue_section': item.get('section'), 'catalogue_media_type': item.get('media_type'), 'name': item.get('name')}
					self._add_native_action(params, item.get('name'), item.get('icon', 'folder.png'))
			for params in _alkopaste_root_tail_shortcuts():
				self._add_native_action(dict(params), params.get('name'), params.get('iconImage', 'folder.png'))
		else:
			for position, item in enumerate(contents):
				try:
					item = dict(item)
					mode = str(item.get('mode') or '')
					if mode == 'navigator.downloads' or mode == 'downloader' or '_downloads' in mode: continue
					name = item.get('name', 'Sans titre')
					icon = item.get('iconImage', 'folder.png')
					is_folder = False if item.get('isFolder') == 'false' else True
					_add_editable_catalogue_dir(self.handle, list_name, position, item, name, icon, self.fanart, is_folder)
				except Exception as e:
					try: logger('Catalogue alkoPaste editable item error', e)
					except: pass
		self._finish('Catalogue alkoPaste', content='')


	def alkopaste_global_progress(self):
		"""Porte d'entrée globale vers les suivis propres à chaque dossier alkoPaste."""
		# Calendrier transversal à tous les types de séries alkoPaste, mais
		# restreint à ses sections : aucun débordement vers TMDb général.
		# Réutilise la même union de sections que les suivis/recommandations.
		_, tv_sections = _alkopaste_global_catalogue_sections()
		if tv_sections:
			self._add_native_action({
				'mode': 'navigator.viewing_tvshows_calendar', 'name': 'Calendrier',
				'progress_group': 'all', 'progress_catalogue_section': tv_sections
			}, 'Calendrier', 'calendar.png')
		for item in ALKOPASTE_CATALOGUE_ROOT:
			params = None
			if item.get('section'):
				entry = _alkopaste_section_progress_entry(item.get('section'), item.get('media_type'))
				if entry: params = dict(entry[1] or {})
			elif item.get('folder'):
				entry = _alkopaste_folder_progress_entry(item.get('folder'))
				if entry: params = dict(entry[1] or {})
			if not params: continue
			self._add_native_action(params, item.get('name', 'Sans titre'), item.get('icon', 'folder.png'))
		self._finish('Vos suivis de lecture', content='')

	def alkopaste_global_favourites(self):
		"""Porte d'entrée globale vers les favoris propres à chaque dossier alkoPaste."""
		for item in ALKOPASTE_CATALOGUE_ROOT:
			entry = None
			if item.get('section'):
				entry = _alkopaste_favourites_entry(item.get('section'), item.get('media_type'))
			elif item.get('folder'):
				entry = _alkopaste_folder_favourites_entry(item.get('folder'))
			if not entry: continue
			self._add_native_action(dict(entry[1] or {}), item.get('name', 'Sans titre'), item.get('icon', 'folder.png'))
		self._finish('Favoris', content='')

	def alkopaste_favourites_documentaries(self):
		"""Favoris du dossier alkoPaste Docus & Télé : films, séries et Replay."""
		entries = (
			('Films', _alkopaste_favourites_entry('documentary_movie', 'film'), 'movies.png'),
			('Séries', _alkopaste_favourites_entry('documentary_series', 'serie'), 'tv.png'),
			('Replay', _alkopaste_favourites_entry('replay', 'serie'), 'tv.png')
		)
		for label, entry, icon in entries:
			if entry: self._add_native_action(dict(entry[1] or {}), label, icon)
		self._finish('Favoris - Docus & Télé', content='')

	def alkopaste_favourites_concerts_spectacles(self):
		"""Favoris du dossier alkoPaste Concerts & Spectacles."""
		entries = (
			('Concerts', _alkopaste_favourites_entry('concerts', 'film'), 'genre_music.png'),
			('Spectacles', _alkopaste_favourites_entry('spectacles', 'film'), 'in_theatres.png')
		)
		for label, entry, icon in entries:
			if entry: self._add_native_action(dict(entry[1] or {}), label, icon)
		self._finish('Favoris - Concerts & Spectacles', content='')


	def tmdb_account(self):
		account = str(self.params_get('catalogue_account', '') or '').strip().lower()
		if not _alkopaste_account_connected(account):
			return notification('Ce compte n’est pas connecté.', 2500)
		label = {'trakt': 'Trakt', 'mdblist': 'MDBList', 'tmdb': 'TMDb'}.get(account, 'Compte')
		self._add_native_action({'mode': 'catalogue.tmdb_account_media', 'catalogue_account': account, 'catalogue_account_media': 'movie', 'name': 'Films'}, 'Films', 'movies.png')
		self._add_native_action({'mode': 'catalogue.tmdb_account_media', 'catalogue_account': account, 'catalogue_account_media': 'tvshow', 'name': 'Séries'}, 'Séries', 'tv.png')
		self._finish('Catalogue TMDb - %s' % label, content='')

	def tmdb_account_media(self):
		account = str(self.params_get('catalogue_account', '') or '').strip().lower()
		media_filter = str(self.params_get('catalogue_account_media', 'movie') or 'movie').strip().lower()
		if media_filter not in ('movie', 'tvshow'):
			media_filter = 'movie'
		if not _alkopaste_account_connected(account):
			return notification('Ce compte n’est pas connecté.', 2500)
		mode = 'build_movie_list' if media_filter == 'movie' else 'build_tvshow_list'
		media_label = 'Films' if media_filter == 'movie' else 'Séries'
		def add(params, label, icon):
			self._add_native_action(dict(params or {}), label, icon)
		if account == 'trakt':
			add({'mode': mode, 'action': 'trakt_watchlist', 'name': 'Watchlist'}, 'Watchlist', 'thumbtack.png')
			add({'mode': mode, 'action': 'trakt_favorites', 'name': 'Favoris'}, 'Favoris', 'favourites.png')
			add({'mode': mode, 'action': 'trakt_collection', 'name': 'Collection'}, 'Collection', 'database.png')
			add({'mode': mode, 'action': 'trakt_recommendations', 'name': 'Recommandations'}, 'Recommandations', 'announce.png')
			add({'mode': 'build_trakt_list.get_trakt_lists', 'list_type': 'my_lists', 'media_filter': media_filter, 'name': 'Mes listes'}, 'Mes listes', 'user.png')
			add({'mode': 'build_trakt_list.get_trakt_lists', 'list_type': 'liked_lists', 'media_filter': media_filter, 'name': 'Listes aimées'}, 'Listes aimées', 'favourites.png')
			add({'mode': 'build_trakt_list.get_trakt_trending_popular_lists', 'list_type': 'trending', 'media_filter': media_filter, 'name': 'Listes tendances'}, 'Listes tendances', 'rocket.png')
			add({'mode': 'build_trakt_list.get_trakt_trending_popular_lists', 'list_type': 'popular', 'media_filter': media_filter, 'name': 'Listes populaires'}, 'Listes populaires', 'popular.png')
			add({'mode': 'build_trakt_list.search_trakt_lists', 'media_filter': media_filter, 'name': 'Recherche de listes'}, 'Recherche de listes', 'search.png')
		elif account == 'mdblist':
			add({'mode': mode, 'action': 'mdblist_watchlist', 'name': 'Watchlist'}, 'Watchlist', 'thumbtack.png')
			add({'mode': mode, 'action': 'mdblist_favorites', 'name': 'Favoris'}, 'Favoris', 'favourites.png')
			add({'mode': mode, 'action': 'mdblist_collection', 'name': 'Collection'}, 'Collection', 'sets.png')
			add({'mode': 'build_mdb_list.get_mdbl_lists', 'list_type': 'my_lists', 'media_filter': media_filter, 'name': 'Mes listes'}, 'Mes listes', 'mdblist.png')
			add({'mode': 'build_mdb_list.get_mdbl_lists', 'list_type': 'liked_lists', 'media_filter': media_filter, 'name': 'Listes aimées'}, 'Listes aimées', 'favourites.png')
			add({'mode': 'build_mdb_list.get_mdbl_toplists', 'media_filter': media_filter, 'name': 'Listes populaires'}, 'Listes populaires', 'popular.png')
			add({'mode': 'build_mdb_list.search_mdbl_lists', 'media_filter': media_filter, 'name': 'Recherche de listes'}, 'Recherche de listes', 'search.png')
		elif account == 'tmdb':
			add({'mode': mode, 'action': 'tmdb_watchlist', 'name': 'Watchlist'}, 'Watchlist', 'thumbtack.png')
			add({'mode': mode, 'action': 'tmdb_favorite', 'name': 'Favoris'}, 'Favoris', 'favourites.png')
			add({'mode': mode, 'action': 'tmdb_recommendations', 'name': 'Recommandations'}, 'Recommandations', 'announce.png')
			add({'mode': 'build_tmdb_list.get_tmdb_lists', 'media_filter': media_filter, 'name': 'Mes listes'}, 'Mes listes', 'tmdb_small.png')
		else:
			return notification('Compte inconnu.', 2500)
		self._finish('Catalogue TMDb - %s - %s' % ({'trakt': 'Trakt', 'mdblist': 'MDBList', 'tmdb': 'TMDb'}.get(account, 'Compte'), media_label), content='')

	def alkopaste_accounts(self):
		accounts = _alkopaste_connected_accounts()
		if len(accounts) == 1:
			account = str(accounts[0].get('catalogue_account') or '').strip().lower()
			if account:
				self.params['catalogue_account'] = account
				return self.alkopaste_account()
		if not accounts:
			return notification('Aucun service connecté.', 2500)
		n_ins = '[B]SERVICE(S)[/B]'
		for item in accounts:
			self._add_native_action(item, item.get('name'), item.get('iconImage', 'user.png'))
		self._finish('Catalogue alkoPaste - Service(s)', content='')

	def alkopaste_account(self):
		account = str(self.params_get('catalogue_account', '') or '').strip().lower()
		if not _alkopaste_account_connected(account):
			return notification('Ce compte n’est pas connecté.', 2500)
		label = {'trakt': 'Trakt', 'mdblist': 'MDBList', 'tmdb': 'TMDb'}.get(account, 'Compte')
		icon = {'trakt': 'trakt.png', 'mdblist': 'mdblist.png', 'tmdb': 'tmdb_small.png'}.get(account, 'user.png')
		self._add_native_action({'mode': 'catalogue.alkopaste_account_media', 'catalogue_account': account, 'catalogue_account_media': 'movie', 'name': 'Films'}, 'Films', 'movies.png')
		self._add_native_action({'mode': 'catalogue.alkopaste_account_media', 'catalogue_account': account, 'catalogue_account_media': 'tvshow', 'name': 'Séries'}, 'Séries', 'tv.png')
		self._finish('Catalogue alkoPaste - %s' % label, content='')

	def _catalogue_account_media_mode(self, media_filter):
		return ('build_movie_list', 'Films') if media_filter == 'movie' else ('build_tvshow_list', 'Séries')

	def _catalogue_account_add(self, params, label, icon):
		params = dict(params or {})
		params['catalogue_only'] = 'true'
		self._add_native_action(params, label, icon)

	def alkopaste_account_media(self):
		account = str(self.params_get('catalogue_account', '') or '').strip().lower()
		media_filter = str(self.params_get('catalogue_account_media', 'movie') or 'movie').strip().lower()
		if media_filter not in ('movie', 'tvshow'):
			media_filter = 'movie'
		if not _alkopaste_account_connected(account):
			return notification('Ce compte n’est pas connecté.', 2500)
		mode, media_label = self._catalogue_account_media_mode(media_filter)
		if account == 'trakt':
			self._catalogue_account_add({'mode': mode, 'action': 'trakt_watchlist', 'name': 'Watchlist'}, 'Watchlist', 'thumbtack.png')
			self._catalogue_account_add({'mode': mode, 'action': 'trakt_favorites', 'name': 'Favoris'}, 'Favoris', 'favourites.png')
			self._catalogue_account_add({'mode': mode, 'action': 'trakt_collection', 'name': 'Collection'}, 'Collection', 'database.png')
			self._catalogue_account_add({'mode': mode, 'action': 'trakt_recommendations', 'name': 'Recommandations'}, 'Recommandations', 'announce.png')
			self._catalogue_account_add({'mode': 'build_trakt_list.get_trakt_lists', 'list_type': 'my_lists', 'media_filter': media_filter, 'name': 'Mes listes'}, 'Mes listes', 'user.png')
			self._catalogue_account_add({'mode': 'build_trakt_list.get_trakt_lists', 'list_type': 'liked_lists', 'media_filter': media_filter, 'name': 'Listes aimées'}, 'Listes aimées', 'favourites.png')
			self._catalogue_account_add({'mode': 'build_trakt_list.get_trakt_trending_popular_lists', 'list_type': 'trending', 'media_filter': media_filter, 'name': 'Listes tendances'}, 'Listes tendances', 'rocket.png')
			self._catalogue_account_add({'mode': 'build_trakt_list.get_trakt_trending_popular_lists', 'list_type': 'popular', 'media_filter': media_filter, 'name': 'Listes populaires'}, 'Listes populaires', 'popular.png')
			self._catalogue_account_add({'mode': 'build_trakt_list.search_trakt_lists', 'media_filter': media_filter, 'name': 'Recherche de listes'}, 'Recherche de listes', 'search.png')
		elif account == 'mdblist':
			self._catalogue_account_add({'mode': mode, 'action': 'mdblist_watchlist', 'name': 'Watchlist'}, 'Watchlist', 'thumbtack.png')
			self._catalogue_account_add({'mode': mode, 'action': 'mdblist_favorites', 'name': 'Favoris'}, 'Favoris', 'favourites.png')
			self._catalogue_account_add({'mode': mode, 'action': 'mdblist_collection', 'name': 'Collection'}, 'Collection', 'sets.png')
			self._catalogue_account_add({'mode': 'build_mdb_list.get_mdbl_lists', 'list_type': 'my_lists', 'media_filter': media_filter, 'name': 'Mes listes'}, 'Mes listes', 'mdblist.png')
			self._catalogue_account_add({'mode': 'build_mdb_list.get_mdbl_lists', 'list_type': 'liked_lists', 'media_filter': media_filter, 'name': 'Listes aimées'}, 'Listes aimées', 'favourites.png')
			self._catalogue_account_add({'mode': 'build_mdb_list.get_mdbl_toplists', 'media_filter': media_filter, 'name': 'Listes populaires'}, 'Listes populaires', 'popular.png')
			self._catalogue_account_add({'mode': 'build_mdb_list.search_mdbl_lists', 'media_filter': media_filter, 'name': 'Recherche de listes'}, 'Recherche de listes', 'search.png')
		elif account == 'tmdb':
			self._catalogue_account_add({'mode': mode, 'action': 'tmdb_watchlist', 'name': 'Watchlist'}, 'Watchlist', 'thumbtack.png')
			self._catalogue_account_add({'mode': mode, 'action': 'tmdb_favorite', 'name': 'Favoris'}, 'Favoris', 'favourites.png')
			self._catalogue_account_add({'mode': mode, 'action': 'tmdb_recommendations', 'name': 'Recommandations'}, 'Recommandations', 'announce.png')
			self._catalogue_account_add({'mode': 'build_tmdb_list.get_tmdb_lists', 'media_filter': media_filter, 'name': 'Mes listes'}, 'Mes listes', 'tmdb_small.png')
		else:
			return notification('Compte inconnu.', 2500)
		self._finish('Catalogue alkoPaste - %s - %s' % ({'trakt': 'Trakt', 'mdblist': 'MDBList', 'tmdb': 'TMDb'}.get(account, 'Compte'), media_label), content='')

	def alkopaste_folder(self):
		folder_id = self.params_get('catalogue_folder', '')
		folder = ALKOPASTE_CATALOGUE_FOLDERS.get(folder_id, {})
		for section, name, icon, media_type in folder.get('children', ()): 
			params = {'mode': 'catalogue.alkopaste_section', 'catalogue_section': section, 'catalogue_media_type': media_type, 'name': name}
			self._add_native_action(params, name, icon)
		if folder_id == 'qc':
			# Nouveau découpage demandé pour Contenu QC. Les médias restent issus de
			# la même base QC ; seules les vues sont remappées/filtrées localement.
			self._add_native_action({'mode': 'catalogue.alkopaste_folder', 'catalogue_folder': 'qc_documentaries', 'name': 'Docus & Télé'}, 'Docus & Télé', 'genre_documentary.png')
			self._add_native_action({'mode': 'catalogue.alkopaste_section', 'catalogue_section': 'qc_spectacles', 'catalogue_media_type': 'film', 'name': 'Spectacles et Humour'}, 'Spectacles et Humour', 'in_theatres.png')
		because_entry = _alkopaste_folder_because_entry(folder_id)
		if because_entry:
			label, params, icon = because_entry
			self._add_native_action(params, label, icon)
		progress_entry = _alkopaste_folder_progress_entry(folder_id)
		if progress_entry:
			label, params, icon = progress_entry
			self._add_native_action(params, label, icon)
		# Le raccourci Favoris reste disponible, mais il se place en fin de menu
		# pour ne pas pousser les entrées principales du catalogue.
		fav_entry = _alkopaste_folder_favourites_entry(folder_id)
		if fav_entry:
			label, params, icon = fav_entry
			self._add_native_action(params, label, icon)
		self._finish(folder.get('title') or self.params_get('name', 'Catalogue alkoPaste'), content='')

	def alkopaste_section(self):
		section = self.params_get('catalogue_section', '')
		media_type = self.params_get('catalogue_media_type', 'film')
		name = self.params_get('name', 'Catalogue alkoPaste')
		if section in ('qc_documentary_series', 'qc_replay'):
			section, name = 'qc_tv', 'Émissions télé'
		entries = []
		entries.append(('Derniers ajouts', _alkopaste_catalogue_params(section, media_type, 'Derniers ajouts', 'recent'), 'recent.png'))
		if media_type == 'serie':
			entries.append(('Calendrier', {'mode': 'navigator.catalogue_calendar', 'catalogue_section': section, 'name': 'Calendrier', 'fav_type': _alkopaste_fav_type(section, media_type)}, 'calendar.png'))
		# Raccourcis TMDb locaux : on utilise les métadonnées enrichies dans la base
		# catalogue plutôt que les listes thématiques, qui peuvent être absentes.
		entries.extend(_alkopaste_tmdblist_shortcut_entries(section, media_type))
		# Les menus catalogue de type films doivent toujours exposer un vrai raccourci
		# local "Les mieux notés" à la racine, même si la liste TMDb équivalente
		# n'existe pas dans les pastes. On évite simplement le doublon quand elle existe.
		if media_type == 'film' and not any(_alkopaste_norm_label(item[0]) == 'lesmieuxnotes' for item in entries):
			entries.append(('Les mieux notés', _alkopaste_catalogue_params(section, media_type, 'Les mieux notés', 'rated'), 'most_voted.png'))
		entries.extend(_alkopaste_film_root_theme_shortcut_entries(section, media_type))
		if section == 'animation_series':
			# Le dossier Listes thématiques est absent/masqué dans cette section,
			# mais la collection doit rester accessible à la racine.
			animation_series_shortcuts = (
				('Collection Il était une fois', 'Collection Il était une fois', 'sets.png'),
			)
			existing_labels = set(_alkopaste_norm_label(item[0]) for item in entries)
			for shortcut_label, shortcut_group2, shortcut_icon in animation_series_shortcuts:
				if _alkopaste_norm_label(shortcut_label) in existing_labels:
					continue
				params = _alkopaste_catalogue_params(section, media_type, shortcut_label, _alkopaste_theme_media_sort(shortcut_label, 'Listes thématiques'), group1='__any__', group2=shortcut_group2)
				entries.append((shortcut_label, params, shortcut_icon))
				existing_labels.add(_alkopaste_norm_label(shortcut_label))
		if section == 'qc_movie_main':
			# Spectacles et humour a été déplacé dans sa propre branche QC.
			qc_root_shortcuts = (
				('Collection Contes pour tous', 'Collection Contes pour tous', 'sets.png'),
			)
			existing_labels = set(_alkopaste_norm_label(item[0]) for item in entries)
			for shortcut_label, shortcut_group2, shortcut_icon in qc_root_shortcuts:
				if _alkopaste_norm_label(shortcut_label) in existing_labels:
					continue
				params = _alkopaste_catalogue_params(section, media_type, shortcut_label, _alkopaste_theme_media_sort(shortcut_label, 'Listes thématiques'), group1='__any__', group2=shortcut_group2)
				entries.append((shortcut_label, params, shortcut_icon))
				existing_labels.add(_alkopaste_norm_label(shortcut_label))
		if section == 'qc_series_main':
			# Replay a été déplacé dans Docus & Télé QC.
			qc_root_shortcuts = (
				('Pour les nostalgiques', 'Pour les nostalgiques', 'drugs_alcohol.png'),
			)
			existing_labels = set(_alkopaste_norm_label(item[0]) for item in entries)
			for shortcut_label, shortcut_group2, shortcut_icon in qc_root_shortcuts:
				if _alkopaste_norm_label(shortcut_label) in existing_labels:
					continue
				params = _alkopaste_catalogue_params(section, media_type, shortcut_label, _alkopaste_theme_media_sort(shortcut_label, 'Listes thématiques'), group1='__any__', group2=shortcut_group2)
				entries.append((shortcut_label, params, shortcut_icon))
				existing_labels.add(_alkopaste_norm_label(shortcut_label))
		entries.extend([
			('Aléatoires', _alkopaste_catalogue_params(section, media_type, 'Aléatoires', 'random'), 'shuffle.png'),
			('Listes thématiques', {'mode': 'catalogue.alkopaste_themes', 'catalogue_section': section, 'catalogue_media_type': media_type, 'name': 'Listes thématiques'}, 'list-check.png'),
			('Genres', {'mode': 'catalogue.alkopaste_values', 'catalogue_section': section, 'catalogue_media_type': media_type, 'catalogue_value_type': 'genre', 'name': 'Genres'}, 'genres.png'),
			('Années', {'mode': 'catalogue.alkopaste_values', 'catalogue_section': section, 'catalogue_media_type': media_type, 'catalogue_value_type': 'year', 'name': 'Années'}, 'calender.png')
		])
		# Les certifications/classifications restent stockées dans la base catalogue
		# pour le contrôle parental et les métadonnées, mais le menu dédié a été
		# retiré : il faisait doublon avec le contrôle parental de l'addon.
		# Les diffuseurs n'ont de sens que pour les séries dans ce catalogue.
		# Pour les films, on évite un menu vide/inutile.
		if media_type == 'serie':
			entries.append(('Diffuseurs', {'mode': 'catalogue.alkopaste_values', 'catalogue_section': section, 'catalogue_media_type': media_type, 'catalogue_value_type': 'network', 'name': 'Diffuseurs'}, 'networks.png'))
		# Ajustements éditoriaux par section : on retire seulement des entrées de
		# présentation à la racine, sans modifier la base catalogue ni les liens.
		hidden_root_labels = set()
		if section == 'concerts':
			hidden_root_labels.update(_alkopaste_norm_label(label) for label in ('Plateformes', 'Genres', 'Listes thématiques'))
		elif section == 'spectacles':
			hidden_root_labels.add(_alkopaste_norm_label('Listes thématiques'))
		elif section in ('qc_movie_main', 'qc_series_main'):
			hidden_root_labels.add(_alkopaste_norm_label('Listes thématiques'))
		elif section == 'qc_spectacles':
			hidden_root_labels.update(_alkopaste_norm_label(label) for label in ('Tendances de la semaine', 'Listes thématiques'))
		elif section == 'qc_documentary_movie':
			hidden_root_labels.update(_alkopaste_norm_label(label) for label in ('Films du moment', 'Tendances de la semaine', 'Listes thématiques'))
		elif section == 'qc_tv':
			hidden_root_labels.update(_alkopaste_norm_label(label) for label in ('Séries tendances cette semaine', 'Listes thématiques'))
		if hidden_root_labels:
			entries = [entry for entry in entries if _alkopaste_norm_label(entry[0]) not in hidden_root_labels]

		# « Parce que vous avez regardé... » conserve ici le périmètre de la section.
		if section:
			if media_type == 'film':
				recommendation_group = 'movie_root' if section == 'films' else 'all'
				entries.append((ku.local_string(32474), {'mode': 'navigator.because_you_watched', 'menu_type': 'movie', 'name': ku.local_string(32474), 'recommendation_group': recommendation_group, 'recommendation_catalogue_section': section}, 'because_you_watched.png'))
			elif media_type == 'serie':
				recommendation_group = 'tv_root' if section == 'series' else 'all'
				entries.append((ku.local_string(32474), {'mode': 'navigator.because_you_watched', 'menu_type': 'tvshow', 'name': ku.local_string(32474), 'recommendation_group': recommendation_group, 'recommendation_catalogue_section': section}, 'because_you_watched.png'))

		# Chaque section alkoPaste reprend le même modèle Films ou Séries que TMDb,
		# mais reste strictement limitée aux IDs de SA section. Le raccourci est
		# centralisé pour que la nouvelle porte d'entrée globale réutilise exactement
		# la même route, sans logique parallèle.
		progress_entry = _alkopaste_section_progress_entry(section, media_type)
		if progress_entry: entries.append(progress_entry)
		# Même logique : Favoris en dernier, jamais devant les menus du catalogue.
		fav_entry = _alkopaste_favourites_entry(section, media_type)
		if fav_entry: entries.append(fav_entry)
		for label, params, icon in entries:
			self._add_native_action(params, label, icon)
		self._finish(name, content='')

	def alkopaste_themes(self):
		section = self.params_get('catalogue_section', '')
		media_type = self.params_get('catalogue_media_type', 'film')
		try:
			from magneto.alkopaste import alkopaste_catalogue_theme_roots
			roots = alkopaste_catalogue_theme_roots(section, media_type)
		except Exception as e:
			logger('Catalogue alkoPaste thèmes error', e)
			roots = []
		if not roots:
			notification('Aucune liste thématique disponible.', 2500)
		entries = []
		for item in roots:
			label = item.get('name') or item.get('value')
			# Les plateformes ont leur propre porte d'entrée dans les menus Films.
			# Ne pas les dupliquer dans les listes, sinon AF3 impose la vue Playlist.
			if _alkopaste_is_provider_theme_group(label) or _alkopaste_is_provider_theme_group(item.get('value')):
				continue
			if _alkopaste_is_retired_movie_theme(label, media_type) or _alkopaste_is_retired_movie_theme(item.get('value'), media_type):
				continue
			display = label
			theme_icon = _alkopaste_theme_icon(label, 'lists.png', section, media_type)
			if item.get('has_children'):
				params = {'mode': 'catalogue.alkopaste_theme_children', 'catalogue_section': section, 'catalogue_media_type': media_type, 'catalogue_group1': item.get('value') or label, 'name': label}
			else:
				params = _alkopaste_catalogue_params(section, media_type, label, _alkopaste_theme_media_sort(label, item.get('value') or label), group1=item.get('value') or label)
			entries.append((display, params, theme_icon))
		visible = self._add_paginated_native_actions(entries)
		# Un seul sous-dossier suffit à garder une vue de navigation normale.
		# Évaluer tout le niveau visible pour conserver le type entre ses pages.
		menu_kind = 'lists' if visible and all(
			params.get('mode') in ('build_movie_list', 'build_tvshow_list')
			for _, params, _ in visible) else ''
		self._finish(self.params_get('name', 'Listes thématiques'), content='', menu_kind=menu_kind)


	def alkopaste_providers(self):
		section = self.params_get('catalogue_section', '')
		media_type = self.params_get('catalogue_media_type', 'film')
		entries = _alkopaste_catalogue_provider_entries(section, media_type)
		if not entries:
			notification('Aucune plateforme disponible dans cette catégorie.', 2500)
		# Toujours la vue Plateformes (param.info=watch_providers), même si une
		# ancienne URL de widget provient du raccourci thématique supprimé.
		# Les éléments filtrés pointent ensuite vers build_movie_list (vue Films).
		for label, params, icon in entries:
			self._add_native_action(params, label, icon)
		self._finish('Plateformes', content='', menu_kind='providers')

	def alkopaste_amazon_channels(self):
		section = self.params_get('catalogue_section', '')
		media_type = self.params_get('catalogue_media_type', 'film')
		entries = _alkopaste_catalogue_provider_entries(section, media_type, include_amazon=True)
		if not entries:
			notification('Aucun Amazon Channel disponible dans cette catégorie.', 2500)
		for label, params, icon in entries:
			self._add_native_action(params, label, icon)
		self._finish(self.params_get('name', 'Amazon Channels'), content='', menu_kind='providers')

	def alkopaste_theme_children(self):
		section = self.params_get('catalogue_section', '')
		media_type = self.params_get('catalogue_media_type', 'film')
		group1 = self.params_get('catalogue_group1', '')
		if media_type == 'film' and _alkopaste_is_provider_theme_group(group1):
			# Compatibilité des anciens favoris/widgets : une ancienne route vers le
			# groupe de diffuseurs ouvre maintenant Plateformes, jamais Playlist.
			return self.alkopaste_providers()
		try:
			from magneto.alkopaste import alkopaste_catalogue_theme_children
			children = alkopaste_catalogue_theme_children(section, group1, media_type)
		except Exception as e:
			logger('Catalogue alkoPaste sous-thèmes error', e)
			children = []
		group1_key = _alkopaste_norm_label(group1)
		# Les builders peuvent exposer à la fois "Populaires" et une copie
		# libellée "Films populaires"/"Séries populaires" dans Listes TMDb.
		# On garde le libellé court unique, plus clair dans tous les catalogues.
		has_generic_tmdb_popular = False
		if group1_key == 'listestmdb':
			for _item in children:
				_label = _item.get('name') or _item.get('label') or _item.get('value')
				if _alkopaste_norm_label(_label) in ('populaires', 'popular', 'tmdbpopular'):
					has_generic_tmdb_popular = True
					break
		entries = []
		for item in children:
			label = item.get('name') or item.get('value')
			# Des builders historiques peuvent aussi placer ce groupe au deuxième
			# niveau (ex. Listes thématiques > Listes Trakt). Le masquer partout.
			if _alkopaste_is_provider_theme_group(label) or _alkopaste_is_provider_theme_group(item.get('value')):
				continue
			if _alkopaste_is_retired_movie_theme(label, media_type) or _alkopaste_is_retired_movie_theme(item.get('value'), media_type):
				continue
			label_key = _alkopaste_norm_label(label)
			if (
				group1_key == 'listestmdb'
				and has_generic_tmdb_popular
				and label_key in ('filmspopulaires', 'filmslespluspopulaires', 'seriespopulaires', 'serieslespluspopulaires')
			):
				continue
			display = label
			params = _alkopaste_catalogue_params(section, media_type, label, _alkopaste_theme_media_sort(label, group1), group1=group1, group2=item.get('value') or label)
			icon = _alkopaste_theme_icon(label, 'lists.png', section, media_type)
			entries.append((display, params, icon))
		self._add_paginated_native_actions(entries)
		self._finish(self.params_get('name', 'Listes thématiques'), menu_kind='lists')

	def alkopaste_multiselect_genres(self):
		section = self.params_get('catalogue_section', '')
		media_type = self.params_get('catalogue_media_type', 'film')
		try:
			from magneto.alkopaste import alkopaste_catalogue_values
			values = alkopaste_catalogue_values(section, 'genre', media_type)
		except Exception as e:
			logger('Catalogue alkoPaste multi-genres error', e)
			values = []
		if not values:
			notification('Aucun genre disponible dans cette catégorie.', 2500)
			return
		icon_path = media_path()
		function_list = []
		list_items = []
		for item in values:
			value = str(item.get('value') or '').strip()
			label = item.get('name') or value
			if not value or not label: continue
			function_list.append(value)
			list_items.append({'line1': label, 'icon': '%s%s' % (icon_path, item.get('icon') or _genre_icon('tv' if media_type == 'serie' else 'movie', value))})
		if not function_list:
			notification('Aucun genre disponible dans cette catégorie.', 2500)
			return
		kwargs = {'items': json.dumps(list_items), 'heading': 'Choisir les genres', 'enumerate': 'false', 'multi_choice': 'true', 'multi_line': 'false'}
		genre_ids = ku.select_dialog(function_list, **kwargs)
		if genre_ids is None: return
		genre_ids = [str(i).strip() for i in genre_ids if str(i).strip()]
		if not genre_ids: return
		params = _alkopaste_catalogue_params(section, media_type, 'Genres', _alkopaste_default_filter_sort('genre'), filter_type='genre', filter_value=','.join(genre_ids))
		return ku.execute_builtin('Container.Update(%s)' % build_url(params))

	def alkopaste_values(self):
		section = self.params_get('catalogue_section', '')
		media_type = self.params_get('catalogue_media_type', 'film')
		value_type = self.params_get('catalogue_value_type', 'genre')
		icon = {'genre': 'genres.png', 'network': 'networks.png', 'year': 'calender.png', 'classification': 'classement.png', 'certification': 'classement.png', 'mpaa': 'classement.png', 'alpha': 'az.png'}.get(value_type, 'folder.png')
		try:
			from magneto.alkopaste import alkopaste_catalogue_values
			values = alkopaste_catalogue_values(section, value_type, media_type)
		except Exception as e:
			logger('Catalogue alkoPaste valeurs error', e)
			values = []
		if not values:
			notification('Aucun élément disponible dans cette catégorie.', 2500)
		default_sort = _alkopaste_default_filter_sort(value_type)
		context_items = []
		if value_type == 'genre' and values:
			multi_params = {'mode': 'catalogue.alkopaste_multiselect_genres', 'catalogue_section': section, 'catalogue_media_type': media_type, 'name': 'Filtre multi-genres'}
			context_items = ku.multigenre_context(multi_params)
		for item in values:
			label = item.get('name') or item.get('value')
			display = label
			params = _alkopaste_catalogue_params(section, media_type, label, default_sort, filter_type=value_type, filter_value=item.get('value') or label)
			item_icon = item.get('icon') or icon
			if value_type == 'provider':
				provider_id = ''
				provider_region = ''
				raw_value = str(item.get('value') or '')
				if ':' in raw_value:
					provider_id, provider_region = [part.strip() for part in raw_value.split(':', 1)]
				elif raw_value.strip().isdigit():
					provider_id = raw_value.strip()
				if provider_id:
					item_icon = _provider_menu_logo(provider_id, 'movie' if media_type == 'film' else 'tv', provider_region)
			if value_type == 'network':
				# Le catalogue alkoPaste stocke généralement les diffuseurs sous la forme
				# "id:Nom". On réutilise donc exactement la même logique que les menus
				# natifs alkoFlix : logo TMDb carré en cache, puis fallback générique.
				network_id = ''
				raw_value = str(item.get('value') or '')
				if ':' in raw_value:
					network_id = raw_value.split(':', 1)[0].strip()
				elif raw_value.strip().isdigit():
					network_id = raw_value.strip()
				if not network_id:
					needle = str(label or '').strip().lower()
					for group_id, group_label in NATIVE_BROADCASTER_GROUPS:
						for candidate_id, candidate_label in NATIVE_BROADCASTERS.get(group_id, ()): 
							if str(candidate_label or '').strip().lower() == needle:
								network_id = candidate_id
								break
						if network_id: break
				if network_id:
					item_icon = _network_menu_logo(network_id)
			self._add_native_action(params, display, item_icon, context_items=context_items)
		self._finish(self.params_get('name', 'Catalogue alkoPaste'), content='', menu_kind={'genre': 'genres', 'network': 'studios', 'provider': 'providers', 'year': 'years'}.get(value_type, ''))


	def root(self):
		if not _manifest_url():
			notification('Aucun catalogue personnalisé configuré.', 3000)
			return self._finish('Catalogue personnalisé', content='')
		manifest = _manifest()
		catalogs = manifest.get('catalogs', [])
		title = french_stream.manifest_label(manifest)
		is_fs_manifest = french_stream.is_manifest(manifest)
		if not catalogs:
			notification('Aucun catalogue disponible.', 3000)
		for group_id, group_label in CATALOGUE_GROUPS:
			if _catalogues_for_group(catalogs, group_id):
				icon = french_stream.group_icon(group_id) if is_fs_manifest else 'folder.png'
				params = {'mode': 'catalogue.group', 'catalogue_group': group_id, 'name': group_label, 'iconImage': icon}
				self._add_native_action(params, group_label, icon, True)
		self._finish(title, content='')

	def group(self):
		manifest = _manifest()
		catalogs = manifest.get('catalogs', [])
		group = self.params_get('catalogue_group', '')
		subgroup = self.params_get('catalogue_subgroup', '')
		group_name = self.params_get('name', 'Catalogue')
		if group == 'lists' and not subgroup:
			is_fs_manifest = french_stream.is_manifest(manifest)
			for sub_id, sub_label in (('movie', 'Films'), ('series', 'Séries')):
				if _catalogues_for_group(catalogs, 'lists', sub_id):
					icon = french_stream.group_icon(sub_id) if is_fs_manifest else 'folder.png'
					params = {'mode': 'catalogue.group', 'catalogue_group': 'lists', 'catalogue_subgroup': sub_id, 'name': sub_label, 'iconImage': icon}
					self._add_native_action(params, sub_label, icon, True)
			self._finish(group_name, content='')
			return
		self._add_catalogue_entries(_catalogues_for_group(catalogs, group, subgroup), group)
		self._finish(group_name, content='')

	def _add_catalogue_entries(self, catalogs, group=''):
		name_count = {}
		for cat in catalogs:
			raw_name = cat.get('name') or cat.get('id')
			if not raw_name: continue
			base_name = _display_catalogue_name(raw_name, group, cat)
			name_count[base_name] = name_count.get(base_name, 0) + 1
		for cat in catalogs:
			raw_name = cat.get('name') or cat.get('id')
			if not raw_name: continue
			name = _display_catalogue_name(raw_name, group, cat)
			if name_count.get(name, 0) > 1:
				name = '%s - %s' % (name, _catalogue_type_label(cat.get('type', 'movie'), cat.get('id', ''), raw_name))
			mode = 'catalogue.options' if _catalogue_options_extra(cat) else 'catalogue.catalog'
			params = _catalogue_route_params(cat, name, mode)
			params['catalogue_group'] = group
			self._add_native_action(params, name, french_stream.icon_for_catalog(cat), True)

	def options(self):
		catalog_type = self.params_get('catalog_type', 'movie')
		catalog_id = self.params_get('catalog_id', '')
		cat = self._catalog_definition(catalog_type, catalog_id)
		extra = _catalogue_options_extra(cat)
		options = extra.get('options') or []
		extra_name = str(extra.get('name') or 'genre')
		if not options:
			return self.catalog()
		for value in options:
			value = str(value)
			label = _translate_option_label(value)
			params = dict(self.params)
			params.pop('handle', None)
			params.update({'mode': 'catalogue.catalog', 'extra_name': extra_name, 'extra_value': value, 'new_page': '1', 'name': label, 'iconImage': 'folder.png'})
			self._add_native_action(params, label, 'folder.png', True)
		self._finish(self.params_get('name', 'Catalogue'), content='')

	def catalog(self):
		catalog_type = self.params_get('catalog_type', 'movie')
		catalog_id = self.params_get('catalog_id', '')
		cat = self._catalog_definition(catalog_type, catalog_id)
		media_type = self.params_get('catalog_media_type') or _catalogue_media_type(catalog_type, catalog_id, cat.get('name', ''))
		try:
			page_no = max(1, int(self.params_get('new_page', '1')))
		except:
			page_no = 1
		search = self.params_get('search', '')
		extra_name = self.params_get('extra_name', '')
		extra_value = self.params_get('extra_value', '')
		if not extra_name:
			extra = _catalogue_options_extra(cat)
			if extra and extra.get('default'):
				extra_name = extra.get('name') or ''
				extra_value = extra.get('default') or ''
		content_type = 'tvshows' if media_type == 'series' else 'movies'
		view_type = 'view.tvshows' if media_type == 'series' else 'view.movies'
		if self.params_get('search_required') == 'true' and not search:
			keyboard = xbmcgui.Dialog().input('Recherche Catalogue')
			if not keyboard: return self._finish(self.params_get('name', 'Catalogue'), content_type, view_type)
			search = keyboard

		page_size = _catalogue_page_size(cat)
		url = _catalog_url(catalog_type, catalog_id, page_no, search, extra_name, extra_value, page_size)
		if not url:
			notification('URL du catalogue non configurée.', 4000)
			return self._finish(self.params_get('name', 'Catalogue'), content_type, view_type)
		data = _json_request(url)
		items = data.get('metas') or data.get('items') or []
		if not items: notification('Aucun élément retourné par ce catalogue.', 3000)

		if len(items) > page_size:
			start = (page_no - 1) * page_size
			end = start + page_size
			visible_items = items[start:end]
			has_next = len(items) > end
		else:
			visible_items = items
			has_next = len(items) >= page_size
		for item in visible_items:
			self._add_catalogue_item(item, catalog_type, media_type)

		if has_next:
			next_params = dict(self.params)
			next_params.pop('handle', None)
			next_params.update({'mode': 'catalogue.catalog', 'new_page': str(page_no + 1)})
			if search: next_params['search'] = search
			next_params.setdefault('iconImage', 'item_next.png')
			_add_catalogue_dir(self.handle, next_params, 'Page suivante', 'item_next.png', self.fanart, True)
		self._finish(self.params_get('name', 'Catalogue'), content_type, view_type)

	def meta(self):
		item_type = self.params_get('item_type', 'series')
		item_id = self.params_get('item_id', '')
		url = _meta_url(item_type, item_id)
		if not url:
			notification('URL du catalogue non configurée.', 4000)
			return self._finish(self.params_get('name', 'Catalogue'))
		response = _json_request(url) or {}
		data = response.get('meta') or {}
		if not isinstance(data, dict):
			data = {}
		# Fallback minimal : si le serveur retourne null pour une fiche, on garde
		# au moins un affichage propre et on évite de casser la navigation Kodi.
		if not data:
			data = {'id': item_id, 'name': _clean_catalogue_title_suffix(self.params_get('name', 'Catalogue'))}
		videos = data.get('videos') or []
		if not isinstance(videos, list):
			videos = []
		if not videos:
			notification('Aucun épisode disponible dans cette fiche.', 3000)
		for video in videos:
			if isinstance(video, dict):
				self._add_episode_item(data, video)
		self._finish(_safe_title(data), 'episodes', 'view.episodes')

	def _add_catalogue_item(self, item, catalog_type, media_type=''):
		# Priorité aux builders natifs d'alkoFlix pour obtenir les mêmes métadonnées,
		# menus contextuels, affiches, fanarts et types de média que les autres sections.
		media_type = media_type or _catalogue_media_type(catalog_type, self.params_get('catalog_id', ''), self.params_get('name', ''))
		id_type, media_id = _resolve_media_id(item, media_type)
		catalogue_id = item.get('id', '')
		imdb_for_scrape = _item_imdb_id(item) or (media_id if id_type == 'imdb_id' else '')
		# French Stream peut exposer un ID interne fs: en plus des IDs standards.
		# Si TMDb/IMDb est disponible, on conserve la navigation native alkoFlix et
		# on transporte seulement l'ID fs: jusqu'aux sources. Le fallback meta du
		# catalogue est réservé aux entrées qui n'ont aucun ID exploitable.
		if media_type == 'series' and french_stream.should_use_catalogue_meta_for_series(item, id_type, media_id):
			self._add_fallback_item(item, catalog_type, media_type)
			return
		if id_type and media_id:
			try:
				catalogue_group = self.params_get('catalogue_group', '')
				catalogue_action = 'catalogue_%s' % catalogue_group if catalogue_group else ('catalogue_tvshows' if media_type == 'series' else 'catalogue_movies')
				is_anime_catalogue_item = _fold(catalog_type).startswith('anime') or _is_anime_catalogue({'type': catalog_type, 'id': self.params_get('catalog_id', ''), 'name': self.params_get('name', '')})
				if media_type == 'series':
					from menus.tvshows import TVShows
					builder_params = {'id_type': id_type, 'list': [], 'action': catalogue_action, 'exit_list_params': self.params_get('exit_list_params', ''), 'catalogue_id': catalogue_id}
					if is_anime_catalogue_item:
						builder_params.update({'native_type': 'anime_series', 'fav_type': 'anime_tv', 'parent_fav_type': 'anime_tv', 'anime_context': 'true'})
					builder = TVShows(builder_params)
					# Évite les affiches RPDB 404 sur les catalogues publics : TMDb reste la source d'art principale.
					builder.rpdb_enabled = False
					builder.build_tvshow_content(0, media_id)
				else:
					from menus.movies import Movies
					builder_params = {'id_type': id_type, 'list': [], 'action': catalogue_action, 'exit_list_params': self.params_get('exit_list_params', ''), 'catalogue_id': catalogue_id}
					if is_anime_catalogue_item:
						builder_params.update({'native_type': 'anime_movie', 'fav_type': 'anime_movie', 'anime_context': 'true'})
					builder = Movies(builder_params)
					# Évite les affiches RPDB 404 sur les catalogues publics : TMDb reste la source d'art principale.
					builder.rpdb_enabled = False
					builder.build_movie_content(0, media_id)
				if getattr(builder, 'parental_blocked', False): return
				if builder.items:
					add_items(self.handle, _append_catalogue_context_to_items(builder.items, imdb_for_scrape, catalogue_id, _base_url()))
					return
			except Exception as e:
				logger('catalogues native builder error', e)
		# Fallback : garde l'ancien comportement si TMDb ne trouve rien.
		self._add_fallback_item(item, catalog_type, media_type)

	def _add_fallback_item(self, item, catalog_type, media_type=''):
		label = _safe_title(item)
		catalogue_id = item.get('id', '')
		listitem = make_listitem()
		listitem.setLabel(label)
		year = _year(item)
		media_type = media_type or _catalogue_media_type(catalog_type, self.params_get('catalog_id', ''), self.params_get('name', ''))
		id_type, media_id = _resolve_media_id(item, media_type)
		tmdb_id = media_id if id_type == 'tmdb_id' else ''
		from modules import custom_art
		listitem.setArt(ku.clean_art(custom_art.apply_art(_item_art(item), 'tvshow' if media_type == 'series' else 'movie', tmdb_id)))
		imdb_id = _item_imdb_id(item) or (media_id if id_type == 'imdb_id' else '')
		if media_type == 'series':
			item_type = catalog_type if _fold(catalog_type).startswith('anime') else 'series'
			nav_url = build_url({'mode': 'catalogue.meta', 'item_type': item_type, 'item_id': catalogue_id, 'name': label})
			click_opens_info = False
			try: click_opens_info = ks.media_click_opens_info()
			except: pass
			if click_opens_info and tmdb_id:
				url = _media_click_info_url('tvshow', tmdb_id)
				is_folder = False
			else:
				url = nav_url
				is_folder = True
			cm = _context_menu('tvshow', tmdb_id=tmdb_id, imdb_id=imdb_id, title=label, year=year, catalogue_id=catalogue_id)
		else:
			meta = _custom_meta(item, 'movie')
			if tmdb_id and (not meta.get('tmdb_id') or meta.get('tmdb_id') == '0'):
				meta['tmdb_id'] = tmdb_id
			if imdb_id and not meta.get('imdb_id'):
				meta['imdb_id'] = imdb_id
			params = {'mode': 'play_media', 'media_type': 'movie', 'custom_title': label, 'custom_year': year, 'meta': json.dumps(meta), 'catalogue_base_url': _base_url()}
			if imdb_id: params['imdb_id'] = imdb_id
			if catalogue_id: params['catalogue_id'] = catalogue_id
			if tmdb_id: params['tmdb_id'] = tmdb_id
			elif meta.get('tmdb_id') and meta.get('tmdb_id') != '0': params['tmdb_id'] = meta.get('tmdb_id')
			play_url = build_url(params)
			click_opens_info = False
			try: click_opens_info = ks.media_click_opens_info()
			except: pass
			url = _media_click_info_url('movie', params.get('tmdb_id') or tmdb_id or meta.get('tmdb_id') or '0') if click_opens_info else play_url
			is_folder = False
			cm = _context_menu('movie', tmdb_id=tmdb_id or meta.get('tmdb_id'), imdb_id=imdb_id, title=label, year=year, catalogue_id=catalogue_id)
			try:
				if not click_opens_info: listitem.setProperty('IsPlayable', 'true')
			except: pass
		try:
			if cm: listitem.addContextMenuItems(cm)
		except: pass
		try:
			info = {'title': label, 'plot': item.get('description') or '', 'year': int(year or 0), 'mediatype': 'tvshow' if media_type == 'series' else 'movie'}
			ratings_index = user_ratings.get_active_ratings_index()
			media_key = 'tvshow' if media_type == 'series' else 'movie'
			user_rating = user_ratings.get_user_rating(ratings_index, media_key, tmdb_id=tmdb_id if media_type == 'series' else (tmdb_id or meta.get('tmdb_id')), imdb_id=imdb_id)
			if user_rating: info['userrating'] = user_rating
			ku.set_listitem_video_info(listitem, info)
		except: pass
		add_item(self.handle, url, listitem, is_folder)

	def _add_episode_item(self, show_meta, video):
		show_title = _safe_title(show_meta)
		season = str(video.get('season') or 1)
		episode = str(video.get('episode') or 1)
		ep_title = video.get('title') or 'S%sE%s' % (season, episode)
		label = 'S%sE%s - %s' % (season.zfill(2), episode.zfill(2), ep_title)
		meta = _custom_meta(show_meta, 'episode')
		# Pour les épisodes de catalogues Stremio, l'ID à scraper est idéalement video.id,
		# pas seulement l'ID de la série. C'est ce que Stremio envoie au manifest.
		catalogue_video_id = str(video.get('id') or '').strip()
		catalogue_stream_id = catalogue_video_id or str(show_meta.get('id') or '').strip()
		meta.update({'mediatype': 'episode', 'season': int(season), 'episode': int(episode), 'ep_name': ep_title})
		is_anime_item = False
		try:
			is_anime_item = _is_anime_catalogue(show_meta) or _fold(show_meta.get('type', '')).startswith('anime') or 'anime' in _fold(show_meta.get('genres', ''))
		except:
			is_anime_item = False
		if is_anime_item:
			meta['anime_context'] = True
			meta['parent_fav_type'] = 'anime_tv'
		if catalogue_stream_id:
			meta['catalogue_id'] = catalogue_stream_id
			meta['id'] = catalogue_stream_id
		params = {
			'mode': 'play_media', 'media_type': 'episode', 'tmdb_id': meta.get('tmdb_id') or '0',
			'season': season, 'episode': episode, 'custom_title': show_title, 'custom_season': season,
			'custom_episode': episode, 'meta': json.dumps(meta)
		}
		if is_anime_item:
			params['anime_context'] = 'true'
			params['parent_fav_type'] = 'anime_tv'
		if meta.get('imdb_id'): params['imdb_id'] = meta.get('imdb_id')
		if _base_url(): params['catalogue_base_url'] = _base_url()
		if catalogue_stream_id:
			params['catalogue_id'] = catalogue_stream_id
			if catalogue_video_id: params['catalogue_video_id'] = 'true'
		listitem = make_listitem()
		listitem.setLabel(label)
		from modules import custom_art
		listitem.setArt(ku.clean_art(custom_art.apply_art(_item_art(show_meta), 'tvshow', meta.get('tmdb_id'))))
		try: listitem.setProperty('IsPlayable', 'true')
		except: pass
		try:
			cm = _context_menu('episode', tmdb_id=meta.get('tmdb_id'), imdb_id=meta.get('imdb_id'), tvdb_id=meta.get('tvdb_id'), title=show_title, catalogue_id=catalogue_stream_id)
			if cm: listitem.addContextMenuItems(cm)
		except: pass
		try:
			info = {'title': ep_title, 'tvshowtitle': show_title, 'season': int(season), 'episode': int(episode), 'plot': video.get('overview') or '', 'mediatype': 'episode'}
			ratings_index = user_ratings.get_active_ratings_index()
			user_rating = user_ratings.get_user_rating(ratings_index, 'episode', tmdb_id=meta.get('tmdb_id'), imdb_id=meta.get('imdb_id'), tvdb_id=meta.get('tvdb_id'), season=season, episode=episode)
			if user_rating: info['userrating'] = user_rating
			ku.set_listitem_video_info(listitem, info)
		except: pass
		play_url = build_url(params)
		add_item(self.handle, play_url, listitem, False)

	def _finish(self, name, content='videos', view_type='view.main', menu_kind=''):
		set_category(self.handle, name)
		try: ku.set_sort_method(self.handle, content or '')
		except: pass
		content = ku.set_menu_content(self.handle, menu_kind, content)
		end_directory(self.handle)
		if not menu_kind: set_view_mode(view_type, content)
