# -*- coding: utf-8 -*-
# plugin.video.alkoflix
# resources/lib/service.py

import time
import json
import re
from threading import Thread
from modules import kodi_utils, settings

logger, path_exists, translate_path = kodi_utils.logger, kodi_utils.path_exists, kodi_utils.translate_path
monitor, is_playing, get_visibility = kodi_utils.monitor, kodi_utils.player.isPlaying, kodi_utils.get_visibility
get_property, set_property, clear_property = kodi_utils.get_property, kodi_utils.set_property, kodi_utils.clear_property
get_setting, set_setting, make_settings_dict = kodi_utils.get_setting, kodi_utils.set_setting, kodi_utils.make_settings_dict


def _alkoflix_service_journal(message):
	# Ne conserver que les mises à jour réelles et les anomalies.
	# Une vérification de routine 'not_due' n'est pas un évènement à conserver.
	message = str(message or '')
	if 'skipped=True' in message:
		return
	if 'ok=False' in message or 'result=unknown' in message:
		logger('Service / Sources', 'Vérification ou synchronisation ALKO anormale', level='warning')
	elif 'skipped=False' in message:
		logger('Service / Sources', message, level='info')


_last_sync_warning = {}


def _warn_sync_throttled(service_name, issue='Synchronisation impossible', interval=900):
	# L'API peut être momentanément indisponible. Ne pas répéter le même WARNING
	# à chaque vérification de fond (et ne jamais afficher les tokens / URL).
	now = time.monotonic()
	if now - _last_sync_warning.get(service_name, -interval) < interval:
		return
	_last_sync_warning[service_name] = now
	logger('Service / %s' % service_name, issue, level='warning')


OBSOLETE_PROFILE_SETTING_IDS = (
	# Débrideurs retirés d'alkoFlix. Ces clés peuvent rester dans les profils
	# ayant migré depuis d'anciennes versions, mais elles ne doivent plus être
	# relues ni conservées dans le cache de réglages.
	'pm.token', 'pm.refresh', 'pm.expires', 'pm.account_id', 'pm.username', 'pm.enabled',
	'pm.torrent.enabled', 'pm.hoster.enabled', 'pm.priority', 'provider.pm_cloud',
	'pm_cloud.title_filter', 'check.pm_cloud', 'results.sort_pmcloud_first',
	'store_torrent.premiumize', 'premiumize.enabled', 'premiumize.token',
	'oc.token', 'oc.refresh', 'oc.expires', 'oc.account_id', 'oc.username', 'oc.enabled',
	'oc.torrent.enabled', 'oc.hoster.enabled', 'oc.priority', 'provider.oc_cloud',
	'oc_cloud.title_filter', 'check.oc_cloud', 'results.sort_occloud_first',
	'store_torrent.offcloud', 'offcloud.enabled', 'offcloud.token',
	'ed.token', 'ed.refresh', 'ed.expires', 'ed.account_id', 'ed.username', 'ed.enabled',
	'ed.torrent.enabled', 'ed.hoster.enabled', 'ed.priority', 'provider.ed_cloud',
	'ed_cloud.title_filter', 'check.ed_cloud', 'results.sort_edcloud_first',
	'store_torrent.easydebrid', 'easydebrid.enabled', 'easydebrid.token',
	# Anciennes couleurs/options de mise en évidence retirées de l'interface.
	# Depuis 1.4.30, seul le mode Qualité est conservé.
	'hoster.identify', 'torrent.identify',
	'provider.ad_colour', 'provider.rd_colour', 'provider.tb_colour',
	'provider.comet_colour', 'provider.aiostreams_colour', 'provider.debrid_cloud_colour',
	'provider.folders_colour', 'provider.c411_colour', 'provider.torr9_colour', 'provider.tr4ker_colour', 'provider.draupnirr_colour',
	'provider.hydracker_colour', 'provider.ygg_colour',
	'provider.pm_colour', 'provider.oc_colour', 'provider.ed_colour', 'provider.free_colour',
	'provider.custom_1_colour', 'provider.custom_2_colour',
	'provider.custom_stremio1_colour', 'provider.custom_stremio2_colour',
	# Réglages cachés retirés définitivement de resources/settings.xml en 1.4.42.
	# Le comportement est maintenant forcé directement dans settings.py / service.py.
	'include_year_in_title', 'single_ep_display', 'single_ep_format',
	'use_season_title', 'thumb_fanart', 'highlight.type', 'tmdb.try_full_pages',
	'kodi_menu_cache', 'kodi_menu_cache_removed_1416', 'trakt.sync_refresh_widgets',
	'sort.favorites', 'sort.favorites.order', 'sort.watchlist', 'sort.watchlist.order',
	# Anciens réglages retirés mais encore susceptibles d'être réécrits par le
	# gestionnaire de réglages Kodi tant que l'ancienne fenêtre est ouverte.
	'ext_dialog_highlight', 'int_dialog_highlight', 'provider.external',
	# Webshare a été retiré des sources visibles : l'ancien interrupteur ne doit
	# plus réactiver quoi que ce soit dans les profils ayant testé les WIP.
	'provider.webshare', 'hoster.webshare.url',
	# Hydracker ne fournit plus de torrents compatibles avec alkoFlix.
	# L'interrupteur et la clé sont supprimés des anciens profils et ne doivent plus être relus.
	'provider.hydracker', 'private.hydracker.api_key',
	# YGG a fermé : son ancien interrupteur doit disparaître des profils.
	'provider.ygg',
	# TORR9 a fermé : retirer l’interrupteur, la clé API et les anciennes couleurs.
	'provider.torr9', 'private.torr9.api_key',
	'provider.darki', 'hoster.darki.api_url', 'hoster.darki.api_key',
	'sort.collection', 'sort.collection.order', 'sort.progress', 'sort.watched',
	'results.language_filter', 'results.language_display', 'results.language',
	'results.sort_order', 'results.sort_order_display', 'results.sort_size',
	# v2.1.77 : le Catalogue alkoPaste est natif et n'a plus d'interrupteur.
	'catalogue.alkopaste.enabled'
)

LEGACY_SETTING_RENAMES = {}

OBSOLETE_SETTINGS_CLEANUP_MARKER = 'obsolete_settings_cleanup_piers38_configuration.done'
REMOVED_YGG_SOURCE_MARKER = 'removed_ygg_source_v2113.done'
REMOVED_TORR9_SOURCE_MARKER = 'removed_torr9_source_v2114.done'
DEFAULT_INTEGRATED_SOURCES_MARKER = 'default_integrated_sources_wip11.done'
DEFAULT_RESULT_CONTROLS_MARKER = 'default_result_controls_v1412.done'
SETTINGS_CLEANUP_LAST_VERSION_SETTING = 'settings.cleanup.last_version'


LEGACY_BOOL_SETTING_VALUES = {
	'media.click_action': {'0': 'false', '1': 'true'},
	'info_extra.window': {'0': 'false', '1': 'true'}
}


def _settings_line_value(line):
	match = re.search(r'value=([\"\'])(.*?)\1', line)
	if match: return match.group(2)
	match = re.search(r'>(.*?)</setting>', line)
	return match.group(1) if match else None


def _replace_settings_line_value(line, value):
	if ' value=' in line:
		return re.sub(r'value=([\"\'])(.*?)\1', lambda match: 'value=%s%s%s' % (match.group(1), value, match.group(1)), line, count=1)
	if '</setting>' in line:
		return re.sub(r'>(.*?)</setting>', '>%s</setting>' % value, line, count=1)
	return line



LEGACY_MIGRATION_MARKER_ALIASES = {
	OBSOLETE_SETTINGS_CLEANUP_MARKER: (),
	DEFAULT_INTEGRATED_SOURCES_MARKER: ('default_integrated_sources_wip1.done',)
}


def _legacy_marker_path(marker_name):
	return kodi_utils.get_addoninfo('profile') + marker_name


def _legacy_marker_names(marker_name):
	return (marker_name,) + tuple(LEGACY_MIGRATION_MARKER_ALIASES.get(marker_name, ()))


def _remove_legacy_marker(marker_name):
	for legacy_name in _legacy_marker_names(marker_name):
		try:
			legacy_path = _legacy_marker_path(legacy_name)
			if path_exists(legacy_path): kodi_utils.delete_file(legacy_path)
		except Exception as exc:
			logger('alkoFlix legacy migration marker cleanup skipped', '%s | %s: %s' % (legacy_name, type(exc).__name__, exc))


def _migration_db_connect():
	dbcon = kodi_utils.database_connect(kodi_utils.maincache_db)
	dbcon.execute("""CREATE TABLE IF NOT EXISTS maincache (id text unique, data text, expires integer)""")
	return dbcon


def _migration_key(marker_name):
	return 'migration:%s' % marker_name


def _migration_done(marker_name):
	# Les anciennes versions écrivaient plusieurs fichiers *.done directement dans addon_data.
	# Depuis 1.4.35, l'état des migrations est rangé dans maincache.db pour garder
	# le dossier addon_data propre. Les anciens fichiers sont convertis puis supprimés.
	legacy_paths = [_legacy_marker_path(name) for name in _legacy_marker_names(marker_name)]
	try:
		dbcon = _migration_db_connect()
		dbcur = dbcon.cursor()
		dbcur.execute("""SELECT id FROM maincache WHERE id=?""", (_migration_key(marker_name),))
		if dbcur.fetchone():
			dbcon.close()
			_remove_legacy_marker(marker_name)
			return True
		if any(path_exists(path) for path in legacy_paths):
			dbcur.execute("""INSERT OR REPLACE INTO maincache VALUES (?, ?, ?)""", (_migration_key(marker_name), str(int(time.time())), 0))
			dbcon.commit()
			dbcon.close()
			_remove_legacy_marker(marker_name)
			return True
		dbcon.close()
		return False
	except Exception as exc:
		# Si la base est momentanément verrouillée, on respecte encore l'ancien marqueur
		# pour éviter de réappliquer une migration ponctuelle.
		if any(path_exists(path) for path in legacy_paths): return True
		logger('alkoFlix migration state check skipped', '%s | %s: %s' % (marker_name, type(exc).__name__, exc))
		return False


def _mark_migration_done(marker_name):
	try:
		dbcon = _migration_db_connect()
		dbcon.execute("""INSERT OR REPLACE INTO maincache VALUES (?, ?, ?)""", (_migration_key(marker_name), str(int(time.time())), 0))
		dbcon.commit()
		dbcon.close()
		_remove_legacy_marker(marker_name)
	except Exception as exc:
		# Ne plus recréer de fichiers *.done dans addon_data : si maincache.db
		# est temporairement indisponible, la migration pourra simplement être
		# retentée au prochain démarrage. C'est plus propre et sans impact sur
		# les comptes, favoris ou sources utilisateur.
		logger('alkoFlix migration state write skipped', '%s | %s: %s' % (marker_name, type(exc).__name__, exc))


def _mark_obsolete_settings_cleanup_done():
	_mark_migration_done(OBSOLETE_SETTINGS_CLEANUP_MARKER)


def _mark_simple_migration_done(marker_name):
	_mark_migration_done(marker_name)


def removeRetiredYggSourceSettings(profile_xml=None):
	# v2.1.13 : l’ancienne source intégrée YGG est retirée définitivement.
	# On la désactive d’abord dans le cache Kodi, puis on supprime sa ligne du
	# profil. Le moteur de sources la bloque également, ce qui couvre les mises à
	# jour atypiques où un ancien fichier ygg.py serait resté sur le disque.
	if _migration_done(REMOVED_YGG_SOURCE_MARKER): return
	profile_xml = profile_xml or (kodi_utils.get_addoninfo('profile') + 'settings.xml')
	removed = []
	try:
		try:
			set_setting('provider.ygg', 'false')
		except Exception:
			pass
		if path_exists(profile_xml):
			import xml.etree.ElementTree as ET
			with kodi_utils.open_file(profile_xml, 'r') as file_obj:
				text = file_obj.read()
			if isinstance(text, bytes): text = text.decode('utf-8', 'ignore')
			if str(text or '').strip():
				root = ET.fromstring(text)
				for item in list(root.findall('setting')):
					if item.get('id') in ('provider.ygg', 'provider.ygg_colour'):
						removed.append(item.get('id'))
						root.remove(item)
				if removed:
					updated_xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n%s' % ET.tostring(root, encoding='unicode')
					with kodi_utils.open_file(profile_xml, 'w') as file_obj:
						file_obj.write(updated_xml)
		clear_property('alkoflix_settings')
		_mark_simple_migration_done(REMOVED_YGG_SOURCE_MARKER)
		logger('alkoFlix retired YGG source cleanup', 'removed=%s' % (', '.join(removed) if removed else 'runtime setting disabled'))
	except Exception as exc:
		# Aucun marqueur n’est écrit en cas d’échec : le nettoyage sera retenté au
		# prochain démarrage, tandis que le blocage moteur reste déjà actif.
		logger('alkoFlix retired YGG source cleanup failed', '%s: %s' % (type(exc).__name__, exc))


