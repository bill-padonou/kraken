
import argparse
import sys
from pathlib import Path

JOB_TYPES = {
    "python": [
        "requirements.txt",
        "app/main.py",
    ],
    "dbt": [
        "dbt_project.yml",
    ],
    "notebook": [
        "main.ipynb",
    ],
}


def detect_job_type(context: Path) -> str:
    if not context.is_dir():
        raise ValueError(
            f"Le contexte n'est pas un répertoire valide : {context}"
        )

    detected = [
        job_type
        for job_type, required_files in JOB_TYPES.items()
        if all((context / file).is_file() for file in required_files)
    ]

    if len(detected) == 0:
        raise ValueError("Aucun type de job reconnu.")

    if len(detected) > 1:
        raise ValueError(
            f"Plusieurs types de jobs détectés : {detected}"
        )

    return detected[0]


def main():
    parser = argparse.ArgumentParser(
        description="Détecte le type d'un dépôt Kraken."
    )
    parser.add_argument(
        "context",
        type=Path,
        help="Chemin vers la racine du dépôt à analyser.",
    )

    args = parser.parse_args()
    context = args.context.resolve()

    if not context.is_dir():
        parser.error(f"Le contexte n'est pas un répertoire : {context}")

    try:
        print(detect_job_type(context))
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
