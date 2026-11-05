# DressMe — Installation et démarrage (équipe, Windows)

**Projet :** DressMe — React/Vite + FastAPI (Python 3.11) + PostgreSQL/pgvector + modèles de mode.  
**Ce guide correspond à l'intégration testée fin octobre 2026.** Si des fichiers ont changé depuis, conserver les fichiers du ZIP : ce README ne remplace aucun code.

## À recevoir

Le dossier extrait doit ressembler à ceci (le nom de la racine n'a pas d'importance) :

```text
IntegrationDressMe/
├── README.md                         ← ce guide
├── dressme_demo.dump                 ← base PostgreSQL fournie SÉPARÉMENT
├── dressmebackend/
│   ├── app/
│   ├── infra/compose.p1.yml
│   ├── requirements.txt
│   ├── scripts/
│   ├── vendor/                       ← conserver si présent
│   ├── catalog/                      ← conserver (catalogue réel)
│   ├── artifacts/                    ← conserver les modèles M3 non téléchargeables
│   └── .private_wardrobe/            ← photos / images sauvegardées : IMPORTANT
└── dressmefrontend/
    ├── package.json
    ├── package-lock.json
    ├── vite.config.js
    └── src/
```

**IMPORTANT :** le dump contient les données SQL (comptes, mots de passe hachés, vêtements, tenues, favoris, historiques, budgets, etc.) **mais PAS les fichiers image**. Pour retrouver les photos du Closet et des looks, fournir également `dressmebackend/.private_wardrobe/` dans le ZIP du projet, ou transférer son contenu séparément au **même endroit**. Les photos de My Looks y sont aussi stockées. Vérifier les autorisations des personnes concernées avant de partager comptes, emails et photos.

Ne pas inclure `.venv/`, `node_modules/`, `.env`, `.env.local`, les backups ni des tokens/mots de passe. **Ne supprimer ni `catalog/` ni les poids M3 inclus dans `artifacts/`**. Un modèle entraîné localement ne se reconstitue pas automatiquement avec `pip install`.

## 1 — Logiciels à installer une seule fois

- **Python 3.11** : https://www.python.org/downloads/
- **Node.js 22 LTS ou plus récent compatible avec Vite** : https://nodejs.org/
- **Docker Desktop**, moteur démarré : https://www.docker.com/products/docker-desktop/

Dans PowerShell :

```powershell
py -3.11 --version
node --version
npm --version
docker info
```

Tous doivent fonctionner avant de continuer. Aucun PostgreSQL local supplémentaire n'est nécessaire : Docker le fournit.

## 2 — Ouvrir le dossier et démarrer PostgreSQL

Ouvrir le dossier extrait qui **contient directement** `dressmebackend` et `dressmefrontend`. Dans la barre d'adresse de l'Explorateur, écrire `powershell` puis Entrée.

```powershell
Test-Path .\dressmebackend\infra\compose.p1.yml
Test-Path .\dressmefrontend\package.json
cd .\dressmebackend
docker compose -p dressme_p1_equipe -f .\infra\compose.p1.yml up -d
docker compose -p dressme_p1_equipe -f .\infra\compose.p1.yml ps
```

Attendu : le service `postgres` est en marche, idéalement `healthy`. Configuration fournie dans `infra/compose.p1.yml` : PostgreSQL **16 + pgvector**, base `dressme`, utilisateur `dressme`, port Windows **5433**. Si ce fichier a été modifié dans le ZIP, suivre **ses valeurs réelles**, pas celles d'une ancienne documentation.

## 3 — Restaurer la base de démonstration (UNE FOIS, sur une base VIDE)

Placer `dressme_demo.dump` à la racine `IntegrationDressMe/`, à côté de `dressmebackend/`.

Dans le PowerShell encore situé dans `dressmebackend/` :

```powershell
$cid = (docker compose -p dressme_p1_equipe -f .\infra\compose.p1.yml ps -q postgres).Trim()
if (-not $cid) { throw 'Conteneur postgres absent. Verifier Docker Desktop.' }
docker cp ..\dressme_demo.dump "${cid}:/tmp/dressme_demo.dump"
docker exec $cid pg_restore --no-owner --no-acl --exit-on-error -U dressme -d dressme /tmp/dressme_demo.dump
docker exec $cid psql -U dressme -d dressme -c 'SELECT COUNT(*) AS comptes FROM users;'
docker exec $cid psql -U dressme -d dressme -c 'SELECT COUNT(*) AS articles FROM wardrobe_items;'
```