def removeRetiredTorr9SourceSettings(profile_xml=None):
	# v2.1.14 : TORR9 est retiré définitivement après la fermeture du site.
	# On coupe d’abord la source dans le cache Kodi, puis on supprime aussi sa
	# clé API du profil. Le blocage moteur couvre en parallèle les mises à jour
	# atypiques où un ancien fichier torr9.py serait resté sur le disque.
	if _migration_done(REMOVED_TORR9_SOURCE_MARKER): return
	profile_xml = profile_xml or (kodi_utils.get_addoninfo('profile') + 'settings.xml')
	removed = []
	try:
		try:
			set_setting('provider.torr9', 'false')
		except Exception:
			pass
		if path_exists(profile_xml):
			import xml.etree.ElementTree as ET
			with kodi_utils.open_file(profile_xml, 'r') as file_obj:
				text = file_obj.read()
			if isinstance(text, bytes): text = text.decode('utf-8', 'ignore')
			if str(text or '').strip():
				root = ET.fromstring(text)
				for item in list(root.findall('setting')):
					if item.get('id') in ('provider.torr9', 'private.torr9.api_key', 'provider.torr9_colour'):
						removed.append(item.get('id'))
						root.remove(item)
				if removed:
					updated_xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n%s' % ET.tostring(root, encoding='unicode')
					with kodi_utils.open_file(profile_xml, 'w') as file_obj:
						file_obj.write(updated_xml)
		clear_property('alkoflix_settings')
		_mark_simple_migration_done(REMOVED_TORR9_SOURCE_MARKER)
		logger('alkoFlix retired TORR9 source cleanup', 'removed=%s' % (', '.join(removed) if removed else 'runtime setting disabled'))
	except Exception as exc:
		# Sans marqueur en cas d’échec : le nettoyage sera retenté au démarrage
		# suivant, tandis que le moteur refuse déjà de charger TORR9.
		logger('alkoFlix retired TORR9 source cleanup failed', '%s: %s' % (type(exc).__name__, exc))


def normalizeDefaultIntegratedSources(profile_xml=None):
	# Sécurité 1.5.7-hosters-wip7 : les valeurs par défaut existent déjà dans
	# resources/settings.xml. On ne réécrit plus les interrupteurs de sources au
	# démarrage, sinon un OFF choisi par l'utilisateur peut redevenir ON.
	if _migration_done(DEFAULT_INTEGRATED_SOURCES_MARKER): return
	try:
		logger('alkoFlix integrated source defaults', 'skipped - user settings preserved')
	except Exception:
		pass
	_mark_simple_migration_done(DEFAULT_INTEGRATED_SOURCES_MARKER)


def normalizeDefaultResultControls(profile_xml=None):
	# Sécurité 1.5.7-hosters-wip7 : ne plus forcer les contrôles de résultats
	# au démarrage. Les defaults restent dans settings.xml; les choix existants
	# de l'utilisateur doivent rester intouchables.
	if _migration_done(DEFAULT_RESULT_CONTROLS_MARKER): return
	try:
		logger('alkoFlix result controls defaults', 'skipped - user settings preserved')
	except Exception:
		pass
	_mark_simple_migration_done(DEFAULT_RESULT_CONTROLS_MARKER)



def _personal_sort_index_from_key(sort_key):
	mapping = {
		'title_asc': '0', 'title_desc': '1',
		'date_desc': '2', 'date_asc': '3',
		'added_desc': '4', 'added_asc': '5', 'random': '6'
	}
	return mapping.get(str(sort_key or '').strip(), '4')

def _legacy_default_sort_key(setting_id, sort_value, order_value):
	try: sort_value = int(str(sort_value or '').strip())
	except: sort_value = 2 if setting_id == 'favorites' else 1
	try: order_value_int = int(str(order_value or '').strip())
	except: order_value_int = 1 if setting_id == 'favorites' else 0
	# Ancien menu Favoris : 0 = titre, 1 = date de sortie, 2 = date d'ajout.
	# Anciens tris Watchlist : 0 = titre, 1 = date d'ajout, 2 = date de sortie.
	if setting_id == 'favorites':
		base = {0: 'title', 1: 'date', 2: 'added'}.get(sort_value, 'added')
		desc = order_value_int == 1
	else:
		base = {0: 'title', 1: 'added', 2: 'date'}.get(sort_value, 'added')
		# Sur les anciens tris globaux, 0 = décroissant, 1 = croissant.
		desc = order_value_int == 0
	if base == 'title': return 'title_desc' if desc else 'title_asc'
	if base == 'date': return 'date_desc' if desc else 'date_asc'
	return 'added_desc' if desc else 'added_asc'

def normalizeDefaultPersonalSortSettings(profile_xml=None):
	# v1.4.32 : les watchlists et favoris ont maintenant leur propre tri par défaut
	# dans Affichage & Navigation. On migre les anciens réglages lorsqu'ils existent,
	# sans écraser les nouveaux choix déjà présents dans le profil Kodi.
	profile_xml = profile_xml or (kodi_utils.get_addoninfo('profile') + 'settings.xml')
	if not path_exists(profile_xml): return
	try:
		file_obj = kodi_utils.open_file(profile_xml, 'r')
		text = file_obj.read()
		file_obj.close()
		if isinstance(text, bytes): text = text.decode('utf-8', 'ignore')
		if not str(text or '').strip(): return
		import xml.etree.ElementTree as ET
		root = ET.fromstring(text)
		values = {item.get('id'): _get_xml_setting_value(item) for item in root.findall('setting') if item.get('id')}
	except Exception as exc:
		return logger('alkoFlix personal default sort migration skipped', '%s: %s' % (type(exc).__name__, exc))
	changed = []
	try:
		if 'default_sort.watchlist' not in values and 'sort.watchlist' in values:
			sort_key = _legacy_default_sort_key('watchlist', values.get('sort.watchlist'), values.get('sort.watchlist.order'))
			set_setting('default_sort.watchlist', _personal_sort_index_from_key(sort_key))
			changed.append('watchlist=%s' % sort_key)
		if 'default_sort.favorites' not in values and 'sort.favorites' in values:
			sort_key = _legacy_default_sort_key('favorites', values.get('sort.favorites'), values.get('sort.favorites.order'))
			set_setting('default_sort.favorites', _personal_sort_index_from_key(sort_key))
			changed.append('favorites=%s' % sort_key)
		for setting_id, fallback in (('default_sort.watchlist', '4'), ('default_sort.favorites', '4')):
			try: selected = int(get_setting(setting_id, fallback))
			except: selected = int(fallback)
			if selected < 0 or selected > 6:
				set_setting(setting_id, fallback)
				changed.append('%s=%s' % (setting_id, fallback))
	except Exception as exc:
		logger('alkoFlix personal default sort migration failed', '%s: %s' % (type(exc).__name__, exc))
	if changed:
		try: clear_property('alkoflix_settings')
		except: pass
		logger('alkoFlix personal default sort migration', ', '.join(changed))

def normalizeDisplayNavigationDefaults():
	# v1.4.42 : les anciens réglages cachés retirés de settings.xml ne sont
	# plus recréés au démarrage. Les fonctions settings.py imposent déjà les
	# valeurs sûres. Ici on ne garde que la normalisation des réglages visibles.
	changed = []
	try:
		current_limit = int(get_setting('page_limit', '20'))
	except:
		current_limit = 20
	if current_limit < 1 or current_limit > 100:
		try:
			safe_limit = '20' if current_limit < 1 else '100'
			set_setting('page_limit', safe_limit)
			changed.append('page_limit=%s' % safe_limit)
		except Exception as exc:
			logger('alkoFlix page limit default skipped', str(exc))
	if changed:
		try: clear_property('alkoflix_settings')
		except: pass
		logger('alkoFlix display/navigation defaults', ', '.join(changed))

def _get_xml_setting_value(item):
	return (item.get('value') if item.get('value') is not None else (item.text or ''))


def _set_xml_setting_value(item, value):
	value = str(value or '')
	# Kodi écrit généralement les réglages en attribut value avec les formats récents.
	# Si un ancien profil utilise du texte, l'attribut reste quand même accepté et évite
	# d'insérer un contenu textuel dans un noeud auto-fermant.
	item.set('value', value)
	item.text = None


def normalizeObsoleteProfileSettings(profile_xml=None, marker_path=None):
	# Migration ponctuelle : les anciennes clés de profil sont nettoyées une seule fois.
	# Après succès, un état de migration en base évite de relire settings.xml
	# à chaque démarrage. Le paramètre marker_path reste accepté pour compatibilité
	# avec d'anciens appels, mais les marqueurs visibles *.done ne sont plus créés.
	if _migration_done(OBSOLETE_SETTINGS_CLEANUP_MARKER): return
	profile_xml = profile_xml or (kodi_utils.get_addoninfo('profile') + 'settings.xml')
	if not path_exists(profile_xml):
		_mark_obsolete_settings_cleanup_done()
		logger('alkoFlix obsolete settings cleanup', 'done - no profile settings file')
		return
	try:
		file_obj = kodi_utils.open_file(profile_xml, 'r')
		text = file_obj.read()
		file_obj.close()
		if isinstance(text, bytes): text = text.decode('utf-8', 'ignore')
		if not str(text or '').strip():
			_mark_obsolete_settings_cleanup_done()
			logger('alkoFlix obsolete settings cleanup', 'done - empty profile settings file')
			return
		import xml.etree.ElementTree as ET
		root = ET.fromstring(text)
	except Exception as exc:
		return logger('alkoFlix obsolete settings cleanup skipped', '%s: %s' % (type(exc).__name__, exc))
	removed, migrated = [], []
	try:
		current_values = {item.get('id'): _get_xml_setting_value(item) for item in root.findall('setting') if item.get('id')}
		# Avant de supprimer les anciens tris cachés, on récupère leur valeur
		# dans les nouveaux réglages visibles. Sinon un ancien profil pourrait
		# perdre son tri par défaut lors du nettoyage automatique.
		for legacy_group in ('watchlist', 'favorites'):
			new_id = 'default_sort.%s' % legacy_group
			old_id = 'sort.%s' % legacy_group
			if new_id not in current_values and old_id in current_values:
				sort_key = _legacy_default_sort_key(legacy_group, current_values.get(old_id), current_values.get('%s.order' % old_id))
				target = next((item for item in root.findall('setting') if item.get('id') == new_id), None)
				if target is None:
					target = ET.SubElement(root, 'setting', {'id': new_id})
				_set_xml_setting_value(target, _personal_sort_index_from_key(sort_key))
				current_values[new_id] = _personal_sort_index_from_key(sort_key)
				migrated.append('%s->%s' % (old_id, new_id))
		for old_id, new_id in LEGACY_SETTING_RENAMES.items():
			old_value = str(current_values.get(old_id, '') or '').strip()
			if old_value and not str(current_values.get(new_id, '') or '').strip():
				target = next((item for item in root.findall('setting') if item.get('id') == new_id), None)
				if target is None:
					target = ET.SubElement(root, 'setting', {'id': new_id})
				_set_xml_setting_value(target, old_value)
				migrated.append('%s->%s' % (old_id, new_id))
		from modules.settings_compat import is_retired_setting
		for item in list(root.findall('setting')):
			setting_id = item.get('id')
			if setting_id in OBSOLETE_PROFILE_SETTING_IDS or is_retired_setting(setting_id):
				root.remove(item)
				removed.append(setting_id)
		if removed or migrated:
			updated_xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n%s' % ET.tostring(root, encoding='unicode')
			file_obj = kodi_utils.open_file(profile_xml, 'w')
			file_obj.write(updated_xml)
			file_obj.close()
			if migrated: logger('alkoFlix obsolete settings migrated', ', '.join(migrated))
			if removed: logger('alkoFlix obsolete settings cleanup', 'removed=%s | %s' % (len(removed), ', '.join(removed)))
		else:
			logger('alkoFlix obsolete settings cleanup', 'done - nothing to clean')
		_mark_obsolete_settings_cleanup_done()
	except Exception as exc:
		logger('alkoFlix obsolete settings cleanup failed', '%s: %s' % (type(exc).__name__, exc))

def normalizeLegacyBoolSettings(profile_xml=None):
	# Compatibilité WIP : certains réglages étaient auparavant des sélecteurs 0/1.
	# Maintenant qu'ils sont des booléens Kodi, il faut convertir les anciennes valeurs
	# directement dans settings.xml, sinon Kodi refuse de les charger correctement.
	profile_xml = profile_xml or (kodi_utils.get_addoninfo('profile') + 'settings.xml')
	if not path_exists(profile_xml): return
	try:
		file_obj = kodi_utils.open_file(profile_xml, 'r')
		text = file_obj.read()
		file_obj.close()
		if isinstance(text, bytes): text = text.decode('utf-8', 'ignore')
	except Exception as exc:
		return logger('alkoFlix settings legacy bool normalize skipped', '%s: %s' % (type(exc).__name__, exc))
	changed = 0
	new_lines = []
	for line in str(text or '').splitlines(True):
		match = re.search(r'id=[\"\']([^\"\']+)[\"\']', line)
		setting_id = match.group(1) if match else ''
		mapping = LEGACY_BOOL_SETTING_VALUES.get(setting_id)
		if mapping:
			value = _settings_line_value(line)
			new_value = mapping.get(str(value or '').strip())
			if new_value is not None:
				updated = _replace_settings_line_value(line, new_value)
				if updated != line:
					line = updated
					changed += 1
		new_lines.append(line)
	if not changed: return
	try:
		file_obj = kodi_utils.open_file(profile_xml, 'w')
		file_obj.write(''.join(new_lines))
		file_obj.close()
		for setting_id, mapping in LEGACY_BOOL_SETTING_VALUES.items():
			for old_value, new_value in mapping.items():
				if get_setting(setting_id, '') == old_value:
					set_setting(setting_id, new_value)
		logger('alkoFlix settings legacy bool normalize', 'converted=%s' % changed)
	except Exception as exc:
		logger('alkoFlix settings legacy bool normalize failed', '%s: %s' % (type(exc).__name__, exc))




