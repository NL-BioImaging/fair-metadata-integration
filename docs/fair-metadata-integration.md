# FAIR metadata integration

How the metadata of one imaging study flows and links between its records: the
ISA records in [FAIRDOM SEEK](https://seek4science.org/) (e.g. the
[FAME](https://seek.famenl.org/) instance), the RO-Crate of each OME-Zarr
store, a package RO-Crate of the whole study, and its
[BioImage Archive](https://www.ebi.ac.uk/bioimage-archive/) submission. It is a
design note and plan for this repository: the packaging of a study (part 2) is
implemented, as is every item of its [to-do list](#to-do).

## Part 1: the metadata flow

### Goal

Enter each piece of metadata once, and have every later step reuse it rather
than ask for it again: automate the ingestion and processing of all metadata,
up to a BioImage Archive submission of the package RO-Crate. The crate is
submitted as it is, not converted to another format first: it carries
everything [REMBI](https://doi.org/10.1038/s41592-021-01166-8) asks for, and the
archive derives its REMBI metadata from it.

- **One manual entry point**: currently FAME (SEEK). Whatever a person types goes
  in there; everything else is taken from the image files, from the workflow
  runs, or from FAME through its API. The entry point may later move (see
  [Future developments](#future-developments)); nothing downstream
  would change.
- **One persistent record**: the SEEK record is kept throughout the life of the
  data. Its data files point to the data once published: the BioImage Archive
  URL. A local location is not recorded: it means nothing outside the group.

A SEEK record's identifier is its URL, e.g.
`https://seek.famenl.org/investigations/22`; any SEEK instance works the same
way. The same URL serves the record as JSON with
`Accept: application/vnd.api+json`.

### The chicken-and-egg problem

Each record wants to refer to the others, but they come into existence at
different times, and a record cannot refer to one that does not exist yet. In an
automated pipeline, nobody types an identifier in later either. The way out is
to link to what already exists at each moment, and to add links only to
records that can still be edited. Planning the ISA records in SEEK first means
their URLs exist before any image does.

### The flow

| Step | Metadata | Source | Reused by |
|---|---|---|---|
| ① Planning | Investigation, study, assay, people, funding | FAME ISA records (MANUAL) | Package crate (REMBI *Study*) |
| ① Planning | Biosample, specimen, preparation | FAME samples / assay fields (MANUAL) | Package crate (REMBI *Biosample* / *Specimen*) |
| ① Planning | Licence, imaging method term | FAME investigation (licence: else its project's default) / assay (MANUAL) | Package crate |
| ② Conversion | Which FAME record the data belongs to | The record's URL given to the converter, or a JSON file in the source folder (see below) | OME-Zarr crate: the URL as its record, the file packaged in it |
| ② Conversion | Acquisition | Image files, at conversion | OME-Zarr crates (REMBI *Image acquisition*) |
| ②b Ingest (interim, optional) | Acquisition metadata | OME-Zarr crates | FAME, until SEEK reads ISA RO-Crates natively |
| ②c Processing | Processing, analysis | Workflow runs (tool, version, parameters, inputs and outputs) | Run crates (REMBI *Analysis*), and the crates of the stores a run writes |
| ③ Packaging | All of the above, for the data to submit | FAME (copied in) + OME-Zarr and run crates (nested) | Submission |
| ④ Submission | All of it, as it is | Package crate | BioImage Archive study `S-BIAD…`, its REMBI derived by the archive |
| ⑤ Back-link | Where the data is | BioImage Archive URL | FAME data files, created then |

All manual input is at ①; every step after it is automatic. The REMBI part in
brackets is where the archive finds it in the crate: nothing here converts the
crate to REMBI. ②b and ②c can run in either order, and repeat (a store can be
processed again); both finish before ③. ③ to ⑤ repeat for each new batch of
data.

![The metadata flow, from planning in FAME to the BioImage Archive](diagrams/metadata-flow.png)

### The FAME record of the data, at conversion

Which FAME record the data belongs to is best known at or before conversion, so
that each crate says so from the start. It is given in either or both of two
ways:

1. **Its URL**, given to the converter (an argument, or a field next to the
   licence in the converter's interface): the crate states it as the record the
   data is part of (`isPartOf`).
2. **A JSON file in the source folder** (`fame.json` or `seek.json`), which
   the converter, through this package, looks for: it is packaged in the crate
   as it is, about the crate's root. The crate does not read it, so it needs no
   fixed format; e.g. the record as FAME serves it (or `fmi record <url>
   <folder>`):
   ```bash
   curl -H "Accept: application/vnd.api+json" https://seek.famenl.org/assays/46 > fame.json
   ```

A run's crate does the same with the files next to its inputs. The file is
looked for in the folder of each input (and in an input that is a folder), not
in the folders above it: for tiles spread over subfolders, it goes in each of
them. Packaging stamps each crate with its assay's URL as well (see [Links](#links)).
The record is a pointer to where the metadata is, not a second place to enter
metadata.

### Reusing records

New data for an existing study reuses its records: at ① only what is new is
added (a new assay on an existing sample, new samples under an existing study),
and the new data is given the URL of its record. Every step finds records by
their URL; nothing is matched by searching.

New data means a new BioImage Archive submission:

- A package holds the new data; the package crate has the same investigation,
  study and assay URLs as the earlier ones.
- Each submission gets its own accession, and its FAME data files link to it.
  Data submitted earlier keeps its link. The new submission can list the earlier
  accessions (found in FAME) as related studies.

Searching SEEK (by sample ids or names) is only for data without a record URL,
e.g. collected before its records existed, and only to suggest matches for a
person to confirm.

### What links to what

- **OME-Zarr and run crates → SEEK.** Their root is `isPartOf` its SEEK record:
  written at conversion (or by the run) when the record's URL is given, and
  added at packaging. A record file next to the sources is packaged in the
  crate as it is.
- **Package crate → OME-Zarr and run crates.** Each assay `Dataset` has its
  stores and runs as parts, as nested crates, included as they are but for the
  `isPartOf` stamp. A store a run wrote is a part of the run's crate, not listed
  again in the package's.
- **Package crate → SEEK.** The investigation, each study and each assay have
  their SEEK record as `sameAs`, and the SEEK metadata REMBI asks for is copied
  in: the crate submitted carries all of it.
- **BioImage Archive → SEEK.** The submission links to the SEEK investigation,
  which exists before it.
- **SEEK → BioImage Archive.** After the accession is assigned, SEEK data files
  are created as links to the BioImage Archive study (no upload; `fmi
  link-submission`). SEEK records
  stay editable and its API takes a token, so this is automated.
- **SEEK ← OME-Zarr crates (②b, interim).** Until SEEK reads ISA RO-Crates
  natively (in development), `fmi ingest` reads a store's crate (and the
  store) and fills in the assay's empty acquisition fields through the API, as
  SEEK takes in BioImage Archive metadata now. The assay is the crate's
  `isPartOf`, else the one its packaged record file names, else given with
  `--record`.

### The metadata models

- **SEEK** holds the ISA structure. The standard SEEK model has no fields for
  acquisition settings (e.g. immersion medium), licence or imaging method; FAME
  adds them as extended metadata, in types named after REMBI and MIHCSME: a
  study's authors, licence, keywords, funding and publications; an assay's
  protocol, imaging (instrument, method as an FBbi term, parameters) and image
  dimensions. Packaging reads all but the image dimensions (which `fmi ingest`
  writes) from any record where they are there; only the investigation's
  licence (else its project's default) becomes the package's licence (see
  future developments for MIHCSME).
- **The OME-Zarr stores** hold the acquisition metadata twice over: the
  store's own attributes (axes, pixel sizes, channels), and an
  `acquisition-metadata.yaml` converted by
  [imaging-metadata-converter](https://github.com/NL-BioImaging/imaging-metadata-converter),
  which the store's crate links as conforming to that converter's LinkML imaging
  model (biomero-converter and fair-segmentation write it). The crate itself
  holds the instrument and acquisition time (`#acquisition`), the conversion
  or processing (`#derivation`), and how images were registered to each other
  (`#correlation`, or one action per step: REMBI's *Image correlation*).
- **Reading:** `fmi ingest` reads these crates with one reader, `reading.py`
  (`store_metadata`, `run_output_metadata`), which treats crate content as
  untrusted input; BIOMERO.shallower and BIOMERO.importer will use it too.
  It also reads a run's values back (`read_run_values`), to run the workflow
  again with them: `check_values` and `flat_values` check them against a
  Bilayers config and take them by name. The values of `secret` entries are
  never written to a crate. A tool's own types are left to it (in BIOMERO,
  biomero-schema's models).
- **The BioImage Archive** describes a study with REMBI, which it derives from
  the submitted crate. REMBI has no investigation layer: that exists only in
  SEEK and in the package crate.

The SEEK records of the current examples were filled in after their BioImage
Archive submission, so they do not show the order described here.

### Future developments

Possible developments outside this repository, which would change parts of the
plan. None of them is certain or scheduled; the plan does not depend on them.

1. **ISA metadata from the MIHCSME model.**
   [MIHCSME](https://doi.org/10.1038/s41597-023-02367-w) maps REMBI onto ISA,
   and is being developed to be the source of the ISA and REMBI metadata, e.g.
   through forms generated from it. Its metadata would then be ingested into
   FAME automatically, replacing manual entry at ① (the one manual entry point
   moves to the forms). Nothing after ① would change. Affects: the
   [to-do list](#to-do) gains an ingest from MIHCSME into FAME.
2. **Native ISA RO-Crate support in SEEK** (in development). SEEK would read
   the crates itself, and the interim ingest (②b, to-do 6) would no longer be
   needed.

### To check before relying on this

- How the BioImage Archive takes in an RO-Crate and derives REMBI from it
  (assumed here): its submission route, which properties it reads, and how it
  links related records and studies. The package crate should carry what it
  reads.
- Whether SEEK can import ISA-JSON or ISA RO-Crate, or only export them, and
  when its native ISA RO-Crate support is ready.
- Whether FAME offers a download of a record's JSON in its web interface.
- Whether the SEEK instance can snapshot an investigation with a DOI (FAIRDOMHub
  can), to link a fixed version rather than a record that keeps changing.

## Part 2: packaging a study as one RO-Crate

Status: **implemented** (steps 1–7 of its plan, and the [to-do list](#to-do)).
A package built from FAME's investigation 22 passes the RO-Crate validator's
(0.14) required checks for RO-Crate 1.3 (see [Checks](#checks)).

### What a package is

A package is the folder that is uploaded to the BioImage Archive: the images
and results of a study, with one RO-Crate describing all of it in ISA terms
(investigation, studies, assays), linked to the study's records in SEEK. It is
built last, when the SEEK records, the conversions and the runs already exist,
so it can link to all of them and nothing has to be known in advance.

### Reference information (checked 2026-12-10; ISA profile 2026-12-11)

| What | Latest | Source |
|---|---|---|
| RO-Crate | **1.3** (Recommendation, published 2026-06-22); RO-Crate 2 is community work without a published version | <https://www.researchobject.org/ro-crate/specification> |
| Process Run Crate / Workflow Run Crate | **0.6** | <https://w3id.org/ro/wfrun/process/>, <https://w3id.org/ro/wfrun/workflow/> |
| ISA RO-Crate profile | **0.1** (published 2026-11-25), permalink `https://w3id.org/arc/ro-crate/isa/0.1`, also the `@id` of its profile crate; extends RO-Crate 1.2 | <https://nfdi4plants.github.io/arc-ro-crate-profile/profiles/isa/> |
| `rocrate` (ro-crate-py) | **0.17.0**; its default RO-Crate version is 1.3. This package's tests pass with it | <https://pypi.org/project/rocrate/> |

The older ISA RO-Crate profile repository (`nfdi4plants/isa-ro-crate-profile`,
`1.0.0-draft.1`, no permalink) has been superseded by the ARC RO-Crate profiles
above; the RO-Crate validator (0.14) still checks against it (see
[Checks](#checks)). An ARC
exported by ARCtrl (DataPLANT) follows the same structure, but declares RO-Crate
1.2, no ISA `conformsTo` and no license, and its runs use Run Crate 0.5: it is
an example, not the reference. Where the profile and an example disagree or are
unclear, the latest RO-Crate specification on researchobject.org is followed.

What the ISA profile requires:

- **Investigation** = the root data entity (`./`), `additionalType`
  `Investigation`. MUST: `identifier`, `name`, `description`, `license`,
  `datePublished`. SHOULD: `creator`, `dateCreated`, `hasPart` (studies, or
  assays).
- **Study**: a `Dataset`, `additionalType` `Study`; its `@id` "Should be a
  subdirectory corresponding to this study". MUST: `identifier`, `name`.
  SHOULD: `hasPart` (assays or files), `description`, `creator`.
- **Assay**: a `Dataset`, `additionalType` `Assay`; `@id` as for a study.
  MUST: `identifier`. SHOULD: `name`, `description`, `hasPart` (files),
  `measurementMethod`, `measurementTechnique`.
- Processes are referenced from a study or assay with `mentions` (since
  2026-11-30; `about` is still allowed for backwards compatibility).
- Not covered by the profile: nested crates, links to external records.

What RO-Crate 1.3 says about nested crates ("Referencing other RO-Crates"): the
nested crate is a `Dataset` that "SHOULD have `conformsTo` pointing to the
generic RO-Crate profile using the fixed URI `https://w3id.org/ro/crate`", which
"MUST be version-less"; its `hasPart` "does not need to be listed". A nested
crate in the crate's folder is an attached crate with its own
`ro-crate-metadata.json`. Profiles are declared with `conformsTo` on the root
data entity, each with a contextual entity for the profile.

### Design

One entry point: `create_ro_crate()` gets an `investigation` argument. It still
makes a data-only crate or a Workflow Run Crate as now; with `investigation`, the
crate's root is also the ISA investigation.

```python
create_ro_crate("package", investigation={
    "identifier": "t1d-em", "name": "...", "description": "...",
    "url": "https://seek.famenl.org/investigations/22",          # optional: its SEEK record
    "studies": [{
        "identifier": "pancreas", "name": "...", "url": ".../studies/20",
        "assays": [{
            "identifier": "em-tiles", "name": "...", "url": ".../assays/46",
            "data": ["package/run-segmentation-1", "package/tile3.ome.zarr"],
        }],
    }],
}, license="https://creativecommons.org/licenses/by/4.0/")
```

#### Layout: flat, with nested crates

```
package/                          ← investigation crate (ISA)
├── run-segmentation-1/           ← a run's own crate (Workflow Run Crate), nested
│   └── tile1.ome.zarr/           ←   a store with its own crate, nested in the run's
├── run-segmentation-2/
└── tile3.ome.zarr/               ← a store directly, without a run (e.g. a conversion)
```

- No `studies/` or `assays/` folders are needed. A study or assay without a
  folder is a `Dataset` with a local id, `#study-<identifier>` /
  `#assay-<identifier>` (the last part of an identifier that is a URL, e.g.
  `#assay-46`; RO-Crate allows a `#` `Dataset` to describe a set of files; the
  profile's subdirectory is a SHOULD). Given a `path` (an existing folder in the
  crate), that folder is the study or assay. This reuses the existing groups of
  files: their files stay parts of the root, so they stay data entities.
- Study `hasPart` assays, assay `hasPart` its data, investigation `hasPart`
  studies (and assays given directly, without a study).
- Paths (`path`, and an assay's `data`) are relative to the crate's folder, or
  absolute; an assay's data not in the crate's folder is data outside it.
- **Single run, flat folder**: one call with both the workflow and
  `investigation` gives one crate whose root is the investigation and which
  holds `#run`; the assay holding the run's data (or a folder with it, e.g. the
  store whose `labels/` it wrote) `mentions` it. A tool has to pass the
  investigation when it runs for this; none does yet (fair-segmentation's run
  is packaged as one of several runs).
- **Single conversion**: `create_zarr_ro_crate(..., investigation=...)` makes
  the store's own crate the package, the store being the flat folder; an assay
  given no data `mentions` the store's `#acquisition`, `#derivation` and
  correlation steps.
- **Several runs**: each run keeps its own crate, written when it ran, in its
  own folder; the package crate is written over them. A run's folder is written
  in place, in the package folder: its input and the store's sources are
  referenced by a path relative to it, which moving it breaks. A run may write
  a store of its own (fair-segmentation writes the image and its labels, its
  crate holding the acquisition, the segmentation as its derivation, and the
  objects counted), nested in the run's crate.

#### Data in the package, and data outside it

Both are supported; data uploaded with the package is the main case.

- **In the package folder**: data entities. A folder with its own
  `ro-crate-metadata.json` (a run, or an OME-Zarr store) is a nested crate:
  `conformsTo` `https://w3id.org/ro/crate` (and its OME-NGFF version, for a
  store), described as a whole even where a run's result is a folder inside it
  (e.g. its `labels/`).
- **Outside it**: a `#` id with its `localPath` relative to the crate, or its URL
  when published (already implemented, see the README's "Files outside the
  crate" and "Data on the web").

#### Links

- **To SEEK**: the `url` of the investigation, a study or an assay is its
  `sameAs`. (The ISA profile has no property for this: its `url` is the path of
  a metadata file, its `identifier` the ISA identifier.)
- **Up from nested crates (`part_of`)**: a generic `part_of` option (a URL, a
  mapping of its `url` and optionally `name` and `description`, or a list of
  those) gives a crate's root an `isPartOf`. At conversion it is given the SEEK
  record's URL when that is known (passed to the converter); a record file in
  the source folder is packaged instead (see part 1). The packaging step, which
  knows both, stamps each nested crate of an assay, the one its data is or is
  in, and every crate nested in that one (e.g. the store in a run's folder),
  with `isPartOf` its SEEK assay URL, unless it has it already: the only change
  made to a nested crate (and its preview, written again). Each points to the
  SEEK record itself rather than to the crate around it: a store that travels
  alone (e.g. downloaded from the archive) then still says which study it
  belongs to, and the crate around it would not be there to point to. The
  nesting itself is recorded downwards, each crate listing the crates directly
  in it.
- **From SEEK**: `investigation_from_seek(url)` reads SEEK's JSON:API and
  returns the `investigation` mapping, with identifiers, names, descriptions,
  URLs and the study / assay tree, and (unless `details=False`) the metadata of
  to-do 4; a token reads private records too. Only each assay's `data` is left
  to add.

#### Profiles and versions

- RO-Crate **1.3** (from `rocrate`), with `rocrate>=0.17`.
- Root `conformsTo`: ISA profile `https://w3id.org/arc/ro-crate/isa/0.1` (with
  the Run Crate profiles when there is a run). The profile extends RO-Crate 1.2
  but does not require crates to declare 1.2; RO-Crate 1.3 changes nothing it
  relies on (its one notable change is the Bioschemas namespace of four workflow
  terms in RO-Crate's context; the ISA terms, e.g. `LabProcess`, are defined in
  the crate's own context, with the URIs the profile's example uses).
- License: the `license` argument, else the investigation's, else CC BY 4.0
  (the ISA profile's default is "ALL RIGHTS RESERVED BY THE AUTHORS"); a package
  should set it explicitly.

#### Checks

- A warning lists files in the package folder that the crate does not describe
  (e.g. a run's CSV or PNG outputs that were not passed as outputs), rather than
  adding them with a guessed role.
- The [RO-Crate validator](https://github.com/crs4/rocrate-validator) (0.14),
  run on a package of FAME's investigation 22: no required check fails for
  RO-Crate 1.3. What remains is recommended, and mostly not in FAME: a
  publisher, contact points, dates, emails and job titles. Its ISA profile is
  the superseded `1.0.0-draft.1` (built on RO-Crate 1.1, identified by its
  repository's URL), not the ARC ISA profile packages declare: it does not
  recognise them as ISA, and named (`-p isa-ro-crate`) it fails only its
  RO-Crate 1.1 version check. The ARC ISA profile has no validator yet.

### Plan

1. `part_of` option on `create_ro_crate` and `create_zarr_ro_crate`.
2. `investigation` argument: root as investigation, studies and assays as
   `Dataset`s (`#` ids or folder ids), `sameAs` to SEEK, ISA profile.
3. Nested crates: found from their `ro-crate-metadata.json`, described as
   wholes, stamped with `isPartOf`.
4. Warning for files not described.
5. `investigation_from_seek(url)`.
6. `rocrate>=0.17`; README section on packaging.
7. Tests: a package of two runs and one store (from a real segmentation output
   and a converted store), a single-run flat package, and data outside the
   package; checked with the RO-Crate validator.

### To do

Towards the goal in part 1: one manual entry point (FAME), and the package
crate submitted to the BioImage Archive as it is, carrying everything REMBI
asks for.

1. ~~**The SEEK record of the data at conversion**~~ (done): a record given
   as `part_of` is the root's `isPartOf`; a `fame.json` or `seek.json` file
   next to the inputs of a run's or a store's crate (not a package's) is
   packaged in it as it is, about its root.
2. ~~*Optional*: a command that writes that file from a record's URL~~ (done:
   `fmi record <url> <folder>`, which also checks the record exists).
3. *Outside this repository*: ~~a field for the record's URL in
   biomero-converter~~ (done: in each input's Metadata window, next to its
   licence, in its Settings tab, and `--isa_record`), passed as `part_of`.
   The other tools (muvis-align, fair-segmentation, containers built with
   bilayers-auto-container) package a `fame.json` next to their inputs without
   code changes, once they are built with this package 0.15 or later; a field
   to give the URL explicitly is added only where wanted.
4. ~~**Package crate copies in SEEK metadata**~~ (done):
   `investigation_from_seek` reads people, licence, keywords, funding,
   publications, and an assay's technology, protocol, imaging, organisms and
   samples, from SEEK's fields and FAME's extended metadata; the package carries
   them as the ISA RO-Crate profile describes.
5. ~~**Back-link after submission**~~ (done): `fmi link-submission <accession>
   <assay>...` creates the SEEK data file linking to the BioImage Archive study,
   as FAME links published data, attached to the assays; run again, it reuses
   it (found through the assays already linked to it). Earlier accessions keep
   their own data files.
6. ~~*Interim*: fill in SEEK fields from OME-Zarr crates~~ (done:
   `fmi ingest <store>`), until SEEK reads ISA RO-Crates natively (see future
   developments): the assay's empty acquisition fields only. Without an
   `isPartOf`, the assay is the one the store's packaged record file names.
7. ~~*Optional*: search SEEK to suggest a record~~ (done: `fmi suggest <seek>
   <query>`), for a person to confirm.
8. ~~**Stamp crates nested in nested crates**~~ (done): a store in a run's
   folder is part of its assay's record too, as is the store holding an assay's
   data (e.g. its `labels/`).

9. ~~**Running a run again from its values**~~ (done): `read_run_values` reads
   a run's `parameters.yaml` from its folder, crate or the file, with its
   config; `check_values`, `flat_values` and `nested_values` check them against
   a Bilayers config and convert between the nested and the by-name form;
   `secret` values (bilayers' new parameter type) stay out of the crate.
   bilayers-auto-container's `--params` takes a run's folder with them.
10. *Outside this repository*, checked 2026-12-19: BIOMERO needs none of
    this. It already records a run's values on its results (provenance map
    annotations, `wf_params_…`), and OMERO.biomero's *Rerun* / *Reuse
    settings* restores them from BIOMERO's own records, with the same checks
    for another workflow version (new, removed and no longer valid values;
    server-set folders left out). The one gap is bilayers' `secret`:
    biomero-schema's adapter maps types it does not know to `string`, so a
    secret would be a plain text field passed on the command line. BIOMERO
    should give it in the job's environment instead (as `<NAME>`) before a
    workflow with a secret is deployed.

The writes (5, 6) follow SEEK's API documentation and examples, and are tested
against a fake SEEK; they have not been run against FAME itself, to keep test
data out of it.

### Open points

- **BioImage Archive**: how it reads a submitted RO-Crate (see "To check" in
  part 1).

### RO-Crate 2

No RO-Crate 2 has been published: what changes in it is not known, so how much
work a move would be cannot be judged yet. This package is placed to follow it:

- The RO-Crate version is not set here but by `rocrate` (its default version, the
  context and the metadata descriptor's `conformsTo`): a `rocrate` release for
  RO-Crate 2 brings most of the move.
- The versions this package sets itself are constants: the Run Crate profiles
  (`RUN_CRATE_VERSION`) and the ISA profile (`ISA_PROFILE_VERSION`).
- Entities are made through `rocrate`, not written as JSON, so a change in
  serialisation stays in `rocrate`; the one exception is the `isPartOf` stamp
  on nested crates, which edits their JSON.

What would take work here is a change in meaning: e.g. in how data outside the
crate, nested crates or profiles are described, which this package does itself.
The tests check the crates' content, so they will show what a new version
changes.

## The diagram

[`diagrams/metadata-flow.mmd`](diagrams/metadata-flow.mmd) is its Mermaid
source, which GitHub also renders in a fenced `mermaid` code block. After
editing it, render the PNG again with a headless Edge or Chrome (no Node needed;
needs Pillow, and loads mermaid.js from a CDN):

```bash
python docs/diagrams/render_mermaid.py docs/diagrams/metadata-flow.mmd
```

The README's simpler overview, [`diagrams/overview.mmd`](diagrams/overview.mmd), shows what the package takes in
and writes, by the kind of metadata in this diagram's colours, without the archive. It is rendered the same way, in
a larger window (its icons are Font Awesome's, which the script loads too):

```bash
python docs/diagrams/render_mermaid.py docs/diagrams/overview.mmd --width 2600 --height 1400
```

The earlier version of the linking note, with its table and diagram, is in
[`archive/`](archive/linking-records.md).
