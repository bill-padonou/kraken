# Pipeline CI/CD

Défini une seule fois dans [`.github/workflows/kraken.yml`](../.github/workflows/kraken.yml),
appelé par chaque dépôt de job.

## Déclencheurs

Le `ci.yml` d'un dépôt de job (sujet p.3) :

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

| Événement | detect + manifeste | lint + tests | build + scan Trivy | push GHCR | deploy |
|---|---|---|---|---|---|
| **pull request** | ✅ | ✅ | ✅ | ❌ | ❌ |
| **push sur `main`** (= merge d'une PR) | ✅ | ✅ | ✅ | ✅ | ✅ si `kraken.yml` existe |

Une PR teste tout ce qui peut l'être sans rien publier : ni image, ni DAG.
Les permissions viennent de l'appelant (`contents: read`, `packages: write`) ;
le secret `KRAKEN_DEPLOY_KEY` est passé explicitement.

## Les étapes

```
detect ──► lint-test ──► build-push ──► deploy
```

Un échec à n'importe quelle étape arrête la suite (`needs:`) : pas d'image publiée,
pas de déploiement.

### 1. `detect`

- `scripts/detect.py` : exactement une règle doit correspondre à la racine du dépôt.
  Sinon le pipeline échoue avec un message qui liste les types trouvés :
  `kraken: 2 types détectés (dbt, python) — un dépôt doit correspondre à exactement un type.`
- **Validation du manifeste** : `render_dag.py --check --manifest kraken.yml`.
  Le manifeste est lu avec PyYAML, validé contre `schema/kraken.schema.json`, puis
  passé aux mêmes contrôles que lors du déploiement (bornes du cron…), sans rien écrire.
  Sans `kraken.yml`, l'étape ne fait rien : le job est testé et construit, mais pas déployé.

### 2. `lint-test`

| Type | Lint | Tests | Artefact (preuve) |
|---|---|---|---|
| python | `ruff check .` | `pytest -m "not quality"` puis **porte qualité** `pytest -m quality`, avec couverture | `test-report` (JUnit unitaires + qualité), `coverage-report` |
| dbt | `sqlfluff lint models macros tests… --dialect duckdb` | `dbt build` (run + test) | `dbt-artifacts` (`run_results.json`, `manifest.json`…) |
| notebook | `nbqa ruff main.ipynb` | exécution `papermill` (smoke run) | `notebook-executed` |

- Les dépendances du job viennent de `requirements.txt` puis `requirements-dev.txt` s'ils existent.
- Les outils de la plateforme (ruff, pytest, pytest-cov, dbt, sqlfluff, papermill) sont
  installés par Kraken : un dépôt de job n'a rien à ajouter.
- Un dépôt python sans test unitaire, ou sans porte qualité, n'échoue pas : un
  avertissement est affiché.
- Les artefacts sont publiés **même en cas d'échec** (`if: always()`).

### 3. `build-push`

1. **Choix du Dockerfile** : le `Dockerfile` du dépôt s'il existe. Sa première
   instruction doit être `FROM ghcr.io/<org>/kraken-<type détecté>`, sinon échec.
   Sans Dockerfile : `images/<type>/Dockerfile.standalone`, avec le dépôt comme contexte.
   Le clone de `kraken` est retiré du contexte avant le build.
2. **Build local** de `ghcr.io/<org>/<job>:<sha>`, avec les labels OCI
   `org.opencontainers.image.revision` et `org.opencontainers.image.source`.
3. **Scan Trivy (bonus, gate bloquant)** : une vulnérabilité **CRITICAL corrigeable**
   bloque le pipeline. Les HIGH sont rapportées sans bloquer (l'image officielle
   `python:3.12-slim` en contient, qu'un job ne peut pas corriger). Artefact `trivy-report`.
4. **Push sur GHCR**, sur `main` uniquement. Le digest de l'image est transmis à `deploy`.

### 4. `deploy` (sur `main` uniquement)

1. Garde : seul le **dernier commit de `main`** est déployé. Relancer un vieux run
   échoue ; pour revenir en arrière, on fait un `git revert` (voir le runbook).
2. `render_dag.py` génère `dags/<job>.py` (DockerOperator, image `:<sha>@sha256:<digest>`).
3. Commit dans `deployments` avec la deploy key `KRAKEN_DEPLOY_KEY`.
   En cas de push rejeté (deux déploiements simultanés) : `pull --rebase` puis nouvel
   essai, trois fois au plus. Les déploiements d'une même organisation sont sérialisés
   (`concurrency`).
4. git-sync récupère le DAG (30 s), Airflow le planifie.

## Gates bloquants pour le merge

Les rulesets de chaque dépôt de job exigent `kraken / detect`, `kraken / lint-test` et
`kraken / build-push`, plus une review. Une PR ne peut donc pas être fusionnée si :

| Défaut | Bloqué par | Démontré par |
|---|---|---|
| deux types de job | `detect` | [`kraken-sample-two-types`](https://github.com/efrei-m2-kraken-bill-carel-hatim/kraken-sample-two-types/actions/runs/47007235428) |
| manifeste invalide | `detect` (schéma + `render_dag --check`) | [`kraken-sample-python-broken-manifest`](https://github.com/efrei-m2-kraken-bill-carel-hatim/kraken-sample-python-broken-manifest/actions/runs/47007250235) |
| test en échec | `lint-test` | [`kraken-sample-python-broken-test`](https://github.com/efrei-m2-kraken-bill-carel-hatim/kraken-sample-python-broken-test/actions/runs/47007241034) |
| donnée invalide (doublon, bornes…) | `lint-test`, porte qualité pandera | PR « doublon Bastide » sur `kraken-bootstrap` |
| erreur de lint | `lint-test` | — |
| Dockerfile qui ne part pas de la base Kraken | `build-push` | — |
| vulnérabilité CRITICAL corrigeable | `build-push`, scan Trivy | PR `pyyaml==5.3.1` sur un sample |

## Preuves d'exécution

Runs de `main`, verts de bout en bout. Les artefacts sont en bas de chaque page de run
(conservés 90 jours).

| Job | Run | Artefacts | Durée des jobs |
|---|---|---|---|
| python | [kraken-sample-python #46953112850](https://github.com/efrei-m2-kraken-bill-carel-hatim/kraken-sample-python/actions/runs/46953112850) | `test-report`, `coverage-report` | detect 8 s, lint-test 19 s, build-push 53 s, deploy 13 s |
| dbt | [kraken-sample-dbt #46936653655](https://github.com/efrei-m2-kraken-bill-carel-hatim/kraken-sample-dbt/actions/runs/46936653655) | `dbt-artifacts` | detect 9 s, lint-test 35 s, build-push 53 s, deploy 12 s |
| notebook | [kraken-sample-notebook #46862193244](https://github.com/efrei-m2-kraken-bill-carel-hatim/kraken-sample-notebook/actions/runs/46862193244) | `notebook-executed` | detect 8 s, lint-test 35 s, build-push 56 s, deploy 13 s |
| plateforme | [kraken (kraken-ci) #47001692125](https://github.com/efrei-m2-kraken-bill-carel-hatim/kraken/actions/runs/47001692125) | `kraken-test-report` | tests + build des 3 images de base |

Pipelines complets en 1 min 35 à 1 min 50, sous l'objectif des 3 minutes.

DAGs déployés : [`deployments/dags`](https://github.com/efrei-m2-kraken-bill-carel-hatim/deployments/tree/main/dags).
