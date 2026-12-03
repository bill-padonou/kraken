# Architecture de Kraken

## Vue d'ensemble

```mermaid
flowchart LR
    dev([Développeur]) -->|PR puis merge| job

    subgraph GH[Organisation GitHub efrei-m2-kraken-bill-carel-hatim]
        job["Dépôt de job<br/>code + kraken.yml (manifeste)<br/>+ ci.yml minimal"]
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
    wf -->|detect, manifeste, lint, tests, build, scan Trivy| wf
    wf -->|push image, main seulement| ghcr
    wf -->|"commit DAG (deploy key)"| deploy
    imgs -->|publish-base-images| ghcr

    subgraph LOCAL[Poste : airflow/docker-compose.yml]
        sync[git-sync] --> af[Airflow<br/>DockerOperator]
    end
    deploy -->|"pull toutes les 30 s"| sync
    af -->|"docker pull :sha@sha256:digest"| ghcr
    af -->|lance le conteneur| run([Exécution planifiée du job])
```

Trois principes structurent l'architecture :

1. **Toute l'intelligence est dans `kraken`.** Un dépôt de job ne contient que son code,
   son manifeste et un `ci.yml` qui appelle `kraken.yml@main`. Corriger ou durcir le
   pipeline se fait à un seul endroit.
2. **Git est la source de vérité, à chaque étage.** Le code est dans le dépôt du job, la
   configuration de planification dans `kraken.yml`, ce qui tourne dans `deployments`.
3. **Déploiement en mode pull.** La CI écrit dans `deployments`, Airflow lit
   `deployments` via git-sync. **La CI ne se connecte jamais à Airflow** : aucun
   identifiant Airflow dans GitHub, et Airflow peut redémarrer sans perdre l'état voulu.

## Les dépôts

| Dépôt | Contenu | Qui écrit sur `main` |
|---|---|---|
| `kraken` | la plateforme : workflow réutilisable, scripts, schéma, images, Airflow, docs | humains, par PR relue |
| `deployments` | **uniquement** les DAGs générés, `dags/<job>.py` | la CI (deploy key, bypass du ruleset) ; humains par PR |
| `kraken-bootstrap`, `kraken-sample-python`, `-dbt`, `-notebook` | des jobs : code, `kraken.yml`, `ci.yml` minimal | humains, par PR relue |
| `kraken-sample-two-types`, `-python-broken-test`, `-python-broken-manifest` dépôts volontairement invalides, qui vérifient que chaque gate bloque | humains, par PR relue |

## Arborescence de `kraken`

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

## Le pipeline, job par job

```mermaid
flowchart LR
    subgraph D[detect]
        d1[detect.py<br/>type du job] --> d2[render_dag.py --check<br/>schéma + règles]
    end
    subgraph L[lint-test]
        l1[lint<br/>ruff / sqlfluff / nbqa] --> l2[tests<br/>pytest + qualité / dbt build / papermill]
    end
    subgraph B[build-push]
        b1[choix et contrôle<br/>du Dockerfile] --> b2[build local] --> b3[scan Trivy] --> b4[push GHCR<br/>main seulement]
    end
    subgraph P[deploy · main seulement]
        p1[garde : dernier<br/>commit de main] --> p2[render_dag.py<br/>dags/&lt;job&gt;.py] --> p3[commit + push<br/>deployments]
    end
    D --> L --> B --> P
```

Chaque job dépend du précédent (`needs`) : un échec arrête tout ce qui suit. Ce qui
coûte le moins cher est vérifié en premier (type et manifeste en quelques secondes,
build et scan en dernier). Sur une PR, tout tourne sauf le push et le deploy.

| Job | Clone de `kraken` | Permissions | Sorties transmises |
|---|---|---|---|
| `detect` | oui (`ref: job.workflow_sha`) | `contents: read` | `job_type` |
| `lint-test` | non | `contents: read` | artefacts : rapports JUnit, couverture, `dbt-artifacts`, notebook exécuté |
| `build-push` | oui, puis **supprimé** avant le build | `contents: read`, `packages: write` | `digest` de l'image ; artefact `trivy-report` |
| `deploy` | oui | `contents: read` + deploy key SSH | commit `deploy <job> <sha>` dans `deployments` |

`ref: job.workflow_sha` garantit que les scripts exécutés viennent **du même commit**
que le workflow appelé : workflow et scripts ne peuvent pas diverger.

## Le manifeste : du `kraken.yml` au DAG

```mermaid
flowchart LR
    y[kraken.yml] -->|yaml.safe_load| m[dict Python]
    m -->|validate_schema| s{schema/<br/>kraken.schema.json}
    s -->|forme, types, bornes,<br/>clés inconnues| r{render}
    r -->|bornes cron, plages,<br/>image, commit| t[gabarit DAG<br/>valeurs via repr]
    t -->|--check| ok([« manifeste valide »])
    t -->|déploiement| f[dags/&lt;job&gt;.py]
```

