from pathlib import Path

import pytest

from scripts.detect import detect_job_type


def make_python(root: Path) -> None:
    (root / "requirements.txt").touch()
    (root / "app").mkdir()
    (root / "app" / "main.py").touch()


def test_detect_python_job(tmp_path):
    make_python(tmp_path)
    assert detect_job_type(tmp_path) == "python"


def test_detect_dbt_job(tmp_path):
    (tmp_path / "dbt_project.yml").touch()
    assert detect_job_type(tmp_path) == "dbt"


def test_detect_notebook_job(tmp_path):
    (tmp_path / "main.ipynb").touch()
    assert detect_job_type(tmp_path) == "notebook"


def test_notebook_with_requirements_is_still_notebook(tmp_path):
    # requirements.txt est optionnel pour un notebook (sujet p.5) : pas de faux « python ».
    (tmp_path / "main.ipynb").touch()
    (tmp_path / "requirements.txt").touch()
    assert detect_job_type(tmp_path) == "notebook"


def test_unknown_job_type(tmp_path):
    with pytest.raises(ValueError, match="aucun type détecté"):
        detect_job_type(tmp_path)


def test_python_without_requirements_is_unknown(tmp_path):
    # app/main.py seul ne suffit pas : la règle python exige aussi requirements.txt.
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").touch()
    with pytest.raises(ValueError, match="aucun type détecté"):
        detect_job_type(tmp_path)


def test_files_in_subfolder_are_ignored(tmp_path):
    # Les règles s'appliquent à la racine du dépôt uniquement.
    make_python(tmp_path)
    (tmp_path / "notebooks").mkdir()
    (tmp_path / "notebooks" / "main.ipynb").touch()
    assert detect_job_type(tmp_path) == "python"


def test_multiple_job_types_message_matches_subject(tmp_path):
    make_python(tmp_path)
    (tmp_path / "dbt_project.yml").touch()
    expected = (
        "kraken: 2 types détectés (dbt, python) — "
        "un dépôt doit correspondre à exactement un type."
    )
    with pytest.raises(ValueError) as error:
        detect_job_type(tmp_path)
    assert str(error.value) == expected


def test_invalid_context():
    with pytest.raises(ValueError, match="pas un répertoire valide"):
        detect_job_type(Path("/chemin/inexistant"))
