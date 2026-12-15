"""Point d'entrée Vercel. La correction du chemin est faite dans l'application (CorrectionChemin)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from app.main import app  # noqa: E402,F401
