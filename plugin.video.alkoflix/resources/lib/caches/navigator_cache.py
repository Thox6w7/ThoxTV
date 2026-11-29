from caches import BaseCache, navigator_db, get_property, set_property, clear_property
import hashlib
import os
import re
import tempfile
import xbmcvfs
from modules import menu_lists as default_menus
from modules.kodi_utils import logger, translate_path

main_menus = default_menus.main_menus
GET_LIST = 'SELECT list_contents FROM navigator WHERE list_name = ? AND list_type = ?'
SET_LIST = 'INSERT OR REPLACE INTO navigator VALUES (?, ?, ?)'
DELETE_LIST = 'DELETE FROM navigator WHERE list_name = ? and list_type = ?'
GET_FOLDERS = 'SELECT list_name, list_contents FROM navigator WHERE list_type = ?'
GET_FOLDER_CONTENTS = 'SELECT list_contents FROM navigator WHERE list_name = ? AND list_type = ?'
REMOVED_ITEMS_TYPE = 'removed_items'
# Les images de dossiers sont des données privées PERMANENTES. La copie binaire
# réside dans navigator.db (déjà sauvegardée/restaurée par alkoFlix). Le fichier
# en profil est une matérialisation portable et recréable sur chaque appareil.
PERSONAL_FOLDER_ART_DIR = 'special://profile/addon_data/plugin.video.alkoflix/personal_folder_icons/'
_PERSONAL_ART_NAME = re.compile(r'^[0-9a-f]{64}\.(?:png|jpg|webp|gif)$')
_PERSONAL_ART_FILE_LIMIT = 4 * 1024 * 1024
_PERSONAL_ART_LIBRARY_LIMIT = 32 * 1024 * 1024


