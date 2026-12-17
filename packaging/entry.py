"""Point d'entrée des exécutables : PyInstaller lance un script, pas « python -m »."""

import sys

from phasedrums.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
