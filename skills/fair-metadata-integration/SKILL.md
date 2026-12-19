---
name: fair-metadata-integration
description: Describe bioimaging data and its processing as RO-Crates with fair-metadata-integration (FMI) - a workflow run's crate, an OME-Zarr store's crate with its acquisition metadata, or a study packaged as one ISA investigation - and link data to its record in FAIRDOM SEEK (e.g. FAME). Use when asked to write or fix an RO-Crate for images, a run or a study, call create_ro_crate / create_zarr_ro_crate, make a Bilayers config for a run, package data for the BioImage Archive, or use the fmi or create-ro-crate commands.
---

# Using fair-metadata-integration

fair-metadata-integration (FMI) writes [RO-Crate 1.3](https://www.researchobject.org/ro-crate/) metadata next to
bioimaging data: an `ro-crate-metadata.json` and a human-readable `ro-crate-preview.html`. It never changes the data
itself. Install with `pip install fair-metadata-integration` (Python 3.12+).

Full documentation: https://nl-bioimaging.github.io/fair-metadata-integration/ - the
[usage page](https://nl-bioimaging.github.io/fair-metadata-integration/usage/) lists every argument, and the
[API reference](https://nl-bioimaging.github.io/fair-metadata-integration/api/) every public function. This skill
covers which function to use and the common mistakes; look an argument up there rather than guessing its name.

## Choosing an entry point

| Situation | Use |
|---|---|
| A tool ran on data: describe the run (workflow, parameters, inputs, outputs) | `create_ro_crate(dest_path, workflow_schema_filename, input_paths, output_paths, parameters=...)` |
| Just describe some data, no run | `create_ro_crate(dest_path, input_paths=..., output_paths=...)` without a workflow |
| An OME-Zarr store something else wrote: describe it, its sources and acquisition | `create_zarr_ro_crate(store, source_paths=..., acquisition_metadata=..., derivation=...)` |
| A whole study as one folder, e.g. for the BioImage Archive | `create_ro_crate(package, investigation=...)`, the investigation from `investigation_from_seek(url)` |
| A tool with no Bilayers `config.yaml` of its own | `bilayers_config(...)` + `write_bilayers_config(...)` + `write_parameters(...)`, then `create_ro_crate` |
| A run's crate from the shell | `create-ro-crate DEST CONFIG --input ... --output ... --parameters ...` |
| Link data to its SEEK record, or fill a SEEK assay in from a store | `fmi record`, `fmi suggest`, `fmi ingest`, `fmi link-submission` |
| A crate's preview as images, e.g. for slides | `render_preview(crate, dest)` or `fmi render-preview CRATE DEST` |
| Read what a store's or a run's crate says, e.g. to ingest its data | `store_metadata(store)`, `run_output_metadata(run_folder, output)` |
| Run a workflow again with an earlier run's values | `read_run_values(run_folder)`, `check_values(config, values)`, `flat_values(config, values)` |

Both create functions share one internal step for what every crate gets (licence, ISA record, `isPartOf`, preview),
then add their own part. Each returns the `rocrate` crate it wrote.

## A run's crate

```python
from fair_metadata_integration import create_ro_crate

create_ro_crate(
    "output",                                   # the run's output folder: the crate's root
    "config.yaml",                              # the Bilayers config of the workflow
    input_paths=["data/input.ome.zarr"],
    output_paths=["output/segmentation.ome.zarr", "output/measurements.csv"],
    parameters={"model": "MitoNet_v1", "confidence": 0.5},   # or the path of a YAML/JSON file
    license="https://creativecommons.org/licenses/by/4.0/",
    software={"name": "my-tool", "url": "https://github.com/me/my-tool", "version": "1.2"},
)
```

- Write the crate into the run's **output folder**, with the outputs in it: they are then part of the crate where
  they are. Data outside it (typically the input) is referenced by its path relative to the crate, not copied
  (`copy_inputs` / `copy_outputs` copy it instead). Data on the web is given by its URL.
- Many files can be one group: `{"name": ..., "paths": [...], "description": ...}` in place of a path.
- `parameters` needs a workflow. Values are nested by the config's `section_id`, as in `config.yaml`.
- Values of `secret` entries (access tokens) are left out of the crate; give them to the run in its environment.

## Running a run again

```python
from fair_metadata_integration import check_values, flat_values, read_run_values

run = read_run_values("output")              # the run's folder, its crate, or a parameters.yaml
problems = check_values(config, run["values"])   # config: the Bilayers config as a dict; [] when fine
values = flat_values(config, run["values"])      # by entry name, ready for a tool's own parser
```

- From a crate, `run["config"]` is the config of the earlier run: compare it with the one used now.
- `check_values` checks names, required values, options and secrets, not types: convert values with the tool.
- A name in two sections of the config cannot be flattened (`ValueError`): keep such values nested.

## An OME-Zarr store's crate

```python
from fair_metadata_integration import create_zarr_ro_crate

create_zarr_ro_crate(
    "fused.ome.zarr",
    source_paths=["tiles/tile1.tif", "tiles/tile2.tif"],     # the store isBasedOn these
    acquisition_metadata=[tile1_metadata, tile2_metadata],   # dicts: instrument, acquisition times
    derivation={"name": "Fusion to OME-Zarr", "software": {"name": "muvis-align", "version": "1.2"}},
    metadata_paths=["fused.ome.zarr/acquisition-metadata.yaml"],   # must be inside the store
)
```

The crate goes into the store itself; only its crate files are written there. The instrument is read from the
acquisition metadata's manufacturer, model and serial number, and its times from `AcquisitionDate`,
`DateTimeOriginal` or a TIFF `DateTime`.

Images registered to each other (REMBI's image correlation) are `correlation=`: a step, or a list of steps in order,
each with its `name`, `images` (a role such as `fixed` or `moving` to a path; the store's path for the store),
`landmarks` (a file or a description), `software`, `method`, `transform` (a file, or where the OME-Zarr coordinate
transformation is), `error` (a measurement) and times. A measurement can give its `unit_code` (an IRI, e.g. UO's) next
to its `unit`.

## Packaging a study

```python
from fair_metadata_integration import create_ro_crate, investigation_from_seek

investigation = investigation_from_seek("https://seek.example.org/investigations/22")   # public: no token
investigation["studies"][0]["assays"][0]["data"] = ["package/run-1", "package/tile3.ome.zarr"]
create_ro_crate("package", investigation=investigation)
```

- Only each assay's `data` is left to fill in; paths are relative to the package folder, or absolute.
- Runs and stores already in the package folder are **nested crates**, kept as they are: each, and every crate
  nested in it, gets `isPartOf` its assay's SEEK URL, the only change made to it.
- Without SEEK, give the investigation by hand: a dict with an `identifier` and `name`, and `studies` with
  `assays`, each also with an `identifier` (required, a `ValueError` otherwise). Optionally `url` (its record,
  which nested crates are then stamped with), `creators`, `license`, `publications` and the other keys
  `investigation_from_seek` fills in.

## Linking data to its record (SEEK / FAME)

- Put the record next to the data: `fmi record https://seek.famenl.org/assays/46 acquisition/` writes
  `acquisition/fame.json`. Every crate made from data in that folder then packages it, about the crate's root.
- `fmi suggest https://seek.famenl.org "pancreas"` lists candidate records, for a person to confirm.
- `part_of="https://seek.famenl.org/assays/46"` states the record in a crate directly, as its `isPartOf`.
- Writes to SEEK (`ingest`, `link-submission`) need a token: `SEEK_TOKEN` in the environment, or `--token`.

## Pitfalls

- **The record file is looked for only in the inputs' own folders** (and in an input that is a folder), not in the
  folders above: for tiles in subfolders, put a `fame.json` in each. A package gets none of its own.
- **A warning about files the crate does not describe** means something in the crate's folder was not given, e.g.
  a result missing from `output_paths`, or a leftover of an earlier run. Give it, or move it out.
- **Reusing an output folder** for several runs replaces the previous run's crate. Give each run its own folder.
- **`metadata_paths` of a store's crate must be inside the store**; `create_ro_crate` copies metadata files from
  outside the crate into its root instead.
- **The licence** defaults to CC BY 4.0; set `license` to the data's actual licence (a URL, or a dict of its
  `url`, `name` and `description`). `COMMON_LICENSES` lists the ones known by URL alone.
- **`fmi ingest` only fills in empty fields** of the assay; it never overwrites what was entered in SEEK. Try it
  with `--dry-run` first.
- **Do not edit `ro-crate-metadata.json` by hand** to add a run or a record: call the function again with the
  arguments, so the preview and the profiles stay consistent.

## Checking a result

- Open `ro-crate-preview.html` in a browser: every entity with its properties, and a summary of each file (CSV
  columns, OME-Zarr axes and levels, the config's parameters with the run's values).
- To show it on slides, `render_preview(crate, dest)` writes it as three PNGs (root, inputs and folders; other
  files; contextual entities) with Edge, Chrome or Chromium run headless; write them outside the crate, which would
  otherwise hold files its metadata does not describe.
- A run's crate passes the [RO-Crate validator](https://github.com/crs4/rocrate-validator)'s required checks for
  its profiles (Workflow RO-Crate 1.1, Process and Workflow Run Crate 0.6).