def _personal_art_format(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'): return 'png'
    if data.startswith(b'\xff\xd8\xff'): return 'jpg'
    if len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP': return 'webp'
    if data[:6] in (b'GIF87a', b'GIF89a'): return 'gif'
    raise ValueError('Format non reconnu : utilisez PNG, JPG, WebP ou GIF.')


MENU_KEY_FIELDS = (
	'mode', 'action', 'menu_type', 'native_type', 'family_type', 'documentary_type',
	'provider_id', 'network_id', 'genre_id', 'language_code', 'year',
	'catalogue_section', 'catalogue_folder', 'fav_type', 'saga_type', 'keyword_id'
)
prop_dict = {'default': 'alkoflix_%s_default', 'edited': 'alkoflix_%s_edited', 'shortcut_folder': 'alkoflix_%s_shortcut_folder', 'shortcut_folder_icon': 'alkoflix_%s_shortcut_folder_icon', REMOVED_ITEMS_TYPE: 'alkoflix_%s_removed_items'}

def menu_item_key(item):
	try: item_get = item.get
	except Exception: return tuple('' for _ in MENU_KEY_FIELDS)
	return tuple(str(item_get(field, '') or '') for field in MENU_KEY_FIELDS)

def _normalize_removed_key(key):
	if isinstance(key, dict): return menu_item_key(key)
	if isinstance(key, (tuple, list)):
		key = tuple(str(i or '') for i in key)
		if len(key) < len(MENU_KEY_FIELDS): key = key + tuple('' for _ in range(len(MENU_KEY_FIELDS) - len(key)))
		return key[:len(MENU_KEY_FIELDS)]
	return None

class NavigatorCache(BaseCache):
	db_file = navigator_db

	def get_main_lists(self, list_name):
		default_contents = self.get_memory_cache(list_name, 'default')
		if not default_contents:
			default_contents = self.get_list(list_name, 'default')
			if default_contents is None:
				self.rebuild_database()
				default_contents = self.get_list(list_name, 'default')
				if default_contents is None and list_name in main_menus:
					default_contents = main_menus[list_name]
					self.set_list(list_name, 'default', default_contents)
				if default_contents is None:
					return [], None
			try: edited_contents = self.get_list(list_name, 'edited')
			except: edited_contents = None
		else:
			edited_contents = self.get_memory_cache(list_name, 'edited')
			if edited_contents is None:
				try: edited_contents = self.get_list(list_name, 'edited')
				except: edited_contents = None
				if edited_contents is not None: self.set_memory_cache(list_name, 'edited', edited_contents)
		return default_contents, edited_contents

	def get_list(self, list_name, list_type):
		contents = None
		try: contents = eval(self.dbcur.execute(GET_LIST, (list_name, list_type)).fetchone()[0])
		except: pass
		return contents

	def set_list(self, list_name, list_type, list_contents):
		self.dbcur.execute(SET_LIST, (list_name, list_type, repr(list_contents)))
		self.set_memory_cache(list_name, list_type, list_contents)

	def delete_list(self, list_name, list_type):
		self.dbcur.execute(DELETE_LIST, (list_name, list_type))
		self.delete_memory_cache(list_name, list_type)
		self.dbcur.execute("""VACUUM""")


	def get_removed_keys(self, list_name):
		try: raw = self.get_list(list_name, REMOVED_ITEMS_TYPE) or []
		except Exception: raw = []
		keys = set()
		for key in raw:
			normalized = _normalize_removed_key(key)
			if normalized: keys.add(normalized)
		return keys

	def set_removed_keys(self, list_name, keys):
		try:
			cleaned = sorted(set(_normalize_removed_key(i) for i in (keys or []) if _normalize_removed_key(i)))
			if cleaned: self.set_list(list_name, REMOVED_ITEMS_TYPE, cleaned)
			else:
				try: self.delete_list(list_name, REMOVED_ITEMS_TYPE)
				except Exception: pass
			return True
		except Exception as exc:
			logger('alkoFlix NavigatorCache removed keys set failed', '%s | %s' % (list_name, exc))
			return False

	def mark_removed_items(self, list_name, items):
		keys = self.get_removed_keys(list_name)
		changed = False
		for item in items or []:
			key = _normalize_removed_key(item)
			if key and key not in keys:
				keys.add(key)
				changed = True
		if changed: self.set_removed_keys(list_name, keys)
		return changed

	def mark_restored_items(self, list_name, items):
		keys = self.get_removed_keys(list_name)
		if not keys: return False
		changed = False
		for item in items or []:
			key = _normalize_removed_key(item)
			if key in keys:
				keys.remove(key)
				changed = True
		if changed: self.set_removed_keys(list_name, keys)
		return changed

	def clear_removed_items(self, list_name):
		try:
			self.delete_list(list_name, REMOVED_ITEMS_TYPE)
			return True
		except Exception:
			return False

	def clear_removed_items_by_prefix(self, prefix):
		try:
			prefix = str(prefix or '')
			if not prefix: return 0
			rows = self.dbcur.execute("SELECT list_name FROM navigator WHERE list_type = ? AND list_name LIKE ?", (REMOVED_ITEMS_TYPE, prefix + '%')).fetchall()
			list_names = [str(i[0]) for i in rows or [] if i and i[0]]
			for list_name in list_names:
				try: self.delete_list(list_name, REMOVED_ITEMS_TYPE)
				except Exception: pass
			return len(list_names)
		except Exception as exc:
			logger('alkoFlix NavigatorCache removed keys clear prefix failed', '%s | %s' % (prefix, exc))
			return 0

	def infer_removed_keys(self, default_contents, edited_contents):
		if edited_contents is None: return set()
		try:
			edited_keys = set(menu_item_key(i) for i in (edited_contents or []))
			return set(menu_item_key(i) for i in (default_contents or []) if menu_item_key(i) not in edited_keys)
		except Exception:
			return set()

	def get_memory_cache(self, list_name, list_type):
		try: return eval(get_property(self._get_list_prop(list_type) % list_name))
		except: return None

	def set_memory_cache(self, list_name, list_type, list_contents):
		set_property(self._get_list_prop(list_type) % list_name, repr(list_contents))

	def delete_memory_cache(self, list_name, list_type):
		clear_property(self._get_list_prop(list_type) % list_name)

	def _personal_folder_art_table(self):
		# Table créée à la première sélection ou restauration d'une image : aucun
		# surcoût de démarrage pour les utilisateurs sans image personnelle.
		self.dbcur.execute("""CREATE TABLE IF NOT EXISTS personal_folder_icons (
			filename TEXT PRIMARY KEY NOT NULL,
			image_bytes BLOB NOT NULL
		)""")

	def _materialize_personal_folder_icon(self, filename, data):
		if not _PERSONAL_ART_NAME.fullmatch(filename):
			raise ValueError('Nom d’image personnelle invalide.')
		if not data or len(data) > _PERSONAL_ART_FILE_LIMIT:
			raise ValueError('Image personnelle absente ou trop volumineuse.')
		if hashlib.sha256(data).hexdigest() != filename.split('.')[0]:
			raise ValueError('Image personnelle corrompue.')
		path = translate_path(PERSONAL_FOLDER_ART_DIR + filename)
		directory = os.path.dirname(path)
		os.makedirs(directory, exist_ok=True)
		# Ecriture atomique pour ne jamais laisser une miniature incomplète
		# après une coupure Kodi, y compris sur Android.
		if not os.path.isfile(path):
			fd, temporary = tempfile.mkstemp(prefix='.alkoflix-', dir=directory)
			try:
				with os.fdopen(fd, 'wb') as output:
					output.write(data)
					output.flush()
					os.fsync(output.fileno())
				os.replace(temporary, path)
			finally:
				if os.path.exists(temporary): os.unlink(temporary)
		return PERSONAL_FOLDER_ART_DIR + filename

	def save_personal_folder_icon(self, source):
		"""Copie durable depuis un chemin Kodi local, SMB, USB ou VFS.
		Les images ne sont ni envoyées sur Internet ni relues lors des widgets.
		"""
		reader = xbmcvfs.File(source, 'rb')
		try:
			data = bytes(reader.readBytes(_PERSONAL_ART_FILE_LIMIT + 1))
		finally:
			reader.close()
		if not data:
			raise ValueError('Impossible de lire l’image choisie.')
		if len(data) > _PERSONAL_ART_FILE_LIMIT:
			raise ValueError('Image trop volumineuse (maximum 4 Mo pour préserver les sauvegardes).')
		extension = _personal_art_format(data)
		filename = '%s.%s' % (hashlib.sha256(data).hexdigest(), extension)
		self._personal_folder_art_table()
		already_saved = self.dbcur.execute(
			'SELECT 1 FROM personal_folder_icons WHERE filename = ?', (filename,)
		).fetchone() is not None
		if not already_saved:
			total = self.dbcur.execute('SELECT COALESCE(SUM(LENGTH(image_bytes)), 0) FROM personal_folder_icons').fetchone()[0] or 0
			if total + len(data) > _PERSONAL_ART_LIBRARY_LIMIT:
				raise ValueError('Limite de 32 Mo atteinte pour les images personnelles des dossiers. Choisissez des fichiers plus petits.')
		# Valider la création du fichier avant de déclarer l'image sélectionnable.
		path = self._materialize_personal_folder_icon(filename, data)
		if not already_saved:
			self.dbcur.execute('INSERT INTO personal_folder_icons (filename, image_bytes) VALUES (?, ?)',
				(filename, data))
		return path

	def resolve_personal_folder_icon(self, icon):
		"""Recrée depuis navigator.db la copie disque sur un autre appareil.
		Aucun accès SQLite si le fichier local est déjà présent.
		"""
		value = str(icon or '')
		if not value.startswith(PERSONAL_FOLDER_ART_DIR): return value
		filename = value[len(PERSONAL_FOLDER_ART_DIR):]
		if not _PERSONAL_ART_NAME.fullmatch(filename): return ''
		if os.path.isfile(translate_path(value)): return value
		try:
			self._personal_folder_art_table()
			row = self.dbcur.execute(
				'SELECT image_bytes FROM personal_folder_icons WHERE filename = ?', (filename,)
			).fetchone()
			if row and row[0]: return self._materialize_personal_folder_icon(filename, bytes(row[0]))
		except Exception as exc:
			logger('alkoFlix restore personal folder image', '%s: %s' % (type(exc).__name__, exc))
		return ''

	def get_shortcut_folders(self):
		try:
			folders = self.dbcur.execute(GET_FOLDERS, ('shortcut_folder',)).fetchall()
			folders = sorted([(str(i[0]), i[1]) for i in folders], key=lambda s: s[0].lower())
		except: folders = []
		return folders

	def get_shortcut_folder_contents(self, list_name):
		contents = []
		try: contents = eval(self.dbcur.execute(GET_FOLDER_CONTENTS, (list_name, 'shortcut_folder')).fetchone()[0])
		except: pass
		return contents

	def get_shortcut_folder_icon(self, list_name):
		icon = self.get_list(list_name, 'shortcut_folder_icon')
		if icon in ('', 'None', None): return 'myfolder.png'
		return str(icon)

	def set_shortcut_folder_icon(self, list_name, icon):
		icon = str(icon or '').strip()
		if not icon or icon == 'myfolder.png':
			return self.delete_shortcut_folder_icon(list_name)
		self.set_list(list_name, 'shortcut_folder_icon', icon)

	def delete_shortcut_folder_icon(self, list_name):
		try: self.delete_list(list_name, 'shortcut_folder_icon')
		except: pass

	def currently_used_list(self, list_name):
		default_contents, edited_contents = self.get_main_lists(list_name)
		list_items = edited_contents or default_contents
		return list_items

	def rebuild_database(self):
		for list_name, list_contents in main_menus.items(): self.set_list(list_name, 'default', list_contents)

	def clear_menu_cache(self, rebuild_defaults=True):
		# Nettoie le cache navigateur sans supprimer les menus édités ni les dossiers personnalisés.
		# navigator.db contient aussi des données utilisateur; il ne faut donc pas le supprimer.
		stats = {'success': True, 'default_deleted': 0, 'props_cleared': 0, 'defaults_rebuilt': 0, 'edited_kept': 0, 'shortcut_kept': 0, 'shortcut_icon_kept': 0}
		try:
			rows = self.dbcur.execute("""SELECT list_name, list_type FROM navigator""").fetchall()
		except Exception as exc:
			rows = []
			stats['success'] = False
			logger('alkoFlix NavigatorCache clear rows failed', str(exc))
		known_rows = set((str(i[0]), str(i[1])) for i in rows)
		for list_name in main_menus:
			known_rows.add((list_name, 'default'))
			known_rows.add((list_name, 'edited'))
		for list_name, list_type in known_rows:
			if list_type in prop_dict:
				try:
					self.delete_memory_cache(list_name, list_type)
					stats['props_cleared'] += 1
				except Exception as exc:
					stats['success'] = False
					logger('alkoFlix NavigatorCache clear property failed', '%s/%s | %s' % (list_name, list_type, exc))
		try:
			stats['edited_kept'] = self.dbcur.execute("""SELECT COUNT(*) FROM navigator WHERE list_type = ?""", ('edited',)).fetchone()[0]
		except: pass
		try:
			stats['shortcut_kept'] = self.dbcur.execute("""SELECT COUNT(*) FROM navigator WHERE list_type = ?""", ('shortcut_folder',)).fetchone()[0]
		except: pass
		try:
			stats['shortcut_icon_kept'] = self.dbcur.execute("""SELECT COUNT(*) FROM navigator WHERE list_type = ?""", ('shortcut_folder_icon',)).fetchone()[0]
		except: pass
		try:
			self.dbcur.execute("""DELETE FROM navigator WHERE list_type = ?""", ('default',))
			stats['default_deleted'] = self.dbcur.rowcount if self.dbcur.rowcount not in (None, -1) else 0
		except Exception as exc:
			stats['success'] = False
			logger('alkoFlix NavigatorCache delete defaults failed', str(exc))
		if rebuild_defaults:
			for list_name, list_contents in main_menus.items():
				try:
					self.set_list(list_name, 'default', list_contents)
					stats['defaults_rebuilt'] += 1
				except Exception as exc:
					stats['success'] = False
					logger('alkoFlix NavigatorCache rebuild default failed', '%s | %s' % (list_name, exc))
		logger('alkoFlix NavigatorCache cleared', 'defaults_deleted=%s | defaults_rebuilt=%s | props_cleared=%s | edited_kept=%s | shortcut_kept=%s | shortcut_icon_kept=%s' % (stats['default_deleted'], stats['defaults_rebuilt'], stats['props_cleared'], stats['edited_kept'], stats['shortcut_kept'], stats['shortcut_icon_kept']))
		return stats

	def _get_list_prop(self, list_type):
		return prop_dict[list_type]

navigator_cache = NavigatorCache()

