import ast

import pytest

from scripts.render_dag import (
    CHECK_COMMIT,
    CHECK_DAG_ID,
    CHECK_IMAGE,
    render,
    validate_schema,
)

SHA = "4268a05ae6c3cb833dcb3387f2689cb52bcdcafe"
DIGEST = "sha256:" + "a" * 64
IMAGE = f"ghcr.io/org/job:{SHA}@{DIGEST}"
BASE = {"schedule": "0 6 * * *", "retries": 2, "retry_delay_minutes": 5, "timeout_minutes": 30}


def check(manifest: dict) -> None:
    """Même enchaînement que render_dag.py --check : schéma puis règles de render()."""
    validate_schema(manifest)
    render(manifest, CHECK_DAG_ID, CHECK_IMAGE, CHECK_COMMIT)


# --- manifestes valides --------------------------------------------------------


@pytest.mark.parametrize(
    "manifest",
    [
        BASE,
        {"schedule": "@daily"},
        {"schedule": "*/15 6-18 * * 1-5"},
        {"schedule": "0 6 * * MON"},
        {"schedule": "0 6 1 jan,jul *"},
        {"schedule": "0 6 * * 7"},
        {"schedule": "0 6 * * *", "retries": 0, "env": {"SOURCE_URL": "https://x", "PORT": "8080"}},
        {"schedule": "0 6 * * *", "retries": 10, "timeout_minutes": 1440},
    ],
)
def test_valid_manifests(manifest):
    check(manifest)


# --- manifestes invalides ------------------------------------------------------


@pytest.mark.parametrize(
    "manifest",
    [
        None,  # kraken.yml vide
        {"retries": 2},  # schedule manquant
        {"schedule": "tous les jours à 6h", "retries": "deux"},  # dépôt broken-manifest
        {"schedule": "0 6 * *"},  # 4 champs
        {"schedule": "0 99 * * *"},  # heure hors bornes
        {"schedule": "0 6 0 * *"},  # jour du mois 0
        {"schedule": "0 18-6 * * *"},  # plage inversée
        {"schedule": "*/0 * * * *"},  # pas nul
        {"schedule": "0 6 * MON *"},  # nom de jour dans le champ mois
        {"schedule": "every day at six am"},  # 5 mots, pas un cron
        {"schedule": "0 6 * * *", "retries": -1},
        {"schedule": "0 6 * * *", "retries": 11},
        {"schedule": "0 6 * * *", "retries": 2.0},
        {"schedule": "0 6 * * *", "retries": True},
        {"schedule": "0 6 * * *", "retry_delay_minutes": 0},
        {"schedule": "0 6 * * *", "timeout_minutes": 0},
        {"schedule": "0 6 * * *", "timeout_minutes": 1441},
        {"schedule": "0 6 * * *", "env": {"PORT": 8080}},
        {"schedule": "0 6 * * *", "env": {"ACTIF": True}},  # « yes » lu par PyYAML
        {"schedule": "0 6 * * *", "env": ["A=1"]},
        {"schedule": "0 6 * * *", "retires": 2},  # faute de frappe
    ],
)
def test_invalid_manifests(manifest):
    with pytest.raises(ValueError):
        check(manifest)


# --- image et DAG généré -------------------------------------------------------


def test_dag_is_valid_python_and_pins_image():
    code = render(BASE, "kraken-bootstrap", IMAGE, SHA)
    ast.parse(code)
    assert "dag_id='kraken-bootstrap'" in code
    assert f"image='{IMAGE}'" in code
    assert f"'commit:{SHA}'" in code
    assert "execution_timeout=timedelta(minutes=30)" in code
    assert '"retries": 2' in code


@pytest.mark.parametrize(
    "image",
    [
        f"ghcr.io/org/job:{SHA}",  # pas de digest
        f"ghcr.io/org/job@{DIGEST}",  # pas de tag SHA (sujet p.9)
        f"ghcr.io/org/job:latest@{DIGEST}",  # tag qui n'est pas le commit
        f"ghcr.io/Org/job:{SHA}@{DIGEST}",  # majuscules refusées par GHCR
    ],
)
def test_invalid_images(image):
    with pytest.raises(ValueError):
        render(BASE, "job", image, SHA)
