# Stratégie CI/CD de Kraken

> Choix techniques de la plateforme, comparés aux alternatives du marché.
> Objectif : **aucun geste manuel entre un commit et une exécution planifiée**.

## 1. Le besoin, et les critères de choix

Kraken prend n'importe quel dépôt de job data (python, dbt, notebook), le vérifie,
le conteneurise et le planifie. Les outils retenus doivent donc :

| Critère | Ce qu'on mesure concrètement |
|---|---|
| **Efficacité** | temps d'un pipeline complet, temps de mise en place, coût pour des dépôts publics, temps entre un merge et la planification |
| **Maintenabilité** | une seule définition du pipeline pour tous les jobs, configuration versionnée et relue par PR, lisibilité pour un nouvel arrivant, taille de l'écosystème |
| Sécurité | gestion des secrets, droits minimaux, traçabilité commit → image → DAG |
| Intégration | registre d'images, protection de branche, déploiement GitOps |

Les deux premiers critères sont prioritaires ; les deux autres départagent les cas
d'égalité.

## 2. Outil de CI : GitHub Actions

### Comparaison

| Critère | **GitHub Actions** (retenu) | GitLab CI | Jenkins |
|---|---|---|---|
| Mise en place | rien à installer : runners hébergés, gratuits et illimités pour des dépôts publics | runners partagés de gitlab.com (quota de minutes) ou runner à installer | serveur à installer, sécuriser et mettre à jour, agents à gérer |
| Un pipeline pour N dépôts | **workflow réutilisable** (`on: workflow_call`) : chaque job appelle `kraken.yml@main` en 10 lignes | `include:` / composants CI, équivalent | bibliothèque partagée Groovy, plus lourde à écrire et à tester |
| Registre d'images | **GHCR** intégré, authentification par `GITHUB_TOKEN` (aucun secret à créer) | GitLab Container Registry intégré, équivalent | registre externe à brancher, identifiants à gérer |
| Protection de `main` | rulesets : PR, review, checks requis, bypass limité à une deploy key | protected branches + merge request approvals, équivalent | dépend de la forge Git, pas de Jenkins |
| Secrets | secrets d'organisation, de dépôt et d'environnement ; jamais affichés dans les logs | variables protégées et masquées, équivalent | plugin Credentials, à administrer |
| Configuration | YAML dans le dépôt, relu par PR | YAML dans le dépôt, relu par MR | `Jenkinsfile` dans le dépôt, mais la configuration du serveur reste hors Git |
| Écosystème | Marketplace d'actions (checkout, build-push, upload-artifact…) | catalogue plus restreint | très grand nombre de plugins, de qualité et de maintenance inégales |

### Pourquoi GitHub Actions