def automaticSettingsCleanupAfterUpdate(profile_xml=None, force=False):
	# Nettoyage silencieux à chaque changement de version : Kodi conserve les
	# anciennes lignes dans userdata/addon_data/.../settings.xml. On retire ici
	# seulement les réglages qui ne sont plus déclarés dans resources/settings.xml
	# ou qui sont explicitement connus comme obsolètes. Les comptes, favoris,
	# sources, PIN et sauvegardes restent intouchés tant que leurs réglages sont
	# encore actifs dans resources/settings.xml.
	current_version = str(kodi_utils.get_addoninfo('version') or '').strip()
	if not current_version: return
	try:
		last_cleaned = str(get_setting(SETTINGS_CLEANUP_LAST_VERSION_SETTING, '') or '').strip()
	except Exception:
		last_cleaned = ''
	if not force and last_cleaned == current_version: return
	profile_xml = profile_xml or (kodi_utils.get_addoninfo('profile') + 'settings.xml')
	if not path_exists(profile_xml):
		try: set_setting(SETTINGS_CLEANUP_LAST_VERSION_SETTING, current_version)
		except Exception: pass
		return
	try:
		import xml.etree.ElementTree as ET
		default_xml = 'special://home/addons/plugin.video.alkoflix/resources/settings.xml'
		with kodi_utils.open_file(default_xml, 'r') as xml_file:
			default_text = xml_file.read()
		if isinstance(default_text, bytes): default_text = default_text.decode('utf-8', 'ignore')
		active_root = ET.fromstring(default_text)
		active_settings = {item.get('id') for item in active_root.iter('setting') if item.get('id')}

		with kodi_utils.open_file(profile_xml, 'r') as xml_file:
			profile_text = xml_file.read()
		if isinstance(profile_text, bytes): profile_text = profile_text.decode('utf-8', 'ignore')
		if not str(profile_text or '').strip():
			set_setting(SETTINGS_CLEANUP_LAST_VERSION_SETTING, current_version)
			return
		root = ET.fromstring(profile_text)
		removed = []
		for item in list(root.findall('setting')):
			setting_id = item.get('id')
			if not setting_id: continue
			if setting_id not in active_settings or setting_id in OBSOLETE_PROFILE_SETTING_IDS:
				root.remove(item)
				removed.append(setting_id)
		if removed:
			updated_xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n%s' % ET.tostring(root, encoding='unicode')
			with kodi_utils.open_file(profile_xml, 'w') as xml_file:
				xml_file.write(updated_xml)
			clear_property('alkoflix_settings')
			logger('alkoFlix settings cleanup after update/restore', 'version=%s removed=%s | %s' % (current_version, len(removed), ', '.join(removed[:80])))
		else:
			logger('alkoFlix settings cleanup after update/restore', 'version=%s nothing to clean' % current_version)

		# v2.0.80 : Trakt a changé les endpoints watched le 30 juin 2026.
		# On force une seule reconstruction complète des indicateurs watched/progress
		# après la mise à jour afin de réparer les statuts épisode perdus localement.
		try:
			if current_version == '2.0.80' and last_cleaned != current_version and _trakt_account_active():
				from caches.trakt_cache import clear_all_trakt_cache_data
				clear_all_trakt_cache_data(refresh=True, reason='trakt_watched_progress_api_2080', clear_indicators=True)
				logger('alkoFlix Trakt watched rebuild', 'scheduled after update | version=%s' % current_version)
		except Exception as rebuild_exc:
			logger('alkoFlix Trakt watched rebuild skipped', '%s: %s' % (type(rebuild_exc).__name__, rebuild_exc))

		set_setting(SETTINGS_CLEANUP_LAST_VERSION_SETTING, current_version)
		clear_property('alkoflix_settings')
		make_settings_dict()
	except Exception as exc:
		logger('alkoFlix settings cleanup after update/restore failed', '%s: %s' % (type(exc).__name__, exc))

def normalizeDebridAccountFlags():
	# Les débrideurs connectés doivent toujours rester actifs.
	# Les interrupteurs correspondants servent uniquement d'information visuelle dans les réglages.
	changed = []
	for prefix, token_id in (('ad', 'ad.token'), ('rd', 'rd.token'), ('tb', 'tb.token')):
		try:
			if not get_setting(token_id, ''): continue
			for setting_id in ('%s.enabled' % prefix, '%s.torrent.enabled' % prefix):
				if get_setting(setting_id, 'true') != 'true':
					set_setting(setting_id, 'true')
					changed.append(setting_id)
		except Exception as exc:
			logger('alkoFlix debrid settings normalize skipped', '%s: %s' % (prefix, exc))
	if changed: logger('alkoFlix debrid settings normalize', ', '.join(changed))

def normalizeDefaultWatchedProvider():
	# Respecter le choix explicite Local, meme sur les anciens profils ou le
	# marqueur watched.local_selected ne pouvait pas etre enregistre par Kodi.
	# Si le profil ne precise pas de fournisseur, conserver le defaut Trakt
	# lors de la connexion d'un compte (comportement historique).
	try:
		current = str(get_setting('watched_indicators', '0') or '0').strip()
		local_selected = get_setting('watched.local_selected', 'false') == 'true'
		if current == '0' and not local_selected:
			try:
				import xml.etree.ElementTree as ET
				profile_xml = kodi_utils.get_addoninfo('profile') + 'settings.xml'
				if path_exists(profile_xml):
					with kodi_utils.open_file(profile_xml, 'r') as xml_file:
						profile_text = xml_file.read()
					if isinstance(profile_text, bytes): profile_text = profile_text.decode('utf-8', 'ignore')
					profile_root = ET.fromstring(profile_text)
					settings_in_profile = {
						item.get('id'): (item.get('value') if item.get('value') is not None else (item.text or ''))
						for item in profile_root.iter('setting') if item.get('id')
					}
					if ('watched.local_selected' not in settings_in_profile
							and str(settings_in_profile.get('watched_indicators', '')).strip() == '0'):
						set_setting('watched.local_selected', 'true')
						local_selected = True
						logger('alkoFlix watched provider default', 'Existing Local selection preserved')
			except Exception as exc:
				logger('alkoFlix watched Local migration skipped', '%s: %s' % (type(exc).__name__, exc))
		trakt_connected = bool(str(get_setting('trakt.token', '') or '').strip() or str(get_setting('trakt_user', '') or '').strip())
		if trakt_connected and current in ('', '0') and not local_selected:
			set_setting('watched_indicators', '1')
			logger('alkoFlix watched provider default', 'Trakt selected automatically')
	except Exception as exc:
		logger('alkoFlix watched provider default skipped', str(exc))

def initializeDatabases():
	from modules.cache import check_databases
	logger('alkoFlix', 'InitializeDatabases Service Starting')
	check_databases()
	return logger('alkoFlix', 'InitializeDatabases Service Finished')


def normalizeCertificationDefaults():
	# Anciennes WIP utilisaient États-Unis/MPAA comme valeur par défaut.
	# Pour alkoFlix FR, le reset de l’onglet Métadonnées doit revenir sur France.
	try:
		country = (get_setting('certification.country', '') or '').strip().upper()
		display = get_setting('certification.country_display', '') or ''
		rating = get_setting('parental.rating', '') or ''
		old_default_display = display in ('', 'États-Unis (MPAA)', 'United States (MPAA)')
		if country in ('', '0', 'US') and old_default_display:
			set_setting('certification.country', 'FR')
			set_setting('certification.country_display', 'France')
			if rating in ('', 'PG-13', 'PG', 'R', 'NC-17', 'G'):
				set_setting('parental.rating', '12')
				set_setting('parental.rating_display', '12')
	except Exception as e:
		logger('alkoFlix certification defaults normalize skipped', str(e))

def normalizeSingleDeviceFavouritesSettings(refresh=True):
	# Par défaut, les favoris ne sont pas synchronisés avec alkoPastes.
	# Les options réseau sont permises seulement si l'utilisateur indique avoir
	# d'autres appareils à synchroniser.
	try:
		multi_device = str(get_setting('alkopastes.favourites_multi_device', 'false')).strip().lower() == 'true'
		legacy_single_device = str(get_setting('alkopastes.favourites_single_device', 'false')).strip().lower() == 'true'
		if multi_device and not legacy_single_device: return False
		changed = []
		if legacy_single_device:
			set_setting('alkopastes.favourites_single_device', 'false')
			changed.append('alkopastes.favourites_single_device')
		if not multi_device:
			for setting_id in ('alkopastes.favourites_sync_enabled', 'alkopastes.favourites_auto_restore_enabled', 'alkopastes.favourites_sync_pending'):
				if str(get_setting(setting_id, 'false')).strip().lower() == 'true':
					set_setting(setting_id, 'false')
					changed.append(setting_id)
			if get_setting('alkopastes.favourites_sync_pending_at', '0') not in ('', '0'):
				set_setting('alkopastes.favourites_sync_pending_at', '0')
				changed.append('alkopastes.favourites_sync_pending_at')
		if changed:
			logger('alkoPastes favourites multi-device normalize', ', '.join(changed))
			if refresh: _rebuild_settings_cache(50)
		return bool(changed)
	except Exception as e:
		logger('alkoPastes favourites multi-device normalize skipped', str(e))
	return False

def _rebuild_settings_cache(delay=0):
	# Ne vide plus le cache avant d'avoir relu un settings.xml valide.
	# Si Kodi émet onSettingsChanged pendant une écriture incomplète du fichier,
	# on garde les anciens réglages au lieu de retomber sur les valeurs par défaut.
	try:
		if delay: kodi_utils.sleep(int(delay))
	except Exception: pass
	try:
		settings_dict = make_settings_dict()
		if settings_dict is None:
			logger('alkoFlix settings cache rebuild skipped', 'settings.xml unreadable; keeping previous cache')
		return settings_dict
	except Exception as exc:
		logger('alkoFlix settings cache rebuild failed', str(exc))
	return None


def _set_setting_if_changed(setting_id, value):
	try:
		value = str(value)
		if str(get_setting(setting_id, '')) == value: return False
		set_setting(setting_id, value)
		return True
	except Exception as exc:
		logger('alkoFlix setting update failed', '%s | %s' % (setting_id, exc))
		return False


def checkSettingsFile():
	logger('alkoFlix', 'CheckSettingsFile Service Starting')
	# On vide le cache une seule fois, puis on reconstruit le dictionnaire après
	# les normalisations. Cela évite deux reconstructions coûteuses au démarrage.
	clear_property('alkoflix_settings')
	profile_dir = kodi_utils.get_addoninfo('profile')
	profile_xml = profile_dir + 'settings.xml'
	if not path_exists(profile_xml):
		kodi_utils.make_directorys(profile_dir)
		kodi_utils.sleep(500)
	# Importer les autorisations avant toute écriture des préférences de Kodi.
	profile_settings = make_settings_dict() or {}
	try:
		from modules.video_filters import migrate
		migrate(get_setting, set_setting)
	except Exception as exc: logger('alkoFlix migration filtres vidéo', str(exc))
	normalizeLegacyBoolSettings(profile_xml)
	normalizeObsoleteProfileSettings(profile_xml)
	removeRetiredYggSourceSettings(profile_xml)
	removeRetiredTorr9SourceSettings(profile_xml)
	normalizeDefaultIntegratedSources(profile_xml)
	normalizeDefaultResultControls(profile_xml)
	normalizeDisplayNavigationDefaults()
	normalizeDefaultPersonalSortSettings(profile_xml)
	automaticSettingsCleanupAfterUpdate(profile_xml)
	normalizeDebridAccountFlags()
	normalizeDefaultWatchedProvider()
	normalizeCertificationDefaults()
	normalizeSingleDeviceFavouritesSettings(refresh=False)
	# Les anciens réglages kodi_menu_cache / trakt.sync_refresh_widgets sont retirés
	# de settings.xml en 1.4.42. Le comportement reste forcé en dur plus bas et
	# dans settings.py, sans recréer de clés cachées dans le profil utilisateur.
	try: settings.normalize_results_xml_style_display()
	except Exception as e: logger('alkoFlix results selector display normalize skipped', str(e))
	try:
		from modules.alkopastes_userdata_backup import normalize_alkoflix_userdata_role
		normalize_alkoflix_userdata_role(refresh=False)
	except Exception as e: logger('alkoPastes userdata role normalize startup skipped', str(e))
	try:
		from modules import parental_control
		parental_control.lock_settings()
	except Exception as e: logger('alkoFlix parental lock startup skipped', str(e))
	# Certains profils antérieurs conservent un nom de langue ou l’ancien index Wyzie.
	legacy_subtitle_language = profile_settings.get('subtitles.language')
	if legacy_subtitle_language not in (None, '', '0', '1'):
		set_setting('subtitles.language', legacy_subtitle_language)
	make_settings_dict()
	set_property('alkoflix_kodi_menu_cache', 'false')
	set_property('alkoflix_rli_fix', get_setting('rli_fix'))
	try: handleFavouritesSourceChange('', get_setting('root.favourites.source', '0'))
	except Exception as e: logger('alkoFlix favourites startup sync skipped', str(e))
	return logger('alkoFlix', 'CheckSettingsFile Service Finished')

