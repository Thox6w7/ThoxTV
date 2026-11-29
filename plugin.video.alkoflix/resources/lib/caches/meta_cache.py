from datetime import datetime, timedelta
from modules.regional_language import qc_request
from caches import BaseCache, metacache_db, get_property, set_property, clear_property
# from modules.kodi_utils import logger

all_tables = ('metadata', 'season_metadata', 'function_cache')
movie_show = ('movie', 'tvshow')
id_types = ('tmdb_id', 'imdb_id', 'tvdb_id')
GET_MOVIE_SHOW = 'SELECT meta, expires FROM metadata WHERE db_type = ? AND %s = ?'
GET_SEASON = 'SELECT meta, expires FROM season_metadata WHERE tmdb_id = ?'
GET_FUNCTION = 'SELECT string_id, data, expires FROM function_cache WHERE string_id = ?'
GET_ALL = 'SELECT db_type, tmdb_id FROM metadata'
SET_MOVIE_SHOW = 'INSERT OR REPLACE INTO metadata VALUES (?, ?, ?, ?, ?, ?)'
SET_SEASON = 'INSERT INTO season_metadata VALUES (?, ?, ?)'
SET_FUNCTION = 'INSERT INTO function_cache VALUES (?, ?, ?)'
DELETE_MOVIE_SHOW = 'DELETE FROM metadata WHERE db_type = ? AND %s = ?'
DELETE_SEASON = 'DELETE FROM season_metadata WHERE tmdb_id = ?'
DELETE_SEASONS = 'DELETE FROM season_metadata WHERE tmdb_id LIKE ?'
DELETE_FUNCTION = 'DELETE FROM function_cache WHERE string_id = ?'
DELETE_ALL = 'DELETE FROM %s'
string = str

