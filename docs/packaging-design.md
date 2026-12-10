# Packaging a study as one RO-Crate: design and plan

Status: **implemented** (steps 1–7 below; the RO-Crate validator has not been run). See
[Linking SEEK, RO-Crates and the BioImage Archive](linking-records.md) for why
the records link the way they do.

## Goal

A package is the folder that is uploaded to the BioImage Archive: the images
and results of a study, with one RO-Crate describing all of it in ISA terms
(investigation, studies, assays), linked to the study's records in SEEK. It is
built last, when the SEEK records, the conversions and the runs already exist,
so it can link to all of them and nothing has to be known in advance.

## Reference information (checked 2026-12-10)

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

## Design

One entry point: `create_ro_crate()` gets an `investigation` argument. It still
makes a data-only crate or a Workflow Run Crate as now; with `investigation`, the
crate's root is also the ISA investigation.

```python
create_ro_crate("package", investigation={
    "identifier": "t1d-em", "name": "...", "description": "...",
    "url": "https://seek.example.org/investigations/22",          # optional: its SEEK record
    "studies": [{
        "identifier": "pancreas", "name": "...", "url": ".../studies/20",
        "assays": [{
            "identifier": "em-tiles", "name": "...", "url": ".../assays/46",
            "data": ["package/run-segmentation-1", "package/tile3.ome.zarr"],
        }],
    }],
}, license="https://creativecommons.org/licenses/by/4.0/")
```

### Layout: flat, with nested crates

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

### Data in the package, and data outside it

Both are supported; data uploaded with the package is the main case.

- **In the package folder**: data entities. A folder with its own
  `ro-crate-metadata.json` (a run, or an OME-Zarr store) is a nested crate:
  `conformsTo` `https://w3id.org/ro/crate` (and its OME-NGFF version, for a
  store), described as a whole even where a run's result is a folder inside it
  (e.g. its `labels/`).
- **Outside it**: a `#` id with its `localPath` relative to the crate, or its URL
  when published (already implemented, see the README's "Files outside the
  crate" and "Data on the web").

### Links

- **To SEEK**: the `url` of the investigation, a study or an assay is its
  `sameAs`. (The ISA profile has no property for this: its `url` is the path of
  a metadata file, its `identifier` the ISA identifier.)
- **Up from nested crates (`part_of`)**: a generic `part_of` option (a URL, or a
  mapping of `url` and `name`) gives a crate's root an `isPartOf`. The converter
  does not use it: at conversion, nobody knows the assay. The packaging step
  does: it knows both, and stamps each nested crate of an assay with
  `isPartOf` its SEEK assay URL, the only change made to a nested crate. A store
  that travels alone (e.g. downloaded from the archive) then still says which
  study it belongs to.
- **From SEEK**: `investigation_from_seek(url)` reads SEEK's public JSON:API and
  returns the `investigation` mapping, with identifiers, names, descriptions,
  URLs and the study / assay tree; only each assay's `data` is left to add.

### Profiles and versions

- RO-Crate **1.3** (from `rocrate`), with `rocrate>=0.17`.
- Root `conformsTo`: ISA profile `https://w3id.org/arc/ro-crate/isa/0.1` (with
  the Run Crate profiles when there is a run).
- License: as now, CC BY 4.0 by default (the ISA profile's default is "ALL RIGHTS
  RESERVED BY THE AUTHORS"); a package should set it explicitly.

### Checks

- A warning lists files in the package folder that the crate does not describe
  (e.g. a run's CSV or PNG outputs that were not passed as outputs), rather than
  adding them with a guessed role.

## Plan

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

## Open points

- **ISA `conformsTo`**: `https://w3id.org/arc/ro-crate/isa/0.1` is inferred from
  the profile's permalink and its sibling profiles (e.g.
  `https://w3id.org/arc/ro-crate/administrative-core/0.1`); no page states the
  value to declare. To confirm from a crate that declares it.
- **RO-Crate 1.3 with a profile built on 1.2**: 1.3 is a minor release on top of
  1.2; a tool that insists on 1.2 would object.
- **BioImage Archive**: its current submission format for links to related
  records, and whether it reads RO-Crates as more than files.
- **fair-segmentation**: check whether its current runs pass every output (an
  earlier run left its measurements CSV and a PNG undescribed).

## RO-Crate 2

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
