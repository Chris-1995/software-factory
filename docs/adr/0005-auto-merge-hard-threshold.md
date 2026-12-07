# Auto-merge only under a hard threshold

A change is merged automatically only when all of these hold: CI is green, the review
approved, at most 200 changed lines, at most 5 files, no migration, no schema change, no
public API change, no auth, CI or infrastructure file, and no new dependency. The
thresholds live in config and are overridable per repo.

Everything else, and every case where reversibility is uncertain, stays as a PR for a
human.
