"""Root Streamlit launcher for Article Forge UI.

Using a repo-root entrypoint avoids import shadowing from `app/ui/app.py`
when Streamlit executes a file directly.
"""

from app.ui.main import main


if __name__ == "__main__":
    main()
