"""The importer: a folder tree in, projects out.

Pure functions over a directory on disk — no database, no network. Both
the GitHub sync and (later) uploads call these, so the two source types
cannot produce different catalogs.
"""
