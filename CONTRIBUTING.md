# Try ResearchFlow and share feedback

Load the six sample orders in the README. Include the exact question, expected totals, actual totals and any verification message.

[Open a reproducible issue](https://github.com/anujxsrivastava/ResearchFlow/issues/new). Give your operating system, Python version, commit or download date, steps and result. For a usability suggestion, tell us which step was confusing and what you expected to happen.

Leave out private CSVs, exported reports, database URLs or environment files. For sensitive issues follow [SECURITY.md](SECURITY.md).

## Send a change

Start from main on a new branch. Use a fresh virtual environment and run these checks from the repository root.

```sh
python -m pip install -e ".[dev,reports,modeling]"
python -m pytest tests/unit/test_workspace_core.py tests/unit/test_workspace_session.py
```

These are local checks. See [the workflows](.github/workflows) for additional environments. Include a regression test for a bug fix, update any affected instructions and report skipped checks in your pull request.

Read [the repository rules](AGENTS.md) before making changes.
