from datetime import datetime, timedelta
from sqlite3 import DatabaseError
from uuid import uuid4
from caches import BaseCache, maincache_db, get_property, set_property, clear_property
# from modules.kodi_utils import logger

BASE_GET = 'SELECT expires, data FROM maincache WHERE id = ?'
BASE_SET = 'INSERT OR REPLACE INTO maincache (id, data, expires) VALUES (?, ?, ?)'
BASE_DELETE = 'DELETE FROM maincache WHERE id = ?'
LIKE_SELECT = 'SELECT id from maincache where id LIKE %s'
LIKE_DELETE = 'DELETE FROM maincache WHERE id LIKE %s'
DELETE = 'DELETE FROM maincache WHERE id = ?'
ALL_LIST_ADD = ' OR id LIKE '

class MainCache(BaseCache):
	db_file = maincache_db
	memory_index_prop = 'alkoflix_maincache_memory_index'
	memory_max_entries = 64

	def _touch_memory_key(self, string):
		try:
			raw = get_property(self.memory_index_prop)
			keys = eval(raw) if raw else []
			if not isinstance(keys, list): keys = []
			string = str(string)
			if string in keys: keys.remove(string)
			keys.append(string)
			while len(keys) > self.memory_max_entries:
				clear_property(keys.pop(0))
			set_property(self.memory_index_prop, repr(keys))
		except: pass


	def get(self, string):
		result = None
		try:
			current_time = self._get_timestamp(datetime.now())
			result = self.get_memory_cache(string, current_time)
			if result is None:
				self.dbcur.execute(BASE_GET, (string,))
				cache_data = self.dbcur.fetchone()
				if cache_data:
					if cache_data[0] > current_time:
						result = eval(cache_data[1])
						self.set_memory_cache(result, string, cache_data[0])
					else:
						self.delete(string, dbcon=None)
		except: pass
		return result

	def set(self, string, data, expiration=timedelta(days=30)):
		try:
			expires = self._get_timestamp(datetime.now() + expiration)
			self.dbcur.execute(BASE_SET, (string, repr(data), int(expires)))
			self.set_memory_cache(data, string, int(expires))
		except: pass

	def get_memory_cache(self, string, current_time):
		result = None
		try:
			cachedata = get_property(string)
			if cachedata:
				cachedata = eval(cachedata)
				if cachedata[0] > current_time: result = cachedata[1]
		except: pass
		return result

	def set_memory_cache(self, data, string, expires):
		try:
			cachedata = (expires, data)
			cachedata = repr(cachedata)
			set_property(string, cachedata)
			self._touch_memory_key(string)
		except: pass

	def delete(self, string, dbcon=None):
		try:
			self.dbcur.execute(BASE_DELETE, (string,))
			self.delete_memory_cache(string)
		except: pass

	def delete_memory_cache(self, string):
		clear_property(string)

	def _list_revision(self, family):
		# SQLite est partagé par les invocations des menus et des widgets, même après un redémarrage.
		marker = family + '/revision'
		read = 'SELECT data FROM maincache WHERE id = ?'
		row = self.dbcur.execute(read, (marker,)).fetchone()
		if row is None:
			value = str(uuid4().int)
			expires = self._get_timestamp(datetime.now() + timedelta(days=30))
			self.dbcur.execute('INSERT OR IGNORE INTO maincache (id, data, expires) VALUES (?, ?, ?)', (marker, value, expires))
			row = self.dbcur.execute(read, (marker,)).fetchone()
			if row is None: return value
		return row[0]

	def invalidate_list(self, family):
		marker = family + '/revision'
		expires = self._get_timestamp(datetime.now() + timedelta(days=30))
		self.dbcur.execute(BASE_SET, (marker, str(uuid4().int), expires))

	def read_list(self, family, slot, minutes, fetch):
		# Une écriture intervenue pendant la lecture rend aussi caduc un résultat multipage.
		for _ in range(2):
			try: revision = self._list_revision(family)
			except DatabaseError: return fetch()
			key = '%s/%s/%s/%s' % (family, revision, minutes, slot)
			value = self.get(key) if minutes else None
			miss = value is None
			if miss: value = fetch()
			try: current = self._list_revision(family)
			except DatabaseError: return value if miss else fetch()
			if revision != current: continue
			if miss and minutes and value is not None:
				self.set(key, value, expiration=timedelta(minutes=minutes))
			return value
		return None

	def delete_prefix(self, prefix):
		"""Invalidate only a named cache family; never purge other services."""
		try:
			prefix = str(prefix or '')
			if not prefix: return False
			self.dbcur.execute('SELECT id FROM maincache WHERE substr(id, 1, ?) = ?', (len(prefix), prefix))
			keys = [row[0] for row in self.dbcur.fetchall()]
			for key in keys: self.delete(key)
			return True
		except Exception: return False

	def delete_matching(self, prefix, token):
		"""Invalidate one list, regardless of its cached source page/limit."""
		try:
			needle = '_%s_' % str(token or '')
			if not token: return False
			prefix = str(prefix or '')
			self.dbcur.execute('SELECT id FROM maincache WHERE substr(id, 1, ?) = ?', (len(prefix), prefix))
			for (key,) in self.dbcur.fetchall():
				if needle in key or key.endswith('_' + str(token)): self.delete(key)
			return True
		except Exception: return False

	def delete_all_lists(self):
		from modules.meta_lists import media_lists
		from caches.cache_policy import is_persistent_maincache_key
		command = LIKE_SELECT % ALL_LIST_ADD.join(media_lists)
		try:
			self.dbcur.execute(command)
			results = [item for item in self.dbcur.fetchall() if not is_persistent_maincache_key(item[0])]
			self.dbcur.executemany(DELETE, [(str(item[0]),) for item in results])
			for item in results:
				self.delete_memory_cache(str(item[0]))
			return True
		except Exception: return False

def cache_object(function, string, url, json=False, expiration=24):
	maincache = MainCache()
	cache = maincache.get(string)
	if cache: return cache
	if isinstance(url, list): args = tuple(url)
	else: args = (url,)
	if json: result = function(*args).json()
	else: result = function(*args)
	maincache.set(string, result, expiration=timedelta(hours=expiration))
	return result

