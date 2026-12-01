"""Génère le DAG Airflow d'un job Kraken à partir de son kraken.yml."""

import argparse
import re
import sys
from pathlib import Path

import yaml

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
CRON_TOKEN = re.compile(r"^(\*|[0-9]+(-[0-9]+)?)(/[0-9]+)?$")
DAG_ID = re.compile(r"^[A-Za-z0-9_.-]+$")
IMAGE = re.compile(r"^[a-z0-9.-]+(/[a-z0-9._-]+)+:[A-Za-z0-9._-]+$")
COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
# Bornes raisonnables pour un job planifié : au plus 24 h de timeout, 10 retries.
LIMITS = {
    "retries": (0, 10),
    "retry_delay_minutes": (1, 1440),
    "timeout_minutes": (1, 1440),
}


def _check_cron_field(token: str, low: int, high: int, value: str) -> None:
    match = CRON_TOKEN.match(token)
    if not match:
        raise ValueError(f"schedule invalide : {value!r} (champ {token!r})")
    numbers = [int(n) for n in re.findall(r"[0-9]+", token)]
    if any(n < low or n > high for n in numbers):
        raise ValueError(f"schedule invalide : {value!r} (valeur hors de {low}-{high})")


def _check_schedule(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("schedule doit être une chaîne (cron ou preset @daily)")
    if value in PRESETS:
        return value
    if not re.fullmatch(r"[0-9*/,\- ]+", value) or "  " in value:
        raise ValueError(f"schedule invalide : {value!r} (espaces simples uniquement)")
    fields = value.split(" ")
    if len(fields) != 5:
        raise ValueError(f"schedule invalide : {value!r} (attendu : cron à 5 champs)")
    for field_value, (low, high) in zip(fields, CRON_BOUNDS):
        for token in field_value.split(","):
            _check_cron_field(token, low, high, value)
    return value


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


def render(manifest: dict | None, dag_id: str, image: str, commit: str) -> str:
    if not isinstance(manifest, dict):
        raise ValueError("kraken.yml est vide ou n'est pas un dictionnaire")
    if "schedule" not in manifest:
        raise ValueError("kraken.yml : 'schedule' est obligatoire")
    if not DAG_ID.match(dag_id):
        raise ValueError(f"dag_id invalide : {dag_id!r}")
    if not IMAGE.match(image):
        raise ValueError(f"image invalide : {image!r}")
    if not COMMIT.match(commit):
        raise ValueError(f"commit invalide : {commit!r}")
    if image.rsplit(":", 1)[1] != commit:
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
    parser.add_argument("--dag-id", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()
    try:
        manifest = yaml.safe_load(Path(args.manifest).read_text(encoding="utf-8"))
        code = render(manifest, args.dag_id, args.image, args.commit)
    except (OSError, yaml.YAMLError, ValueError) as err:
        print(f"ERREUR : {err}", file=sys.stderr)
        sys.exit(1)
    out_file = Path(args.out_dir) / f"{args.dag_id}.py"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(code, encoding="utf-8")
    print(f"DAG écrit : {out_file}")


if __name__ == "__main__":
    main()