Le même chemin sert en PR (`--check`, dans `detect`) et au déploiement : un manifeste
validé en PR ne peut pas être refusé au `deploy`. Les valeurs sont insérées dans le
gabarit avec `repr()` après validation par regex, ce qui empêche d'injecter du code
Python dans le DAG via le manifeste. Détail des règles : [manifest.md](manifest.md) ;
justification des bornes : [strategy.md](strategy.md#52-un-json-schema-pour-le-manifeste-avec-des-bornes-maximales).

## Les images

```mermaid
flowchart TB
    py[python:3.12-slim<br/>image officielle]
    py --> base["Dockerfile.base<br/>venv + outils du type + ONBUILD<br/>→ ghcr.io/&lt;org&gt;/kraken-&lt;type&gt;"]
    py --> sa["Dockerfile.standalone<br/>3 étapes : deps → src → finale"]
    base -->|"FROM … (Dockerfile du dépôt)"| j1[image du job<br/>ghcr.io/&lt;org&gt;/&lt;job&gt;:&lt;sha&gt;]
    sa -->|dépôt sans Dockerfile| j1
```

Pour chaque type, deux Dockerfiles partent uniquement de l'image officielle
`python:3.12-slim` et s'exécutent avec l'utilisateur non-root `app` (uid 1000) :

- **standalone** : construit un dépôt de job qui n'a pas de Dockerfile. Build en
  3 étapes : dépendances dans un venv, copie du code puis suppression de tout ce qui
  est inutile à l'exécution (`.git`, `tests`, `Dockerfile`, `kraken.yml`,
  `requirements*`, caches), image finale avec seulement le venv et le code utile.
- **base** : même comportement via `ONBUILD`. Un dépôt de job peut se contenter de
  `FROM ghcr.io/efrei-m2-kraken-bill-carel-hatim/kraken-<type>`. Elle se construit seule,
  sans contexte : `docker build -t kraken-dbt - < images/dbt/Dockerfile.base`.
  `build-push` refuse un Dockerfile de dépôt qui ne commence pas par ce `FROM`.

| Type | Détection (racine du dépôt) | Exécution | Dépendances |
|---|---|---|---|
| dbt | `dbt_project.yml` | `dbt build` (DuckDB, `DBT_PROFILES_DIR=/app`) | dbt-core 1.12.7, dbt-duckdb 1.11.1, `requirements.txt` optionnel |
| notebook | `main.ipynb` | `papermill main.ipynb output/main.out.ipynb` | papermill 2.6.0, ipykernel 6.29.5, `requirements.txt` optionnel |
| python | `requirements.txt` **et** `app/main.py` | `python -m app.main` | `requirements.txt` |

Les versions de dbt et de papermill sont les mêmes en CI et dans les images : la CI
teste ce que l'image exécutera. Ce qui a été durci et pourquoi :
[strategy.md](strategy.md#53-des-images-plus-sûres-plus-petites-et-reproductibles).

## Airflow local

```mermaid
flowchart LR
    gh[(deployments<br/>sur GitHub)] -->|HTTPS, toutes les 30 s| gs[git-sync]
    gs -->|"volume dags<br/>/git/current (lien atomique)"| af[airflow standalone<br/>lecture seule]
    af -->|/var/run/docker.sock| dk[Docker de l'hôte]
    dk -->|docker run image@digest| c([conteneur du job])
```

- **git-sync** clone `deployments/main` dans un volume partagé ; le lien `current`
  bascule d'un coup vers la nouvelle version, Airflow ne lit jamais un clone à moitié écrit.
- **Airflow** (`apache/airflow:3.3.2` + provider Docker) monte ce volume en **lecture
  seule** : il ne peut pas modifier ce qui doit tourner.
- Le **DockerOperator** lance les conteneurs des jobs sur le Docker de l'hôte via le
  socket (`group_add: DOCKER_GID` donne le droit d'y accéder). Conteneur supprimé en cas
  de succès, conservé en cas d'échec pour l'analyse.

## Sécurité : qui peut faire quoi

| Acteur | Peut | Ne peut pas |
|---|---|---|
| Développeur | ouvrir une PR, relire celle des autres | pousser sur `main` (rulesets, pas de bypass, administrateurs compris) ; approuver sa propre PR |
| Workflow sur une PR | lire le code, construire et scanner l'image | pousser une image, déployer (le job `deploy` ne tourne pas) |
| Job `build-push` sur `main` | pousser `ghcr.io/<org>/<job>` avec le `GITHUB_TOKEN` | écrire dans un autre dépôt |
| Job `deploy` sur `main` | pousser dans `deployments` avec la deploy key | écrire dans un autre dépôt que `deployments` ; déployer un commit qui n'est plus le dernier de `main` |
| Airflow | lire `deployments`, tirer les images publiques, lancer des conteneurs | modifier `deployments` (volume en lecture seule) ; être contacté par la CI |

Secrets : `KRAKEN_DEPLOY_KEY` est un secret d'organisation, passé explicitement par le
`ci.yml` de chaque job. Le `GITHUB_TOKEN` suffit pour GHCR. Les secrets des jobs vont dans
les Connections / Variables Airflow, jamais dans `kraken.yml` (le champ `env` est réservé
aux valeurs non secrètes, il est visible dans le DAG).

## Traçabilité

| Lien | Où le lire |
|---|---|
| commit → image | tag `:<sha>` et label OCI `org.opencontainers.image.revision` |
| image → dépôt | label OCI `org.opencontainers.image.source` |
| DAG → image | `image='ghcr.io/<org>/<job>:<sha>@sha256:<digest>'` : Docker tire le digest, immuable |
| DAG → commit | tag Airflow `commit:<sha>` ; message du commit dans `deployments` : `deploy <job> <sha>` |
| image → vulnérabilités | artefact `trivy-report` du run qui l'a construite |

Depuis un run Airflow, on remonte donc au commit exact du job, à son run de CI (tests,
couverture, scan) et à l'image exacte exécutée.
