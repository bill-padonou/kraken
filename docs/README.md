# Documentation de Kraken

> « Tous vos jobs, une seule plateforme » : un `git push` sur `main` d'un dépôt de job
> suffit pour qu'il tourne, à l'heure prévue, dans Airflow, avec une image testée et traçable.

| Document | Contenu |
|---|---|
| [strategy.md](strategy.md) | choix de l'outil de CI et de l'orchestrateur, comparés à des alternatives sur des critères explicites ; **durcissement** (manifeste validé dès la PR, JSON Schema et bornes, images) ; modèle de collaboration |
| [architecture.md](architecture.md) | schémas d'architecture, pipeline job par job, du manifeste au DAG, images, Airflow local, sécurité, traçabilité |
| [pipeline.md](pipeline.md) | déclencheurs, étapes du pipeline, gates bloquants, exemples d'exécutions |
| [manifest.md](manifest.md) | paramètres du manifeste `kraken.yml` et leur validation |
| [runbook.md](runbook.md) | lancer Airflow, déployer, rollback, ajouter un job, modifier la plateforme, incidents |

## Sécurité et qualité

| Fonctionnalité | Où |
|---|---|
| Scan d'image Trivy, bloquant sur les vulnérabilités critiques corrigeables | `build-push` de [`kraken.yml`](../.github/workflows/kraken.yml), voir [pipeline.md](pipeline.md#3-build-push) |
| Contrôles de qualité des données (pandera) | `kraken-bootstrap` : `app/quality.py`, appliqué dans le job et dans sa CI |
