# Changelog

All notable changes to this project will be documented in this file.

## Unreleased

### Added
- `lif-figure init INPUT.lif` scaffolds a `lif-figure.yaml` from a LIF.
- `collections:` block in the YAML allows per-collection overrides of any
  config field, matched by exact collection path.

### Changed
- Default `--output` is now `<lif-dir>/figures/` (was `./figures/`).
- Config auto-detection prefers `<lif-dir>/lif-figure.yaml` over the cwd
  copy.
- `--channels` is no longer required on the CLI when set in the YAML.

### Errors and warnings
- Setting the same field via CLI and per-collection YAML now errors at
  startup, listing the offending collection keys.
- Collection keys with no matching series emit a warning.
