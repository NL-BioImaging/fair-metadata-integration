# FAIR metadata integration

How the metadata of one imaging study flows and links between its records: the
ISA records in [FAIRDOM SEEK](https://seek4science.org/) (e.g. the
[FAME](https://seek.famenl.org/) instance), the RO-Crate of each OME-Zarr
store, a package RO-Crate of the whole study, and its
[BioImage Archive](https://www.ebi.ac.uk/bioimage-archive/) submission. It is a
design note and plan for this repository: the packaging of a study (part 2) is
implemented; the [to-do list](#to-do) says what is not.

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
| ① Planning | Licence, imaging method term | FAME investigation / project (MANUAL) | Package crate |
| ② Conversion | Which FAME record the data belongs to | The record's URL given to the converter, or a JSON file in the source folder (see below) | OME-Zarr crate: the URL as its record, the file packaged in it |
| ② Conversion | Acquisition | Image files, at conversion | OME-Zarr crates (REMBI *Image acquisition*) |
| ②b Ingest (interim, optional) | Acquisition metadata | OME-Zarr crates | FAME, until SEEK reads ISA RO-Crates natively |
| ②c Processing | Processing, analysis | Workflow runs (tool, version, parameters) | Run crates (REMBI *Analysis*) |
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
   as it is, and linked from it as being about the data. It is not read, so it
   needs no fixed format; e.g. the record as FAME serves it:
   ```bash
   curl -H "Accept: application/vnd.api+json" https://seek.famenl.org/assays/46 > fame.json
   ```

A run's crate does the same with the files next to its inputs. With neither,
packaging adds the `isPartOf` later. The record is a pointer to where the
metadata is, not a second place to enter metadata.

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

- **OME-Zarr crate → SEEK.** Its root is `isPartOf` its SEEK record: written at
  conversion when the record's URL is given, otherwise added at packaging. A
  record file next to the sources is packaged in the crate as it is.
- **Package crate → OME-Zarr crates.** Each assay `Dataset` has its OME-Zarr
  stores as parts, as nested crates, included as they are.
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
  natively (in development), `fmi ingest` reads a store's crate and fills in
  the assay's empty acquisition fields through the API, as SEEK takes in
  BioImage Archive metadata now.

### The metadata models

- **SEEK** holds the ISA structure. The standard SEEK model has no fields for
  acquisition settings (e.g. immersion medium), licence or imaging method; FAME
  adds them as extended metadata, in types named after REMBI and MIHCSME: a
  study's authors, licence, keywords, funding and publications; an assay's
  protocol, imaging (instrument, method as an FBbi term, parameters) and image
  dimensions. Packaging reads them where they are there (see future
  developments for MIHCSME).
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
A package built from FAME's investigation 22 passes the RO-Crate validator
(0.14) for RO-Crate 1.3 and for the ISA RO-Crate profile, required checks,
except the one below (see [Checks](#checks)).

### What a package is

A package is the folder that is uploaded to the BioImage Archive: the images
and results of a study, with one RO-Crate describing all of it in ISA terms
(investigation, studies, assays), linked to the study's records in SEEK. It is
built last, when the SEEK records, the conversions and the runs already exist,
so it can link to all of them and nothing has to be known in advance.

### Reference information (checked 2026-12-10)

| What | Latest | Source |
|---|---|---|
| RO-Crate | **1.3** (Recommendation, published 2026-06-22); RO-Crate 2 is community work without a published version | <https://www.researchobject.org/ro-crate/specification> |
| Process Run Crate / Workflow Run Crate | **0.6** | <https://w3id.org/ro/wfrun/process/>, <https://w3id.org/ro/wfrun/workflow/> |
| ISA RO-Crate profile | **0.1**, permalink `https://w3id.org/arc/ro-crate/isa/0.1`; built on RO-Crate 1.2 | <https://nfdi4plants.github.io/arc-ro-crate-profile/profiles/isa/> |
| `rocrate` (ro-crate-py) | **0.17.0**; its default RO-Crate version is 1.3. This package's tests pass with it | <https://pypi.org/project/rocrate/> |

The older ISA RO-Crate profile repository (`nfdi4plants/isa-ro-crate-profile`,
`1.0.0-draft.1`) has been superseded by the ARC RO-Crate profiles above. An ARC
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
- Processes are referenced from a study or assay with `mentions`.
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
  `#assay-<identifier>` (RO-Crate allows a `#` `Dataset` to describe a set of
  files; the profile's subdirectory is a SHOULD). Where a matching folder does
  exist, its path is the id. This reuses the existing groups of files: their
  files stay parts of the root, so they stay data entities.
- Study `hasPart` assays, assay `hasPart` its data, investigation `hasPart`
  studies.
- **Single run, flat folder** (the common case, e.g. one segmentation): one
  call with both the workflow and `investigation` gives one crate whose root is
  the investigation and which holds `#run`; the assay holding the run's data
  (or a folder with it, e.g. the store whose `labels/` it wrote) `mentions` it.
- **Single conversion**: `create_zarr_ro_crate(..., investigation=...)` makes
  the store's own crate the package, the store being the flat folder; an assay
  given no data `mentions` the store's `#acquisition` and `#derivation`.
- **Several runs**: each run keeps its own crate, written when it ran, in its
  own folder; the package crate is written over them.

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
- **Up from nested crates (`part_of`)**: a generic `part_of` option (a URL, or a
  mapping of `url` and `name`) gives a crate's root an `isPartOf`. At
  conversion it is given the SEEK record's URL when that is known: passed to the
  converter, or found in a JSON file in the source folder (see the to-do list
  below, and part 1). Otherwise the packaging step, which
  knows both, stamps each nested crate of an assay with `isPartOf` its SEEK
  assay URL, the only change made to a nested crate. A store that travels alone
  (e.g. downloaded from the archive) then still says which study it belongs to.
- **From SEEK**: `investigation_from_seek(url)` reads SEEK's public JSON:API and
  returns the `investigation` mapping, with identifiers, names, descriptions,
  URLs and the study / assay tree; only each assay's `data` is left to add.

#### Profiles and versions

- RO-Crate **1.3** (from `rocrate`), with `rocrate>=0.17`.
- Root `conformsTo`: ISA profile `https://w3id.org/arc/ro-crate/isa/0.1` (with
  the Run Crate profiles when there is a run).
- License: as now, CC BY 4.0 by default (the ISA profile's default is "ALL RIGHTS
  RESERVED BY THE AUTHORS"); a package should set it explicitly.

#### Checks

- A warning lists files in the package folder that the crate does not describe
  (e.g. a run's CSV or PNG outputs that were not passed as outputs), rather than
  adding them with a guessed role.
- The [RO-Crate validator](https://github.com/crs4/rocrate-validator) (0.14),
  run on a package of FAME's investigation 22: no required check fails for
  RO-Crate 1.3. For the ISA RO-Crate profile, one fails: the profile is built on
  RO-Crate 1.1 and expects the crate to declare 1.1, not 1.3. What remains is
  recommended, and mostly not in FAME: a publisher, contact points, dates,
  emails and job titles. The validator does not recognise the package as ISA by
  itself (see open points); it was named (`-p isa-ro-crate`).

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
   licence, and `--isa_record`), passed as `part_of`. The other tools
   (muvis-align, fair-segmentation, bilayers containers) package a `fame.json`
   next to their inputs without changes; a field to give the URL explicitly is
   added only where wanted.
4. ~~**Package crate copies in SEEK metadata**~~ (done):
   `investigation_from_seek` reads people, licence, keywords, funding,
   publications, and an assay's technology, protocol, imaging, organisms and
   samples, from SEEK's fields and FAME's extended metadata; the package carries
   them as the ISA RO-Crate profile describes.
5. ~~**Back-link after submission**~~ (done): `fmi link-submission <accession>
   <assay>...` creates the SEEK data file linking to the BioImage Archive study,
   as FAME links published data, attached to the assays; run again, it reuses
   it. Earlier accessions keep their own data files.
6. ~~*Interim*: fill in SEEK fields from OME-Zarr crates~~ (done:
   `fmi ingest <store>`), until SEEK reads ISA RO-Crates natively (see future
   developments): the assay's empty acquisition fields only.
7. ~~*Optional*: search SEEK to suggest a record~~ (done: `fmi suggest <seek>
   <query>`), for a person to confirm.

The writes (5, 6) follow SEEK's API documentation and examples, and are tested
against a fake SEEK; they have not been run against FAME itself, to keep test
data out of it.

### Open points

- **ISA `conformsTo`**: `https://w3id.org/arc/ro-crate/isa/0.1` is inferred from
  the profile's permalink and its sibling profiles (e.g.
  `https://w3id.org/arc/ro-crate/administrative-core/0.1`); no page states the
  value to declare. The RO-Crate validator (0.14) knows the profile as
  `https://github.com/nfdi4plants/isa-ro-crate-profile` (built on RO-Crate 1.1)
  and does not recognise a package as ISA from the inferred value. To settle
  with the profile's authors before declaring another.
- **RO-Crate 1.3 with a profile built on 1.2**: 1.3 is a minor release on top of
  1.2; a tool that insists on 1.2 would object.
- **BioImage Archive**: how it reads a submitted RO-Crate (see "To check" in
  part 1).
- **fair-segmentation**: check whether its current runs pass every output (an
  earlier run left its measurements CSV and a PNG undescribed).

### RO-Crate 2

No RO-Crate 2 has been published: what changes in it is not known, so how much
work a move would be cannot be judged yet. This package is placed to follow it:

- The RO-Crate version is not set here but by `rocrate` (its default version, the
  context and the metadata descriptor's `conformsTo`): a `rocrate` release for
  RO-Crate 2 brings most of the move.
- The versions this package sets itself are constants: the Run Crate profiles
  (`RUN_CRATE_VERSION`), and the ISA profile once added.
- Entities are made through `rocrate`, not written as JSON, so a change in
  serialisation stays in `rocrate`.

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

The earlier version of the linking note, with its table and diagram, is in
[`archive/`](archive/linking-records.md).
