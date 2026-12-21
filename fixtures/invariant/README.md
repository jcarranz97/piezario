# The invariant corpus

One models tree full of awkward cases, and `expected.json`: the projects
it must produce and each project's files, relative to the project
folder. Three implementations read it in CI and must all agree:

| Implementation | Test |
|---|---|
| `backend/app/imports/walker.py` (hosted importer) | `backend/tests/test_invariant_corpus.py` |
| `walk()` in `web/lib/catalog.ts` (desktop app) | `web/tests/invariant-corpus.test.ts` |
| `find_model_dirs()` in `web/scripts/thumbnail.py` | `web/scripts/tests/test_invariant_corpus.py` |

What each folder under `models/` pins down:

| Folder | Rule |
|---|---|
| `keychains/…`, `a/b/c/deep-leaf` | Ancestors are categories, at any depth |
| `top-level` | A project needs no README, just a visible file |
| `generator`, `only-output` | Output folders belong to the parent, recursively; a folder holding only output is still a project |
| `special` | A path pattern in `output_dirs` (`special/refs`) |
| `with-venv`, `with-upper-build` | A plain `exclude` name matches at any depth, case-insensitively |
| `old.bak` | A `*` glob matches within one segment |
| `scratch/junk` vs `scratch/keep` | A path pattern excludes that one folder only |
| `.hidden`, `with-dot-folder/.cache`, `.dotfile-at-root.txt` | Dot-prefixed entries are always skipped |
| `empty` | A folder with nothing visible is not a project |
| `category-with-strays` | Any non-output subfolder, even an empty one, makes a category; its own files are not listed |
| `kit` | A README alone is a project |
| `spaced name+plus` | Spaces and `+` survive in paths |

Adding a case: add the folder, regenerate nothing by hand — write the
expected entry into `expected.json` yourself, then run all three tests.
A test that disagrees is a bug in that implementation, not in the file.
