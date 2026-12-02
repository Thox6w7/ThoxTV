import json
from pathlib import Path
import sys
from urllib.parse import parse_qs

import xbmcgui
import xbmcplugin

handle = int(sys.argv[1])
section = parse_qs(sys.argv[2].lstrip("?")).get("section", [""])[0]
with Path(__file__).with_name("thoxtv_defaults.json").open(encoding="utf-8") as file:
    directories = json.load(file)["directories"]
for label, url in directories.get(section, []):
    item = xbmcgui.ListItem(label=label, offscreen=True)
    item.setArt({"icon": "DefaultFolder.png"})
    xbmcplugin.addDirectoryItem(handle, url, item, isFolder=True)
xbmcplugin.endOfDirectory(handle)
