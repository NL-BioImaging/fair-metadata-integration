"""A crate as an ISA investigation (ISA RO-Crate profile), the records it is part of, and its nested crates."""
import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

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
    e.g. in SEEK), 'studies' and 'assays', and the metadata :func:`add_details` describes. A study has an 'identifier', and optionally a 'name', 'description',
    'url', 'path' (its folder in the crate) and 'assays'; an assay the same, with 'data' in place of 'assays': the
    paths, groups or URLs of its data, added with *add_data* unless the crate already describes them. Without a
    'path', a study or assay is a Dataset with a local id, so the crate's folder can stay flat.

    An assay whose data the *run* used or made mentions the run. Each nested crate among an assay's data (or holding
    it), and every crate nested in that one, is part of the assay's record: its root gets isPartOf the assay's 'url',
    in its own metadata file (see :func:`stamp_part_of`).
    """
    check_investigation(investigation)
    root = crate.root_dataset
    root['additionalType'] = 'Investigation'
    root['identifier'] = str(investigation['identifier'])
    if investigation.get('url'):
        root['sameAs'] = add_record(crate, investigation['url'])
    details = {key: value for key, value in investigation.items() if key != 'license'}
    if not details.get('creators'):
        # who made its studies
        details['creators'] = [person for study in investigation.get('studies') or ()
                               for person in study.get('creators') or ()]
    add_details(crate, root, details, 'investigation')
    if root.get('creator'):
        # RO-Crate's word for who made the crate's content
        root['author'] = root['creator']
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
            folder = part_crate_folder(part, crate_path)
            if folder is not None:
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
    add_details(crate, entity, item, local_name(identifier))
    return entity


def add_details(crate, entity, item, name):
    """Give the investigation, study or assay *entity* the metadata in its mapping *item* (e.g. from SEEK, see
    :func:`~fair_metadata_integration.seek.record_details`), where given, as the ISA RO-Crate profile describes it;
    *name* makes its local ids unique.

    - 'creators': people, as mappings of their 'name', and optionally 'given_name', 'family_name', 'orcid' and
      'affiliation': its creators.
    - 'license': its license, a URL or a mapping of its 'url' and optionally 'name'.
    - 'keywords': a list of words.
    - 'funding': mappings of an 'agency' and optionally a 'grant' (its id): Grants.
    - 'publications': mappings of a 'title', and optionally 'authors', 'doi', 'pubmed' and 'year':
      ScholarlyArticles; cited when they have a DOI or PubMed id, else mentioned.
    - 'technology': a mapping of a 'name' and optionally 'url' (e.g. SEEK's technology type): its
      measurementMethod.
    - 'imaging': a mapping of the 'method' and 'method_id' (e.g. FBbi_00000380), its measurementTechnique, and of
      the 'instrument' and 'parameters'.
    - 'protocol' (how the samples were prepared, as text), 'imaging', 'samples' (mappings of a 'url', 'name' and
      'properties') and 'organisms' (mappings of a 'name' and optionally 'url'): a LabProcess it mentions (as the
      profile prefers to about), that executes the preparation and imaging LabProtocols on the samples, the
      organisms being a characteristic of each (or, without samples, of a source).
    """
    from .metadata_integration import add_license_entity
    for person in item.get('creators') or ():
        entity.append_to('creator', add_person(crate, person))
    if item.get('license'):
        entity['license'] = add_license_entity(crate, item['license'])
    if item.get('keywords'):
        entity['keywords'] = ', '.join(str(keyword) for keyword in item['keywords'])
    for grant in item.get('funding') or ():
        entity.append_to('funding', add_grant(crate, grant))
    for publication in item.get('publications') or ():
        article = add_publication(crate, publication)
        # RO-Crate cites by absolute URI only
        entity.append_to('citation' if not article.id.startswith('#') else 'mentions', article)
    technology = item.get('technology') or {}
    if technology.get('name'):
        entity['measurementMethod'] = add_term(crate, technology['name'], technology.get('url'))
    imaging = item.get('imaging') or {}
    if imaging.get('method'):
        entity['measurementTechnique'] = add_term(crate, imaging['method'], imaging.get('method_id'))
    protocols = []
    if item.get('protocol'):
        protocols.append(crate.add(ContextEntity(crate, f'#protocol-{name}', {
            '@type': 'LabProtocol', 'name': 'Sample preparation', 'description': str(item['protocol'])})))
    if imaging.get('instrument') or imaging.get('parameters'):
        properties = {'@type': 'LabProtocol', 'name': 'Imaging'}
        if imaging.get('instrument'):
            properties['labEquipment'] = str(imaging['instrument'])
        if imaging.get('parameters'):
            properties['description'] = str(imaging['parameters'])
        protocols.append(crate.add(ContextEntity(crate, f'#imaging-{name}', properties)))
    organisms = list(item.get('organisms') or ())
    samples = [add_sample(crate, sample, organisms) for sample in item.get('samples') or ()]
    if not samples:
        samples = [add_sample(crate, {'name': organism['name']}, [organism], source=True) for organism in organisms]
    if protocols or samples:
        process = crate.add(ContextEntity(crate, f'#process-{name}', {
            '@type': 'LabProcess', 'name': str(item.get('name') or name)}))
        for sample in samples:
            process.append_to('object', sample)
        for protocol in protocols:
            process.append_to('executesLabProtocol', protocol)
        entity.append_to('mentions', process)


def add_person(crate, person):
    """A Person, by their ORCID where given."""
    identifier = person.get('orcid') or f'#person-{quote(str(person["name"]), safe="")}'
    existing = crate.get(identifier)
    if existing is not None:
        return existing
    properties = {'@type': 'Person', 'name': str(person['name'])}
    if person.get('orcid'):
        properties['identifier'] = str(person['orcid'])
    for key, term in (('given_name', 'givenName'), ('family_name', 'familyName')):
        if person.get(key):
            properties[term] = str(person[key])
    if person.get('affiliation'):
        properties['affiliation'] = add_organization(crate, person['affiliation'])
    return crate.add(ContextEntity(crate, identifier, properties))


def add_organization(crate, name):
    identifier = f'#organization-{quote(str(name), safe="")}'
    return crate.get(identifier) or crate.add(ContextEntity(crate, identifier, {
        '@type': 'Organization', 'name': str(name)}))


def add_grant(crate, grant):
    """A Grant, and the Organization funding it."""
    identifier = f'#grant-{quote(str(grant.get("grant") or grant["agency"]), safe="")}'
    existing = crate.get(identifier)
    if existing is not None:
        return existing
    properties = {'@type': 'Grant', 'name': str(grant.get('grant') or grant['agency'])}
    if grant.get('grant'):
        properties['identifier'] = str(grant['grant'])
    entity = crate.add(ContextEntity(crate, identifier, properties))
    if grant.get('agency'):
        entity['funder'] = add_organization(crate, grant['agency'])
    return entity


def add_publication(crate, publication):
    """A ScholarlyArticle, by its DOI or PubMed id where given."""
    doi, pubmed = str(publication.get('doi') or ''), str(publication.get('pubmed') or '')
    identifier = (doi if doi.startswith('http') else f'https://doi.org/{doi}') if doi else \
        f'https://pubmed.ncbi.nlm.nih.gov/{pubmed}/' if pubmed else \
        f'#publication-{quote(str(publication["title"]), safe="")}'
    existing = crate.get(identifier)
    if existing is not None:
        return existing
    properties = {'@type': 'ScholarlyArticle', 'name': str(publication['title']),
                  'headline': str(publication['title']), 'identifier': identifier}
    if publication.get('authors'):
        properties['creditText'] = str(publication['authors'])
    if publication.get('year'):
        properties['datePublished'] = str(publication['year'])
    return crate.add(ContextEntity(crate, identifier, properties))


def add_term(crate, name, term_id=None):
    """A DefinedTerm, e.g. an imaging method; by its OBO URL when *term_id* (e.g. FBbi_00000380) is given."""
    term_id = str(term_id or '')
    identifier = term_id if term_id.startswith('http') else \
        f'http://purl.obolibrary.org/obo/{term_id.replace(":", "_")}' if term_id else \
        f'#term-{quote(str(name), safe="")}'
    properties = {'@type': 'DefinedTerm', 'name': str(name)}
    if term_id and not term_id.startswith('http'):
        properties['termCode'] = term_id.replace('_', ':', 1)
    elif term_id:
        # the term's code, from its URL (e.g. ...JERMOntology#Microscopy)
        properties['termCode'] = re.split('[#/]', term_id.rstrip('/'))[-1]
    return crate.get(identifier) or crate.add(ContextEntity(crate, identifier, properties))


def add_sample(crate, sample, organisms=(), source=False):
    """A Sample (Bioschemas), by its record's URL, with its properties and *organisms* (mappings of a 'name' and
    optionally 'url') as PropertyValues; with *source*, a source (e.g. the organism sampled)."""
    identifier = sample.get('url') or f'#{"source" if source else "sample"}-{quote(str(sample["name"]), safe="")}'
    existing = crate.get(identifier)
    if existing is not None:
        return existing
    properties = {'@type': 'Sample', 'name': str(sample['name'])}
    if source:
        properties['additionalType'] = 'Source'
    entity = crate.add(ContextEntity(crate, identifier, properties))
    values = [(str(key), {'value': str(value)}) for key, value in (sample.get('properties') or {}).items()]
    values += [('Organism', {'value': str(organism['name']), **({'valueReference': str(organism['url'])}
                                                               if organism.get('url') else {})})
               for organism in organisms]
    for index, (key, value) in enumerate(values):
        entity.append_to('additionalProperty', crate.add(ContextEntity(
            crate, f'{identifier}#property-{index + 1}' if not identifier.startswith('#')
            else f'{identifier}-property-{index + 1}', {'@type': 'PropertyValue', 'name': key, **value})))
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


def local_source(entity):
    """The local file or folder an entity was made from, or None."""
    source = getattr(entity, 'source', None)
    return source if source is not None and os.path.exists(source) else None


def part_crate_folder(part, crate_path):
    """The folder of the crate an assay's data entity *part* is, or is in, other than the crate at *crate_path*;
    or None. In the crate's folder that is the nearest nested crate holding it (e.g. the store whose labels are the
    assay's data); outside it (data not in the package), only a folder that is a crate itself."""
    source = local_source(part)
    if source is None:
        return None
    if Path(source).resolve().is_relative_to(Path(crate_path).resolve()):
        return nested_crate_folder(source, crate_path)
    return source if os.path.isdir(source) and is_nested_crate(source) else None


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
    """Make the crate in *crate_folder*, and every crate nested in it, part of the record at *url*: the root of each
    gets isPartOf the record, in its ro-crate-metadata.json, and its preview (if any) is written again. Nothing else
    of them changes. A nested crate is one the crate describes as a folder of its own with an
    ro-crate-metadata.json (e.g. the OME-Zarr store a run wrote), and so on down: each points to the record itself,
    as it may later be used without the crates around it."""
    done = set()
    pending = [Path(crate_folder).resolve()]
    while pending:
        folder = pending.pop(0)
        if folder in done:
            continue
        done.add(folder)
        pending.extend(stamp_crate(folder, url, name))


