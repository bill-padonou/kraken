# Kraken

**Plateforme de déploiement continu pour jobs data.** Poussez un job Python, dbt ou
notebook sur `main` : Kraken le teste, le conteneurise, le scanne et le planifie dans
Airflow. Aucun geste manuel entre le merge et l'exécution planifiée.

```
dépôt de job ─► detect ─► lint-test ─► build-push ─► deploy ─► deployments ─► git-sync ─► Airflow
```

## Fonctionnalités

- **Un pipeline pour tous les jobs** : un workflow GitHub Actions réutilisable, appelé
  en quelques lignes depuis chaque dépôt.
- **Détection automatique du type** : python, dbt (DuckDB) ou notebook, selon les
  fichiers présents à la racine.
- **Manifeste validé dès la pull request** : `kraken.yml` est vérifié contre un JSON
  Schema et des règles de cron, avec toutes les erreurs affichées d'un coup.
- **Images durcies** : utilisateur non-root, build multi-étapes, aucun fichier de
  développement embarqué, versions d'outils identiques en CI et à l'exécution.
- **Scan de vulnérabilités** : Trivy bloque toute vulnérabilité critique corrigeable
  avant la publication de l'image.
- **Déploiement GitOps** : les DAGs sont générés dans un dépôt `deployments` que
  Airflow synchronise ; la CI n'a jamais accès à Airflow.
- **Traçabilité complète** : chaque DAG est épinglé sur l'image exacte
  (`:<sha>@sha256:<digest>`) et tagué avec le commit qui l'a produit.

## Démarrage rapide : planifier un job

### 1. Organiser le code

Exactement un type doit correspondre, à la racine du dépôt :

| Type | Fichiers requis | Commande exécutée |
|---|---|---|
| python | `requirements.txt` **et** `app/main.py` | `python -m app.main` |
| dbt | `dbt_project.yml` (+ `profiles.yml`, adapter DuckDB) | `dbt build` |
| notebook | `main.ipynb` | `papermill main.ipynb output/main.out.ipynb` |

### 2. Décrire la planification dans `kraken.yml`

```yaml
schedule: "0 6 * * *"     # obligatoire : cron à 5 champs ou @daily, @hourly…
retries: 2                # 0 à 10, défaut 0
retry_delay_minutes: 5    # 1 à 1440, défaut 5
timeout_minutes: 30       # 1 à 1440, défaut 60
env:                      # variables non secrètes, valeurs entre guillemets
  SOURCE_URL: "https://…"
```

Sans `kraken.yml`, le job est testé et construit, mais pas déployé.
Référence complète : [docs/manifest.md](docs/manifest.md).

### 3. Appeler Kraken depuis `.github/workflows/ci.yml`

```yaml
name: ci
on:
  push:
    branches: [main]
  pull_request:
permissions:
  contents: read
  packages: write
jobs:
  kraken:
    uses: efrei-m2-kraken-bill-carel-hatim/kraken/.github/workflows/kraken.yml@main
    secrets:
      KRAKEN_DEPLOY_KEY: ${{ secrets.KRAKEN_DEPLOY_KEY }}
```

### 4. (Optionnel) Un Dockerfile

Sans Dockerfile, Kraken construit l'image avec son Dockerfile standalone. Pour
personnaliser l'image, partez de l'image de base du type ; ses instructions `ONBUILD`
copient le code et installent les dépendances :

```dockerfile
FROM ghcr.io/efrei-m2-kraken-bill-carel-hatim/kraken-python
```

Tout autre `FROM` est refusé par le pipeline.

