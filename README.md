# ThoxTV Repository

Dépôt Kodi personnel regroupant **Arctic Horizon 2 — version custom ThoxTV** et toutes ses dépendances, dont **Alkoflix**.

## Structure

```
ThoxTV/
├── repository.thoxtv/        # Addon repository à installer dans Kodi
├── skin.arctic.horizon.2/    # AH2 0.8.30~omega + menus custom (shortcuts/)
├── script.skinshortcuts/
├── script.skinvariables/
├── script.texturemaker/
├── plugin.video.themoviedb.helper/
├── plugin.video.alkoflix/
├── resource.* / script.module.*   # Dépendances
├── tools/
│   └── set_repo_url.ps1
├── generate_repo.py          # Génère zips/, addons.xml et addons.xml.md5
└── zips/                     # Généré (à commiter)
```

## Personnalisation incluse

- Menu **Films** : 8 widgets, tous `plugin.video.alkoflix`
- Menu **Séries** : 9 widgets, tous `plugin.video.alkoflix`
- Menu **Recherche** : recherche TMDb via Alkoflix
- Ces menus sont fournis comme **valeurs par défaut du skin** dans `skin.arctic.horizon.2/shortcuts/` :
  `mainmenu.DATA.xml`, `films-1.DATA.xml`, `series-1.DATA.xml`, `searchmenu.DATA.xml`

## Générer / mettre à jour le dépôt

1. Modifier les addons ou les fichiers `shortcuts/`.
2. Définir l’URL publique du dépôt (une seule fois, ou après changement d’hébergement) :
   ```powershell
   .\tools\set_repo_url.ps1 -BaseUrl "https://raw.githubusercontent.com/<USER>/ThoxTV/main"
   ```
3. Régénérer les archives :
   ```powershell
   python generate_repo.py
   ```
4. Commiter :
   ```powershell
   git add .
   git commit -m "Update ThoxTV repo"
   git push
   ```

`generate_repo.py` crée `zips/<addon_id>/<addon_id>-<version>.zip`, `zips/addons.xml` et `zips/addons.xml.md5`.

## Installer dans Kodi

1. Kodi → **Paramètres → Gestion des addons → Sources de fichiers** → Ajouter une source pointant sur la racine du dépôt (l’URL de base, contenant `repository.thoxtv/`).
2. **Installer depuis un ZIP** → sélectionner la source → `repository.thoxtv`.
3. Une fois le repository installé : **Tous les addons → ThoxTV Repository** → installer *Arctic Horizon 2* (les dépendances suivent automatiquement).
4. Redémarrer Kodi. Le `.hash` SkinShortcuts est régénéré automatiquement.

## Notes

- Les identifiants **AlkoPaste / débrideur** ne sont pas inclus : à configurer après installation.
- `resource.images.alkodicons.coal`, déclaré par Alkoflix, n’était pas présent dans l’installation source : Kodi le récupérera depuis un dépôt public si nécessaire.
- Le skin est sous **CC BY-NC-SA 4.0** (jurialmunkey). Ce dépôt est à usage **personnel**.
- Ne pas commiter de `.pyc`, `__pycache__` ni de fichiers de credentials (voir `.gitignore`).
