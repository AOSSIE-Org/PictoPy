import os

# settings.py picks the database once, at import, and only this flag points it
# away from the user's live library.
os.environ["GITHUB_ACTIONS"] = "true"
