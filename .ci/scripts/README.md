# CI Scripts

This directory contains the scripts for the Helm charts CI/CD pipeline,
invoked by GitLab CI ([`.gitlab-ci.yml`](../../.gitlab-ci.yml)).

## Chart pipeline scripts

- **`detect_changes.py`** - Lists the charts changed in a git diff
  (`validate:charts`); with `--unpublished`, the charts whose version is
  missing from the registry or unsigned (`publish:charts`)
- **`validate_chart.py`** - Validates a chart (strict lint, template rendering,
  kubeconform)
- **`package_chart.py`** - Packages a chart into a `.tgz` file
- **`publish_chart.py`** - Publishes a chart to the OCI registry
- **`notify.py`** - Reports publish results (ntfy, topic `ci`)
- **`check_chart_standard.py`** - Checks every chart against the enforced rules
  in [`docs/CHARTS.md`](../../docs/CHARTS.md); exceptions live in
  [`.ci/chart-standard.yaml`](../chart-standard.yaml)
- **`ci_env.py`** / **`common.py`** - Shared CI environment + helper utilities

The GitHub public-mirror tooling (`publish_github.py`, `sanitize_repo.py`,
`verify_sanitization.py`) is provided by the shared `ci-base` image at `/opt/ci`
and run by the `mirror-github` component; this repo keeps only its own
[`.ci/sanitize/sanitize-config.yaml`](../sanitize/sanitize-config.yaml), which
the tooling reads.

## Pre-Commit Linting

File-level linting (YAML, shell, Markdown) and secret scanning (gitleaks) are
handled by [pre-commit](https://pre-commit.com). The configuration lives in
`.pre-commit-config.yaml` at the repo root. Install it locally with
`pre-commit install`. It is a **local** hook only — CI runs the equivalent
checks as native per-tool jobs, not via pre-commit.

## Testing

Each script has a `test_*.py` unit test (pytest). Run them from the repo
root with:

```bash
python3 -m pytest .ci/scripts
```

`pytest.ini` holds the pytest configuration. The Python dependencies (PyYAML,
requests, pytest, pytest-cov) come from the ci-base image, pinned in
ci-components' `.ci/docker/Dockerfile`. Outside the image:

```bash
uvx --with pyyaml --with requests --with pytest-cov \
  pytest .ci/scripts
```
