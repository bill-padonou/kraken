# Stratégie CI/CD de Kraken

> Livrable « Stratégie CI justifiée par une veille » (sujet p.11).
> Objectif du projet : **aucun geste manuel entre un commit et une exécution planifiée**.

## 1. Le besoin, et les critères de choix

Kraken prend n'importe quel dépôt de job data (python, dbt, notebook), le vérifie,
le conteneurise et le planifie. Les outils retenus doivent donc :

| Critère | Ce qu'on mesure concrètement |
|---|---|
| **Efficacité** | temps d'un pipeline complet, temps de mise en place, coût pour des dépôts publics, temps entre un merge et la planification |
| **Maintenabilité** | une seule définition du pipeline pour tous les jobs, configuration versionnée et relue par PR, lisibilité pour un nouvel arrivant, taille de l'écosystème |
| Sécurité | gestion des secrets, droits minimaux, traçabilité commit → image → DAG |
| Intégration | registre d'images, protection de branche, déploiement GitOps |

Les deux premiers critères sont ceux imposés par le sujet ; les deux autres départagent
les cas d'égalité.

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
  [pipeline.md](pipeline.md#preuves-dexécution)), sous l'objectif des 3 minutes.
  Une PR obtient son verdict (detect → lint → tests → build → scan) sans attendre.
- **Maintenabilité.** Tout le pipeline vit dans **un seul fichier**,
  `.github/workflows/kraken.yml`. Ajouter une étape (validation du manifeste, scan
  Trivy…) la donne à tous les jobs au prochain run, sans toucher un seul dépôt de job.
  Le code, les images, le registre, les reviews et la CI sont au même endroit.
- **Limite assumée.** On dépend de la disponibilité de GitHub : une panne d'Actions
  (vécue le 2/12) bloque tous les déploiements. Avec Jenkins on maîtriserait
  l'infrastructure, mais au prix d'un serveur à exploiter, ce qui n'est pas justifié ici.

## 3. Orchestrateur : Apache Airflow

### Comparaison

| Critère | **Airflow** (retenu) | Dagster | Prefect |
|---|---|---|---|
| Modèle | DAG de tâches planifiées (cron) | graphe d'*assets* (données produites) | flows Python, planification par déploiements |
| Lancer un conteneur par job | `DockerOperator` (provider officiel), `KubernetesPodOperator` pour le bonus Kubernetes | possible (`dagster-docker`), moins direct pour une image arbitraire | possible (workers Docker), configuration plus spécifique |
| Déploiement GitOps | les DAGs sont des fichiers Python dans un dossier : **git-sync** du dépôt `deployments` suffit | code chargé comme *code location*, redéploiement à prévoir | déploiements enregistrés via API/CLI : la CI devrait se connecter au serveur |
| Mapping avec le manifeste | `schedule`, `retries`, `retry_delay`, `execution_timeout` existent tels quels | équivalents, noms différents | équivalents, noms différents |
| Maturité, écosystème | standard du marché, Apache, très nombreux providers | plus récent, forte croissance | plus récent |
| Interface | historique des runs, logs par tâche, relance | très riche côté lignée des données | riche |

### Pourquoi Airflow

- **Efficacité.** Le modèle « un fichier DAG dans un dossier » rend le déploiement
  **pull** trivial : la CI écrit un fichier dans `deployments`, git-sync le récupère,
  Airflow le planifie. **La CI ne se connecte jamais à Airflow** (sujet p.9) : pas de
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

## 5. Modèle de collaboration

### Rôles

Trio, organisation GitHub `efrei-m2-kraken-bill-carel-hatim`.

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

### Rulesets (état au 3/12)

| Dépôt | PR + approbation | Checks requis | Bypass |
|---|---|---|---|
| `kraken` | 1 | `tests`, `base-images (python)`, `base-images (dbt)`, `base-images (notebook)` | aucun |
| dépôts de jobs | 1 | `kraken / detect`, `kraken / lint-test`, `kraken / build-push` | aucun |
| `deployments` | 1 | — | deploy key de la CI uniquement |
