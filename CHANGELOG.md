# Changelog

All notable changes to this project will be documented in this file.

## Unreleased

### Added
- `lif-figure init INPUT.lif` scaffolds a `lif-figure.yaml` from a LIF.
- `collections:` block in the YAML allows per-collection overrides of any
  config field, matched by exact collection path.
- `series:` block in the YAML allows per-series overrides keyed by full
  series name. Applied after the per-collection block; `colors:`
  dict-unions across global, collection, and series layers. `init`
  scaffolds entries for series whose channel count differs from their
  collection's modal count.

### Changed
- Default `--output` is now `<lif-dir>/figures/` (was `./figures/`).
- Config auto-detection prefers `<lif-dir>/lif-figure.yaml` over the cwd
  copy.
- `--channels` is no longer required on the CLI when set in the YAML.

### Errors and warnings
- Setting the same field via CLI and per-collection YAML now errors at
  startup, listing the offending collection keys.
- Collection keys with no matching series emit a warning.
- Setting the same field via CLI and a `series:` block now errors at
  startup, listing the offending series keys.
- Series keys with no matching series in the LIF emit a warning.
