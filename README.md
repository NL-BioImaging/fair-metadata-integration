# fair-metadata-integration

<img src="https://raw.githubusercontent.com/NL-BioImaging/fair-metadata-integration/main/docs/images/fmi-logo.png" alt="fair-metadata-integration logo" width="120" align="right">

Integrate and package all metadata into RO-Crate, linking to other metadata files.

Given a [Bilayers](https://github.com/bilayer-containers/bilayers) workflow
specification and the image data an analysis consumed and produced, this package
writes a [Workflow RO-Crate](https://w3id.org/workflowhub/workflow-ro-crate/1.1):
an `ro-crate-metadata.json` describing the run, alongside the files it
describes (only the workflow specification, parameters and metadata files are
copied in; see below).

![What fair-metadata-integration takes in and writes](docs/diagrams/overview.png)

Both functions start from the crate that `build_ro_crate`, an internal step they share, makes with the ISA metadata,
the licence and the record file, and add their own part: `create_zarr_ro_crate` the images and their acquisition,
`create_ro_crate` the workflow run or, given an investigation, the package of a study. The colours are the kinds of
metadata: ISA (blue), acquisition (purple), workflow (gold), the image data (orange) and the crates (green). The
diagram's source is
[docs/diagrams/overview.mmd](docs/diagrams/overview.mmd); how the metadata of a study flows between its ISA records,
the crates and its archive submission is in [docs/fair-metadata-integration.md](https://github.com/NL-BioImaging/fair-metadata-integration/blob/main/docs/fair-metadata-integration.md).

## Installation

```bash
pip install fair-metadata-integration
```

Requires Python 3.12 or newer. [`rocrate`](https://pypi.org/project/rocrate/) is
installed automatically.

## Usage

```python
from fair_metadata_integration import create_ro_crate

create_ro_crate(
    dest_path="crate",
    workflow_schema_filename="config.yaml",
    input_paths=["data/input.ome.zarr"],
    output_paths=["crate/output.ome.zarr"],
    metadata_paths=["data/metadata.yaml"],
    parameters="parameters.yaml",
)
```

- `dest_path` — directory the crate is written to, created if it does not exist.
- `workflow_schema_filename` — the Bilayers `config.yaml` describing the workflow.
- `input_paths` — the data the workflow consumed (e.g. OME-Zarr directories or
  TIFF files). A single input can also be given as just its path.
- `output_paths` — the data the workflow produced.

  In `input_paths` and `output_paths`, many files can be given as one group: a
  `dict` of its `name`, `paths` and optionally `description`, in place of a
  path. See [Groups of files](#groups-of-files). Data on the web is given by its
  URL; see [Data on the web](#data-on-the-web).

- `metadata_paths` — further files describing the data
  (typically text: JSON, YAML, XML, CSV). They are part of the crate,
  and copied into its root when outside `dest_path`.
- `parameters` — the values the run used: the path of a YAML or JSON file, which
  is copied into the crate, or a `dict`, which is written to `parameters.yaml` in
  it. The file is `about` the run; its values are not entities of the crate.
  They are nested as `config.yaml` is: an entry with a `section_id` has its value
  under that key, so one name can be used in several sections:

  ```yaml
  pre_processing:
    normalisation: none
  registration:
    normalisation: true
  ```

  Every value is kept; values at no entry of `config.yaml` are listed in one
  warning (e.g. `registration.tiling`). The values of `secret` entries are left
  out of the crate's copy, with a warning when a file held them: a secret is given
  to a run in its environment, never published. See
  [Running a run again](#running-a-run-again) to read the values back.

- `copy_inputs`, `copy_outputs` — copy the inputs, or the outputs, into the crate
  root when they are outside `dest_path` (default `False`: referenced, see below).
- `gen_preview` — write an `ro-crate-preview.html` alongside the metadata
  (default `True`).
- `name`, `description` — the name and description of the crate's root dataset;
  the description defaults to what the crate holds, as RO-Crate requires one.
- `license` — the license of the crate's content, which RO-Crate requires: its
  URL, or a `dict` of its `url`, `name` and `description` (default: CC BY 4.0).
  The licenses in `COMMON_LICENSES` (Creative Commons 4.0 and CC0, Open Data
  Commons) are named and described by their URL alone.
- `metadata_conforms_to` — the schema the metadata files follow, as a `dict` of
  its `url` and optionally its `name` and `version`; each metadata file gets a
  `conformsTo` link to it.
- `ome_version` — when `dest_path` is itself an OME-Zarr store, the OME-NGFF
  version it conforms to (default: the version the store states; see below).
- `run_name`, `start_time`, `end_time` — the name of the run, and when it started
  and ended (datetimes or ISO text).
- `software` — the software implementing the workflow, as a `dict` of its `name`
  and optionally its `url` and `version`; the workflow `isPartOf` it.

`workflow_schema_filename` is optional: without it, the crate describes just the
data — the root dataset with the inputs, outputs and metadata files as its
parts — and has no workflow or run. `parameters` then cannot be given.

OME-Zarr stores, as inputs, outputs or as the crate itself, conform to the
OME-NGFF version they state (`conformsTo` e.g.
`https://ngff.openmicroscopy.org/0.5/`), read from `zarr.json` (0.5) or
`.zattrs` (0.4 and earlier).

### An RO-Crate in an OME-Zarr store

`create_zarr_ro_crate` describes an OME-Zarr store, written by something else,
with an RO-Crate in the store itself. Only `ro-crate-metadata.json` (the
preview, and the `list_file` of a group of sources) is written; the store is left
as it is:

```python
from fair_metadata_integration import create_zarr_ro_crate

create_zarr_ro_crate(
    "cells.ome.zarr",
    metadata_paths=["cells.ome.zarr/acquisition-metadata.yaml"],
    metadata_conforms_to={"url": "https://example.org/model.yaml", "name": "Imaging model", "version": "2.0"},
)
```

The root dataset is the store: named after it (`cells`), with the EDAM Zarr
format, the OME-NGFF version it conforms to — `ome_version`, or else the one the
store states (a warning if they differ, or if neither is known) — and a
`description`, by default "OME-Zarr image", or "OME-Zarr image with labels".
The metadata files must be in the store; they are `about` the store.
`get_ome_zarr_version(path)` gives the version a store states.

Where the store came from, as the Process Run Crate profile models it:

```python
create_zarr_ro_crate(
    "fused.ome.zarr",
    source_paths=["tiles/tile1.tif", "tiles/tile2.tif"],
    acquisition_metadata=[tile1_metadata, tile2_metadata],
    derivation={"name": "Fusion to OME-Zarr", "end_time": "2026-11-05T16:00:00",
                "software": {"name": "muvis-align", "url": "https://github.com/ccp-volume-em/muvis-align",
                             "version": "1.2"}},
    measurements={"ncc": 0.75, "nmi": {"value": 0.5, "description": "Registration NMI"}},
)
```

- `source_paths` — the images the store was made from: the store `isBasedOn`
  them. They are not copied into the store, but described as files outside the
  crate (see [Files outside the crate](#files-outside-the-crate)); like any file
  or folder the crate describes, they are among its root's `hasPart`. Many
  images can be one group, as for `input_paths`.
- `acquisition_metadata` — metadata of (some of) the sources, as `dict`s: an
  `Image acquisition` `CreateAction` (`#acquisition`) with the sources as
  `result`, an `IndividualProduct` instrument from the manufacturer, model and
  serial number found in it (preferring fields under an instrument, microscope,
  device or system; the same instrument has the same id in every crate), and the
  earliest and latest acquisition time (an `AcquisitionDate`, `DateTimeOriginal`
  or `DateTime`, a TIFF `DateTime` made ISO 8601) as start and end time. Keys are
  matched ignoring case and separators (`SerialNumber`, `serial_number`).
  Without sources, the store itself is the acquisition's `result`.
- `derivation` — how the store was made: a `CreateAction` (`#derivation`) with
  the sources as `object`, the store as `result` and the software as
  `instrument`; its end time is the store's `datePublished`.
- `measurements` — values measured on the store, as `PropertyValue`s of its
  `variableMeasured`: a value, or a `dict` of its `value`, `description`, `unit`
  (its `unitText`) and `unit_code` (its `unitCode`, an IRI such as UO's
  `http://purl.obolibrary.org/obo/UO_0000017` for micrometre).

How images were correlated (REMBI's *Image correlation*), e.g. a light
microscopy image registered to an EM volume, a manual affine and then an
automated rigid fit:

```python
create_zarr_ro_crate(
    "fib-sem.ome.zarr",
    correlation=[
        {"name": "Manual affine", "images": {"fixed": "fib-sem.ome.zarr", "moving": "lm/airyscan.czi"},
         "landmarks": "landmarks.csv", "method": "manual affine", "software": {"name": "BigWarp"},
         "transform": "fib-sem.ome.zarr/affine.json"},
        {"name": "Rigid fit", "images": {"fixed": "fib-sem.ome.zarr", "moving": "lm/airyscan.czi"},
         "landmarks": "mitochondria as landmarks", "method": "automated rigid fit",
         "software": {"name": "napari-clemreg"},
         "transform": "zarr.json#/attributes/ome/coordinateTransformations/0",
         "error": {"value": 0.15, "unit": "µm", "unit_code": "http://purl.obolibrary.org/obo/UO_0000017"},
         "end_time": "2026-11-05T16:00:00"},
    ],
)
```

- `correlation` — a `dict` of one step, or a list of steps in order: a
  `CreateAction` each, `#correlation` for one step, else `#correlation-1`,
  `#correlation-2`… Its `object` is each image of `images` (a role, e.g.
  `fixed` or `moving`, to a path or URL; the store's own path for the store) in
  a schema.org `Role` (`roleName`, and the image as its `object`), and the
  `landmarks`; its `instrument` the `software` and the `method` (a `HowTo`);
  its `result` the `transform` and the `error` (a `PropertyValue`
  `<id>-error`, given as a measurement, default name `registration error`).
  `landmarks` and `transform` are files (described as above, also outside the
  crate) when they are an existing path or a URL, else text (a
  `PropertyValue`), e.g. where in the store the OME-Zarr coordinate
  transformation is. `start_time` and `end_time` are its times.

### Packaging a study: an ISA investigation

The folder uploaded to an archive (e.g. the BioImage Archive) can be described
as one ISA investigation, following the
[ISA RO-Crate profile](https://nfdi4plants.github.io/arc-ro-crate-profile/profiles/isa/):
`create_ro_crate` and `create_zarr_ro_crate` take an `investigation`, with its
studies and assays, and each assay's data. Their `url`s, e.g. their records in
FAIRDOM SEEK, become their `sameAs`.

```python
from fair_metadata_integration import create_ro_crate, investigation_from_seek

investigation = investigation_from_seek("https://seek.example.org/investigations/22")
investigation["studies"][0]["assays"][0]["data"] = ["package/run-1", "package/tile3.ome.zarr"]
create_ro_crate("package", investigation=investigation,
                license="https://creativecommons.org/licenses/by/4.0/")
```

- **Flat folders**: a study or assay is a `Dataset` with a local id
  (`#study-<identifier>`, `#assay-<identifier>`, the last part of an identifier
  that is a URL), so its data can be anywhere in the crate; give it a `path` to
  make an existing folder the study or assay.
- **Nested crates**: a folder with its own `ro-crate-metadata.json`, such as a
  run's folder or an OME-Zarr store, conforms to `https://w3id.org/ro/crate` and
  is described as a whole, also when only something in it (e.g. its `labels/`)
  is given. The preview links to its own preview. Each nested crate of an assay
  that has a `url` (the one its data is, or is in), and every crate nested in
  that one (e.g. the store in a run's folder), gets `isPartOf` that record, in
  its own metadata (and preview), unless it has it already: the only change made
  to it. Each points to the record itself, so it still says so on its own.
- **A single run**: with a workflow as well, the investigation and the run are
  one crate, and the assay whose data the run used or made `mentions` it.
- **Several runs**: each run's folder, written in place in the package folder
  (its data outside it is referenced by relative paths), is a nested crate.
- **Paths** (a study's or assay's `path`, an assay's `data`) are relative to the
  crate's folder, or absolute.
- **A single conversion**: `create_zarr_ro_crate(store, ..., investigation=...)`
  makes the store's crate the package; an assay given no data then `mentions`
  the store's acquisition, derivation and correlation.
- **Data outside the folder** is referenced as described above (`localPath` or
  its URL).
- `investigation_from_seek(url, token=None)` reads an investigation, its
  studies and their assays from SEEK's JSON:API (public records need no token)
  and returns the `investigation` above, with each record's URL as its
  `identifier` and `url`, and its title as `name`; only each assay's `data` is
  left to add. It also reads the metadata entered in SEEK, where it is there:
  people, licence (or the project's default), keywords, funding and
  publications, and an assay's technology type, protocol, imaging (instrument,
  parameters, FBbi method), organisms and samples, from SEEK's own fields and
  from extended metadata such as FAME's REMBI types. The package then carries
  it as the ISA RO-Crate profile describes: creators, grants, citations, and an
  assay that `mentions` a `LabProcess` executing its protocols on its samples.
  `details=False` reads only the tree.
- **Metadata of an investigation given by hand**: the investigation, a study or
  an assay takes the keys `investigation_from_seek` fills in, where given:
  `creators` (mappings of a `name`, and optionally `given_name`, `family_name`,
  `orcid` and `affiliation`), `license`, `keywords`, `funding` (an `agency` and
  optionally a `grant`), `publications` (a `title`, and optionally `authors`,
  `doi`, `pubmed` and `year`), `technology` (a `name` and optionally `url`),
  `imaging` (`method`, `method_id` such as `FBbi_00000380`, `instrument`,
  `parameters`), `protocol` (text), `samples` (a `url`, `name` and
  `properties`) and `organisms` (a `name` and optionally `url`). An
  investigation without creators takes its studies'; its creators are also its
  `author`. Publications with a DOI or PubMed id are cited, others mentioned;
  organisms without samples become source samples. The investigation's licence
  is the crate's, unless `license` is given. The preview lists the studies and
  assays.
- `part_of` (a URL, a `dict` of its `url` and optionally `name` and
  `description`, or a list) gives any crate an `isPartOf`.
- **The ISA record the data belongs to**: a record given as `part_of` (its URL)
  is stated in the crate as the root's `isPartOf`. A record file next to the
  data, a `fame.json` or `seek.json` in the folder of an input (a run's inputs,
  a store's sources; also in an input that is a folder, and in the folders of a
  group's paths), is packaged in the crate as it is, about the crate's root; it
  is not read, so any content will do, e.g. the record as FAME serves it. The
  file is not looked for in the folders above (for tiles in subfolders, put it in
  each). One outside the crate is copied to its root (`fame-2.json` and so on
  when there are several):

  ```bash
  curl -H "Accept: application/vnd.api+json" https://seek.famenl.org/assays/46 > fame.json
  ```

  Both can be given. `find_record=False` leaves the file out; a package (with
  `investigation`) gets none, as its records are the investigation's.
  The names looked for are `RECORD_FILE_NAMES`.
  `find_record_file(path)` finds the file, and `record_from_folder(path)` reads
  a record's URL and name from it, for tools that want them (from the record as
  SEEK serves it, a mapping of its `url`, its bare URL, or a list of those).

`create_ro_crate` warns about files in the crate's folder that the crate does
not describe, e.g. results that were not given as outputs (not for a crate in an
OME-Zarr store). See
[docs/fair-metadata-integration.md](https://github.com/NL-BioImaging/fair-metadata-integration/blob/main/docs/fair-metadata-integration.md) for the design.

### Helpers for writing a run's files

To package a run of a tool with no hand-written Bilayers config, generate one
from the values the run used, and write those values as its parameters file:

```python
from fair_metadata_integration import (WORKFLOW_CONFIG_NAME, bilayers_config, bilayers_format,
                                       create_ro_crate, image_entry, write_bilayers_config,
                                       write_parameters)

values = {"model": "MitoNet_v1", "confidence": 0.5}
config = bilayers_config(
    "empanada_3d", values,
    inputs=[image_entry("input_image", formats=[bilayers_format("data/input.tif")])],
    outputs=[image_entry("segmentation", formats=["omezarr"], section="outputs")],
    citations=[{"name": "empanada-napari", "doi": "10.1083/jcb.202208005"}],
    docker_image={"org": "ghcr.io/me", "name": "tool", "tag": "1.0", "platform": "linux/amd64"},
    cli_command="python run.py",
    choices={"model": ["MitoNet_v1", "MitoNet_v1_mini"]},
)
config_path = write_bilayers_config(f"crate/{WORKFLOW_CONFIG_NAME}", config)
parameters_path = write_parameters("crate", values)  # crate/parameters.yaml
create_ro_crate("crate", config_path, ["data/input.tif"], ["crate/output.ome.zarr"],
                parameters=parameters_path)
```

- `bilayers_config` makes every value a parameter whose default is that value,
  typed from it (`checkbox`, `integer`, `float`, `textbox`, or `dropdown` when it
  has `choices`); values that are `None` are left out. With `section`, the
  parameters get that `section_id`, so the run's values go under that key in
  `parameters.yaml`. `display_only` takes entries for values that are shown but
  not passed to the command, e.g. those of other tools of the run, made with
  `display_entry(name, value, section=...)`. `parameter_entry` and
  `image_entry` build single entries.
- `write_bilayers_config` validates the config by converting it with
  biomero-schema's Bilayers adapter when biomero-schema is installed
  (`validate_bilayers_config` on its own), and writes it.
- `bilayers_format(path)` gives a file's Bilayers format from its extension
  (`tif` as `tiff`, `jpg` as `jpeg`, a Zarr store as `omezarr`).
- `write_parameters` writes possibly nested values to `parameters.yaml`
  (`PARAMETERS_FILE_NAME`), with values YAML cannot hold (e.g. paths) as text;
  `plain_value` and `write_yaml` do this for any data. With `config=` (the
  Bilayers config as a `dict`), it leaves out the values of `secret` entries.

### Reading a crate

One reader is meant for the tools that ingest the data (e.g. BIOMERO's
importer and shallower) to read what its crate says (the concept is credited to Torec Luik):

```python
from fair_metadata_integration import run_output_metadata, store_metadata

store_metadata("tile.ome.zarr")      # licence, record, acquisition, derivation, correlation, metadata files
run_output_metadata("run", "tile_cp_masks.ome.tif")   # run, workflow, software, parameters, inputs
```

- `store_metadata(folder)` reads the crate in a store (as
  `create_zarr_ro_crate` writes it): its `license`, the ISA `record`
  (`isPartOf`, else the packaged record file), the `acquisition` (instrument,
  times), the `derivation` (name, software, times, `sources`), the
  `correlation` (its steps: name, `images` with their `role`, `landmarks`,
  `software`, `method`, `transform`, `error` with its `unit` and `unit_code`,
  times) and the `metadata_files` that conform to a schema, as plain mappings; None without a
  crate. A key is there only when the crate states it.
- `run_output_metadata(folder, relative_path)` reads a run's crate (as
  `create_ro_crate` writes it) for one of its outputs: the `run`, `workflow`,
  `software`, `parameters` (from `parameters.yaml`) and the paths of its
  `inputs`; None when the crate does not list that output.
- Crate content is untrusted: a crate and its `parameters.yaml` are read only
  up to a size, a crate with ambiguous entity ids is refused, a file a crate
  names is opened only inside its folder (`entity_path` refuses URLs, absolute
  paths and `..`), and URLs are never fetched.
- `read_crate(location)` reads the crate of a metadata file, or of a store,
  file or folder (the crate in its parent folder, else the one inside it; None
  without one), with these checks. `entity_path(value, name_only=False)` gives
  the path in the crate an entity id names, or for an entity the path of its id
  or, for a file outside the crate, its `localPath`; with `name_only`, just the
  file name.
- A crate that cannot be read, is too large or is not an RO-Crate raises
  `OSError` or `ValueError`; parameter values that are not valid YAML (or use
  tags or aliases), and files outside the crate's folder, are skipped with a
  warning.

### Running a run again

A run's `parameters.yaml` holds what is needed to run it again with the same
values. A tool that runs Bilayers workflows (e.g. bilayers-auto-container's
`--params`) reads them, checks them against its config and takes them by name:

```python
from fair_metadata_integration import check_values, flat_values, read_run_values

run = read_run_values("run")             # a run's folder, its crate, or a parameters.yaml
problems = check_values(config, run["values"])   # config: the tool's Bilayers config, as a dict
if not problems:
    values = flat_values(config, run["values"])  # {"diameter": 30.0, "flow_threshold": 0.4, ...}
```

- `read_run_values(source)` reads the values of a run from its folder (its
  output folder, holding its crate), its crate's metadata file, or a values file
  (YAML or JSON). It gives a `dict` of the `values`, nested as the file holds
  them, and, from a crate, the run's `config` (its Bilayers config), to compare
  with the one the values are now used with; None when the crate describes no run
  or no values. It reads as the crate reader does (see above), but a values file
  that cannot be read raises `ValueError`.
- `check_values(config, values)` lists the problems of the values for the
  Bilayers `config`, as text (empty when there are none): a value at no entry of
  it, a required parameter (not optional, no default) without a value (unless
  `complete=False`, for values others such as command line arguments complete), a
  value that is not one of its entry's `options` (a multiselect's as a list or
  comma-separated), and a `secret`, which is given in the environment instead. Types are not checked: each tool converts values to its own
  types.
- `flat_values(config, values)` takes the values by entry name, from values
  nested by `section_id` or already by name; values at no entry are left out.
  `nested_values(config, values)` nests values given by name as
  `parameters.yaml` holds them, names at no entry at the top. Both raise
  `ValueError` for a name in two sections, which names alone cannot tell apart.

### Command line

A run's crate is available as the `create-ro-crate` command (or
`python -m fair_metadata_integration`); the license, name and description,
`part_of`, `investigation` and the other arguments above are set from Python:

```bash
create-ro-crate crate config.yaml \
    --input data/input.ome.zarr \
    --output crate/output.ome.zarr \
    --metadata data/metadata.yaml \
    --parameters parameters.yaml
```

`--input`, `--output` and `--metadata` each take one or more paths;
`--copy-inputs`, `--copy-outputs`, `--run-name`, `--start-time`, `--end-time`,
`--software NAME [URL [VERSION]]` and `--gen-preview` / `--no-gen-preview` match
the arguments above.
Run `create-ro-crate --help` for details.

The `fmi` command works with the SEEK records (e.g. in FAME) data belongs to,
and renders a crate's preview to images; SEEK writes take a SEEK API token, by default from the `SEEK_TOKEN` environment
variable, or `--token`:

```bash
fmi record https://seek.famenl.org/assays/46 acquisition/   # write acquisition/fame.json
fmi suggest https://seek.famenl.org "pancreas"              # records to confirm, for data without one
fmi ingest scan.ome.zarr --dry-run                          # interim: fill in the assay's empty acquisition fields
fmi link-submission S-BIAD217 https://seek.famenl.org/assays/46   # after submission: link the assays to it
fmi render-preview crate renders/                           # the crate's preview as PNGs, e.g. for slides
```

- `record`: the record as SEEK serves it, which also checks it exists
  (`write_record_file()`); `--name` sets the file's name.
- `suggest`: what SEEK's search finds, for a person to confirm
  (`suggest_records()`); `--type` limits it to a kind of record (default
  `assays`; `types=None` in Python searches all).
- `ingest`: until SEEK reads ISA RO-Crates itself, fills in the acquisition
  fields of the assay (instrument, pixels, z, channels, time points; FAME's
  assay metadata by default), only where they are empty: what was entered in
  SEEK is never overwritten (`ingest_crate()`). The assay is the one the store's
  crate is part of, else the one its packaged record file names, else
  `--record`. In Python, `crate_acquisition(store)` gives what is read, and
  `ingest_crate(..., fields=...)` maps it to other extended metadata
  attributes; only attributes the assay's metadata type has are filled in, and
  an assay without extended metadata is left as it is, with a warning.
- `link-submission`: a SEEK data file linking to the BioImage Archive study,
  as FAME links published data, attached to the assays; run again, it reuses
  it when one of the assays is already linked to it (`link_submission()`);
  `--title`, `--description` and `--license` describe it.
- `render-preview`: the crate's preview as three PNGs (`render_preview()`, see
  above); `--scale`, `--width` and `--browser` match its arguments, and it needs
  no token.

Run `fmi <command> --help` for all options.

Only the workflow specification, the parameters file and metadata files are
copied into the crate. Data inside `dest_path`, such as the outputs the workflow
wrote there, is part of the crate where it is. Data outside it, typically the
original input, is not copied (unless `copy_inputs` or `copy_outputs` is set)
but described as a file outside the crate (see
[Files outside the crate](#files-outside-the-crate)):

```
crate/
├── config.yaml
├── output.ome.zarr/
├── ro-crate-metadata.json
└── ro-crate-preview.html
```

`ro-crate-preview.html` is the human-readable
[RO-Crate Website](https://www.researchobject.org/ro-crate/specification/1.3/structure.html)
for the crate: a static HTML page with a section for every entity
and all its properties. References between entities link to each other's
section, so you can follow e.g. the run to the workflow and on to the files it
produced; external URIs, types and property names link to their
definitions. One click selects a URL; data on the web also gets a copy icon,
which copies its URL. That button is the page's only script, which is only
there when such data is, and the page works the same without it.
Files and folders are listed in the order of the run: its inputs, its outputs,
the workflow and the parameters file, then the rest (a folder holding one of
them, such as the OME-Zarr store of a label image, comes just before it). Each
says what it is to the run, from the run's own properties as the Process Run
Crate profile uses them: *input* (the run's `object`), *output* (its `result`)
or *workflow* (its `instrument`), linking to the run. They also get a summary
of their content:

- CSV and TSV files: number of rows and columns, and the column names (with
  their types, for CellProfiler's `# header` line).
- The Bilayers `config.yaml`: citations, Docker image, command, and the
  inputs, outputs and parameters, with the values the run gave the parameters
  (read from the parameters file).
- OME-Zarr folders (Zarr v2 and v3): axes and units, the shape, chunks, data
  type and scale of each resolution level, channels, label images, and the plate
  layout or bioformats2raw image series.

Text files, which a browser would download rather than show, link to a
browsable view in `ro-crate-preview_files/`: CSV and TSV files as a table (the
first 1,000 rows), JSON and YAML files as a tree of keys and values you can
collapse, and other text files such as CellProfiler pipelines as text (the first
1,000,000 characters).

The preview is described in the metadata as a `CreativeWork` `about` the root
dataset, and is not part of the root dataset's `hasPart`.

To show a crate on slides, `render_preview(crate, dest)` renders its preview to
three high-resolution PNGs in `dest`, one per part of the page:
`ro-crate-preview-1-root-inputs-and-folders.png` (the root dataset, any studies
and assays, the run's inputs, and the folders, such as OME-Zarr stores),
`ro-crate-preview-2-files.png` (the other files) and
`ro-crate-preview-3-contextual-entities.png`; a part with nothing in it is left
out. The page is shown in light colours with every collapsed part open. Write
them outside the crate, or it holds files its metadata does not describe.
`scale` (default 3, about 290 dpi on a slide) sets the pixels per CSS pixel, and
`width` (default 1000) the page's width. It needs a Chromium-based browser,
which it runs headless: Edge, Chrome or Chromium, found on the `PATH` or in its
usual folder, or given as `browser`. Edge is tried first, as a Chrome managed by
an organisation can hang in headless mode. From the shell:
`fmi render-preview crate renders/`.

### What the crate contains

The workflow specification is the crate's `mainEntity`, typed as a
`ComputationalWorkflow`. The metadata descriptor declares RO-Crate 1.3, and the
root dataset declares the Workflow RO-Crate 1.1 profile, and the
[Process Run Crate and Workflow Run Crate](https://www.researchobject.org/workflow-run-crate/)
0.6 profiles for the run (not shown): the versions built on RO-Crate 1.3. Crates
pass the [RO-Crate validator](https://github.com/crs4/rocrate-validator)'s
required checks for these profiles:

```json
{
  "@id": "ro-crate-metadata.json",
  "@type": "CreativeWork",
  "about": { "@id": "./" },
  "conformsTo": { "@id": "https://w3id.org/ro/crate/1.3" }
},
{
  "@id": "./",
  "@type": "Dataset",
  "conformsTo": [
    { "@id": "https://w3id.org/workflowhub/workflow-ro-crate/1.1" }
  ],
  "mainEntity": { "@id": "config.yaml" }
}
```

The workflow's `programmingLanguage` is a `ComputerLanguage` entity for the
Bilayers specification, identified by its Zenodo concept DOI
[`10.5281/zenodo.17652333`](https://doi.org/10.5281/zenodo.17652333), which
resolves to the latest release of the spec, with the `version` of the release
the configs follow (`1.0.0rc1`). Software (e.g. the `software` of the run) gives
its `version`.

Folders (e.g. OME-Zarr) are `Dataset` entities, files `File` entities, with a
path relative to the crate when they are in it. Their `encodingFormat` is an [EDAM](https://edamontology.org/)
format, from the file name: `format_3915` for Zarr, `format_3727` for OME-TIFF,
`format_3591` for TIFF, and PNG, JPEG, HDF5, CSV, TSV, xlsx, JSON, YAML, XML and
text. Files also give their IANA media type, and each EDAM format is a `WebPage`
contextual entity with its name, as RO-Crate recommends.

The run is a `CreateAction`, mentioned by the root dataset, with the workflow
as `instrument`, the input data as `object` and the output data as `result`. The
workflow's parameters and the run's values are not entities of the crate: they
are in `config.yaml` and the parameters file, which is `about` the run:

```json
{
  "@id": "#run",
  "@type": "CreateAction",
  "name": "Run of config.yaml",
  "instrument": { "@id": "config.yaml" },
  "object": [{ "@id": "#input.ome.zarr" }],
  "result": [{ "@id": "output.ome.zarr/" }]
},
{
  "@id": "parameters.yaml",
  "@type": "File",
  "about": { "@id": "#run" }
}
```

#### Groups of files

A run over many files, e.g. the tiles of a mosaic, can give them as one group:

```python
create_ro_crate("crate", "config.yaml",
                input_paths={"name": "Source tiles", "description": "Tiles of the mosaic",
                             "paths": ["data/tiles/tile1.tif", "data/tiles/tile2.tif"]})
```

The group is a `Dataset` with the files as its `hasPart`; it is what the run's
`object` (or `result`, or a store's `isBasedOn`) refers to. Each file is still
its own entity. The `Dataset` is the files' common folder, listing only the
files given, not everything in it: in the crate, it has the folder's path as its
id; outside it, a local id, `#dataset-` and its name, with the folder as its
`localPath`. When that folder would be the crate itself (files in or copied to
its root), the `Dataset` has that local id too.

For hundreds of files, give the group a `list_file` name: the files are then not
entities of the crate. Their paths, relative to the group's folder, are written
to that CSV file in the crate (one `path` column), which is `about` the group, and
the group has no `hasPart`. A listed group is referenced, so it cannot be copied
(`copy_inputs` / `copy_outputs`).

```json
{
  "@id": "#dataset-Source%20tiles",
  "@type": "Dataset",
  "name": "Source tiles",
  "localPath": "../data/tiles"
},
{
  "@id": "tiles.csv",
  "@type": "File",
  "about": { "@id": "#dataset-Source%20tiles" }
}
```

Without `list_file`:

```json
{
  "@id": "#dataset-Source%20tiles",
  "@type": "Dataset",
  "name": "Source tiles",
  "description": "Tiles of the mosaic",
  "localPath": "../data/tiles",
  "hasPart": [{ "@id": "#tile1.tif" }, { "@id": "#tile2.tif" }]
}
```

#### Files outside the crate

Data outside the crate that is not copied into it, such as the original input
or a store's source images, is described as RO-Crate describes data that is
deliberately not present: a `File` or `Dataset` with a local `#` id, its name,
and where it is as its `localPath`, relative to the crate (its absolute path
only when it is on another drive). Such an entity is not a data entity, but it
is one of the root's `hasPart` and the run's `object`, and it gets the same
format, description and size as a file in the crate. Two files of one name (e.g.
`tile1.tif` in two folders) get `#tile1.tif` and `#tile1.tif-2`.

```json
{
  "@id": "#input.ome.zarr",
  "@type": "Dataset",
  "name": "input.ome.zarr",
  "localPath": "../data/input.ome.zarr"
}
```

The crate records no absolute paths (but for data on another drive), and stays valid when it is moved
together with its data. The preview lists these with the other files and
folders, links them at their `localPath` and summarises their content.

#### Data on the web

Data that is published, e.g. a source image on Zenodo or in a public archive, is
best referenced where anyone can get it: give its URL in place of a path. Its
URL is then its `@id`, a Web-based Data Entity, described from its name in the
URL; nothing is downloaded. To describe it in full (its size, OME-NGFF version,
and the preview's summary), give a `dict` of its `url` and the `path` of a local
copy; the local path itself is not recorded.

```python
create_zarr_ro_crate("fused.ome.zarr", source_paths=[
    "https://zenodo.org/records/123/files/tile1.tif",
    {"url": "https://example.org/data/scan.ome.zarr", "path": "data/scan.ome.zarr"},
])
```

```json
{
  "@id": "https://zenodo.org/records/123/files/tile1.tif",
  "@type": "File",
  "name": "tile1.tif",
  "description": "TIFF file"
}
```

A group can hold URLs too; with a `list_file`, they are listed as they are.

#### Filled in automatically

What RO-Crate and the run profiles recommend is filled in from what is known, so
a crate passes the validator's required checks and nearly all recommended ones:

- every file and folder: its `name`, a `description` from its format (e.g.
  "OME-Zarr image", "CSV file") and, for a file, its `contentSize`;
- the run: a `description`, and times with their UTC offset (a `datetime` is
  local time; text, such as an acquisition time, is kept as it is);
- the workflow: its format, size, a `description` from the config's first
  citation, `conformsTo` the Bioschemas ComputationalWorkflow profile, and the
  `version` and `url` of the `software` it is part of;
- for a run's crate, a `README.md` about it, written from its name and
  description; a README of your own is described as it is, never overwritten;
- a property with one value is written as that value, not a list of one.

The run's `agent` and the crate's `publisher`, a person or organisation, are
not known, so they are left out. A Bilayers config can offer the licenses as a
drop-down with `license_entry()`.

The crate's JSON-LD context is extended with terms for describing biological
imaging metadata — `biosample`, `specimen`, `organism_classification`,
`preparation_method`, `channel` and others — so those properties can be added to
the crate's entities, and with the Bioschemas terms a package uses for its
assays (`Sample`, `LabProcess`, `LabProtocol`, `executesLabProtocol`,
`labEquipment`).

### For AI coding agents

A skill teaches coding agents to use fair-metadata-integration: choosing the function for a run, a store or a
study, writing its arguments, and linking data to its SEEK record. In Claude Code:

```
/plugin marketplace add NL-BioImaging/fair-metadata-integration
/plugin install fair-metadata-integration@fair-metadata-integration
```

Other agents that read `SKILL.md` skills can use the
[skills/fair-metadata-integration](https://github.com/NL-BioImaging/fair-metadata-integration/tree/main/skills/fair-metadata-integration)
folder as it is.

## Development

```bash
git clone https://github.com/NL-BioImaging/fair-metadata-integration.git
cd fair-metadata-integration
pip install -e ".[test]"
pytest
```

The design and plan are in
[docs/fair-metadata-integration.md](https://github.com/NL-BioImaging/fair-metadata-integration/blob/main/docs/fair-metadata-integration.md):
the metadata flow from planning in SEEK (FAME) to a BioImage Archive submission,
the packaging of a study as one ISA RO-Crate, and the to-do list.

To inspect an example crate (OME-Zarr input, OME-Zarr and CellProfiler CSV
outputs), `test_example_crate` writes one and prints its path and that of its
preview; pytest keeps the folders of its last three runs. Run the test module as
a script to write it to a folder of your choice instead:

```bash
pytest -s -k test_example_crate
python tests/test_metadata_integration.py [folder]
```

For coding agents working on FMI itself,
[AGENTS.md](https://github.com/NL-BioImaging/fair-metadata-integration/blob/main/AGENTS.md) holds the conventions to
follow, and the `fmi-change-round` skill in `.claude/skills/` the steps of a change: checking the tools that use FMI
against a branch, the docs, the diagrams and a release. Claude Code picks both up when it works in a checkout.

The [documentation site](https://nl-bioimaging.github.io/fair-metadata-integration/) is built with MkDocs from
this README: each page in `docs/` includes its part of it (the design doc and its diagrams are not on the site), and
the API reference comes from the docstrings. The *docs* workflow builds it on every pull request and deploys it from
`main`. To build and view it locally:

```bash
pip install -r docs/requirements.txt
mkdocs serve
```

### Releasing

The package version comes from the git tag, via
[`setuptools-scm`](https://setuptools-scm.readthedocs.io/); there is no version
to bump in `pyproject.toml`.

1. Optionally, do a dry run: run the *Publish to PyPI* workflow manually from
   the Actions tab. It builds, tests and uploads a development version (e.g.
   `0.2.4.dev2`) to [TestPyPI](https://test.pypi.org/project/fair-metadata-integration/).
2. Create a GitHub release with a new tag, e.g. `v0.2.4`, on the commit to
   release. Publishing the release builds, tests and uploads that version to
   [PyPI](https://pypi.org/project/fair-metadata-integration/).

PyPI never accepts the same version twice. If a release fails after uploading,
release a new version rather than reusing the tag.

<!-- docs site: the home page ends with what follows -->
## Use of AI

Generative AI coding assistants were used in developing this software, including tests and documentation.
All changes are directed and approved by a maintainer, and checked by automated tests where applicable.

## Citing

Please cite fair-metadata-integration using the following DOI: [![DOI](https://zenodo.org/badge/github/1353290562.svg)](https://doi.org/10.5281/zenodo.24761589)

## License

[MIT]


[MIT]: http://opensource.org/licenses/MIT
