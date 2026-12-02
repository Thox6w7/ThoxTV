import os
import re
import shutil
import hashlib
import zipfile
import xml.etree.ElementTree as ET

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
ZIPS_DIR = os.path.join(ROOT_DIR, "zips")

def zip_addon(addon_dir, addon_id, version):
    target_dir = os.path.join(ZIPS_DIR, addon_id)
    os.makedirs(target_dir, exist_ok=True)
    zip_path = os.path.join(target_dir, f"{addon_id}-{version}.zip")
    
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(addon_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for file in files:
                if file.startswith(".") or file.endswith((".pyc", ".pyo")):
                    continue
                full_path = os.path.join(root, file)
                rel_path = os.path.relpath(full_path, ROOT_DIR)
                zf.write(full_path, rel_path)
    print(f"[OK] Archive générée : {zip_path}")

def copy_assets(addon_dir, addon_root, addon_id):
    target_dir = os.path.join(ZIPS_DIR, addon_id)
    os.makedirs(target_dir, exist_ok=True)
    assets = addon_root.find("./extension[@point='xbmc.addon.metadata']/assets")
    if assets is None:
        return
    # Kodi resolves artwork as <datadir>/<addon_id>/<asset>, so every asset
    # declared in addon.xml (icon, fanart, screenshots, ...) must also exist
    # next to the zip in the repository.
    for node in assets:
        rel_path = (node.text or "").strip().replace("\\", "/")
        if not rel_path:
            continue
        source = os.path.join(addon_dir, rel_path)
        if not os.path.isfile(source):
            continue
        target = os.path.join(target_dir, rel_path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(source, target)

def build_repo():
    os.makedirs(ZIPS_DIR, exist_ok=True)
    addons_xml_content = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<addons>\n']

    for item in sorted(os.listdir(ROOT_DIR)):
        item_path = os.path.join(ROOT_DIR, item)
        addon_xml_path = os.path.join(item_path, "addon.xml")
        
        if os.path.isdir(item_path) and os.path.exists(addon_xml_path) and not item.startswith("."):
            tree = ET.parse(addon_xml_path)
            root = tree.getroot()
            addon_id = root.attrib["id"]
            version = root.attrib["version"]

            zip_addon(item_path, addon_id, version)
            copy_assets(item_path, root, addon_id)

            with open(addon_xml_path, "r", encoding="utf-8") as f:
                xml_text = f.read()
                xml_text = re.sub(r'<\?xml.*?\?>', '', xml_text).strip()
                addons_xml_content.append(xml_text + "\n")

    addons_xml_content.append("</addons>\n")
    final_xml = "".join(addons_xml_content)

    addons_xml_file = os.path.join(ZIPS_DIR, "addons.xml")
    with open(addons_xml_file, "w", encoding="utf-8", newline="") as f:
        f.write(final_xml)

    md5_hash = hashlib.md5(final_xml.encode("utf-8")).hexdigest()
    with open(os.path.join(ZIPS_DIR, "addons.xml.md5"), "w", encoding="utf-8") as f:
        f.write(md5_hash)

    print(f"[OK] addons.xml et addons.xml.md5 mis à jour (MD5: {md5_hash})")

if __name__ == "__main__":
    build_repo()