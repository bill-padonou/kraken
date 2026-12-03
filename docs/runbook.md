# Runbook

Commandes à lancer depuis la racine du dépôt concerné.
`<org>` = `efrei-m2-kraken-bill-carel-hatim`.

## Lancer Airflow en local

```bash
cd kraken/airflow
docker compose up -d --build          # http://localhost:8080 (AIRFLOW_PORT pour changer)
docker compose logs -f git-sync       # vérifier la synchronisation de deployments
```

- Si le port 8080 est pris : `AIRFLOW_PORT=8082 docker compose up -d --build`.
- Si les tâches échouent avec `permission denied … docker.sock` : lancer
  `stat -c %g /var/run/docker.sock` et relancer avec `DOCKER_GID=<ce nombre>`.
- Les DAGs apparaissent environ 1 minute après un déploiement (git-sync 30 s, puis
  rafraîchissement Airflow 30 s). Ils sont créés en pause : les activer dans l'interface.

## Déployer un job

Il n'y a **aucun geste manuel** : un merge sur `main` suffit.

1. Créer une branche, faire le changement (code ou `kraken.yml`), pousser, ouvrir une PR.
2. Attendre les checks `kraken / detect`, `kraken / lint-test`, `kraken / build-push`.
3. Faire relire et approuver par un autre membre, puis fusionner.
4. Suivre le run de `main` dans *Actions* : `deploy` pousse `dags/<job>.py` dans `deployments`.
5. Vérifier dans Airflow que le DAG `<job>` porte le tag `commit:<sha du merge>`.

## Rollback

La source de vérité est le dépôt du **job**, pas `deployments`.

```bash
git switch main && git pull
git log --oneline -5                       # repérer le commit fautif
git switch -c revert-<sujet>
git revert --no-edit <sha>                 # pour un merge commit : git revert -m 1 <sha>
git push -u origin revert-<sujet>
gh pr create --base main --title "Revert <sujet>"
```

Après review et merge, la CI reconstruit l'image sous un **nouveau** SHA et redéploie
le DAG : schedule, retries, timeout et code redeviennent ceux d'avant.

À ne pas faire :
- relancer un vieux run : `deploy` le refuse (« n'est pas le dernier commit de main ») ;
- modifier ou revert `deployments` à la main : au mieux un correctif temporaire, écrasé
  au prochain déploiement du job.

## Ajouter un job

1. Créer un dépôt **public** dans l'organisation, avec à la racine, selon le type :
   - python : `requirements.txt` et `app/main.py` (tests dans `tests/`) ;
   - dbt : `dbt_project.yml` et `profiles.yml` (adapter DuckDB) ;
   - notebook : `main.ipynb` ;
   - optionnel : `requirements.txt` (dbt, notebook), `requirements-dev.txt` (dépendances de test).
2. Optionnel : un `Dockerfile` réduit à
   `FROM ghcr.io/efrei-m2-kraken-bill-carel-hatim/kraken-<type>`.
   Sans Dockerfile, Kraken utilise son image standalone.
3. Ajouter `.github/workflows/ci.yml` (voir [pipeline.md](pipeline.md#déclencheurs)).
   Le secret `KRAKEN_DEPLOY_KEY` est un secret d'organisation : rien à créer.
4. Ajouter `kraken.yml` pour le planifier (voir [manifest.md](manifest.md)), et le
   vérifier en local : `python ../kraken/scripts/render_dag.py --check --manifest kraken.yml`.
5. Pousser sur `main` une première fois, pour que les checks existent.
6. Créer le ruleset de `main` : PR, 1 approbation, checks `kraken / detect`,
   `kraken / lint-test`, `kraken / build-push`, pas de bypass, *Block force pushes*,
   *Restrict deletions*. Ne pas exiger `kraken / deploy`, qui ne tourne pas sur une PR.
7. Ajouter `peauc` en lecture (*Settings → Collaborators*).
8. Rendre le package GHCR du job public (*Package settings → Change visibility*),
   sinon Airflow ne peut pas tirer l'image.

## Modifier la plateforme

Un changement de `kraken` (workflow, scripts, images) s'applique à **tous** les jobs au
prochain run.

1. Branche et PR sur `kraken`. Les checks `tests` et `base-images (…)` doivent être verts.
2. **Avant de fusionner**, rejouer les dépôts d'exemple concernés contre la branche :
   dans le `ci.yml` d'une branche de test du dépôt de job, remplacer `@main` par
   `@<branche de kraken>`, ouvrir une PR (sans la fusionner) et vérifier le résultat :
   - `kraken-sample-python`, `-dbt`, `-notebook`, `kraken-bootstrap` : vert ;
   - `kraken-sample-two-types` : rouge à `detect` ;
   - `kraken-sample-python-broken-manifest` : rouge à `detect` ;
   - `kraken-sample-python-broken-test` : rouge à `lint-test`.
3. Review, merge. Si `images/` a changé, `publish-base-images` republie les images de base.
4. Pour appliquer le changement à un run existant : **Re-run all jobs**
   (*Re-run failed jobs* réutilise l'ancien commit de `kraken`).

## Incidents fréquents

| Symptôme | Cause | Action |
|---|---|---|
| `kraken: aucun type détecté` / `2 types détectés` | fichiers de détection absents ou en double à la racine | garder exactement une règle (voir architecture.md) |
| `ERREUR : kraken.yml ne respecte pas le schéma` | manifeste invalide | corriger le champ indiqué, vérifier avec `--check` |
| `Le Dockerfile du dépôt doit commencer par 'FROM ghcr.io/…/kraken-<type>'` | Dockerfile qui ne part pas de la base du bon type | corriger le `FROM`, ou supprimer le Dockerfile |
| `Trivy : vulnérabilité CRITICAL corrigeable` | dépendance vulnérable | monter la version indiquée dans la colonne *Fixed Version* (artefact `trivy-report`) |
| `n'est pas le dernier commit de main` | vieux run relancé | suivre le dernier run ; pour revenir en arrière, faire un revert |
| `KRAKEN_DEPLOY_KEY est vide ou inaccessible` | secret non passé par `ci.yml` | vérifier le bloc `secrets:` de l'appelant |
| `Échec du push vers deployments après 3 essais` | conflit persistant ou deploy key retirée du bypass | vérifier le ruleset de `deployments`, relancer le dernier run |
| DAG absent d'Airflow | git-sync arrêté, ou mauvais dépôt synchronisé | `docker compose logs git-sync` ; vérifier `GITSYNC_REPO` |
| Tâche Airflow `pull access denied` | package GHCR privé | le rendre public |
