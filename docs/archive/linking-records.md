# Linking SEEK, RO-Crates and the BioImage Archive

> **Archived** (2026-12-10 version). Superseded by [FAIR metadata integration](../fair-metadata-integration.md); kept for its original table and diagram.

How the records of one imaging study link to each other: the ISA records in
[FAIRDOM SEEK](https://seek4science.org/), the RO-Crate of each OME-Zarr
store, a package RO-Crate of the whole study, and its
[BioImage Archive](https://www.ebi.ac.uk/bioimage-archive/) submission. It is a
design note for packaging work in this repository, not a description of what is
implemented; the [packaging design](../fair-metadata-integration.md) is the plan.

## The chicken-and-egg problem

Each record wants to refer to the others, but they come into existence at
different times, and a record cannot refer to one that does not exist yet. In an
automated pipeline, nobody types an identifier in later either. The way out is
to link to what already exists at each moment, and to add links only to
records that can still be edited.

## What exists when

| Moment | What is created | Identifier available | Can link to |
|---|---|---|---|
| ① Planning | SEEK investigation / study / assay (ISA) | SEEK URL, e.g. `https://seek.example.org/assays/46` | Nothing yet |
| ② Acquisition and conversion | OME-Zarr store, with its own RO-Crate (sources, acquisition, conversion, acquisition metadata) | Local ids only | Its source images: a `#` id with a relative `localPath`, or their URL when published |
| ③ Packaging | Package RO-Crate: root dataset = investigation, studies and assays as `Dataset`s, each assay holding its OME-Zarr stores as nested crates | — | Down to the OME-Zarr crates; out to the SEEK records |
| ④ Submission | BioImage Archive study, with the package crate as what is submitted | Accession `S-BIAD…`, assigned at submission (also before public release) | The package crate, and the SEEK investigation |
| ⑤ Back-link | The SEEK records get the BioImage Archive accession | — | The BioImage Archive study |

SEEK comes first, as the ISA structure is planned there before any image exists.
The BioImage Archive comes last, as the public archive. The package crate is
built in between, when both the SEEK records and the OME-Zarr crates exist,
so it can link to everything before it.

## What links to what

![How SEEK, the RO-Crates and the BioImage Archive link](ro-crate-links.png)

- **Package crate → OME-Zarr crates.** Each assay `Dataset` has its OME-Zarr
  stores as parts, as nested crates. The OME-Zarr crates are included as they
  are: written at conversion, they need no knowledge of SEEK or of the package.
- **Package crate → SEEK.** The investigation, each study and each assay have
  their SEEK record as `sameAs` / `identifier`. These can be filled in from
  SEEK's JSON:API, which serves public records without a login
  (`curl -H "Accept: application/vnd.api+json" https://<seek>/investigations/22`).
- **BioImage Archive → SEEK.** The submission links to the SEEK investigation,
  whose URL already exists when it is submitted.
- **SEEK → BioImage Archive.** Added after the accession is assigned: SEEK
  records stay editable, and the API takes a token, so this can be automated. A
  SEEK data file can be a link to remote content (the BioImage Archive study),
  without uploading anything.

Finding the SEEK records of a BioImage Archive submission is then a lookup, not
a matching problem: follow the study's link to the SEEK investigation, or
search SEEK for the `S-BIAD` accession. Without those links one would be left
matching on shared metadata (sample ids, file names, checksums), which is
fragile.

## Consequences for this package

- **Data outside a crate.** An OME-Zarr crate written at conversion knows its
  source images only by where they are. A source that is not in the crate has a
  local `#` id and its `localPath` relative to the crate; a published source
  has its URL as its id. See "Files outside the crate" and "Data on the web" in
  the [README](../../README.md).
- **`part_of` at packaging, not at conversion.** A link from an OME-Zarr crate
  up to its SEEK assay would need the assay's URL at conversion time, which an
  automated pipeline does not have, so the converter does not write one. The
  packaging step knows both, and stamps each nested crate with `isPartOf` its
  SEEK assay; the package crate itself links down to the nested crates.
- **Packaging is the missing piece**: `create_ro_crate()` with an
  `investigation`, following the ISA RO-Crate profile (which DataPLANT's ARC
  uses for the same structure) on RO-Crate 1.3. See the
  [packaging design](../fair-metadata-integration.md).

## To check before relying on this

- The BioImage Archive's current submission format for links to related
  records, and whether it treats RO-Crates as more than plain files.
- See also the open points of the [packaging design](../fair-metadata-integration.md).
- Whether the SEEK instance can snapshot an investigation with a DOI (FAIRDOMHub
  can), to link a fixed version rather than a record that keeps changing.

## The diagram

[`ro-crate-links.mmd`](ro-crate-links.mmd) is its Mermaid
source, which GitHub also renders in a fenced `mermaid` code block. After
editing it, render the PNG again with a headless Edge or Chrome (no Node needed;
needs Pillow, and loads mermaid.js from a CDN):

```bash
python docs/diagrams/render_mermaid.py docs/archive/ro-crate-links.mmd
```