La commande `pg_restore` doit terminer **sans erreur**. Les comptes et données préexistants sont alors présents. **Ne pas exécuter `python -m scripts.init_p1_db` avant la restauration** : le dump contient déjà le schéma. Ne pas restaurer dans une base contenant d'autres données : ce guide suppose une installation neuve. Ne jamais utiliser `docker compose down -v` sur une base à conserver : cela détruit les données du volume.

Si le dump est dans un autre dossier, modifier simplement le chemin dans `docker cp`.

## 4 — Installer et configurer le backend (UNE FOIS)

Toujours dans `dressmebackend/` :

```powershell
py -3.11 -m venv .venv
Set-ExecutionPolicy -Scope Process Bypass -Force
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip check
```

Créer la configuration **locale** à partir de l'exemple, puis ouvrir le fichier :

```powershell
if (-not (Test-Path .\.env)) { Copy-Item .\.env.example .\.env }
py -3.11 -c "import secrets; print('DRESSME_SESSION_SECRET=' + secrets.token_urlsafe(48))"
notepad .\.env
```

**Copier la ligne `DRESSME_SESSION_SECRET=...` affichée par Python dans `.env`** (une clé différente par ordinateur). Vérifier aussi ces paramètres dans `.env` :

```dotenv
P1_DATABASE_URL=postgresql://dressme:dressme_local_only@127.0.0.1:5433/dressme
P1_DEV_AUTH=0
P1_DEVICE=cpu
P1_THREADS=4
P1_SEG_ENABLED=1
DRESSME_COOKIE_SECURE=0
DRESSME_KAGGLE_URL=
DRESSME_GRADIO_USER=
DRESSME_GRADIO_PASSWORD=
```

Ne pas recopier deux fois la même variable dans `.env` ; modifier sa valeur si elle existe déjà. **Ne jamais partager ce `.env`.** `P1_DEV_AUTH=0` conserve les vraies connexions par compte et cookie signé. Les mots de passe d'origine ne sont pas dans ce guide : demander les identifiants des comptes de **démo** à la personne qui les a créés, par canal privé.

### Poids des modèles (UNE FOIS si absents)

Le code peut avoir besoin de checkpoints préentraînés en plus des données SQL. Si les scripts suivants sont présents dans `scripts/`, lancer :

```powershell
if (Test-Path .\scripts\download_p1_models.py) { python -m scripts.download_p1_models }
if (Test-Path .\scripts\download_segformer_optional.py) { python -m scripts.download_segformer_optional }
```

Internet et plusieurs Go de disque peuvent être nécessaires. Garder les artefacts locaux de **M3 Siamese/calibrateurs**, le **catalogue Parquet et ses embeddings**, et les éventuels fichiers de style déjà présents dans le ZIP : ces éléments ne sont pas tous recréés par ces scripts. Si un fichier manque, le demander au membre qui exporte le projet.

## 5 — Installer le frontend (UNE FOIS)

**Ouvrir un deuxième PowerShell** à la racine du projet, puis :

```powershell
cd .\dressmefrontend
npm ci
```

Ne pas installer les bibliothèques Python dans ce terminal. Si `npm ci` échoue parce que le lockfile manque ou ne correspond plus à `package.json`, prévenir l'expéditeur : il doit fournir le `package-lock.json` à jour. Ne pas régénérer silencieusement les versions du projet.

## 6 — Démarrer DressMe au quotidien

**Terminal 1 — Backend**, à partir de la racine du projet :

