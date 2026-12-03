# Le manifeste `kraken.yml`

Placé à la racine d'un dépôt de job, il décrit **comment le job est planifié**.
Sans manifeste, le job est testé et construit, mais pas déployé.

```yaml
schedule: "0 6 * * *"      # obligatoire
retries: 2                 # optionnel, défaut 0
retry_delay_minutes: 5     # optionnel, défaut 5
timeout_minutes: 30        # optionnel, défaut 60
env:                       # optionnel, valeurs NON secrètes uniquement
  SOURCE_URL: "https://…"
```

## Paramètres

| Champ | Type | Obligatoire | Défaut | Bornes | Devient dans le DAG |
|---|---|---|---|---|---|
| `schedule` | chaîne : cron à 5 champs ou preset | oui | — | voir ci-dessous | `schedule` |
| `retries` | entier | non | 0 | 0 à 10 | `default_args.retries` |
| `retry_delay_minutes` | entier | non | 5 | 1 à 1440 | `default_args.retry_delay` |
| `timeout_minutes` | entier | non | 60 | 1 à 1440 (24 h) | `execution_timeout` |
| `env` | dictionnaire chaîne → chaîne | non | `{}` | — | `environment` du conteneur |

Les bornes hautes (10 retries, 24 h) sont un choix de la plateforme : au-delà, c'est
presque toujours une erreur de saisie.

**`schedule`** :
- presets : `@once`, `@hourly`, `@daily`, `@weekly`, `@monthly`, `@yearly` ;
- cron `minute heure jour-du-mois mois jour-de-semaine`, séparés par **un** espace :
  `*`, nombres, plages `1-5`, listes `1,15`, pas `*/15` ; noms `JAN`–`DEC` (mois) et
  `SUN`–`SAT` (jour de semaine). Chaque valeur est vérifiée dans ses bornes
  (minute 0–59, heure 0–23, jour 1–31, mois 1–12, jour de semaine 0–7).

**`env`** : toutes les valeurs doivent être des **chaînes**. En YAML, mettez des
guillemets : `PORT: "8080"`, `ACTIF: "yes"`. Sans guillemets, `8080` est un nombre et
`yes` un booléen : le manifeste est refusé.

**Secrets** : jamais dans le manifeste ni dans le dépôt. Ils vont dans les
Connections / Variables Airflow.

## Validation

Le manifeste est validé **dès la PR**, dans le job `detect`, et de nouveau au déploiement :

```bash
python scripts/render_dag.py --check --manifest kraken.yml
```

1. lecture avec PyYAML (le même lecteur que pour le déploiement) ;
2. validation contre [`schema/kraken.schema.json`](../schema/kraken.schema.json)
   (JSON Schema 2020-12) : champs autorisés, types, bornes, clés inconnues refusées ;
3. contrôles de `render_dag.py` : bornes de chaque champ cron, plages inversées, pas nul.

Toutes les erreurs sont affichées d'un coup :

```
ERREUR : kraken.yml ne respecte pas le schéma :
  - retries : 'deux' is not of type 'integer'
  - schedule : 'tous les jours à 6h' does not match '^(@(once|hourly|…'
```

Une faute de frappe (`retires: 2`) est refusée, au lieu d'être ignorée en silence.

## Exemples

| Manifeste | Résultat |
|---|---|
| `schedule: "@daily"` | valide |
| `schedule: "*/15 6-18 * * MON-FRI"` | valide |
| `schedule: "0 99 * * *"` | refusé : heure hors de 0–23 |
| `retry_delay_minutes: 0` | refusé : doit être > 0 |
| `retries: 20` | refusé : au plus 10 |
| `env: {PORT: 8080}` | refusé : valeur non chaîne |
| `retires: 2` | refusé : clé inconnue |
