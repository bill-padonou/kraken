# Architecture de Kraken

## Vue d'ensemble

```mermaid
flowchart LR
    dev([Développeur]) -->|PR puis merge| job

    subgraph GH[Organisation GitHub efrei-m2-kraken-bill-carel-hatim]
        job["Dépôt de job<br/>code + kraken.yml (manifeste)<br/>+ ci.yml (10 lignes)"]
        subgraph K[Dépôt kraken]
            wf["kraken.yml<br/>workflow réutilisable"]
            scripts["scripts/detect.py<br/>scripts/render_dag.py"]
            schema["schema/kraken.schema.json"]
            imgs["images/&lt;type&gt;/<br/>Dockerfile.standalone / .base"]
        end
        ghcr[("GHCR<br/>ghcr.io/&lt;org&gt;/&lt;job&gt;:&lt;sha&gt;<br/>ghcr.io/&lt;org&gt;/kraken-&lt;type&gt;")]
        deploy[("Dépôt deployments<br/>dags/&lt;job&gt;.py")]
    end

    job -->|"uses: kraken.yml@main"| wf
    wf -->|detect, manifeste, lint, tests, build, scan| wf
    wf -->|push image main| ghcr
    wf -->|"commit DAG (deploy key)"| deploy
    imgs -->|publish-base-images| ghcr

    subgraph LOCAL[Poste : airflow/docker-compose.yml]
        sync[git-sync] --> af[Airflow<br/>DockerOperator]
    end
    deploy -->|"pull toutes les 30 s"| sync
    af -->|"docker pull :sha@sha256:digest"| ghcr
    af -->|lance le conteneur| run([Exécution planifiée du job])
```

Le déploiement est en mode **pull** : la CI écrit dans `deployments`, Airflow lit
`deployments`. La CI ne se connecte jamais à Airflow.

## Les dépôts

| Dépôt | Contenu | Qui écrit sur `main` |
|---|---|---|
| `kraken` | la plateforme : workflow réutilisable, scripts, schéma, images, Airflow, docs | humains, par PR relue |
| `deployments` | **uniquement** les DAGs générés, `dags/<job>.py` | la CI (deploy key, bypass du ruleset) ; humains par PR |
| `kraken-bootstrap`, `kraken-sample-python`, `-dbt`, `-notebook` | des jobs : code, `kraken.yml`, `ci.yml` minimal | humains, par PR relue |
| `kraken-sample-two-types`, `-python-broken-test`, `-python-broken-manifest` | variantes cassées pour démontrer les gates | humains, par PR relue |

## Arborescence de `kraken` (chemins imposés, sujet p.4)

```
kraken/
├── .github/workflows/
│   ├── kraken.yml                # workflow réutilisable (on: workflow_call)
│   ├── ci.yml                    # CI de kraken lui-même (tests, images de base)
│   └── publish-base-images.yml   # publie ghcr.io/<org>/kraken-<type> sur main
├── images/
│   ├── python/    Dockerfile.standalone  Dockerfile.base
│   ├── dbt/       Dockerfile.standalone  Dockerfile.base
│   └── notebook/  Dockerfile.standalone  Dockerfile.base
├── scripts/
│   ├── detect.py                 # type du job : dbt | notebook | python
│   └── render_dag.py             # kraken.yml → DAG Airflow (et --check)
├── schema/kraken.schema.json     # JSON Schema du manifeste
├── airflow/
│   ├── docker-compose.yml        # Airflow + git-sync de deployments
│   └── Dockerfile                # apache/airflow + provider Docker
├── tests/                        # tests de detect, render_dag, schéma
└── docs/                         # cette documentation
```

## Les images

Pour chaque type, deux Dockerfiles partent uniquement d'images officielles
(`python:3.12-slim`) et s'exécutent avec l'utilisateur non-root `app` :

- **standalone** : construit un dépôt de job qui n'a pas de Dockerfile. Build en
  3 étapes : dépendances dans un venv, copie du code puis suppression de tout ce qui
  est inutile à l'exécution (`.git`, `tests`, `Dockerfile`, `kraken.yml`,
  `requirements*`, caches), image finale avec seulement le venv et le code utile.
- **base** : même comportement via `ONBUILD`. Un dépôt de job peut se contenter de
  `FROM ghcr.io/efrei-m2-kraken-bill-carel-hatim/kraken-<type>`. Elle se construit seule,
  sans contexte : `docker build -t kraken-dbt - < images/dbt/Dockerfile.base`.

| Type | Détection (racine du dépôt) | Exécution | Dépendances |
|---|---|---|---|
| dbt | `dbt_project.yml` | `dbt build` (DuckDB, `DBT_PROFILES_DIR=/app`) | dbt-core 1.12.7, dbt-duckdb 1.11.1, `requirements.txt` optionnel |
| notebook | `main.ipynb` | `papermill main.ipynb output/main.out.ipynb` | papermill 2.6.0, ipykernel 6.29.5, `requirements.txt` optionnel |
| python | `requirements.txt` **et** `app/main.py` | `python -m app.main` | `requirements.txt` |

Les versions de dbt et de papermill sont les mêmes en CI et dans les images : la CI
teste ce que l'image exécutera.

## Traçabilité

| Lien | Où le lire |
|---|---|
| commit → image | tag `:<sha>` et label OCI `org.opencontainers.image.revision` |
| image → dépôt | label OCI `org.opencontainers.image.source` |
| DAG → image | `image='ghcr.io/<org>/<job>:<sha>@sha256:<digest>'` : Docker tire le digest, immuable |
| DAG → commit | tag Airflow `commit:<sha>` ; message du commit dans `deployments` : `deploy <job> <sha>` |