def handleWatchedProviderChange(previous_provider='', current_provider=''):
	"""Transfère automatiquement le fournisseur externe vers Local lors d'un basculement manuel.

	Les déconnexions Trakt/MDBList font déjà leur copie avant de supprimer le compte ;
	on ne recommence donc ici que si le compte externe est encore connecté.
	"""
	try:
		previous_provider = int(previous_provider or 0)
		current_provider = int(current_provider or 0)
	except: return
	try:
		if current_provider == 0 and previous_provider != 0:
			set_setting('watched.local_selected', 'true')
		elif current_provider in (1, 2) and previous_provider != current_provider:
			set_setting('watched.local_selected', 'false')
	except Exception: pass
	if previous_provider not in (1, 2) or current_provider != 0: return
	try:
		if previous_provider == 1:
			connected = bool(get_setting('trakt_user', '') or get_setting('trakt.token', ''))
			name = 'Trakt'
		else:
			connected = bool(get_setting('mdblist_user', '') or get_setting('mdblist.access_token', '') or get_setting('mdblist.token', ''))
			name = 'MDBList'
		if not connected: return
		from caches.watched_cache import sync_watched_provider_to_local
		result = sync_watched_provider_to_local(previous_provider, reconcile=True, refresh_provider=True)
		if result.get('success'):
			logger('alkoFlix watched provider switch', '%s -> Local | watched=%s | progress=%s | watchlist=%s' % (name, result.get('watched', 0), result.get('progress', 0), result.get('watchlist', 0)))
			kodi_utils.notification('%s → Local : visionnages et Watchlist synchronisés' % name, time=3000)
		else:
			logger('alkoFlix watched provider switch', '%s -> Local FAILED' % name)
			kodi_utils.notification('%s → Local : synchronisation impossible' % name, time=3000)
	except Exception as exc:
		logger('alkoFlix watched provider change handler failed', str(exc))


def handleFavouritesSourceChange(previous_source='', current_source='', force=False):
	try:
		previous_source = str(previous_source if previous_source not in (None, '') else get_setting('root.favourites.source', '0'))
		current_source = str(current_source if current_source not in (None, '') else get_setting('root.favourites.source', '0'))
		if current_source not in ('1', '2', '3'): return
		if not force and previous_source == current_source and get_setting('favourites.sync.initialized.source', '') == current_source: return
		def _run():
			try:
				from modules.favourites_sync import import_external_favourites
				import_external_favourites(int(current_source), force=True)
			except Exception as exc:
				logger('alkoFlix favourites source sync failed', str(exc))
		thread = Thread(target=_run)
		thread.daemon = True
		thread.start()
	except Exception as exc:
		logger('alkoFlix favourites source change handler failed', str(exc))

def handleCatalogueManifestChange(previous_url='', current_url=''):
	previous_url = (previous_url or '').strip()
	current_url = (current_url or '').strip()
	if previous_url == current_url: return
	logger('alkoFlix', 'Catalogue custom manifest setting changed')
	try:
		from catalogue.catalogs import clear_catalogue_cache
		clear_catalogue_cache()
	except Exception as e:
		logger('Catalogue manifest cache clear failed', str(e))
	try:
		from caches.navigator_cache import navigator_cache
		# Force la prochaine ouverture du menu racine à relire la DB au lieu de
		# réutiliser les propriétés de fenêtre déjà en mémoire.
		navigator_cache.delete_memory_cache('RootList', 'default')
		navigator_cache.delete_memory_cache('RootList', 'edited')
	except Exception as e:
		logger('Catalogue root menu cache clear failed', str(e))
	try:
		if 'alkoflix' in kodi_utils.get_infolabel('Container.PluginName').lower():
			kodi_utils.container_refresh()
	except Exception as e:
		logger('Catalogue root refresh skipped', str(e))

def _thumbnail_auto_clean_days():
	value = str(get_setting('thumbnails.auto_clean.days', '1')).strip()
	mapping = {'0': 30, '1': 15, '2': 7, '30': 30, '15': 15, '7': 7}
	return mapping.get(value, 15)


def thumbnailMaintenance(current_time=None):
	try:
		if get_setting('thumbnails.auto_clean.enabled', 'true') != 'true': return
		if is_playing(): return
		current_time = int(current_time or time.time())
		next_clean = current_time + 259200 # 3 days
		due_clean = int(get_setting('thumbnails.auto_clean.due', '0') or '0')
		if current_time < due_clean: return
		from modules.thumbnails import clean_obsolete_thumbnails
		days = _thumbnail_auto_clean_days()
		logger('alkoFlix', 'Obsolete Thumbnails Maintenance Service Starting | days=%s' % days)
		result = clean_obsolete_thumbnails(days=days, silent=True, progress=False)
		if result is None:
			# La lecture a commence ou Kodi n'a pas termine le nettoyage :
			# laisser l'echeance en attente pour le prochain demarrage au repos.
			logger('alkoFlix', 'Obsolete Thumbnails Maintenance postponed/incomplete')
			return
		set_setting('thumbnails.auto_clean.due', str(next_clean))
		logger('alkoFlix', 'Obsolete Thumbnails Maintenance Service Finished')
	except Exception as exc:
		logger('alkoFlix', 'Obsolete Thumbnails Maintenance Service Failed: %s' % exc)


def databaseMaintenance():
	# Evite un nettoyage disque au demarrage si Kodi lit deja une video.
	if is_playing(): return
	from modules.cache import clean_databases
	current_time = int(time.time())
	next_clean = current_time + 259200 # 3 days
	due_clean = int(get_setting('database.maintenance.due', '0'))
	if current_time >= due_clean:
		logger('alkoFlix', 'Database Maintenance Service Starting')
		clean_databases(current_time, database_check=False, silent=True)
		set_setting('database.maintenance.due', str(next_clean))
		logger('alkoFlix', 'Database Maintenance Service Finished')
	thumbnailMaintenance(current_time)

def viewsSetWindowProperties():
	logger('alkoFlix', 'ViewsSetWindowProperties Service Starting')
	kodi_utils.set_view_properties()
	return logger('alkoFlix', 'ViewsSetWindowProperties Service Finished')

def reuseLanguageInvokerCheck():
	import xml.etree.ElementTree as ET
	logger('alkoFlix', 'ReuseLanguageInvokerCheck Service Starting')
	addon_xml = translate_path('special://home/addons/plugin.video.alkoflix/addon.xml')
	tree = ET.parse(addon_xml)
	root = tree.getroot()
	current_addon_setting = get_setting('reuse_language_invoker', 'false')
	text = '[B]ReuseLanguageInvoker[/B] PARAMÈTRE INCOMPATIBLE [CR]alkoFlix rechargera votre profil pour actualiser le fichier addon.xml'
	item, refresh = next(root.iter('reuselanguageinvoker'), None), False
	if item is None: kodi_utils.notification(text.split('[CR]')[0])
	if not item is None and not item.text == current_addon_setting:
		item.text = current_addon_setting
		tree.write(addon_xml)
		refresh = True
	if refresh and kodi_utils.confirm_dialog(text=text):
		kodi_utils.execute_builtin('LoadProfile(%s)' % kodi_utils.get_infolabel('system.profilename'))
	return logger('alkoFlix', 'ReuseLanguageInvokerCheck Service Finished')

def autoRun():
	logger('alkoFlix', 'AutoRun Service Starting')
	# L'ancien démarrage automatique n'est plus proposé : si un profil l'avait activé,
	# il est désactivé proprement au lancement du service pour éviter une ouverture forcée.
	if get_setting('auto_start_alkoflix', 'false') == 'true':
		set_setting('auto_start_alkoflix', 'false')
		logger('alkoFlix', 'Auto-start disabled: legacy setting was true')
	return logger('alkoFlix', 'AutoRun Service Finished')

def clearSubs():
	logger('alkoFlix', 'Clear Subtitles Service Starting')
	sub_formats = ('.srt', '.ssa', '.smi', '.sub', '.idx')
	subtitle_path = 'special://temp/'
	for i in kodi_utils.list_dirs(subtitle_path)[1]:
		if i.startswith('alkoFlixSubs_') or i.endswith(sub_formats):
			kodi_utils.delete_file(subtitle_path + i)
	return logger('alkoFlix', 'Clear Subtitles Service Finished')

def cleanObsoleteUiFiles():
	logger('alkoFlix', 'Obsolete UI Cleanup Service Starting')
	obsolete_files = (
		'special://home/addons/plugin.video.alkoflix/resources/skins/Default/1080i/extras.xml',
	)
	for obsolete_file in obsolete_files:
		try:
			if path_exists(obsolete_file):
				kodi_utils.delete_file(obsolete_file)
				logger('alkoFlix', 'Obsolete UI Cleanup Removed: %s' % obsolete_file)
		except Exception as exc:
			logger('alkoFlix', 'Obsolete UI Cleanup Failed: %s - %s' % (obsolete_file, exc))
	return logger('alkoFlix', 'Obsolete UI Cleanup Service Finished')

# v2.0 stable : l'ancien vérificateur de version interne a été retiré.
# La distribution des mises à jour se fait maintenant proprement via GitHub/release ZIP.

def alkoPastesUserdataBackupMonitor():
	logger('alkoFlix', 'alkoPastes Auto Backup Monitor Service Starting')
	while not monitor.abortRequested():
		while is_playing() or get_visibility('Container().isUpdating') or get_property('alkoflix_pause_services') == 'true':
			if monitor.waitForAbort(10): return
		try:
			from modules.alkopastes_userdata_backup import automatic_alkoflix_userdata_backup
			automatic_alkoflix_userdata_backup()
		except Exception as exc:
			logger('alkoFlix', 'alkoPastes Auto Backup Monitor Failed: %s' % exc)
		if monitor.waitForAbort(3600): break
	return logger('alkoFlix', 'alkoPastes Auto Backup Monitor Service Finished')



def alkoPastesFavouritesRestoreMonitor():
	logger('alkoFlix', 'alkoPastes Favourites Restore Monitor Service Starting')
	startup_restore_done = False
	while not monitor.abortRequested():
		while is_playing() or get_visibility('Container().isUpdating') or get_property('alkoflix_pause_services') == 'true':
			if monitor.waitForAbort(10): return
		try:
			from modules.alkopastes_backup import automatic_alkopastes_favourites_restore, automatic_alkopastes_favourites_cleanup
			automatic_alkopastes_favourites_restore(startup=not startup_restore_done)
			startup_restore_done = True
			automatic_alkopastes_favourites_cleanup()
		except Exception as exc:
			startup_restore_done = True
			logger('alkoFlix', 'alkoPastes Favourites Restore Monitor Failed: %s' % exc)
		if monitor.waitForAbort(300): break
	return logger('alkoFlix', 'alkoPastes Favourites Restore Monitor Service Finished')

def _parental_current_window_ids():
	try:
		import xbmcgui
		return xbmcgui.getCurrentWindowId(), xbmcgui.getCurrentWindowDialogId()
	except Exception:
		return 0, 0


def _parental_addon_settings_window_active():
	# Kodi uses the same addon-settings window ID for every skin. Only query
	# registered names/IDs; invented dialog aliases produce Window Translator errors.
	try:
		current_window, current_dialog = _parental_current_window_ids()
		if current_window == 10140 or current_dialog == 10140:
			return True
	except Exception:
		pass
	conditions = (
		'Window.IsActive(addonsettings)', 'Window.IsVisible(addonsettings)',
		'Window.IsActive(10140)', 'Window.IsVisible(10140)'
	)
	try:
		for condition in conditions:
			if get_visibility(condition): return True
	except Exception:
		pass
	return False


