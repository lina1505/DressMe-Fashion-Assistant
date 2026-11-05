# DressMe — My Closet + My Mirror (frontend officiel connecté)

## Livrables
- `dressmefrontend/` : dossier frontend React/Vite complet basé sur le ZIP fourni, avec les anciens assets/pages conservés.
- `DressMe_ClosetPreview_BACKEND_PATCH.zip` : mini-patch backend obligatoire pour la prévisualisation AVANT validation. Il contient seulement `app/main.py` et `app/api/routes/closet_preview.py`.

## Avant d'installer

Le backend doit être la version officielle intégrée SegFormer/VTO déjà installée, avec ses poids téléchargés et PostgreSQL healthy. Le patch frontend ne remplace **aucun modèle**.

Le mode actuel `P1_DEV_AUTH=1` est exclusivement local. Ne pas déployer publiquement, ni mettre le mot de passe Gradio dans React.

## Installer le patch backend (une fois)

Depuis PowerShell à la racine `C:\Users\USER\Desktop\IntegrationDressMe` :

1. Arrêter Uvicorn (`Ctrl+C`).
2. Sauvegarder `dressmebackend\app\main.py`.
3. Extraire `DressMe_ClosetPreview_BACKEND_PATCH.zip` **dans la racine du projet**, en autorisant le remplacement de `dressmebackend\app\main.py`. Le patch ajoute `dressmebackend\app\api\routes\closet_preview.py`.
4. Vérifier :

```powershell
Test-Path .\dressmebackend\app\api\routes\closet_preview.py
Select-String .\dressmebackend\app\main.py -Pattern 'closet_preview_router'
```

## Installer le frontend (une fois)

1. Sauvegarder ton ancien dossier `dressmefrontend` (utile pour revenir en arrière).
2. Extraire `DressMe_Frontend_Closet_Mirror_Connecte.zip` à la racine du projet, pour obtenir `IntegrationDressMe\dressmefrontend\`.
3. Ouvrir un terminal PowerShell dans le frontend :

```powershell
cd C:\Users\USER\Desktop\IntegrationDressMe\dressmefrontend
npm ci
npm run dev
```

**IMPORTANT** : on n'expédie pas les `node_modules` dans le ZIP, car ils sont dépendants du système. `npm ci` les installe sur chaque machine.

## Lancer les trois services

Terminal A — Base de données (avec Docker Desktop démarré) :

```powershell
cd C:\Users\USER\Desktop\IntegrationDressMe\dressmebackend
docker compose -p dressme_p1_equipe -f .\infra\compose.p1.yml up -d
```

Terminal B — FastAPI :

```powershell
cd C:\Users\USER\Desktop\IntegrationDressMe\dressmebackend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Terminal C — React :

```powershell
cd C:\Users\USER\Desktop\IntegrationDressMe\dressmefrontend
npm run dev
```

Ouvrir l'adresse Vite, généralement http://localhost:5173. Le proxy `vite.config.js` transmet `/p1` à `http://127.0.0.1:8000`, sans CORS supplémentaire. Ne pas démarrer le navigateur à partir du fichier `index.html` local.

## Tester My Closet

1. Cliquer sur `+ Add to Closet` bien visible à côté du titre My Closet (ou sur la Polaroid d'ajout).
2. Choisir **uniquement** `Clothing` ou `Accessory` : ces deux boutons sont indépendants des filtres (`Tops`, `Shoes`, etc.).
3. Choisir une photo claire avec **un seul article**, porté ou posé, puis recadrer en faisant glisser et en zoomant.
4. `Preview my piece` : le crop est envoyé à `/p1/closet/preview?upload_kind=...`. Le backend fait une analyse P1 réelle et, si c'est fiable et supporté, un détourage SegFormer. Rien n'est encore enregistré dans PostgreSQL.
5. Vérifier le rendu. `Re-crop` permet de refaire le cadrage, sans enregistrer l'ancien brouillon.
6. `Love it! Add to Closet` confirme le brouillon dans la base ; le vêtement apparaît dans le hanger/Polaroid et persiste après actualisation.
7. Cliquer sur une pièce pour voir la fiche Y2K, les attributs et le bouton `Try in My Mirror`. Cliquer sur les onglets `Tops/Bottoms/...` ne fait que filtrer.

Les petits bijoux et les chaussures portées peuvent rester en photo originale si aucun détourage fiable n'est disponible. La perception, les embeddings et le VTO utilisent l'image originale recadrée, pas l'image détourée.

## Tester My Mirror

1. Ouvrir `My Mirror` depuis My Closet ou `Try in My Mirror` sur une Polaroid.
2. Charger une photo **personnelle** en pied dans le miroir. Le backend conserve cette photo dans une session privée (24h par défaut).
3. Sélectionner un haut, un bas **ou** une robe depuis le vrai Closet. Cliquer sur `Try On My Outfit` pour appeler `/p1/tryon/sessions/{id}/core` → Kaggle `/render_core`.
4. Dans `You Should Accessorize It!`, choisir shoes/bag/hat/necklace/etc. Une seule sélection à la fois, puis `Add to My Look` → Kaggle `/add_accessory`.
5. `Undo` restaure une étape précédente, et `Start Over` remet la photo d'origine sans générer.

Pour les **générations réelles**, le notebook Kaggle T4 doit être lancé. Dans le `.env` **backend** seulement :

```dotenv
DRESSME_KAGGLE_URL=https://VOTRE-SESSION.gradio.live
DRESSME_GRADIO_USER=dressme
DRESSME_GRADIO_PASSWORD=VOTRE_SECRET
```

Redémarrer Uvicorn après modification. Le bouton `Check Kaggle connection` permet de voir l'état. Ne recopier aucun secret dans `VITE_*` ni dans un fichier frontend.

## Limitations actuelles (MVP)

- L'authentification est simulée en localhost via `X-Dev-User-Id` (UUID fixe de démonstration). Pas de production publique sans auth réelle.
- L'analyse catégorielle dépend de la perception P1 existante ; si une pièce est mal classée, le mapping VTO peut refuser son slot. Pas de correction manuelle de catégorie principale dans ce patch.
- La segmentation est heuristique et peut choisir l'image originale ; la récupération « shoe rescue » n'est pas activée automatiquement pour des chaussures dont on ignore si elles sont portées.
- Kaggle/Gradio : session et URL temporaires, génération distante non garantie, plusieurs générations progressives peuvent modifier des détails secondaires.
- Les recommandations `Generate outfit` et `Find my gaps` restent des modules non branchés ; ce patch concerne My Closet + My Mirror, pas l'ensemble des autres objectifs métier.
- Les rendus VTO restent dans les sessions backend, pas dans une table persistante des looks.

## Vérifications rapides

```powershell
# Dans dressmebackend
python -m pip check
python -m scripts.verify_p1_environment
python -m pytest tests/test_optional_modules_offline.py tests/test_vto_routes_mocked.py -q
# Dans dressmefrontend
npm ci
npm run build
```

Les fichiers ont été vérifiés syntaxiquement ; les intégrations GPU, PostgreSQL et navigateur doivent encore être testées sur votre PC.