- **Efficacité.** Aucun serveur à maintenir, et le pipeline complet d'un job tourne en
  **1 min 35 à 1 min 50** sur `main` (mesuré sur les 3 dépôts d'exemple, voir
  [pipeline.md](pipeline.md#exemples-dexécutions)), sous l'objectif des 3 minutes.
  Une PR obtient son verdict (detect → lint → tests → build → scan) sans attendre.
- **Maintenabilité.** Tout le pipeline vit dans **un seul fichier**,
  `.github/workflows/kraken.yml`. Ajouter une étape (validation du manifeste, scan
  Trivy…) la donne à tous les jobs au prochain run, sans toucher un seul dépôt de job.
  Le code, les images, le registre, les reviews et la CI sont au même endroit.
- **Limite assumée.** On dépend de la disponibilité de GitHub : une panne d'Actions
  (déjà rencontrée) bloque tous les déploiements. Avec Jenkins on maîtriserait
  l'infrastructure, mais au prix d'un serveur à exploiter, ce qui n'est pas justifié ici.

## 3. Orchestrateur : Apache Airflow

### Comparaison

| Critère | **Airflow** (retenu) | Dagster | Prefect |
|---|---|---|---|
| Modèle | DAG de tâches planifiées (cron) | graphe d'*assets* (données produites) | flows Python, planification par déploiements |
| Lancer un conteneur par job | `DockerOperator` (provider officiel), `KubernetesPodOperator` pour un passage à Kubernetes | possible (`dagster-docker`), moins direct pour une image arbitraire | possible (workers Docker), configuration plus spécifique |
| Déploiement GitOps | les DAGs sont des fichiers Python dans un dossier : **git-sync** du dépôt `deployments` suffit | code chargé comme *code location*, redéploiement à prévoir | déploiements enregistrés via API/CLI : la CI devrait se connecter au serveur |
| Mapping avec le manifeste | `schedule`, `retries`, `retry_delay`, `execution_timeout` existent tels quels | équivalents, noms différents | équivalents, noms différents |
| Maturité, écosystème | standard du marché, Apache, très nombreux providers | plus récent, forte croissance | plus récent |
| Interface | historique des runs, logs par tâche, relance | très riche côté lignée des données | riche |

### Pourquoi Airflow

- **Efficacité.** Le modèle « un fichier DAG dans un dossier » rend le déploiement
  **pull** trivial : la CI écrit un fichier dans `deployments`, git-sync le récupère,
  Airflow le planifie. **La CI ne se connecte jamais à Airflow** : pas de
  credentials Airflow dans GitHub. Avec Prefect, il faudrait appeler son API depuis la CI.
- **Maintenabilité.** Les DAGs sont **générés** par `scripts/render_dag.py` à partir
  d'un gabarit unique : 30 lignes de Python lisibles, identiques pour tous les jobs.
  Chaque champ du manifeste a un équivalent Airflow direct, donc le gabarit reste trivial.
  Airflow est le plus répandu des trois : documentation, providers et recrutement.
- **Limite assumée.** Airflow est plus lourd à faire tourner que Prefect en local, et
  son modèle « tâches » ne décrit pas la lignée des données comme les *assets* de
  Dagster. Pour planifier des conteneurs opaques, ce n'est pas un manque.

## 4. Stratégie retenue

```
dépôt job → detect → manifeste → lint → tests → build → scan Trivy → GHCR → DAG → deployments → git-sync → Airflow
```

1. **Une plateforme, des dépôts de jobs minimaux.** Chaque dépôt de job n'a qu'un
   `ci.yml` de 10 lignes qui appelle `kraken.yml@main`. Toute l'intelligence est dans `kraken`.
2. **Échouer tôt.** Ordre des gates : détection et manifeste (secondes) → lint → tests et
   porte qualité → build → scan. Un échec arrête tout : pas d'image, pas de déploiement.
3. **Même verdict en PR et sur `main`.** La PR exécute tout sauf le push et le deploy ;
   `main` exécute les mêmes contrôles avant de publier. Le manifeste est validé par le
   même script (`render_dag.py --check`) en PR et au deploy.
4. **Traçabilité de bout en bout.** Image `ghcr.io/<org>/<job>:<sha>` avec labels OCI
   `revision` et `source` ; DAG épinglé sur `:<sha>@sha256:<digest>` et tagué
   `commit:<sha>`. Depuis un run Airflow, on remonte au commit exact.
5. **GitOps.** `deployments` ne contient que des DAGs générés. Seule la deploy key de la
   CI peut y pousser ; les humains passent par PR. Le rollback est un `git revert` dans
   le dépôt du job, jamais une modification à la main de `deployments`.
6. **Secrets hors du code.** `KRAKEN_DEPLOY_KEY` est un secret d'organisation ; les
   secrets des jobs vont dans les Connections/Variables Airflow, jamais dans `kraken.yml`.

## 5. Durcissement : ce qu'on a renforcé, et pourquoi

La première version de Kraken faisait déjà tourner le pipeline de bout en
bout. En la relisant comme un attaquant ou comme un utilisateur maladroit, on a trouvé
des trous : des erreurs découvertes trop tard, des images trop grosses et trop permissives,
des valeurs acceptées sans contrôle. Les renforcements ci-dessous ont été faits par PR
relue, dans cet ordre (commits `2b5b332`, `9fef355`, `c58f40e`, `bb6f6eb`).

### 5.1 Valider le manifeste dès `detect`, en réutilisant `render_dag.py`

**Le problème.** Au départ, `kraken.yml` n'était lu qu'**une seule fois**, dans le job
`deploy`, par `render_dag.py`. Conséquences :

- une PR avec un manifeste faux (`retries: deux`) était **verte** : aucun job ne lisait
  le manifeste sur une PR, puisque `deploy` ne tourne que sur `main` ;
- l'erreur n'apparaissait qu'**après le merge**, une fois l'image construite et poussée
  sur GHCR : on avait une image publiée sans DAG, et un `main` rouge à réparer.

**Ce qu'on a fait.**

1. **Un mode `--check` dans `render_dag.py`** plutôt qu'un second validateur.
   `--check` exécute exactement le même chemin que le déploiement (lecture PyYAML,
   validation, puis `render()`), mais sans écrire de fichier. Comme `render()` exige un
   `dag_id`, une image et un commit, on lui passe des **valeurs factices qui respectent
   les regex** (`CHECK_DAG_ID = "check"`, `CHECK_COMMIT = "0000000"`,
   `CHECK_IMAGE = "ghcr.io/kraken/check:0000000@sha256:000…"`). Les arguments
   `--dag-id`, `--image`, `--commit`, `--out-dir` ne sont obligatoires que sans `--check`.
2. **Une étape dans le job `detect`** du workflow, juste après `detect.py` :

   ```yaml
   - name: Valider le manifeste kraken.yml
     run: |
       if [ ! -f kraken.yml ]; then echo "Pas de kraken.yml : rien à valider"; exit 0; fi
       pip install -q pyyaml==6.0.3 jsonschema==4.26.0
       python3 kraken/scripts/render_dag.py --check --manifest kraken.yml
   ```

**Pourquoi ces choix.**

- **Une seule source de vérité.** Le même code décide en PR et au déploiement : un
  manifeste qui passe `--check` ne peut pas casser au `deploy`, et une règle ajoutée dans
  `render_dag.py` s'applique automatiquement aux deux moments.
- **Dans le job `detect`, pas dans `detect.py`.** `detect.py` garde une seule
  responsabilité (dire le type du job) ; la validation est une étape à côté, dans le même
  job. Ce job est le premier et tous les autres en dépendent (`needs`) : un manifeste
  invalide coûte **quelques secondes**, avant lint, tests, build et push.
- **Bloquant pour le merge.** `kraken / detect` est un check requis par les rulesets :
  la PR ne peut plus être fusionnée. C'est ce que montre
  `kraken-sample-python-broken-manifest`.
- **Même version du script que du workflow.** Le clone de `kraken` utilise
  `ref: ${{ job.workflow_sha }}` : le workflow `kraken.yml@main` et les scripts qu'il
  appelle viennent toujours du même commit (avant, les scripts étaient pris sur la branche
  par défaut, et pouvaient diverger du workflow pendant une PR sur `kraken`).

### 5.2 Un JSON Schema pour le manifeste, avec des bornes maximales

**Le problème.** `render_dag.py` vérifiait déjà les types et les bornes, mais :

- il **ignorait les clés inconnues** : `retires: 2` (faute de frappe) passait sans
  erreur, et le job tournait avec `retries: 0` sans que personne ne le sache ;
- il **s'arrêtait à la première erreur** : corriger un manifeste demandait plusieurs
  allers-retours avec la CI ;
- le contrat n'existait que dans du code Python : pour savoir ce qui est autorisé, il
  fallait lire `render_dag.py`.

**Ce qu'on a fait.** `schema/kraken.schema.json` (JSON Schema 2020-12), appliqué par
`validate_schema()` avant `render()` :

| Règle du schéma | Ce qu'elle empêche |
|---|---|
| `required: ["schedule"]` | un job sans planification |
| `additionalProperties: false` | les fautes de frappe silencieuses (`retires`, `timeout`) |
| `type: integer` sur les nombres | `retries: deux`, `retries: "2"` |
| `env.additionalProperties: {type: string}` | `PORT: 8080` (entier) ou `ACTIF: yes` (booléen pour YAML), que Docker recevrait mal |
| `pattern` du `schedule` | une phrase au lieu d'un cron (`"tous les jours à 6h"`) |
| `minimum` / `exclusiveMinimum` / `maximum` | les valeurs absurdes (voir ci-dessous) |

Toutes les violations sont listées en une fois, avec leur emplacement :

```
ERREUR : kraken.yml ne respecte pas le schéma :
  - retries : 'deux' is not of type 'integer'
  - schedule : 'tous les jours à 6h' does not match '^(@(once|hourly|…'
```

**Pourquoi des bornes maximales.** C'est un choix de la plateforme, parce qu'Airflow accepterait n'importe quelle valeur et que l'erreur ne se
verrait qu'en production :

| Champ | Bornes | Justification |
|---|---|---|
| `retries` | 0 à **10** | au-delà de 10 échecs d'affilée, ce n'est plus un incident passager (réseau, source indisponible) mais un bug : relancer ne fait que consommer des ressources et retarder l'alerte |
| `retry_delay_minutes` | **1** à **1440** | 0 relancerait immédiatement, en boucle, contre la source qui vient d'échouer ; plus de 24 h chevaucherait l'exécution suivante d'un job quotidien |
| `timeout_minutes` | **1** à **1440** | 0 tuerait la tâche dès son lancement ; sans plafond, un job bloqué occuperait un conteneur et un slot Airflow indéfiniment. 24 h couvre largement un job batch |

Dans tous les cas, une valeur hors bornes est presque toujours une **erreur de saisie**
(`timeout_minutes: 30000` au lieu de `300`) : la refuser tout de suite coûte moins cher
qu'un job qui reste bloqué une semaine.

**Pourquoi garder aussi les contrôles en Python.** Les deux couches sont complémentaires :

- le **schéma** décrit la **forme** (clés, types, bornes simples) de façon déclarative,
  lisible et standard ;
- `render_dag.py` vérifie ce que JSON Schema exprime mal : les **bornes de chaque champ
  cron** (heure ≤ 23, jour du mois ≥ 1), les plages inversées (`18-6`), le pas nul (`*/0`),
  les noms `MON`/`JAN` placés dans le bon champ, et le piège Python `True` vu comme un
  entier.

Les bornes sont **identiques** des deux côtés (`maximum` du schéma = `LIMITS` de
`render_dag.py`), et `tests/test_render_dag.py` vérifie les cas limites : `retries: 10`
et `timeout_minutes: 1440` acceptés, `11` et `1441` refusés, parmi 21 manifestes
invalides testés.

### 5.3 Des images plus sûres, plus petites et reproductibles

| Avant | Après | Pourquoi |
|---|---|---|
| `pip install` dans le Python système ; les `ONBUILD RUN pip install` s'exécutaient avec `USER app`, sans droit d'écriture | un **venv `/opt/venv` qui appartient à `app`** ; `PATH` pointe dessus | les dépendances s'installent sans root, et le conteneur tourne toujours en non-root (uid 1000) |
| `COPY . .` : `.git`, `tests/`, `kraken.yml`, `requirements-dev.txt`, `Dockerfile`… finissaient dans l'image | suppression de tout ce qui est inutile à l'exécution (`.git .github tests docs Makefile kraken.yml requirements*`, caches, bases `*.duckdb`, `target/`) | moins de surface d'attaque, pas d'historique Git ni de configuration de dev embarqués |
| standalone en une seule étape | **build multi-étapes** : `deps` (venv) → `src` (code nettoyé) → image finale qui ne copie que le venv et le code | un `rm` dans une couche suivante ne réduit pas l'image ; ici les fichiers supprimés n'existent dans aucune couche finale |
| le Dockerfile standalone était pris dans `kraken/images/…`, donc le clone de `kraken` était **dans le contexte de build** et pouvait être copié dans l'image du job | le Dockerfile est copié dans `$RUNNER_TEMP`, puis `rm -rf kraken` avant le build | l'image ne contient que le dépôt du job |
| images de base construites avec le dépôt `kraken` comme contexte (`.`) | construites **sans contexte** : `docker build - < images/<type>/Dockerfile.base`, vérifié par la CI de `kraken` (job `base-images`, matrice des 3 types) | garantit qu'une base ne dépend d'aucun fichier local : elle se reconstruit à l'identique n'importe où |
| `requirements.txt` copié avec tout le code | dépendances copiées **avant** le code ; optionnelles pour dbt et notebook (`COPY dbt_project.yml requirements*.txt /tmp/req/` : le glob peut être vide sans faire échouer le `COPY`) | la couche `pip install` reste en cache tant que les dépendances ne changent pas |
| dbt et papermill installés sans version en CI | **mêmes versions en CI et dans l'image** (`dbt-core==1.12.7`, `dbt-duckdb==1.11.1`, `papermill==2.6.0`, `ipykernel==6.29.5`) | la CI teste ce que l'image exécutera |
| n'importe quel `Dockerfile` de dépôt était accepté | sa première instruction doit être `FROM ghcr.io/<org>/kraken-<type détecté>` (tag et digest optionnels), sinon `build-push` échoue | chaque job hérite des protections de la base ; impossible de repartir d'une image arbitraire |
| — | `PYTHONUNBUFFERED=1` (logs visibles tout de suite dans Airflow), `PYTHONDONTWRITEBYTECODE=1`, télémétrie dbt coupée | exploitation plus simple, pas d'appel réseau inutile |

Deux renforcements complètent l'image elle-même :

- **Épinglage par digest** (`9fef355`). Le DAG référence
  `ghcr.io/<org>/<job>:<sha>@sha256:<digest>` : le tag SHA reste lisible, le digest est
  immuable (un tag GHCR peut être réécrit, pas un digest). `render_dag.py` refuse une
  image sans digest ou dont le tag n'est pas le commit déployé. Le même commit ajoute la
  garde « seul le dernier commit de `main` est déployé » : relancer un vieux run ne fait
  pas revenir en arrière en silence, le rollback passe par `git revert`.
- **Scan Trivy bloquant** (`bb6f6eb`). L'image est d'abord construite **sans
  être poussée**, scannée, et poussée seulement si le scan passe. Une vulnérabilité
  **CRITICAL qui a un correctif** bloque ; les HIGH sont rapportées sans bloquer
  (l'image officielle `python:3.12-slim` en contient, qu'un job ne peut pas corriger).
  Trivy est lancé depuis son image officielle épinglée par digest, plutôt qu'une action
  tierce.

**Limite connue.** Dans les images **base**, le nettoyage `ONBUILD RUN rm …` vient
après `ONBUILD COPY` : les fichiers supprimés ne sont plus visibles à l'exécution, mais
restent dans la couche du `COPY`. L'image standalone, multi-étapes, n'a pas ce défaut.
Avec l'image de base, un `.dockerignore` dans le dépôt de job évite de copier ces fichiers.

### 5.4 Une CI pour la plateforme elle-même

Un changement de `kraken` touche tous les jobs : il fallait le tester avant de le
fusionner. `.github/workflows/ci.yml` (dans `kraken`) exécute `ruff`, vérifie que le
schéma est un JSON Schema valide (`check_schema`), lance les tests de `detect.py` et
`render_dag.py`, et construit les trois images de base sans contexte. Ces checks sont
exigés par le ruleset de `kraken`.

## 6. Modèle de collaboration

### Rôles

Équipe de trois personnes, réunie dans une organisation GitHub dédiée.

| Membre | Responsabilité principale | Relit en priorité |
|---|---|---|
| `bill-padonou` | workflow réutilisable `kraken.yml`, validation du manifeste, rulesets | images, documentation |
| `hatim381` | images `images/<type>/` (standalone et base), Airflow et git-sync | workflow, scripts |
| `carel-guy` | dépôts de jobs, porte qualité, documentation et runbook | workflow, images |

Chacun peut intervenir partout ; la responsabilité principale désigne qui répond d'une
partie en cas de problème.

### Flux de travail

1. Une branche par changement (`feat/…`, `fix/…`), jamais de commit direct sur `main`.
2. PR vers `main`. La CI tourne : sur `kraken`, `tests` et `base-images (python|dbt|notebook)` ;
   sur un dépôt de job, `kraken / detect`, `kraken / lint-test`, `kraken / build-push`.
3. **Review obligatoire par un autre membre** (1 approbation ; l'auteur ne peut pas
   approuver sa propre PR ; sur `kraken`, une approbation est annulée si un nouveau
   commit est poussé).
4. Merge uniquement si **CI verte et review faite** : c'est imposé par les rulesets,
   personne n'a de bypass, administrateurs compris.
5. Le merge déclenche le run de `main` : publication de l'image et déploiement.
6. Un changement de `kraken` touche tous les jobs : avant de le fusionner, on rejoue les
   dépôts d'exemple concernés (voir [runbook.md](runbook.md#modifier-la-plateforme)).

### Rulesets

| Dépôt | PR + approbation | Checks requis | Bypass |
|---|---|---|---|
| `kraken` | 1 | `tests`, `base-images (python)`, `base-images (dbt)`, `base-images (notebook)` | aucun |
| dépôts de jobs | 1 | `kraken / detect`, `kraken / lint-test`, `kraken / build-push` | aucun |
| `deployments` | 1 | — | deploy key de la CI uniquement |