def stamp_crate(crate_folder, url, name=None):
    """Give the root of the crate in *crate_folder* isPartOf the record at *url* (unless it has it), writing its
    preview again if it has one; return the folders of the crates nested in it."""
    metadata_path = os.path.join(crate_folder, METADATA_FILE_NAME)
    with open(metadata_path, encoding='utf-8') as file:
        metadata = json.load(file)
    graph = metadata['@graph']
    descriptor = next(entity for entity in graph if entity.get('@id') == METADATA_FILE_NAME)
    root_id = descriptor['about']['@id']
    root = next(entity for entity in graph if entity.get('@id') == root_id)
    nested = nested_crate_folders(crate_folder, graph, root_id)
    if url in {ref.get('@id') for ref in as_list(root.get('isPartOf')) if isinstance(ref, Mapping)}:
        return nested
    root['isPartOf'] = as_list(root.get('isPartOf')) + [{'@id': url}]
    if len(root['isPartOf']) == 1:
        root['isPartOf'] = root['isPartOf'][0]
    if not any(entity.get('@id') == url for entity in graph):
        graph.append({'@id': url, '@type': 'CreativeWork', 'name': name or url})
    with open(metadata_path, 'w', encoding='utf-8') as file:
        json.dump(metadata, file, indent=4, ensure_ascii=False)
    if os.path.isfile(os.path.join(crate_folder, PREVIEW_FILE_NAME)):
        write_preview(crate_folder)
    return nested


def nested_crate_folders(crate_folder, graph, root_id='./'):
    """The folders of the crates nested in the crate in *crate_folder*, from its *graph*: the folders it describes
    (by a relative id) that have an ro-crate-metadata.json of their own. Only what the crate describes is looked at,
    not every folder in it (an OME-Zarr store has many)."""
    base = Path(crate_folder).resolve()
    folders = []
    for entity in graph:
        identifier = entity.get('@id') or ''
        if (identifier in (root_id, METADATA_FILE_NAME) or identifier.startswith('#')
                or urlsplit(identifier).scheme):
            continue
        folder = (base / unquote(identifier)).resolve()
        if folder != base and folder.is_relative_to(base) and folder.is_dir() and is_nested_crate(folder):
            if folder not in folders:
                folders.append(folder)
    return folders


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