def parentalSettingsLockMonitor():
	logger('alkoFlix', 'Parental Settings Lock Monitor Service Starting')
	settings_window_seen_after_unlock = False
	while not monitor.abortRequested():
		try:
			if get_setting('parental.settings_unlocked', 'false') == 'true':
				from modules import parental_control
				settings_active = _parental_addon_settings_window_active()
				if settings_active:
					settings_window_seen_after_unlock = True
					set_property('alkoflix_parental_settings_window_seen', 'true')
				else:
					seen = settings_window_seen_after_unlock or get_property('alkoflix_parental_settings_window_seen') == 'true'
					unlocked_at = int(get_property('alkoflix_parental_settings_unlocked_at') or '0')
					# Le délai court évite de reverrouiller pendant le RunPlugin de déverrouillage,
					# mais force le verrouillage si Kodi ne signale jamais correctement la fenêtre.
					stale_unlock = unlocked_at and int(time.time()) - unlocked_at >= 10
					if seen or stale_unlock:
						parental_control.lock_settings()
						settings_window_seen_after_unlock = False
			else:
				settings_window_seen_after_unlock = False
		except Exception as exc:
			logger('alkoFlix', 'Parental Settings Lock Monitor Failed: %s' % exc)
		if monitor.waitForAbort(1): break
	return logger('alkoFlix', 'Parental Settings Lock Monitor Service Finished')

def traktMonitor():
	logger('alkoFlix', 'TraktMonitor Service Starting')
	trakt_service_string = 'TraktMonitor Service Update %s - %s'
	update_string = 'Next Update in %s minutes...'
	if not kodi_utils.get_property('alkoflix_traktmonitor_first_run') == 'true':
		try:
			if _trakt_account_active():
				from caches.trakt_cache import clear_trakt_list_contents_data, trakt_indicators_empty, clear_all_trakt_cache_data
				for i in ('user_lists', 'liked_lists', 'my_lists'): clear_trakt_list_contents_data(i)
				if trakt_indicators_empty():
					clear_all_trakt_cache_data(reason='startup_empty_indicators')
		except Exception as exc: logger('alkoFlix', 'TraktMonitor startup Trakt cache clear skipped: %s' % exc)
		try:
			if _mdblist_account_active():
				from indexers.mdblist_api import clear_mdbl_cache
				clear_mdbl_cache()
		except Exception as exc: logger('alkoFlix', 'TraktMonitor startup MDBList cache clear skipped: %s' % exc)
		try:
			if _tmdb_watchlist_sync_active():
				from indexers.tmdb_api import clear_tmdbl_cache
				clear_tmdbl_cache()
		except Exception as exc: logger('alkoFlix', 'TraktMonitor startup TMDb cache clear skipped: %s' % exc)
		kodi_utils.set_property('alkoflix_traktmonitor_first_run', 'true')
	while not monitor.abortRequested():
		while is_playing() or get_visibility('Container().isUpdating') or get_property('alkoflix_pause_services') == 'true':
			if monitor.waitForAbort(10): return
		if not kodi_utils.get_property('alkoflix_traktmonitor_first_run') == 'true':
			if monitor.waitForAbort(5): return
		value, interval = settings.trakt_sync_interval()
		next_update_string = update_string % value
		if _trakt_account_active():
			try:
				from indexers.trakt_api import trakt_sync_activities
				status = trakt_sync_activities()
			except Exception: status = 'failed'
			if status == 'success':
				logger('alkoFlix', trakt_service_string % ('alkoFlix TraktMonitor - Success', 'Trakt Update Performed'))
				if settings.trakt_sync_refresh_widgets():
					if _widget_refresh_throttled('TraktMonitor'):
						logger('alkoFlix', trakt_service_string % ('alkoFlix TraktMonitor - Widgets Refresh', 'Setting Activated. Widget Refresh Performed'))
					else:
						logger('alkoFlix', trakt_service_string % ('alkoFlix TraktMonitor - Widgets Refresh', 'Setting Activated. Widget Refresh Throttled'))
				else: logger('alkoFlix', trakt_service_string % ('alkoFlix TraktMonitor - Widgets Refresh', 'Setting Disabled. Skipping Widget Refresh'))
			elif status == 'no account':
				logger('alkoFlix', trakt_service_string % ('alkoFlix TraktMonitor - Aborted. No Trakt Account Active', next_update_string))
			elif status == 'failed':
				logger('alkoFlix', trakt_service_string % ('alkoFlix TraktMonitor - Failed. Error from Trakt', next_update_string))
			else:# 'not needed'
				logger('alkoFlix', trakt_service_string % ('alkoFlix TraktMonitor - Success. No Changes Needed', next_update_string))
		else:
			logger('alkoFlix', trakt_service_string % ('alkoFlix TraktMonitor - Skipped. No Trakt Account Active', next_update_string))
		if _mdblist_account_active():
			try:
				from indexers.mdblist_api import mdbl_sync_activities
				status = mdbl_sync_activities()
			except Exception: status = 'failed'
			if status == 'success':
				logger('alkoFlix', trakt_service_string % ('alkoFlix MDBListMonitor - Success', 'MDBList Update Performed'))
				if settings.trakt_sync_refresh_widgets():
					if _widget_refresh_throttled('MDBListMonitor'):
						logger('alkoFlix', trakt_service_string % ('alkoFlix MDBListMonitor - Widgets Refresh', 'Setting Activated. Widget Refresh Performed'))
					else:
						logger('alkoFlix', trakt_service_string % ('alkoFlix MDBListMonitor - Widgets Refresh', 'Setting Activated. Widget Refresh Throttled'))
				else: logger('alkoFlix', trakt_service_string % ('alkoFlix MDBListMonitor - Widgets Refresh', 'Setting Disabled. Skipping Widget Refresh'))
			elif status == 'no account':
				logger('alkoFlix', trakt_service_string % ('alkoFlix MDBListMonitor - Aborted. No MDBList Account Active', next_update_string))
			elif status == 'failed':
				logger('alkoFlix', trakt_service_string % ('alkoFlix MDBListMonitor - Failed. Error from MDBList', next_update_string))
			else:# 'not needed'
				logger('alkoFlix', trakt_service_string % ('alkoFlix MDBListMonitor - Success. No Changes Needed', next_update_string))
		else:
			logger('alkoFlix', trakt_service_string % ('alkoFlix MDBListMonitor - Skipped. No MDBList Account Active', next_update_string))
		if _tmdb_watchlist_sync_active():
			try:
				from indexers.tmdb_api import tmdb_clean_watchlist
				status = tmdb_clean_watchlist(silent=True)
				if status: logger('alkoFlix', 'TMDB Lists Service Update - Success. %s' % status)
			except Exception as exc: logger('alkoFlix', 'TMDB Lists Service Update - Failed. %s' % exc)
		else:
			logger('alkoFlix', 'TMDB Lists Service Update - Skipped. Watchlist sync inactive')
		if monitor.waitForAbort(interval): break
	return logger('alkoFlix', 'TraktMonitor Service Finished')
def premAccntNotification():
	logger('alkoFlix', 'Debrid Account Expiry Notification Service Starting')
	from importlib import import_module
	for user, expires, module, cls in (
		('ad.account_id', 'ad.expires', 'alldebrid_api', 'AllDebridAPI'),
		('rd.username', 'rd.expires', 'real_debrid_api', 'RealDebridAPI'),
		('tb.account_id', 'tb.expires', 'torbox_api', 'TorBoxAPI')
	):
		try:
			if not get_setting(user): continue
			if limit := int(get_setting(expires, '7')):
				module = 'debrids.%s' % module
				cls = getattr(import_module(module), cls)
				days_remaining = cls().days_remaining()
				if not days_remaining is None and days_remaining <= limit:
					kodi_utils.notification('%s expires in %s days' % (cls.__name__, days_remaining))
		except: pass
	return logger('alkoFlix', 'Debrid Account Expiry Notification Service Finished')


def upnextPlayAction(data):
	def _run(params):
		try:
			if isinstance(params, str):
				try: params = json.loads(params)
				except: pass
			if isinstance(params, list) and params:
				params = params[0]
			if not isinstance(params, dict):
				logger('alkoFlix', 'UpNext Play Action Failed - Invalid data: %s' % str(params))
				return kodi_utils.notification('Up Next : données invalides', 3000)

			params = dict(params)
			handoff = params.pop('nextep_handoff', '')
			if handoff: kodi_utils.set_property('alkoflix_nextep_handoff', handoff)
			# Up Next peut maintenant servir autant le mode lecture automatique
			# que le mode sélection de source. On respecte donc l'intention
			# transmise dans play_info, avec une exception volontaire : si un
			# bingeGroup est transmis, l'enchaînement Up Next peut choisir
			# automatiquement un lien similaire au premier lien sélectionné.
			requested_autoplay = str(params.get('autoplay', 'true')).lower()
			binge_autoplay = str(params.get('upnext_binge_autoplay', 'false')).lower() in ('true', '1', 'yes', 'on')
			params['autoplay'] = 'true' if binge_autoplay else ('false' if requested_autoplay in ('false', '0', 'no', 'off') else 'true')
			params['media_type'] = 'episode'

			from modules.sources import SourceSelect
			try: SourceSelect.nextep_params.clear()
			except: pass

			logger('alkoFlix', 'UpNext Plugin Play Action Starting - S%sE%s' % (params.get('season'), params.get('episode')))
			if handoff:
				# Laisse au lecteur courant le temps de finaliser le scrobble Trakt
				# avant de lancer la sélection/lecture de l’épisode suivant.
				kodi_utils.sleep(1500)
				try:
					from modules.post_playback_ratings import offer_episode_handoff
					offer_episode_handoff(handoff)
				except Exception: pass
			from modules.playback import open_native_episode
			open_native_episode(params)
			logger('alkoFlix', 'UpNext Plugin Play Action Finished')
		except Exception as exc:
			logger('alkoFlix', 'UpNext Play Action Failed: %s' % exc)
			try: kodi_utils.notification('Up Next : lecture impossible', 3000)
			except: pass

	Thread(target=_run, args=(data,)).start()

def registerUpNextProvider():
	try:
		try:
			import AddonSignals
		except Exception:
			from addon import signals as AddonSignals

		signal = '%s_play_action' % kodi_utils.get_addoninfo('id')
		AddonSignals.registerSlot('upnextprovider', signal, upnextPlayAction)
		logger('alkoFlix', 'UpNext Provider Registered: %s' % signal)
	except Exception as exc:
		logger('alkoFlix', 'UpNext Provider Registration Failed: %s' % exc)


def _delayed_service_runner(target, delay=0, label=''):
	# Démarre certains services non critiques avec un léger délai pour éviter que
	# tous les appels réseau/cache se lancent au même moment au démarrage de Kodi.
	try:
		delay = int(delay or 0)
	except Exception:
		delay = 0
	if delay > 0:
		try: logger('alkoFlix', '%s Service Delayed Start - %ss' % (label or getattr(target, '__name__', 'Service'), delay))
		except Exception: pass
		if monitor.waitForAbort(delay): return
	try:
		return target()
	except Exception as exc:
		logger('alkoFlix', '%s Service Failed: %s' % (label or getattr(target, '__name__', 'Service'), exc))


def _service_thread(target, delay=0, label=''):
	thread = Thread(target=_delayed_service_runner, args=(target, delay, label or getattr(target, '__name__', 'Service')))
	thread.daemon = True
	return thread

def _setting_true(setting_id, default='false'):
	try: return str(get_setting(setting_id, default)).strip().lower() in ('true', '1', 'yes', 'on')
	except Exception: return False


def _setting_text(setting_id, default=''):
	try: return str(get_setting(setting_id, default) or '').strip()
	except Exception: return str(default or '').strip()


def _setting_int(setting_id, default=0):
	try: return int(_setting_text(setting_id, str(default)) or default)
	except Exception: return int(default or 0)


def _trakt_account_active():
	return bool(_setting_text('trakt.token') or _setting_text('trakt_user'))


def _mdblist_account_active():
	return bool(_setting_text('mdblist.access_token') or _setting_text('mdblist.token') or _setting_text('mdblist_user'))


def _tmdb_watchlist_sync_active():
	return bool(_setting_text('tmdb.token') and _setting_true('tmdblist.watchlist_sync'))


def _alkopastes_connected():
	return bool(_setting_text('alkopastes.api_key_user'))


def _parental_lock_monitor_enabled():
	# Le moniteur de verrouillage sert uniquement si un PIN/contrôle parental existe
	# ou si une ancienne session est restée déverrouillée.
	return bool(_setting_text('parental.pin_hash') or _setting_true('parental.enabled') or _setting_true('parental.settings_unlocked'))


def _favourites_pending_sync_monitor_enabled():
	return _alkopastes_connected() and _setting_true('alkopastes.favourites_multi_device') and _setting_true('alkopastes.favourites_sync_enabled')


def _favourites_restore_monitor_enabled():
	# Le même moniteur gère aussi le compactage/nettoyage périodique des favoris.
	# On le garde donc actif si la récupération OU l'envoi auto est activé en multi-appareils.
	return _alkopastes_connected() and _setting_true('alkopastes.favourites_multi_device') and (
		_setting_true('alkopastes.favourites_auto_restore_enabled') or _setting_true('alkopastes.favourites_sync_enabled')
	)

