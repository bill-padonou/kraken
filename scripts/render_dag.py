"""Génère le DAG Airflow d'un job Kraken à partir de son kraken.yml.

Deux modes :
- normal : valide le manifeste puis écrit <out-dir>/<dag-id>.py ;
- --check : valide le manifeste (schéma + règles ci-dessous) sans rien écrire.
"""

import argparse
import json
import re
import sys
from pathlib import Path

import jsonschema
import yaml

# Le schéma vit dans le dépôt kraken : scripts/../schema/kraken.schema.json
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "kraken.schema.json"

TEMPLATE = """from datetime import datetime, timedelta

from airflow.providers.docker.operators.docker import DockerOperator
from airflow.sdk import DAG

with DAG(
    dag_id={dag_id},
    schedule={schedule},
    start_date=datetime(2026, 11, 1),
    catchup=False,
    default_args={{"retries": {retries}, "retry_delay": timedelta(minutes={retry_delay})}},
    tags=["kraken", {commit_tag}],
):
    DockerOperator(
        task_id="run_job",
        image={image},
        execution_timeout=timedelta(minutes={timeout}),
        mount_tmp_dir=False,
        auto_remove="success",
        environment={env},
    )
"""

PRESETS = {"@once", "@hourly", "@daily", "@weekly", "@monthly", "@yearly"}
# Une valeur par champ : minute, heure, jour du mois, mois, jour de la semaine.
CRON_BOUNDS = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]
# Noms acceptés par cron (insensibles à la casse) : mois (champ 4) et jours (champ 5).
CRON_NAMES = {
    3: {m: i for i, m in enumerate(
        ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"],
        start=1)},
    4: {d: i for i, d in enumerate(["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"])},
}
# Un élément de champ cron : *, n ou n-m, suivi éventuellement d'un pas /k (k >= 1).
CRON_TOKEN = re.compile(r"(\*|[0-9]+(-[0-9]+)?)(/[1-9][0-9]*)?")
DAG_ID = re.compile(r"^[A-Za-z0-9_.-]+$")
# Image épinglée par son tag SHA (sujet p.9) ET par son digest : un tag GHCR peut être
# réécrit, un digest non. Docker tire l'image par le digest ; le tag reste lisible.
IMAGE = re.compile(
    r"^(?P<name>[a-z0-9.-]+(/[a-z0-9._-]+)+)"
    r":(?P<tag>[A-Za-z0-9._-]+)"
    r"@sha256:[0-9a-f]{64}$"
)
COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
# Bornes raisonnables pour un job planifié : au plus 24 h de timeout, 10 retries.
# Mêmes bornes que les "maximum" de schema/kraken.schema.json.
LIMITS = {
    "retries": (0, 10),
    "retry_delay_minutes": (1, 1440),
    "timeout_minutes": (1, 1440),
}

# Valeurs factices pour --check : elles satisfont DAG_ID, IMAGE et COMMIT.
CHECK_DAG_ID = "check"
CHECK_COMMIT = "0000000"
CHECK_IMAGE = f"ghcr.io/kraken/check:{CHECK_COMMIT}@sha256:{'0' * 64}"


def _check_cron_field(token: str, low: int, high: int, value: str) -> None:
    if not CRON_TOKEN.fullmatch(token):
        raise ValueError(f"schedule invalide : {value!r} (champ {token!r})")
    bounds = re.match(r"([0-9]+)-([0-9]+)", token)
    if bounds and int(bounds.group(1)) > int(bounds.group(2)):
        raise ValueError(f"schedule invalide : {value!r} (plage inversée {token!r})")
    numbers = [int(n) for n in re.findall(r"[0-9]+", token)]
    if any(n < low or n > high for n in numbers):
        raise ValueError(f"schedule invalide : {value!r} (valeur hors de {low}-{high})")