Ouvrez une pull request : les checks `kraken / detect`, `kraken / lint-test` et
`kraken / build-push` s'exécutent. Après le merge, le job apparaît dans Airflow en
une minute environ. Checklist complète (ruleset, visibilité du package) :
[docs/runbook.md](docs/runbook.md#ajouter-un-job).

## Le pipeline

| Étape | Pull request | `main` | Échoue si… |
|---|---|---|---|
| `detect` | ✅ | ✅ | aucun ou plusieurs types détectés ; manifeste invalide |
| `lint-test` | ✅ | ✅ | lint, tests, contrôles qualité, `dbt build` ou exécution du notebook en échec |
| `build-push` | build + scan | build + scan + **publication** | `FROM` non conforme ; vulnérabilité CRITICAL corrigeable |
| `deploy` | — | ✅ | le commit n'est plus le dernier de `main` ; clé de déploiement absente |

Chaque étape dépend de la précédente : un échec arrête la chaîne, sans image publiée
ni DAG déployé. Détails : [docs/pipeline.md](docs/pipeline.md).

## Structure du dépôt

```
kraken/
├── .github/workflows/
│   ├── kraken.yml                # workflow réutilisable appelé par les dépôts de jobs
│   ├── ci.yml                    # CI de la plateforme : lint, tests, images de base
│   └── publish-base-images.yml   # publie ghcr.io/<org>/kraken-<type>
├── scripts/
│   ├── detect.py                 # détecte le type d'un dépôt de job
│   └── render_dag.py             # kraken.yml → DAG Airflow ; --check pour valider
├── schema/kraken.schema.json     # JSON Schema du manifeste
├── images/<type>/
│   ├── Dockerfile.base           # image de base (ONBUILD), publiée sur GHCR
│   └── Dockerfile.standalone     # image multi-étapes pour les dépôts sans Dockerfile
├── airflow/
│   ├── docker-compose.yml        # Airflow + git-sync du dépôt deployments
│   └── Dockerfile                # apache/airflow + provider Docker
├── tests/                        # tests de detect.py, render_dag.py et du schéma
└── docs/                         # documentation
```

## Développement

Prérequis : Python 3.12, Docker.

```bash
python -m venv .venv && . .venv/bin/activate
pip install pyyaml==6.0.3 jsonschema==4.26.0 pytest==8.4.2 ruff==0.14.3

pytest -q                     # tests
ruff check scripts tests      # lint

# Utiliser les scripts sur un dépôt de job
python scripts/detect.py ../mon-job
python scripts/render_dag.py --check --manifest ../mon-job/kraken.yml

# Construire une image de base, sans contexte
docker build -t kraken-python - < images/python/Dockerfile.base
```

### Lancer Airflow en local

```bash
cd airflow
docker compose up -d --build      # http://localhost:8080
```

| Variable | Défaut | Rôle |
|---|---|---|
| `AIRFLOW_PORT` | `8080` | port publié sur le poste |
| `DOCKER_GID` | `986` | GID du socket Docker de l'hôte (`stat -c %g /var/run/docker.sock`) |

Les DAGs apparaissent environ une minute après un déploiement, en pause.

## Contribuer

Un changement de Kraken s'applique à **tous** les jobs au prochain run.

1. Travaillez sur une branche et ouvrez une pull request vers `main`.
2. Les checks `tests` et `base-images (python|dbt|notebook)` doivent être verts, et la
   PR approuvée par un autre membre de l'équipe.
3. Avant de fusionner, rejouez les dépôts d'exemple contre votre branche
   ([docs/runbook.md](docs/runbook.md#modifier-la-plateforme)).

## Documentation

| Document | Contenu |
|---|---|
| [strategy.md](docs/strategy.md) | choix techniques, durcissement de la plateforme, fonctionnement de l'équipe |
| [architecture.md](docs/architecture.md) | schémas, dépôts, images, sécurité, traçabilité |
| [pipeline.md](docs/pipeline.md) | étapes, checks bloquants, exemples d'exécutions |
| [manifest.md](docs/manifest.md) | référence de `kraken.yml` |
| [runbook.md](docs/runbook.md) | déployer, revenir en arrière, ajouter un job, incidents |

## Dépôts associés

| Dépôt | Rôle |
|---|---|
| `deployments` | DAGs générés (`dags/<job>.py`), écrits uniquement par la CI |
| `kraken-bootstrap` | job python de référence, avec contrôles qualité pandera |
| `kraken-sample-python`, `-dbt`, `-notebook` | un exemple valide par type |
| `kraken-sample-two-types`, `-python-broken-test`, `-python-broken-manifest` | dépôts volontairement invalides, qui vérifient que chaque check bloque |