```powershell
cd .\dressmebackend
docker compose -p dressme_p1_equipe -f .\infra\compose.p1.yml up -d
Set-ExecutionPolicy -Scope Process Bypass -Force
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

**Terminal 2 — Frontend**, à partir de la racine du projet :

```powershell
cd .\dressmefrontend
npm run dev
```

Ouvrir **http://localhost:5173** dans Chrome. Vérifier **http://127.0.0.1:8000/health** et **http://127.0.0.1:8000/docs**. Garder les deux terminaux ouverts. Pour arrêter : `Ctrl+C` dans chacun. **Ne pas réexécuter `pg_restore` à chaque démarrage** : le volume PostgreSQL conserve les données.

## 7 — Vérification rapide après installation

1. Ouvrir DressMe, utiliser **Login** avec un compte de démonstration connu ; le compte doit être retrouvé après la restauration.
2. Dans **My Closet**, vérifier les vêtements **et leurs photos**. Si les photos sont manquantes, vérifier `dressmebackend/.private_wardrobe` et sa structure `users/...`.
3. Dans **My Looks**, vérifier les looks sauvegardés et leurs images (`.private_wardrobe/outfits/...`).
4. Tester **Generate Outfit (M4)**, puis **Find My Gaps (M5)**, My Profile (style et budget), et My Shops.
5. Tester la séparation des comptes : une garde-robe ne doit pas apparaître sur l'autre compte.

Le Virtual Try-On **My Mirror** nécessite **en plus** un notebook Kaggle T4/Gradio actif. Son URL et ses identifiants sont temporaires et doivent être renseignés dans `.env` : `DRESSME_KAGGLE_URL`, `DRESSME_GRADIO_USER`, `DRESSME_GRADIO_PASSWORD`, puis redémarrer le backend. **Sans Kaggle actif, le reste du projet peut fonctionner** ; ne pas interpréter un VTO indisponible comme une panne de PostgreSQL.

## Problèmes courants

| Symptôme | Solution directe |
|---|---|
| `py -3.11` introuvable | Installer Python 3.11 et rouvrir PowerShell. |
| Erreur `Activate.ps1` | `Set-ExecutionPolicy -Scope Process Bypass -Force`, puis réactiver. |
| Docker ne répond pas | Démarrer Docker Desktop et vérifier `docker info`. |
| Port 5433 occupé | Vérifier `docker ps`. Changer **ensemble** le port dans `infra/compose.p1.yml` et dans `P1_DATABASE_URL` ; ne pas supprimer une autre base. |
| `relation ... already exists` pendant `pg_restore` | La base n'était pas vide : arrêter. Ne pas écraser les données. La restauration est prévue sur une base neuve. |
| `/health` ne répond pas | Démarrer Uvicorn dans `dressmebackend` et vérifier l'environnement `.venv`. |
| Login échoue avec HTTP 503 | Ajouter une clé `DRESSME_SESSION_SECRET` d'au moins 32 caractères dans `dressmebackend/.env` ; redémarrer le backend. |
| Compte introuvable | Vérifier que le dump chargé contient bien des `users` et que `P1_DATABASE_URL` pointe sur cette base. |
| Closet vide / images 404 | Vérifier dump **ET** `.private_wardrobe/` ; ces deux éléments sont indépendants. |
| `/gaps` ou M4 renvoie 503 | Vérifier les artefacts M3, le catalogue/embeddings et les modèles manquants, pas uniquement la base. |
| VTO ne fonctionne pas | Vérifier l'URL Kaggle/Gradio active. Le CPU local ne fait pas tourner FLUX. |
| Un module Python est introuvable | `(.venv)` actif, puis `python -m pip install -r requirements.txt`. |

## Pour la personne qui EXPORTe la base (ordinateur source)

Ouvrir PowerShell **dans `dressmebackend/`**, avec Docker Desktop démarré. Vérifier d'abord que le conteneur trouvé est celui de la **vraie base contenant les comptes de démo** (notamment si plusieurs PostgreSQL tournent) :

```powershell
$cid = (docker compose -p dressme_p1_equipe -f .\infra\compose.p1.yml ps -q postgres).Trim()
if (-not $cid) { throw 'PostgreSQL DressMe introuvable.' }
docker exec $cid psql -U dressme -d dressme -c 'SELECT COUNT(*) AS comptes FROM users;'
docker exec $cid psql -U dressme -d dressme -c 'SELECT COUNT(*) AS articles FROM wardrobe_items;'
docker exec $cid pg_dump -U dressme -d dressme -Fc --no-owner --no-acl -f /tmp/dressme_demo.dump
if ($LASTEXITCODE -ne 0) { throw 'pg_dump a echoue' }
docker cp "${cid}:/tmp/dressme_demo.dump" ..\dressme_demo.dump
if ($LASTEXITCODE -ne 0) { throw 'docker cp a echoue' }
docker exec $cid pg_restore -l /tmp/dressme_demo.dump | Select-Object -First 12
Get-Item ..\dressme_demo.dump | Select-Object Name,Length,LastWriteTime
```

Le fichier **`IntegrationDressMe/dressme_demo.dump`** peut être transmis **séparément du ZIP du code**. Si besoin, transférer aussi le dossier `.private_wardrobe` (photos) séparément. **Ne pas faire `pg_dump -Fc > fichier.dump` dans Windows PowerShell 5.1** : les redirections de flux binaires peuvent corrompre le dump. Ici, le dump est créé dans le conteneur puis copié avec `docker cp`.

**Confidentialité :** un dump complet contient données de comptes, adresses email, hashes de mots de passe, historiques, budgets, etc. N'envoyer qu'à l'équipe autorisée, et uniquement si les utilisateurs des comptes y consentent. Idéalement, créer/utiliser des comptes spécifiquement dédiés à la démonstration. Transmettre les mots de passe **des comptes de démo** séparément et de façon sécurisée ; ne pas les écrire dans ce README.
