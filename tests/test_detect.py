
import pytest
from pathlib import Path

from scripts.detect import detect_job_type


def test_detect_python_job(tmp_path):
    (tmp_path / "requirements.txt").touch()
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").touch()

    assert detect_job_type(tmp_path) == "python"


def test_detect_dbt_job(tmp_path):
    (tmp_path / "dbt_project.yml").touch()

    assert detect_job_type(tmp_path) == "dbt"


def test_detect_notebook_job(tmp_path):
    (tmp_path / "main.ipynb").touch()

    assert detect_job_type(tmp_path) == "notebook"


def test_unknown_job_type(tmp_path):
    with pytest.raises(ValueError, match="Aucun type de job reconnu"):
        detect_job_type(tmp_path)


def test_multiple_job_types(tmp_path):
    # Python
    (tmp_path / "requirements.txt").touch()
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").touch()

    # dbt
    (tmp_path / "dbt_project.yml").touch()

    with pytest.raises(ValueError, match="Plusieurs types de jobs"):
        detect_job_type(tmp_path)

def test_invalid_context():
    invalid_context = Path("/chemin/inexistant")

    with pytest.raises(ValueError, match="Le contexte n'est pas un répertoire valide"):
        detect_job_type(invalid_context)