def _watched_paste_monitor_enabled():
	# La synchro alkoPaste des suivis appartient exclusivement au fournisseur Local.
	# Sous Trakt/MDBList, aucun moniteur dédié ne doit tourner en arrière-plan.
	return _setting_text('watched_indicators', '0') == '0' and _alkopastes_connected() and _setting_true('alkopastes.watched_multi_device')


def _external_accounts_monitor_enabled():
	return bool(_trakt_account_active() or _mdblist_account_active() or _tmdb_watchlist_sync_active())


def _debrid_expiry_monitor_enabled():
	# Inutile de lancer la vérification si les notifications d'expiration sont à 0 jour.
	return bool(
		((_setting_text('ad.token') or _setting_text('ad.account_id')) and _setting_int('ad.expires', 0) > 0) or
		((_setting_text('rd.token') or _setting_text('rd.username')) and _setting_int('rd.expires', 0) > 0) or
		((_setting_text('tb.token') or _setting_text('tb.account_id')) and _setting_int('tb.expires', 0) > 0)
	)


def _userdata_backup_monitor_enabled():
	if not _alkopastes_connected(): return False
	secondary = _setting_true('alkopastes.userdata_secondary_installation_v2') or _setting_true('alkopastes.userdata_secondary_installation')
	multi_device = _setting_true('alkopastes.userdata_multi_device') or _setting_true('alkopastes.userdata_master_installation') or secondary
	if _setting_true('alkopastes.userdata_auto_backup') and not secondary:
		return True
	if _setting_true('alkopastes.userdata_auto_restore') and multi_device and secondary and _setting_text('alkopastes.userdata_multi_backup_code'):
		return True
	return False


def _alkopaste_source_enabled():
	# v2.1.77 : le Catalogue alkoPaste est toujours actif. Le moniteur doit donc
	# toujours démarrer, même si la source de liens alkoPaste est désactivée.
	# La source elle-même reste gérée séparément par provider.alkopaste/fallback.
	return True


def _background_service_specs():
	# Conditions centralisées : on évite de lancer des moniteurs réseau/cache quand
	# la fonctionnalité correspondante n'est pas configurée. Les services critiques
	# ou légers restent actifs.
	return (
		(parentalSettingsLockMonitor, 0, 'Parental Settings Lock Monitor', _parental_lock_monitor_enabled, 'PIN/contrôle parental inactif'),
		(alkoPastesFavouritesSyncMonitor, 8, 'alkoPastes Favourites Pending Sync Monitor', _favourites_pending_sync_monitor_enabled, 'sync favoris désactivée ou alkoPastes non connecté'),
		(externalFavouritesSyncMonitor, 10, 'External Favourites Sync Monitor', None, ''),
		(traktMonitor, 12, 'TraktMonitor', _external_accounts_monitor_enabled, 'aucun compte Trakt/MDBList/TMDb à synchroniser'),
		(alkoPastesFavouritesRestoreMonitor, 20, 'alkoPastes Favourites Restore Monitor', _favourites_restore_monitor_enabled, 'récupération/nettoyage favoris inactif'),
		(alkoPastesWatchedSyncMonitor, 24, 'alkoPastes Watched Sync Monitor', _watched_paste_monitor_enabled, 'sync suivis locaux désactivée ou alkoPastes non connecté'),
		(premAccntNotification, 45, 'Debrid Account Expiry Notification', _debrid_expiry_monitor_enabled, 'aucun débrideur connecté'),
		(alkoPastesUserdataBackupMonitor, 60, 'alkoPastes Auto Backup Monitor', _userdata_backup_monitor_enabled, 'sauvegarde/restauration auto alkoPastes inactive'),
		(alkoPasteSourceSyncMonitor, 15, 'ALKO Source/Catalogue Sync Monitor', _alkopaste_source_enabled, '')
	)



def _service_is_busy():
	"""Évite les travaux de fond pendant lecture, mise à jour d'un conteneur ou pause explicite."""
	try:
		return bool(is_playing() or get_visibility('Container().isUpdating') or get_property('alkoflix_pause_services') == 'true')
	except Exception:
		return False


def _tick_parental_settings(state):
	seen_after_unlock = bool(state.get('settings_window_seen_after_unlock', False))
	try:
		if get_setting('parental.settings_unlocked', 'false') == 'true':
			from modules import parental_control
			settings_active = _parental_addon_settings_window_active()
			if settings_active:
				seen_after_unlock = True
				set_property('alkoflix_parental_settings_window_seen', 'true')
			else:
				seen = seen_after_unlock or get_property('alkoflix_parental_settings_window_seen') == 'true'
				unlocked_at = int(get_property('alkoflix_parental_settings_unlocked_at') or '0')
				stale_unlock = unlocked_at and int(time.time()) - unlocked_at >= 10
				if seen or stale_unlock:
					parental_control.lock_settings()
					seen_after_unlock = False
		else:
			seen_after_unlock = False
	except Exception as exc:
		logger('alkoFlix', 'Parental Settings Lock Scheduler Failed: %s' % exc)
	state['settings_window_seen_after_unlock'] = seen_after_unlock
	return 1


def _tick_account_settings(_state):
	if _parental_addon_settings_window_active(): return 1
	kodi_utils.sync_native_account_settings()
	return 3600


def _tick_favourites_pending(state):
	next_wait = 60
	try:
		from modules.alkopastes_backup import pending_favourites_sync_due, flush_pending_favourites_sync
		if pending_favourites_sync_due():
			flush_pending_favourites_sync(reason='service_debounce')
			next_wait = ALKO_BACKGROUND_ACTIVE_SECONDS
	except Exception as exc:
		logger('alkoFlix', 'alkoPastes Favourites Pending Sync Scheduler Failed: %s' % exc)
	return next_wait


def _tick_external_favourites(state):
	next_wait = ALKO_BACKGROUND_IDLE_SECONDS
	try:
		from modules.favourites_background_sync import flush_pending_external_favourites_sync
		result = flush_pending_external_favourites_sync(max_items=8)
		remaining = int((result or {}).get('remaining') or 0)
		processed = int((result or {}).get('processed') or 0)
		retry_wait = int((result or {}).get('retry_after') or 0)
		next_wait = max(ALKO_BACKGROUND_ACTIVE_SECONDS, retry_wait) if remaining else ALKO_BACKGROUND_IDLE_SECONDS
		if processed or remaining:
			logger('alkoFlix', 'External Favourites Scheduler queue | processed=%s | remaining=%s | next=%ss' % (processed, remaining, next_wait))
	except Exception as exc:
		_warn_sync_throttled('Favoris', 'Synchronisation externe impossible | %s' % type(exc).__name__)
		logger('alkoFlix', 'External Favourites Scheduler Failed: %s' % exc)
		next_wait = 60
	return next_wait


def _tick_trakt_accounts(state):
	trakt_service_string = 'TraktMonitor Service Update %s - %s'
	if not state.get('startup_done'):
		# A10 : ne plus vider les caches personnels Trakt/MDbList/TMDb à chaque
		# démarrage. Les activités distantes et les TTL pilotent leur invalidation.
		# Exception : indicateurs Trakt complètement absents, à reconstruire.
		try:
			if _trakt_account_active():
				from caches.trakt_cache import trakt_indicators_empty, clear_all_trakt_cache_data
				if trakt_indicators_empty(): clear_all_trakt_cache_data(reason='startup_empty_indicators')
		except Exception as exc: logger('alkoFlix', 'Trakt scheduler startup indicators check skipped: %s' % exc)
		state['startup_done'] = True
		kodi_utils.set_property('alkoflix_traktmonitor_first_run', 'true')

	value, interval = settings.trakt_sync_interval()
	if _trakt_account_active() and not monitor.abortRequested():
		try:
			from indexers.trakt_api import trakt_sync_activities
			status = trakt_sync_activities()
		except Exception: status = 'failed'
		if status == 'success':
			logger('alkoFlix', trakt_service_string % ('alkoFlix TraktMonitor - Success', 'Trakt Update Performed'))
			if settings.trakt_sync_refresh_widgets(): _widget_refresh_throttled('TraktMonitor')
		elif status == 'failed':
			_warn_sync_throttled('Trakt')
	if _mdblist_account_active() and not monitor.abortRequested():
		try:
			from indexers.mdblist_api import mdbl_sync_activities
			status = mdbl_sync_activities()
		except Exception: status = 'failed'
		if status == 'success':
			logger('alkoFlix', trakt_service_string % ('alkoFlix MDBListMonitor - Success', 'MDBList Update Performed'))
			if settings.trakt_sync_refresh_widgets(): _widget_refresh_throttled('MDBListMonitor')
		elif status == 'failed':
			_warn_sync_throttled('MDbList')
	if _tmdb_watchlist_sync_active() and not monitor.abortRequested():
		try:
			from indexers.tmdb_api import tmdb_clean_watchlist
			status = tmdb_clean_watchlist(silent=True)
			if status: logger('alkoFlix', 'TMDB Lists Service Update - Success. %s' % status)
		except Exception as exc:
			_warn_sync_throttled('TMDb', 'Synchronisation des listes impossible | %s' % type(exc).__name__)
	return _service_wait_interval(interval, fallback=300)


def _tick_favourites_restore(state):
	try:
		from modules.alkopastes_backup import automatic_alkopastes_favourites_restore, automatic_alkopastes_favourites_cleanup
		startup_done = bool(state.get('startup_done'))
		automatic_alkopastes_favourites_restore(startup=not startup_done)
		state['startup_done'] = True
		automatic_alkopastes_favourites_cleanup()
	except Exception as exc:
		state['startup_done'] = True
		logger('alkoFlix', 'alkoPastes Favourites Restore Scheduler Failed: %s' % exc)
	return 300


def _tick_watched_sync(state):
	if not _watched_paste_monitor_enabled(): return 60
	next_wait = 60
	try:
		from modules.alkopastes_watched_sync import automatic_restore, pending_sync_due, flush_pending_sync, initialize_sync_state
		if not state.get('startup_done'):
			initialize_sync_state()
			automatic_restore(startup=True)
			state['startup_done'] = True
		else:
			automatic_restore(startup=False)
		if pending_sync_due():
			flush_pending_sync()
			next_wait = ALKO_BACKGROUND_ACTIVE_SECONDS
	except Exception as exc:
		_warn_sync_throttled('alkoPastes', 'Synchronisation du suivi impossible | %s' % type(exc).__name__)
		logger('alkoFlix', 'alkoPastes Watched Sync Scheduler Failed: %s' % exc)
	return next_wait


def _tick_debrid_expiry(state):
	# L'ancien service s'exécutait une seule fois après le démarrage.
	if state.get('done'): return 86400
	state['done'] = True
	try: premAccntNotification()
	except Exception as exc: logger('alkoFlix', 'Debrid expiry scheduler failed: %s' % exc)
	return 86400


def _tick_userdata_backup(state):
	try:
		from modules.alkopastes_userdata_backup import automatic_alkoflix_userdata_backup
		automatic_alkoflix_userdata_backup()
	except Exception as exc:
		logger('alkoFlix', 'alkoPastes Auto Backup Scheduler Failed: %s' % exc)
	return 3600


def _tick_alkopaste_source(state):
	# A11-SCHED : les ecritures internes (ex. horodatage du poll des suivis)
	# declenchent onSettingsChanged, qui reveille aussi cette tache. Respecter
	# son echeance effective meme apres un reveil non pertinent, sans toucher
	# aux commandes manuelles force=True/rebuild=True.
	now = time.time()
	signature = (_setting_true('provider.alkopaste'), _setting_true('results.alkopaste_fallback'))
	try:
		remaining = float(state.get('next_due_at', 0) or 0) - now
	except (TypeError, ValueError, OverflowError):
		remaining = 0
	if state.get('source_signature') == signature and remaining > 1:
		return max(1, int(remaining))
	next_interval = ALKOPASTE_SYNC_MIN_CHECK_SECONDS
	try:
		from magneto.alkopaste import sync_alkopaste_database
		result = sync_alkopaste_database(force=False, rebuild=False)
		next_interval = _alkopaste_source_sync_next_interval()
		if isinstance(result, dict):
			_alkoflix_service_journal('ALKO Source/Catalogue auto-check | ok=%s | skipped=%s | reason=%s | liens=%s | catalogue=%s | next_check=%ss' % (
				bool(result.get('ok')), bool(result.get('skipped')), result.get('reason') or '', result.get('links', 0), result.get('catalogue', 0), next_interval))
	except Exception as exc:
		logger('Service / ALKO', 'Vérification automatique échouée | %s' % type(exc).__name__, level='warning')
		logger('alkoFlix', 'ALKO Source Sync Scheduler Failed: %s' % exc)
	state['source_signature'] = signature
	state['next_due_at'] = time.time() + next_interval
	return next_interval


