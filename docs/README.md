# Documentation de Kraken

> « Tous vos jobs, une seule plateforme » : un `git push` sur `main` d'un dépôt de job
> suffit pour qu'il tourne, à l'heure prévue, dans Airflow, avec une image testée et traçable.

| Document | Contenu |
|---|---|
| [strategy.md](strategy.md) | choix de l'outil de CI et de l'orchestrateur, comparés à des alternatives sur des critères explicites ; modèle de collaboration |
| [architecture.md](architecture.md) | schéma d'architecture, rôle de chaque dépôt, images, traçabilité |
| [pipeline.md](pipeline.md) | déclencheurs, étapes du pipeline, gates bloquants, **liens vers les preuves d'exécution** |
| [manifest.md](manifest.md) | paramètres du manifeste `kraken.yml` et leur validation |
| [runbook.md](runbook.md) | lancer Airflow, déployer, rollback, ajouter un job, modifier la plateforme, incidents |

## Bonus réalisés

| Bonus (sujet p.12) | Où |
|---|---|
| Scan d'image Trivy comme gate bloquant | `build-push` de [`kraken.yml`](../.github/workflows/kraken.yml), voir [pipeline.md](pipeline.md#3-build-push) |
| Contrôles de qualité des données (pandera) | `kraken-bootstrap` : `app/quality.py`, appliqué dans le job et dans la porte qualité de la CI |