class MetaCache(BaseCache):
	db_file = metacache_db
	memory_index_prop = 'alkoflix_metacache_memory_index'
	memory_max_entries = 120

	def _media_key(self, media_type):
		# Les widgets QC et ordinaires peuvent demander le même titre en parallèle.
		return media_type + '.qc' if media_type in movie_show and qc_request() else media_type

	def _touch_memory_key(self, prop_string):
		try:
			raw = get_property(self.memory_index_prop)
			keys = eval(raw) if raw else []
			if not isinstance(keys, list): keys = []
			prop_string = str(prop_string)
			if prop_string in keys: keys.remove(prop_string)
			keys.append(prop_string)
			while len(keys) > self.memory_max_entries:
				clear_property(keys.pop(0))
			set_property(self.memory_index_prop, repr(keys))
		except: pass


	def _set_PRAGMAS(self):
		self.dbcur.execute("""PRAGMA synchronous = OFF""")
		self.dbcur.execute("""PRAGMA journal_mode = OFF""")
		self.dbcur.execute("""PRAGMA mmap_size = 268435456""")

	def get(self, media_type, id_type, media_id):
		meta, fanarttv_data = None, None
		try:
			media_id = string(media_id)
			current_time = self._get_timestamp(datetime.now())
			meta = self.get_memory_cache(media_type, id_type, media_id, current_time)
			if meta is None:
				if media_type in movie_show:
					self.dbcur.execute(GET_MOVIE_SHOW % id_type, (self._media_key(media_type), media_id))
				else: self.dbcur.execute(GET_SEASON, (media_id,))
				cache_data = self.dbcur.fetchone()
				if cache_data:
					meta, expiry = eval(cache_data[0]), cache_data[1]
					if expiry < current_time:
						fanarttv_data = self.make_fanart_dict(meta) if isinstance(meta, dict) else None
						self.delete(media_type, id_type, media_id, meta=meta, dbcon=None)
						meta = None
					else: self.set_memory_cache(media_type, id_type, meta, expiry, media_id)
		except: pass
		return fanarttv_data or meta

	def set(self, media_type, id_type, meta, expiration=30, tmdb_id=None):
		try:
			expires = self._get_timestamp(datetime.now() + timedelta(days=expiration))
			if media_type in movie_show:
				media_id, command = string(meta[id_type]), SET_MOVIE_SHOW
				args = self._media_key(media_type), string(meta['tmdb_id']), meta['imdb_id'], string(meta['tvdb_id']), repr(meta)
			else:
				media_id, command = string(tmdb_id), SET_SEASON
				args = media_id, repr(meta)
			self.dbcur.execute(command, (*args, expires))
		except: return None
		self.set_memory_cache(media_type, id_type, meta, expires, media_id)

	def delete(self, media_type, id_type, media_id, meta=None, dbcon=None):
		try:
			media_id = string(media_id)
			if media_type in movie_show:
				self.dbcur.execute(DELETE_MOVIE_SHOW % id_type, (self._media_key(media_type), media_id))
				for item in id_types: self.delete_memory_cache(media_type, item, meta[item])
				if media_type == 'tvshow':
					self.dbcur.execute("DELETE FROM season_metadata WHERE tmdb_id GLOB ?", (str(meta.get('tmdb_id') or media_id)+'_*',))
			else:
				self.dbcur.execute(DELETE_SEASON, (media_id,))
				self.delete_memory_cache(media_type, id_type, media_id)
		except: return

	def get_memory_cache(self, media_type, id_type, media_id, current_time):
		result = None
		try:
			if media_type in movie_show: prop_string = 'alkoflix_%s_%s_%s' % (self._media_key(media_type), id_type, media_id)
			else: prop_string = 'alkoflix_meta_season_%s' % media_id
			cachedata = get_property(prop_string)
			if cachedata:
				cachedata = eval(cachedata)
				if cachedata[0] > current_time: result = cachedata[1]
		except: pass
		return result

	def set_memory_cache(self, media_type, id_type, meta, expires, media_id):
		try:
			media_id = string(media_id)
			if media_type in movie_show: cachedata, prop_string = (expires, meta), 'alkoflix_%s_%s_%s' % (self._media_key(media_type), id_type, string(media_id))
			else: cachedata, prop_string = (expires, meta), 'alkoflix_meta_season_%s' % string(media_id)
			set_property(prop_string, repr(cachedata))
			self._touch_memory_key(prop_string)
		except: pass

	def delete_memory_cache(self, media_type, id_type, media_id):
		try:
			if media_type in movie_show or media_type in ('movie.qc', 'tvshow.qc'): clear_property('alkoflix_%s_%s_%s' % (self._media_key(media_type), id_type, media_id))
			else: clear_property('alkoflix_meta_season_%s' % media_id)
		except: pass

	def get_function(self, prop_string):
		result = None
		try:
			current_time = self._get_timestamp(datetime.now())
			self.dbcur.execute(GET_FUNCTION, (prop_string,))
			cache_data = self.dbcur.fetchone()
			if cache_data and cache_data[2] > current_time: result = eval(cache_data[1])
			else: self.dbcur.execute(DELETE_FUNCTION, (prop_string,))
		except: pass
		return result

	def set_function(self, prop_string, result, expiration=timedelta(days=1)):
		try:
			expires = self._get_timestamp(datetime.now() + expiration)
			self.dbcur.execute(SET_FUNCTION, (prop_string, repr(result), expires))
		except: return

	def delete_all_seasons_memory_cache(self, media_id):
		for item in range(1, 51): clear_property('alkoflix_meta_season_%s_%s' % (string(media_id), string(item)))

	def delete_all(self):
		try:
			self.dbcur.execute(GET_ALL)
			all_entries = self.dbcur.fetchall()
			for i in all_tables: self.dbcur.execute(DELETE_ALL % i)
			# The bounded memory index includes IMDb/TVDb aliases and season-only
			# entries, which the metadata table alone cannot enumerate.
			from ast import literal_eval
			try: memory_keys = literal_eval(get_property(self.memory_index_prop) or '[]')
			except (ValueError, SyntaxError): memory_keys = []
			if isinstance(memory_keys, list):
				for key in memory_keys:
					if str(key).startswith('alkoflix_'): clear_property(key)
			clear_property(self.memory_index_prop)
			for i in all_entries:
				try:
					tmdb_id = string(i[1])
					self.delete_memory_cache(str(i[0]), 'tmdb_id', tmdb_id)
					self.delete_all_seasons_memory_cache(tmdb_id)
				except: pass
			return True
		except Exception: return False

	def make_fanart_dict(self, meta):
		if meta.get('fanart_added', False):
			return {'qc_poster_priority': meta.get('qc_poster_priority', False), 'fanarttv_languages': meta.get('fanarttv_languages', {}), 'fanarttv_any_language': meta.get('fanarttv_any_language', False), 'fanarttv_selection_version': meta.get('fanarttv_selection_version', 0), 'image_language': meta.get('image_language'), 'artwork_selection_version': meta.get('artwork_selection_version'), 'poster2': meta['poster2'], 'poster2_text': meta.get('poster2_text', ''), 'fanart2': meta['fanart2'], 'banner': meta['banner'], 'clearart': meta['clearart'],
					'clearlogo': meta['clearlogo'], 'landscape': meta['landscape'], 'landscape_text': meta.get('landscape_text', ''), 'discart': meta['discart'],
					'season_posters': meta.get('season_posters', {}), 'season_posters_text': meta.get('season_posters_text', {}), 'season_landscapes': meta.get('season_landscapes', {}), 'season_landscapes_text': meta.get('season_landscapes_text', {}), 'fanart_added': True}
		else: return None

def cache_function(function, prop_string, url, expiration=96, json=False):
	metacache = MetaCache()
	data = metacache.get_function(prop_string)
	if data: return data
	if json: result = function(url).json()
	else: result = function(url)
	metacache.set_function(prop_string, result, expiration=timedelta(hours=expiration))
	return result

