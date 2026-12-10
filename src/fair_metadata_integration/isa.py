"""A crate as an ISA investigation (ISA RO-Crate profile), the records it is part of, and its nested crates."""
import json
import os
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote, urlsplit

from rocrate.model import ContextEntity

# The ISA RO-Crate profile of the ARC RO-Crate profiles (built on RO-Crate 1.2)
ISA_PROFILE_VERSION = '0.1'
ISA_PROFILE = f'https://w3id.org/arc/ro-crate/isa/{ISA_PROFILE_VERSION}'
# The generic RO-Crate profile a nested crate conforms to: version-less, as RO-Crate 1.3 requires
RO_CRATE_PROFILE = 'https://w3id.org/ro/crate'
METADATA_FILE_NAME = 'ro-crate-metadata.json'
PREVIEW_FILE_NAME = 'ro-crate-preview.html'


def check_investigation(investigation):
    """Raise ValueError if the mapping *investigation* lacks what the ISA profile requires."""
    if not isinstance(investigation, Mapping) or not investigation.get('identifier'):
        raise ValueError("An investigation needs an 'identifier'")
    for study in investigation.get('studies') or ():
        if not isinstance(study, Mapping) or not study.get('identifier'):
            raise ValueError("A study needs an 'identifier'")
    for assay in all_assays(investigation):
        if not isinstance(assay, Mapping) or not assay.get('identifier'):
            raise ValueError("An assay needs an 'identifier'")


def all_assays(investigation):
    """The assays of an investigation: of its studies, and those given directly."""
    assays = list(investigation.get('assays') or ())
    for study in investigation.get('studies') or ():
        assays.extend(study.get('assays') or ())
    return assays


def add_investigation(crate, investigation, crate_path, add_data, run=None):
    """Make the crate's root the ISA investigation described by the mapping *investigation*, with its studies and
    assays; return the root.

    The investigation has an 'identifier', and optionally a 'name', 'description', 'url' (its record elsewhere,
    e.g. in SEEK), 'studies' and 'assays'. A study has an 'identifier', and optionally a 'name', 'description',
    'url', 'path' (its folder in the crate) and 'assays'; an assay the same, with 'data' in place of 'assays': the
    paths, groups or URLs of its data, added with *add_data* unless the crate already describes them. Without a
    'path', a study or assay is a Dataset with a local id, so the crate's folder can stay flat.

    An assay whose data the *run* used or made mentions the run. Each nested crate among an assay's data is part of
    the assay's record: its root gets isPartOf the assay's 'url', in its own metadata file (see
    :func:`stamp_part_of`).
    """
    check_investigation(investigation)
    root = crate.root_dataset
    root['additionalType'] = 'Investigation'
    root['identifier'] = str(investigation['identifier'])
    if investigation.get('url'):
        root['sameAs'] = add_record(crate, investigation['url'])
    root.append_to('conformsTo', crate.add(ContextEntity(crate, ISA_PROFILE, {
        '@type': ['CreativeWork', 'Profile'], 'name': 'ISA RO-Crate profile', 'version': ISA_PROFILE_VERSION})))
    for study in investigation.get('studies') or ():
        entity = add_isa_dataset(crate, study, 'Study', crate_path)
        root.append_to('hasPart', entity)
        for assay in study.get('assays') or ():
            entity.append_to('hasPart', add_assay(crate, assay, crate_path, add_data, run))
    for assay in investigation.get('assays') or ():
        root.append_to('hasPart', add_assay(crate, assay, crate_path, add_data, run))
    return root


def add_assay(crate, assay, crate_path, add_data, run=None):
    entity = add_isa_dataset(crate, assay, 'Assay', crate_path)
    data = [existing_entity(crate, item, crate_path) or add_data(item) for item in assay.get('data') or ()]
    for part in data:
        entity.append_to('hasPart', part)
    if run is not None:
        # the run used or made one of the assay's data, or something in one of its folders (e.g. a store's labels)
        used = [ref.id for key in ('object', 'result') for ref in as_list(run.get(key)) if hasattr(ref, 'id')]
        if any(used_id == part.id or (part.id.endswith('/') and used_id.startswith(part.id))
               for used_id in used for part in data):
            entity.append_to('mentions', run)
    if assay.get('url'):
        for part in data:
            folder = local_folder(part)
            if folder is not None and is_nested_crate(folder) and Path(folder).resolve() != Path(crate_path).resolve():
                stamp_part_of(folder, assay['url'], assay.get('name'))
    return entity