def _background_scheduler_specs():
	"""Un seul ordonnanceur coopératif, aucun moniteur permanent par fonctionnalité."""
	return (
		('parental', 0, _parental_lock_monitor_enabled, _tick_parental_settings),
		('account_settings', 0, None, _tick_account_settings),
		('favourites_pending', 8, _favourites_pending_sync_monitor_enabled, _tick_favourites_pending),
		('external_favourites', 10, None, _tick_external_favourites),
		('accounts', 12, _external_accounts_monitor_enabled, _tick_trakt_accounts),
		('favourites_restore', 20, _favourites_restore_monitor_enabled, _tick_favourites_restore),
		('watched_sync', 24, _watched_paste_monitor_enabled, _tick_watched_sync),
		('debrid_expiry', 45, _debrid_expiry_monitor_enabled, _tick_debrid_expiry),
		('userdata_backup', 60, _userdata_backup_monitor_enabled, _tick_userdata_backup),
		('alkopaste_source', 15, _alkopaste_source_enabled, _tick_alkopaste_source),
	)

def _background_service_threads():
	threads = []
	for target, delay, label, enabled_func, disabled_reason in _background_service_specs():
		try:
			if enabled_func is not None and not enabled_func():
				logger('alkoFlix', '%s Service Skipped - %s' % (label, disabled_reason or 'inactive'))
				continue
		except Exception as exc:
			# En cas d'erreur de lecture d'un réglage, on démarre le service par prudence
			# afin de ne pas couper une fonctionnalité active.
			logger('alkoFlix', '%s Service Condition Failed - starting defensively: %s' % (label, exc))
		threads.append(_service_thread(target, delay, label))
	return tuple(threads)



def _widget_refresh_throttled(reason='', minimum_delay=120):
	# Kodi peut devenir lourd si plusieurs services rafraîchissent les widgets
	# dans la même minute. On autorise le premier refresh, puis on ignore les doublons.
	try:
		current_time = int(time.time())
		last_refresh = int(get_property('alkoflix_widget_refresh_last') or '0')
		if current_time - last_refresh < int(minimum_delay or 120):
			logger('alkoFlix', 'Widget Refresh Skipped - throttle | %s | remaining=%ss' % (reason or 'service', int(minimum_delay or 120) - (current_time - last_refresh)))
			return False
		set_property('alkoflix_widget_refresh_last', str(current_time))
		kodi_utils.widget_refresh()
		logger('alkoFlix', 'Widget Refresh Performed - %s' % (reason or 'service'))
		return True
	except Exception as exc:
		logger('alkoFlix', 'Widget Refresh Failed - %s | %s' % (reason or 'service', exc))
		return False



# 2.0.29 : services plus calmes
# Les services de fond peuvent se réveiller pour vérifier leur état, mais ils
# doivent éviter les lectures réseau/DB inutiles quand rien n'est à faire.
ALKO_BACKGROUND_IDLE_SECONDS = 120
ALKO_BACKGROUND_ACTIVE_SECONDS = 10
ALKOPASTE_SYNC_MIN_CHECK_SECONDS = 3600
ALKOPASTE_SYNC_MAX_CHECK_SECONDS = 86400


def _service_wait_interval(seconds, minimum=1, fallback=60):
	try:
		seconds = int(seconds or fallback)
	except Exception:
		seconds = int(fallback or 60)
	return max(int(minimum or 1), seconds)


def _alkopaste_source_sync_next_interval():
	# La source ALKO et le catalogue restent limités à 24 h dans magneto.alkopaste.
	# Ici, on évite simplement que le service les interroge inutilement chaque heure
	# quand la prochaine vraie synchro est encore loin.
	try:
		from magneto import alkopaste as alkopaste_module
		interval_hours = int(getattr(alkopaste_module, 'DB_SYNC_INTERVAL_HOURS', 24) or 24)
		interval_seconds = max(3600, interval_hours * 3600)
		now = int(time.time())
		next_due_values = []
		if _setting_true('provider.alkopaste') or _setting_true('results.alkopaste_fallback'):
			status = alkopaste_module.alkopaste_database_status()
			last_sync = int((status or {}).get('last_sync') or 0)
			if not (status or {}).get('ready') or last_sync <= 0:
				return ALKOPASTE_SYNC_MIN_CHECK_SECONDS
			next_due_values.append(max(0, (last_sync + interval_seconds) - now))
		# Le catalogue est toujours natif/actif depuis v2.1.77.
		status = alkopaste_module.alkopaste_catalogue_database_status()
		last_sync = int((status or {}).get('last_sync') or 0)
		if not (status or {}).get('ready') or last_sync <= 0:
			return ALKOPASTE_SYNC_MIN_CHECK_SECONDS
		next_due_values.append(max(0, (last_sync + interval_seconds) - now))
		if not next_due_values:
			return ALKOPASTE_SYNC_MAX_CHECK_SECONDS
		next_due = min(next_due_values) + 60
		return _service_wait_interval(min(max(next_due, ALKOPASTE_SYNC_MIN_CHECK_SECONDS), ALKOPASTE_SYNC_MAX_CHECK_SECONDS), fallback=ALKOPASTE_SYNC_MIN_CHECK_SECONDS)
	except Exception as exc:
		logger('alkoFlix', 'ALKO Source Sync Monitor interval fallback: %s' % exc)
		return ALKOPASTE_SYNC_MIN_CHECK_SECONDS

def alkoPasteSourceSyncMonitor():
	logger('alkoFlix', 'ALKO Source Sync Monitor Service Starting')
	while not monitor.abortRequested():
		while is_playing() or get_visibility('Container().isUpdating') or get_property('alkoflix_pause_services') == 'true':
			if monitor.waitForAbort(10): return
		try:
			from magneto.alkopaste import sync_alkopaste_database
			result = sync_alkopaste_database(force=False, rebuild=False)
			next_interval = _alkopaste_source_sync_next_interval()
			if isinstance(result, dict):
				_alkoflix_service_journal('ALKO Source/Catalogue auto-check | ok=%s | skipped=%s | reason=%s | liens=%s | catalogue=%s | next_check=%ss' % (
					bool(result.get('ok')), bool(result.get('skipped')), result.get('reason') or '',
					result.get('links', 0), result.get('catalogue', 0), next_interval
				))
				if result.get('ok') and not result.get('skipped'):
					logger('alkoFlix', 'ALKO Source Sync Monitor updated | liens=%s | catalogue=%s' % (result.get('links', 0), result.get('catalogue', 0)))
			else:
				_alkoflix_service_journal('ALKO Source/Catalogue auto-check | result=unknown | next_check=%ss' % next_interval)
		except Exception as exc:
			logger('Service / ALKO', 'Synchronisation échouée | %s' % type(exc).__name__, level='warning')
			logger('alkoFlix', 'ALKO Source Sync Monitor Failed: %s' % exc)
			next_interval = ALKOPASTE_SYNC_MIN_CHECK_SECONDS
		# Vérifie moins souvent quand la prochaine vraie mise à jour 24 h n'est pas encore due.
		if monitor.waitForAbort(next_interval): break
	return logger('alkoFlix', 'ALKO Source Sync Monitor Service Finished')


def externalFavouritesSyncMonitor():
	logger('alkoFlix', 'External Favourites Sync Monitor Service Starting')
	while not monitor.abortRequested():
		while is_playing() or get_visibility('Container().isUpdating') or get_property('alkoflix_pause_services') == 'true':
			if monitor.waitForAbort(10): return
		next_wait = ALKO_BACKGROUND_IDLE_SECONDS
		try:
			from modules.favourites_background_sync import flush_pending_external_favourites_sync
			result = flush_pending_external_favourites_sync(max_items=8)
			remaining = int((result or {}).get('remaining') or 0)
			processed = int((result or {}).get('processed') or 0)
			# S'il reste une file à vider, on reste réactif; sinon on laisse Kodi respirer.
			next_wait = ALKO_BACKGROUND_ACTIVE_SECONDS if remaining else ALKO_BACKGROUND_IDLE_SECONDS
			if processed or remaining:
				logger('alkoFlix', 'External Favourites Sync Monitor queue | processed=%s | remaining=%s | next=%ss' % (processed, remaining, next_wait))
		except Exception as exc:
			logger('alkoFlix', 'External Favourites Sync Monitor Failed: %s' % exc)
			next_wait = 60
		if monitor.waitForAbort(_service_wait_interval(next_wait, fallback=ALKO_BACKGROUND_IDLE_SECONDS)): break
	return logger('alkoFlix', 'External Favourites Sync Monitor Service Finished')


def alkoPastesWatchedSyncMonitor():
	# Un seul exemplaire à la fois. Le moniteur peut être démarré dynamiquement
	# depuis onSettingsChanged lorsque l'utilisateur active la synchro.
	if get_property('alkoflix_watched_paste_monitor_running') == 'true': return
	set_property('alkoflix_watched_paste_monitor_running', 'true')
	logger('alkoFlix', 'alkoPastes Watched Sync Monitor Service Starting')
	startup_done = False
	try:
		while not monitor.abortRequested():
			# Dès que Local n'est plus le fournisseur, que l'option est coupée ou
			# qu'alkoPastes n'est plus connecté, aucune tâche dédiée ne subsiste.
			if not _watched_paste_monitor_enabled(): break
			while is_playing() or get_visibility('Container().isUpdating') or get_property('alkoflix_pause_services') == 'true':
				if monitor.waitForAbort(10): return
				if not _watched_paste_monitor_enabled(): return
			next_wait = 60
			try:
				from modules.alkopastes_watched_sync import automatic_restore, pending_sync_due, flush_pending_sync, initialize_sync_state
				if not startup_done:
					initialize_sync_state()
					automatic_restore(startup=True)
					startup_done = True
				else:
					automatic_restore(startup=False)
				if pending_sync_due():
					flush_pending_sync()
					next_wait = ALKO_BACKGROUND_ACTIVE_SECONDS
			except Exception as exc:
				logger('alkoFlix', 'alkoPastes Watched Sync Monitor Failed: %s' % exc)
				next_wait = 60
			if monitor.waitForAbort(_service_wait_interval(next_wait, fallback=60)): break
	finally:
		clear_property('alkoflix_watched_paste_monitor_running')
		logger('alkoFlix', 'alkoPastes Watched Sync Monitor Service Finished')


def alkoPastesFavouritesSyncMonitor():
	logger('alkoFlix', 'alkoPastes Favourites Pending Sync Monitor Service Starting')
	while not monitor.abortRequested():
		while is_playing() or get_visibility('Container().isUpdating') or get_property('alkoflix_pause_services') == 'true':
			if monitor.waitForAbort(10): return
		next_wait = 60
		try:
			from modules.alkopastes_backup import pending_favourites_sync_due, flush_pending_favourites_sync
			if pending_favourites_sync_due():
				flush_pending_favourites_sync(reason='service_debounce')
				next_wait = ALKO_BACKGROUND_ACTIVE_SECONDS
		except Exception as exc:
			logger('alkoFlix', 'alkoPastes Favourites Pending Sync Monitor Failed: %s' % exc)
			next_wait = 60
		if monitor.waitForAbort(_service_wait_interval(next_wait, fallback=60)): break
	return logger('alkoFlix', 'alkoPastes Favourites Pending Sync Monitor Service Finished')

