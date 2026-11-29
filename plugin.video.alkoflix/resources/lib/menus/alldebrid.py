import sys
from datetime import datetime
from debrids.alldebrid_api import AllDebridAPI as Debrid
from modules import kodi_utils
from modules.source_utils import supported_video_extensions
from modules.utils import clean_file_name, normalize
# from modules.kodi_utils import logger

get_setting, set_setting = kodi_utils.get_setting, kodi_utils.set_setting
ls, build_url, make_listitem = kodi_utils.local_string, kodi_utils.build_url, kodi_utils.make_listitem
folder_str, file_str, delete_str, down_str = ls(32742).upper(), ls(32743).upper(), ls(32785), ls(32747)
fanart = ''
default_icon = kodi_utils.media_path(Debrid.icon)
default_art = {'icon': default_icon, 'poster': default_icon, 'thumb': default_icon, 'fanart': fanart, 'banner': default_icon}
extensions = supported_video_extensions()

class Menu(Debrid):
	def run(self, params):
		if   '_saved_link_delete' in params['mode']:
			return self.saved_link_delete(params.get('link'))
		elif '_delete' in params['mode']:
			return self.cloud_delete(params['id'])
		elif '_browse_cloud' in params['mode']:
			items = self.torrent_info(params['id'])
			items = self.flatten_magnet_files(items.get('files', []))
			_builder = self.browse_cloud
		elif '_torrent_cloud' in params['mode']:
			items = self.user_cloud().get('magnets', [])
			_builder = self.torrent_cloud
		elif '_links' in params['mode']:
			items = self.saved_links().get('links', [])
			_builder = self.browse_links
		elif '_downloads' in params['mode']:
			items = self.downloads().get('links', [])
			_builder = self.browse_downloads
		else: return getattr(self, params['mode'].split('.')[-1])()
		__handle__ = int(sys.argv[1])
		kodi_utils.add_items(__handle__, list(_builder(items)))
		kodi_utils.set_content(__handle__, 'files')
		kodi_utils.end_directory(__handle__)
		kodi_utils.set_view_mode('view.premium')

	def torrent_cloud(self, items):
		items.sort(key=lambda k: (k['uploadDate'], k['id']), reverse=True)
		for count, item in enumerate(items, 1):
			try:
				cm = []
				cm_append = cm.append
				folder_name = item['filename']
				display = '%02d | [B]%s[/B] | %s ' % (count, folder_str, clean_file_name(normalize(folder_name)).upper())
				url_params = {'mode': 'alldebrid.ad_browse_cloud', 'id': item['id']}
				delete_params = {'mode': 'alldebrid.ad_delete', 'id': item['id']}
				cm_append(('%s %s' % (delete_str, folder_str.capitalize()), 'RunPlugin(%s)' % build_url(delete_params)))
				url = build_url(url_params)
				listitem = make_listitem()
				listitem.setLabel(display)
				listitem.addContextMenuItems(cm)
				listitem.setArt(default_art)
				yield (url, listitem, True)
			except: pass

	def browse_cloud(self, items):
		for count, item in enumerate(items, 1):
			try:
				if not item['n'].lower().endswith(tuple(extensions)): continue
				cm = []
				cm_append = cm.append
				name = clean_file_name(item['n']).upper()
				size = float(int(item['s']))/1073741824
				display = '%02d | [B]%s[/B] | %.2f GB | %s ' % (count, file_str, size, name)
				params = {'name': name, 'url': self.normalize_download_link(item['l']), 'image': default_icon}
				url_params = {**params, 'mode': 'alldebrid.resolve_ad', 'play': 'true'}
				url = build_url(url_params)
				listitem = make_listitem()
				listitem.setLabel(display)
				listitem.addContextMenuItems(cm)
				listitem.setArt(default_art)
				kodi_utils.set_listitem_video_info(listitem, {})
				yield (url, listitem, False)
			except: pass

	def _browse_link_items(self, items, saved=False):
		try: items.sort(key=lambda k: k.get('date', 0), reverse=True)
		except: pass
		for count, item in enumerate(items, 1):
			try:
				filename = item.get('filename') or item.get('name') or item.get('link') or item.get('link_dl') or ''
				if not filename or not filename.lower().endswith(tuple(extensions)): continue
				link = item.get('link_dl') or item.get('link')
				link = self.normalize_download_link(link)
				if not link: continue
				cm = []
				cm_append = cm.append
				name = clean_file_name(filename).upper()
				size = float(int(item.get('size') or 0))/1073741824
				datetime_object = datetime.fromtimestamp(int(item.get('date') or 0)).strftime('%Y-%m-%d') if item.get('date') else 'N/A'
				host = item.get('host') or ''
				display = '%02d | %.2f GB | %s | %s ' % (count, size, datetime_object, name)
				if host: display = '%02d | %.2f GB | %s | %s | %s ' % (count, size, datetime_object, host.upper(), name)
				if saved:
					delete_params = {'mode': 'alldebrid.ad_saved_link_delete', 'link': link}
					cm_append(('%s %s' % (delete_str, 'lien'), 'RunPlugin(%s)' % build_url(delete_params)))
				params = {'name': name, 'url': link, 'image': default_icon}
				url_params = {**params, 'mode': 'alldebrid.resolve_ad', 'play': 'true'}
				url = build_url(url_params)
				listitem = make_listitem()
				listitem.setLabel(display)
				listitem.addContextMenuItems(cm)
				listitem.setArt(default_art)
				yield (url, listitem, False)
			except: pass

	def browse_links(self, items):
		return self._browse_link_items(items, saved=True)

	def browse_downloads(self, items):
		return self._browse_link_items(items, saved=False)

	def saved_link_delete(self, link):
		if not link or not kodi_utils.confirm_dialog(): return
		result = self.delete_saved_link(link)
		if not result: return kodi_utils.notification(32574)
		self.clear_cache()
		kodi_utils.container_refresh()

	def cloud_delete(self, file_id):
		if not kodi_utils.confirm_dialog(): return
		result = self.delete_torrent(file_id)
		if not result: return kodi_utils.notification(32574)
		self.clear_cache()
		kodi_utils.container_refresh()

	def show_account_info(self):
		try:
			kodi_utils.show_busy_dialog()
			account_info = self.account_info()['user']
			username = account_info['username']
			email = account_info['email']
			status = 'Premium' if account_info['isPremium'] else 'Not Active'
			expires = datetime.fromtimestamp(account_info['premiumUntil'])
			days_remaining = (expires - datetime.today()).days
			body = []
			append = body.append
			append(ls(32755) % username)
			append(ls(32756) % email)
			append(ls(32757) % status)
			append(ls(32750) % expires)
			append(ls(32751) % days_remaining)
			kodi_utils.hide_busy_dialog()
			return kodi_utils.show_text(ls(32063).upper(), '\n\n'.join(body), font_size='large')
		except: kodi_utils.hide_busy_dialog()

def resolve_ad(params):
	url = Debrid.normalize_download_link(params['url'])
	# Les dossiers AllDebrid > Historique et Links peuvent déjà fournir une URL
	# directe lisible par Kodi (ex: *.debrid.it/dl/...). Dans ce cas, il ne faut
	# pas la renvoyer vers /link/unlock : AllDebrid peut répondre avec une page
	# non JSON et faire planter le routeur avant la lecture. Les pages /f/
	# AllDebrid restent exclues par is_probably_playable_link() et seront donc
	# déverrouillées normalement.
	if Debrid.is_probably_playable_link(url):
		resolved_link = url
	else:
		resolved_link = Debrid().unrestrict_link(url) or url
	resolved_link = Debrid.normalize_download_link(resolved_link)
	if params.get('play', 'false') != 'true': return resolved_link
	from modules.playback import play_url
	return play_url(resolved_link)