def add_isa_dataset(crate, item, kind, crate_path):
    """A study or assay: a Dataset, its folder in the crate when it has a 'path', else with a local id."""
    identifier = str(item['identifier'])
    properties = {'@type': 'Dataset', 'additionalType': kind, 'identifier': identifier,
                  'name': str(item.get('name') or identifier)}
    if item.get('description'):
        properties['description'] = str(item['description'])
    if item.get('path'):
        folder = Path(crate_path) / item['path'] if not os.path.isabs(item['path']) else Path(item['path'])
        if not folder.is_dir():
            raise ValueError(f'The folder of {kind.lower()} {identifier} is not there: {folder}')
        relative = folder.resolve().relative_to(Path(crate_path).resolve()).as_posix()
        entity = crate.add_dataset(source=str(folder), dest_path=relative, properties=properties)
    else:
        entity = crate.add(ContextEntity(crate, f'#{kind.lower()}-{local_name(identifier)}', properties))
    if item.get('url'):
        entity['sameAs'] = add_record(crate, item['url'])
    return entity


def local_name(identifier):
    """A short, URI-safe name for a local id: the last part of an identifier that is a URL."""
    parts = urlsplit(identifier)
    if parts.scheme and parts.netloc:
        identifier = parts.path.rstrip('/').rsplit('/', 1)[-1] or parts.netloc
    return quote(identifier, safe='')


def add_record(crate, record):
    """A record elsewhere (e.g. in SEEK), from its URL or a mapping of its 'url', and optionally 'name' and
    'description', as a contextual entity."""
    if not isinstance(record, Mapping):
        record = {'url': record}
    if not record.get('url'):
        raise ValueError("A record needs a 'url'")
    url = str(record['url'])
    existing = crate.get(url)
    if existing is not None:
        return existing
    properties = {'@type': 'CreativeWork', 'name': str(record.get('name') or url)}
    if record.get('description'):
        properties['description'] = str(record['description'])
    return crate.add(ContextEntity(crate, url, properties))


def add_part_of(crate, part_of):
    """Give the crate's root isPartOf the records *part_of*: a URL, a mapping of its 'url' and optionally 'name'
    and 'description', or a list of those."""
    for record in part_of if isinstance(part_of, (list, tuple)) else [part_of]:
        crate.root_dataset.append_to('isPartOf', add_record(crate, record))


def existing_entity(crate, item, crate_path):
    """The entity the crate already has for the path *item* in it (e.g. a run's output), or None."""
    if isinstance(item, Mapping) or not isinstance(item, (str, os.PathLike)):
        return None
    path = Path(crate_path) / item if not os.path.isabs(item) else Path(item)
    try:
        relative = path.resolve().relative_to(Path(crate_path).resolve()).as_posix()
    except ValueError:
        return None
    return crate.get(relative + ('/' if path.is_dir() else ''))


def local_folder(entity):
    """The local folder an entity was made from, or None."""
    source = getattr(entity, 'source', None)
    return source if source is not None and os.path.isdir(source) else None


def is_nested_crate(folder):
    """Whether the folder is an RO-Crate of its own: it has an ro-crate-metadata.json."""
    return os.path.isfile(os.path.join(folder, METADATA_FILE_NAME))


def nested_crate_folder(path, crate_path):
    """The nearest folder between *crate_path* (excluded) and *path* (included) that is a nested crate, or None."""
    path, root = Path(path).resolve(), Path(crate_path).resolve()
    for folder in [path, *path.parents]:
        if folder == root or not folder.is_relative_to(root):
            return None
        if folder.is_dir() and is_nested_crate(folder):
            return folder
    return None


def stamp_part_of(crate_folder, url, name=None):
    """Make the crate in *crate_folder* part of the record at *url*: its root gets isPartOf the record, in its
    ro-crate-metadata.json, and its preview (if any) is written again. Nothing else of it changes."""
    metadata_path = os.path.join(crate_folder, METADATA_FILE_NAME)
    with open(metadata_path, encoding='utf-8') as file:
        metadata = json.load(file)
    graph = metadata['@graph']
    descriptor = next(entity for entity in graph if entity.get('@id') == METADATA_FILE_NAME)
    root_id = descriptor['about']['@id']
    root = next(entity for entity in graph if entity.get('@id') == root_id)
    if url in {ref.get('@id') for ref in as_list(root.get('isPartOf')) if isinstance(ref, Mapping)}:
        return
    root['isPartOf'] = as_list(root.get('isPartOf')) + [{'@id': url}]
    if len(root['isPartOf']) == 1:
        root['isPartOf'] = root['isPartOf'][0]
    if not any(entity.get('@id') == url for entity in graph):
        graph.append({'@id': url, '@type': 'CreativeWork', 'name': name or url})
    with open(metadata_path, 'w', encoding='utf-8') as file:
        json.dump(metadata, file, indent=4, ensure_ascii=False)
    if os.path.isfile(os.path.join(crate_folder, PREVIEW_FILE_NAME)):
        write_preview(crate_folder)


def write_preview(crate_folder):
    """Write the preview of the crate in *crate_folder* again, from its ro-crate-metadata.json."""
    from rocrate.rocrate import ROCrate

    from .preview import CratePreview
    crate = ROCrate(crate_folder)
    preview = crate.add(CratePreview(crate, properties={
        'name': 'Preview of the crate', 'description': 'Its entities and their properties, as a web page'}))
    preview.write(crate_folder)


def as_list(value):
    return value if isinstance(value, list) else [] if value is None else [value]