class AlkoFlixMonitor(kodi_utils.xbmc_monitor):
	def __enter__(self):
		self.threads = ()  # compatibilité : plus aucun moniteur permanent n'est lancé ici
		self._background_tasks = {}
		return self

	def __exit__(self, exc_type, exc_value, traceback):
		self.threads = ()
		self._background_tasks = {}

	def _init_background_scheduler(self):
		now = time.time()
		self._background_tasks = {}
		for name, delay, enabled_func, runner in _background_scheduler_specs():
			self._background_tasks[name] = {
				'name': name, 'enabled': enabled_func, 'runner': runner, 'state': {},
				'next_run': now + max(0, int(delay or 0))
			}

	def wakeBackgroundService(self, name=None, exclude=()):
		now = time.time()
		if not self._background_tasks: return
		if name and name in self._background_tasks:
			self._background_tasks[name]['next_run'] = now
		elif name is None:
			for key, task in self._background_tasks.items():
				if key not in exclude:
					task['next_run'] = min(task.get('next_run', now), now + 1)

	def runBackgroundServices(self):
		"""Boucle unique inspirée d'un poller : une tâche à la fois, arrêt coopératif Kodi."""
		while not self.abortRequested():
			if _service_is_busy():
				if self.waitForAbort(1): break
				continue
			now = time.time()
			# Un événement de lecture locale réveille la synchro après son
			# debounce de 10 s, sans scanner 7 000 entrées toutes les 10 s.
			if get_property('alkoflix_watched_sync_wakeup') == 'true':
				clear_property('alkoflix_watched_sync_wakeup')
				task = self._background_tasks.get('watched_sync')
				if task:
					task['next_run'] = min(task.get('next_run', now + 10), now + 10)
			due = [task for task in self._background_tasks.values() if task.get('next_run', now + 60) <= now]
			if due:
				task = min(due, key=lambda item: item.get('next_run', now))
				enabled_func = task.get('enabled')
				try:
					enabled = True if enabled_func is None else bool(enabled_func())
				except Exception as exc:
					logger('alkoFlix', 'Background Scheduler condition failed | %s | %s' % (task.get('name'), exc))
					enabled = False
				if not enabled:
					task['next_run'] = now + 60
				else:
					try:
						next_wait = task['runner'](task['state'])
					except Exception as exc:
						logger('alkoFlix', 'Background Scheduler task failed | %s | %s' % (task.get('name'), exc))
						next_wait = 60
					task['next_run'] = time.time() + _service_wait_interval(next_wait, fallback=60)
				# Une seule tâche par cycle : pas de rafale de services au même instant.
				if self.waitForAbort(0.25): break
				continue
			if self.waitForAbort(1): break

	def startUpServices(self):
		try: clear_property('alkoflix.logging.active_playback')
		except Exception: pass
		try: initializeDatabases()
		except: pass
		try: checkSettingsFile()
		except: pass
		try:
			settings.certification_country()
		except Exception as exc:
			logger('alkoFlix Parental certification display sync failed', str(exc))
		try: databaseMaintenance()
		except: pass
		try: viewsSetWindowProperties()
		except: pass
		try: reuseLanguageInvokerCheck()
		except: pass
		try: self._init_background_scheduler()
		except Exception as exc:
			logger('alkoFlix', 'Background Scheduler Build Failed: %s' % exc)
			self._background_tasks = {}
		try: autoRun()
		except: pass
		try: clearSubs()
		except: pass
		try: cleanObsoleteUiFiles()
		except: pass
		try: registerUpNextProvider()
		except: pass

	def onScreensaverActivated(self):
		# A11 : l'économiseur Kodi n'est PAS une veille système.
		# Les tâches restent cadencées, avec leurs protections pendant la lecture.
		pass

	def onScreensaverDeactivated(self):
		# Ne surtout pas lever une pause causée par System.OnSleep.
		pass

	def onSettingsChanged(self):
		# Les réglages d'une sauvegarde forment un ensemble : ne pas interpréter
		# leurs écritures intermédiaires comme des clics sur les préréglages/rôles.
		if get_property('alkoflix_userdata_restoring') == 'true': return
		self.wakeBackgroundService('account_settings')
		if get_property('alkoflix_preset_applying') == 'true' or get_property('alkoflix_preset_settings_syncing') == 'true':
			_rebuild_settings_cache(50)
			return
		previous_preset_apply_1080p = get_setting('preset.apply_1080p', 'false')
		previous_preset_apply_4k = get_setting('preset.apply_4k', 'false')
		previous_preset_autoplay = get_setting('preset.autoplay', 'false')
		previous_preset_country = get_setting('preset.certification.country_choice', '0')
		previous_preset_active = get_setting('preset.active_profile', 'none')
		previous_catalogue_manifest = get_setting('catalogue.custom.manifest_url', '')
		previous_favourites_source = get_setting('root.favourites.source', '0')
		previous_watched_provider = get_setting('watched_indicators', '0')
		previous_watched_paste_sync = get_setting('alkopastes.watched_multi_device', 'false')
		previous_favourites_multi_device = get_setting('alkopastes.favourites_multi_device', 'false')
		previous_favourites_auto_restore = get_setting('alkopastes.favourites_auto_restore_enabled', 'false')
		previous_favourites_auto_restore_interval = get_setting('alkopastes.favourites_auto_restore_interval', '0')
		previous_widget_hide_watched = get_setting('widget_hide_watched', 'false')
		previous_menu_hide_watched = get_setting('menu_hide_watched', 'false')
		previous_userdata_auto_restore = get_setting('alkopastes.userdata_auto_restore', 'false')
		previous_userdata_auto_backup = get_setting('alkopastes.userdata_auto_backup', 'false')
		# Les changements de réglages sans rapport avec les comptes ne doivent
		# jamais forcer une nouvelle synchronisation Trakt/MDbList/TMDb.
		account_setting_ids = (
			'trakt_user', 'trakt.token', 'mdblist_user', 'mdblist.token',
			'mdblist.access_token', 'tmdb.token', 'tmdblist.watchlist_sync',
			'trakt.sync_interval',
		)
		previous_account_settings = tuple(get_setting(key, '') for key in account_setting_ids)
		if _rebuild_settings_cache(50) is None:
			logger('alkoFlix settings changed skipped', 'settings.xml unreadable; no source/cache changes applied')
			return
		current_preset_apply_1080p = get_setting('preset.apply_1080p', 'false')
		current_preset_apply_4k = get_setting('preset.apply_4k', 'false')
		current_preset_autoplay = get_setting('preset.autoplay', 'false')
		current_preset_country = get_setting('preset.certification.country_choice', '0')
		current_preset_active = get_setting('preset.active_profile', 'none')
		current_catalogue_manifest = get_setting('catalogue.custom.manifest_url', '')
		current_favourites_source = get_setting('root.favourites.source', '0')
		current_watched_provider = get_setting('watched_indicators', '0')
		current_watched_paste_sync = get_setting('alkopastes.watched_multi_device', 'false')
		current_favourites_multi_device = get_setting('alkopastes.favourites_multi_device', 'false')
		# La synchro des suivis nécessite obligatoirement la clé API personnelle
		# alkoPastes. Ne jamais laisser un interrupteur actif qui ne peut rien faire.
		if previous_watched_paste_sync != 'true' and current_watched_paste_sync == 'true' and not _alkopastes_connected():
			try:
				set_setting('alkopastes.watched_multi_device', 'false')
				_rebuild_settings_cache(50)
				current_watched_paste_sync = 'false'
				text = ('Une clé API personnelle est nécessaire pour synchroniser le suivi de lecture.[CR][CR]%s'
					'[CR][CR]Après la connexion, activez de nouveau cette option.') % kodi_utils.local_string(30906)
				if kodi_utils.confirm_dialog(text=text, ok_label=32455, cancel_label='Annuler', top_space=True):
					kodi_utils.execute_builtin('RunPlugin(plugin://plugin.video.alkoflix/?mode=myservices)')
				try: kodi_utils.refresh_addon_settings_window()
				except Exception: pass
			except Exception as exc:
				logger('alkoPastes watched sync authorization dialog failed', str(exc))
		current_favourites_auto_restore = get_setting('alkopastes.favourites_auto_restore_enabled', 'false')
		current_favourites_auto_restore_interval = get_setting('alkopastes.favourites_auto_restore_interval', '0')
		current_widget_hide_watched = get_setting('widget_hide_watched', 'false')
		current_menu_hide_watched = get_setting('menu_hide_watched', 'false')
		try:
			from modules.alkopastes_userdata_backup import normalize_alkoflix_userdata_role
			normalize_alkoflix_userdata_role(refresh=False)
			_rebuild_settings_cache(50)
		except Exception as exc:
			logger('alkoPastes userdata role normalize setting update failed', str(exc))
		current_userdata_auto_restore = get_setting('alkopastes.userdata_auto_restore', 'false')
		current_userdata_auto_backup = get_setting('alkopastes.userdata_auto_backup', 'false')
		current_account_settings = tuple(get_setting(key, '') for key in account_setting_ids)
		if previous_account_settings != current_account_settings:
			try: settings.sync_ratings_provider_display()
			except Exception as exc: logger('ratings provider display sync failed', type(exc).__name__)
		set_property('alkoflix_kodi_menu_cache', 'false')
		set_property('alkoflix_rli_fix', get_setting('rli_fix'))
		if current_preset_apply_1080p == 'true' and (previous_preset_apply_1080p != 'true' or current_preset_active != '1080p'):
			try:
				from modules.presets import apply_settings_preset
				apply_settings_preset('1080p')
			except Exception as exc:
				logger('alkoFlix preset 1080p apply failed', str(exc))
			_rebuild_settings_cache(50)
			return
		if current_preset_apply_4k == 'true' and (previous_preset_apply_4k != 'true' or current_preset_active != '4k'):
			try:
				from modules.presets import apply_settings_preset
				apply_settings_preset('4k')
			except Exception as exc:
				logger('alkoFlix preset 4K apply failed', str(exc))
			_rebuild_settings_cache(50)
			return
		if current_preset_apply_1080p != 'true' and current_preset_apply_4k != 'true' and current_preset_active != 'none':
			try:
				set_setting('preset.active_profile', 'none')
				_rebuild_settings_cache(50)
			except Exception as exc:
				logger('alkoFlix preset active reset failed', str(exc))
		if previous_preset_autoplay != current_preset_autoplay or previous_preset_country != current_preset_country:
			try:
				from modules.presets import sync_preset_controls_from_settings
				sync_preset_controls_from_settings(clear_meta=(previous_preset_country != current_preset_country))
				_rebuild_settings_cache(50)
			except Exception as exc:
				logger('alkoFlix preset controls sync failed', str(exc))
		handleCatalogueManifestChange(previous_catalogue_manifest, current_catalogue_manifest)
		handleFavouritesSourceChange(previous_favourites_source, current_favourites_source)
		handleWatchedProviderChange(previous_watched_provider, current_watched_provider)
		# La synchro du suivi doit réagir immédiatement au changement de réglage :
		# démarrage sans redémarrage Kodi en Local, arrêt naturel sous fournisseur externe.
		if previous_watched_paste_sync != current_watched_paste_sync or previous_watched_provider != current_watched_provider:
			try: self.wakeBackgroundService('watched_sync')
			except Exception as exc: logger('alkoPastes watched sync setting update failed', str(exc))
		if previous_widget_hide_watched != current_widget_hide_watched:
			try: kodi_utils.ok_dialog(heading='alkoFlix', text='La modification prendra effet lors du prochain redémarrage Kodi.', top_space=True)
			except Exception as exc: logger('alkoFlix hide watched restart dialog failed', str(exc))
		if previous_favourites_multi_device != current_favourites_multi_device or current_favourites_multi_device != 'true':
			try:
				if normalizeSingleDeviceFavouritesSettings(refresh=False):
					_rebuild_settings_cache()
			except Exception as exc:
				logger('alkoPastes favourites multi-device setting update failed', str(exc))
			current_favourites_auto_restore = get_setting('alkopastes.favourites_auto_restore_enabled', 'false')
		current_favourites_auto_restore_interval = get_setting('alkopastes.favourites_auto_restore_interval', '0')
		if previous_favourites_auto_restore != current_favourites_auto_restore or previous_favourites_auto_restore_interval != current_favourites_auto_restore_interval:
			try:
				if _set_setting_if_changed('alkopastes.favourites_auto_restore_due', '0'):
					_rebuild_settings_cache()
			except Exception as exc:
				logger('alkoPastes favourites auto restore setting update failed', str(exc))
		if previous_userdata_auto_restore != current_userdata_auto_restore:
			try:
				if _set_setting_if_changed('alkopastes.userdata_auto_restore_due', '0'):
					_rebuild_settings_cache()
			except Exception as exc:
				logger('alkoPastes userdata auto restore setting update failed', str(exc))
		if previous_userdata_auto_backup != current_userdata_auto_backup:
			try:
				if _set_setting_if_changed('alkopastes.userdata_auto_backup_due', '0'):
					_rebuild_settings_cache()
			except Exception as exc:
				logger('alkoPastes userdata auto backup setting update failed', str(exc))
		# Conserver les réveils historiques des autres fonctions, mais laisser
		# le moniteur comptes respecter sa cadence sauf modification pertinente.
		try:
			self.wakeBackgroundService(exclude=('accounts',))
			if previous_account_settings != current_account_settings:
				self.wakeBackgroundService('accounts')
		except Exception as exc:
			logger('alkoFlix', 'Background Scheduler settings wake failed: %s' % exc)

	def onNotification(self, sender, method, data):
		if method == 'System.OnSleep': set_property('alkoflix_pause_services', 'true')
		elif method == 'System.OnWake': clear_property('alkoflix_pause_services')
		elif method == 'Player.OnStop':
			# Les callbacks xbmc.Player d'une invocation courte ne survivent pas
			# toujours à son retour. Le service persistant reçoit l'arrêt Kodi.
			try:
				playback = get_property('alkoflix.logging.active_playback')
				if not playback: return
				clear_property('alkoflix.logging.active_playback')
				item = json.loads(playback)
				info = json.loads(data) if isinstance(data, str) else (data or {})
				status = 'Fin de lecture' if info.get('end') is True else 'Arrêt du lecteur'
				logger('Lecteur', '%s | média=%s | tmdb=%s' % (
					status, item.get('media_type', ''), item.get('tmdb_id', '')), level='info')
			except Exception: pass


logger('Service', 'Démarrage | version=%s | Kodi=%s' % (kodi_utils.get_addoninfo('version'), kodi_utils.get_kodi_version()), level='info')
logger('alkoFlix', 'Main Monitor Service Starting')
logger('alkoFlix', 'Settings Monitor Service Starting')
try: settings.sync_ratings_provider_display()
except Exception as exc: logger('ratings provider display startup sync failed', type(exc).__name__)

try:
	with AlkoFlixMonitor() as alkoflix:
		alkoflix.startUpServices()
		alkoflix.runBackgroundServices()
finally:
	try: kodi_utils.cleanup_kodi_runtime()
	except: pass

logger('alkoFlix', 'Settings Monitor Service Finished')
logger('alkoFlix', 'Main Monitor Service Finished')
logger('Service', 'Arrêt du moniteur principal', level='info')