def _check_schedule(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("schedule doit être une chaîne (cron ou preset @daily)")
    if value in PRESETS:
        return value
    if not re.fullmatch(r"[0-9A-Za-z*/,\- ]+", value) or "  " in value:
        raise ValueError(f"schedule invalide : {value!r} (espaces simples uniquement)")
    fields = value.split(" ")
    if len(fields) != 5:
        raise ValueError(f"schedule invalide : {value!r} (attendu : cron à 5 champs)")
    for index, (field_value, (low, high)) in enumerate(zip(fields, CRON_BOUNDS)):
        field_value = _replace_cron_names(field_value, index, value)
        for token in field_value.split(","):
            _check_cron_field(token, low, high, value)
    return value


def _replace_cron_names(field_value: str, index: int, value: str) -> str:
    """Remplace MON, JAN… par leur numéro ; un nom ailleurs (ou inconnu) est refusé."""
    names = CRON_NAMES.get(index, {})

    def to_number(match: re.Match) -> str:
        name = match.group(0).upper()
        if name not in names:
            raise ValueError(f"schedule invalide : {value!r} (nom {match.group(0)!r} inconnu ici)")
        return str(names[name])

    return re.sub(r"[A-Za-z]+", to_number, field_value)


def _check_int(manifest: dict, key: str, default: int) -> int:
    value = manifest.get(key, default)
    low, high = LIMITS[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{key} doit être un entier entre {low} et {high}")
    if value < low or value > high:
        raise ValueError(f"{key} doit être un entier entre {low} et {high} (reçu {value})")
    return value


def _check_env(value: object) -> dict:
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    ):
        raise ValueError("env doit être un dictionnaire chaîne → chaîne")
    return value


def validate_schema(manifest: object, schema_path: Path = SCHEMA_PATH) -> None:
    """Valide le manifeste contre schema/kraken.schema.json ; lève ValueError sinon."""
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(manifest), key=lambda e: list(e.absolute_path))
    if errors:
        lines = []
        for error in errors:
            where = ".".join(str(p) for p in error.absolute_path) or "(racine)"
            lines.append(f"  - {where} : {error.message}")
        raise ValueError("kraken.yml ne respecte pas le schéma :\n" + "\n".join(lines))


def render(manifest: dict | None, dag_id: str, image: str, commit: str) -> str:
    if not isinstance(manifest, dict):
        raise ValueError("kraken.yml est vide ou n'est pas un dictionnaire")
    if "schedule" not in manifest:
        raise ValueError("kraken.yml : 'schedule' est obligatoire")
    if not DAG_ID.fullmatch(dag_id):
        raise ValueError(f"dag_id invalide : {dag_id!r}")
    image_match = IMAGE.fullmatch(image)
    if not image_match:
        raise ValueError(f"image invalide : {image!r} (attendu : nom:<sha>@sha256:<64 hex>)")
    if not COMMIT.fullmatch(commit):
        raise ValueError(f"commit invalide : {commit!r}")
    if image_match.group("tag") != commit:
        raise ValueError(f"image {image!r} ne porte pas le tag du commit {commit!r}")
    return TEMPLATE.format(
        dag_id=repr(dag_id),
        schedule=repr(_check_schedule(manifest["schedule"])),
        retries=_check_int(manifest, "retries", 0),
        retry_delay=_check_int(manifest, "retry_delay_minutes", 5),
        timeout=_check_int(manifest, "timeout_minutes", 60),
        env=repr(_check_env(manifest.get("env", {}))),
        image=repr(image),
        commit_tag=repr(f"commit:{commit}"),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument(
        "--check",
        action="store_true",
        help="valide le manifeste (schéma + règles de render) sans écrire de DAG",
    )
    parser.add_argument("--dag-id")
    parser.add_argument("--image")
    parser.add_argument("--commit")
    parser.add_argument("--out-dir")
    args = parser.parse_args()

    if not args.check:
        missing = [
            f"--{name.replace('_', '-')}"
            for name in ("dag_id", "image", "commit", "out_dir")
            if getattr(args, name) is None
        ]
        if missing:
            parser.error(f"arguments requis sans --check : {', '.join(missing)}")

    try:
        manifest = yaml.safe_load(Path(args.manifest).read_text(encoding="utf-8"))
        validate_schema(manifest)
        if args.check:
            render(manifest, CHECK_DAG_ID, CHECK_IMAGE, CHECK_COMMIT)
        else:
            code = render(manifest, args.dag_id, args.image, args.commit)
    except (OSError, yaml.YAMLError, ValueError) as err:
        print(f"ERREUR : {err}", file=sys.stderr)
        sys.exit(1)

    if args.check:
        print(f"{args.manifest} : manifeste valide")
        return

    out_file = Path(args.out_dir) / f"{args.dag_id}.py"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(code, encoding="utf-8")
    print(f"DAG écrit : {out_file}")


if __name__ == "__main__":
    main()
