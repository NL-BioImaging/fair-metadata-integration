"""Records in FAIRDOM SEEK (e.g. the FAME instance), through SEEK's JSON:API: an ISA investigation with the metadata
entered in it, the record a source's data belongs to (from a file next to the data), and what is written back to
SEEK: a record file, suggested records, acquisition metadata from a store's crate, and the link to a BioImage Archive
submission."""
import json
import os
import re
import warnings
from collections.abc import Mapping
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

from .licenses import COMMON_LICENSES

JSON_API = 'application/vnd.api+json'
# a BioImage Archive study, by its accession (e.g. S-BIAD217), as FAME links it
BIA_STUDY_URL = 'https://www.ebi.ac.uk/biostudies/BioImages/studies/{accession}'
# SEEK names licenses by their SPDX id (e.g. CC-BY-4.0): the common ones' URLs by it
SPDX_LICENSES = {common['name'].replace(' ', '-'): common for common in COMMON_LICENSES}
# the file next to the source data that names the SEEK record the data belongs to, e.g. from the FAME instance
RECORD_FILE_NAMES = ('fame.json', 'seek.json')


def investigation_from_seek(url, token=None, timeout=30, details=True):
    """The investigation at *url* in SEEK (e.g. https://seek.example.org/investigations/22), with its studies and
    their assays, as the mapping :func:`~fair_metadata_integration.create_ro_crate` takes as its *investigation*.

    Each record's URL is its 'identifier' and 'url', its title its 'name', its description its 'description'.
    With *details*, the metadata entered in SEEK is read too, where it is there (see :func:`record_details`): people,
    license, keywords, funding and publications; an assay's protocol, imaging, organisms and samples. Only each
    assay's 'data' is left to add: which files and folders of the crate it holds. Public records need no *token*;
    with a SEEK API token, private records the token can read are read too.
    """
    parts = urlsplit(url)
    base = f'{parts.scheme}://{parts.netloc}'
    cache = {}

    def read(record_link):
        if record_link not in cache:
            cache[record_link] = read_record(record_link, token, timeout)
        return cache[record_link]

    def mapping(record):
        result = record_mapping(base, record)
        if details:
            result.update(record_details(base, record, read))
        return result

    investigation = read(url)
    result = mapping(investigation)
    if details and not result.get('license'):
        # the project's default license, as SEEK gives it
        for project_ref in related(investigation, 'projects'):
            license = seek_license((read(record_url(base, project_ref)).get('attributes') or {}).get('default_license'))
            if license:
                result['license'] = license
                break
    result['studies'] = []
    for study_ref in related(investigation, 'studies'):
        study = read(record_url(base, study_ref))
        study_mapping = mapping(study)
        study_mapping['assays'] = [mapping(read(record_url(base, assay_ref))) for assay_ref in related(study, 'assays')]
        result['studies'].append(study_mapping)
    return result


def record_details(base, record, read):
    """The metadata entered in the SEEK *record*, as the optional keys of an investigation's, study's or assay's
    mapping (see :func:`~fair_metadata_integration.isa.add_details`); only those found are given.

    SEEK's own fields give the people ('creators'), and an assay's 'technology' (type), 'organisms' and 'samples'
    (read with *read*).
    Extended metadata (e.g. FAME's, which follows REMBI) gives, by the names of its attributes: 'authors',
    'data_license', 'keywords', 'funding', 'publications', 'protocol' and 'imaging'.
    """
    attributes = record.get('attributes') or {}
    extended = extended_attributes(record)
    details = {}
    creators = [person for person in map(seek_person, attributes.get('creators') or ()) if person]
    for author in extended.get('authors') or ():
        person = seek_person(author)
        if person and not any(same_person(person, known) for known in creators):
            creators.append(person)
    if creators:
        details['creators'] = creators
    license = seek_license(extended.get('datalicense'))
    if license:
        details['license'] = license
    keywords = extended.get('keywords')
    if isinstance(keywords, str):
        keywords = [keyword.strip() for keyword in re.split('[;,]', keywords)]
    if keywords:
        details['keywords'] = [str(keyword) for keyword in keywords if keyword]
    funding = [{key: str(value) for key, value in (('agency', field(item, 'agency', 'funder')),
                                                   ('grant', field(item, 'grantid', 'grant'))) if value}
               for item in extended.get('funding') or () if isinstance(item, Mapping)]
    if any(funding):
        details['funding'] = [item for item in funding if item]
    publications = [{key: str(value) for key, value in (('title', field(item, 'title')),
                                                        ('authors', field(item, 'authors')),
                                                        ('doi', field(item, 'doi')),
                                                        ('pubmed', field(item, 'pubmedid', 'pubmed')),
                                                        ('year', field(item, 'year'))) if value}
                    for item in extended.get('publications') or () if isinstance(item, Mapping)]
    if any(publication.get('title') for publication in publications):
        details['publications'] = [publication for publication in publications if publication.get('title')]
    technology = attributes.get('technology_type')
    if isinstance(technology, Mapping) and technology.get('label'):
        details['technology'] = {key: value for key, value in (('name', technology['label']),
                                                               ('url', technology.get('uri'))) if value}
    if isinstance(extended.get('protocol'), str) and extended['protocol'].strip():
        details['protocol'] = extended['protocol'].strip()
    imaging = extended.get('imaging')
    if isinstance(imaging, Mapping):
        imaging = {key: str(value) for key, value in (
            ('instrument', field(imaging, 'imaginginstrument', 'instrument')),
            ('method', field(imaging, 'imagingmethod', 'method')),
            ('method_id', field(imaging, 'imagingmethodid', 'methodid')),
            ('parameters', field(imaging, 'imageacquisitionparameters', 'parameters'))) if value}
        if imaging:
            details['imaging'] = imaging
    organisms = []
    for organism_ref in related(record, 'organisms'):
        organism = read(record_url(base, organism_ref)).get('attributes') or {}
        if organism.get('title'):
            organisms.append({key: value for key, value in (('name', organism['title']),
                                                            ('url', organism.get('concept_uri'))) if value})
    if organisms:
        details['organisms'] = organisms
    samples = []
    for sample_ref in related(record, 'samples'):
        sample = read(record_url(base, sample_ref))
        sample_attributes = sample.get('attributes') or {}
        properties = {str(name): value for name, value in (sample_attributes.get('attribute_map') or {}).items()
                      if value not in (None, '', []) and not isinstance(value, (Mapping, list))}
        samples.append({'url': record_url(base, sample_ref),
                        'name': sample_attributes.get('title') or properties.get('Name') or record_url(base, sample_ref),
                        'properties': {name: value for name, value in properties.items() if name != 'Name'}})
    if samples:
        details['samples'] = samples
    return details


def extended_attributes(record):
    """The extended metadata of a SEEK record, by the names of its attributes in lower case without spaces or
    underscores (e.g. 'datalicense')."""
    attribute_map = ((record.get('attributes') or {}).get('extended_attributes') or {}).get('attribute_map') or {}
    return {simple_name(name): value for name, value in attribute_map.items() if value not in (None, '', [], {})}


def simple_name(name):
    return re.sub(r'[^a-z0-9]', '', str(name).lower())


def field(mapping, *names):
    """The first of the fields *names* (as :func:`simple_name` gives them) that *mapping* has a value for."""
    simple = {simple_name(name): value for name, value in mapping.items() if value not in (None, '', [], {})}
    return next((simple[name] for name in names if name in simple), None)


def seek_person(person):
    """A person, as SEEK lists its creators or as extended metadata lists authors, as a mapping of their 'name',
    'given_name', 'family_name', 'orcid' and 'affiliation' (those given); None without a name."""
    if not isinstance(person, Mapping):
        return None
    given = field(person, 'givenname', 'name', 'firstname')
    family = field(person, 'familyname', 'surname', 'lastname')
    result = {key: str(value) for key, value in (('given_name', given), ('family_name', family),
                                                 ('orcid', field(person, 'orcid')),
                                                 ('affiliation', field(person, 'affiliation'))) if value}
    name = ' '.join(str(part) for part in (given, family) if part)
    if not name:
        return None
    result['name'] = name
    return result


def same_person(person, other):
    if person.get('orcid') and other.get('orcid'):
        return person['orcid'].rstrip('/') == other['orcid'].rstrip('/')
    return person['name'].casefold() == other['name'].casefold()


def seek_license(license):
    """A license as SEEK gives it (its SPDX id, e.g. CC-BY-4.0) or as extended metadata does (a mapping of its
    'License' and 'License URL'), as a mapping of its 'url' and 'name'; None if there is none."""
    if isinstance(license, Mapping):
        url, name = field(license, 'licenseurl', 'url'), field(license, 'license', 'name')
        # a Creative Commons license's legal code is the license
        url = re.sub(r'legalcode(\.[a-z-]+)?$', '', str(url)) if url else url
        if not url and name:
            return seek_license(str(name).replace(' ', '-'))
        return {key: str(value) for key, value in (('url', url), ('name', name)) if value} if url else None
    if isinstance(license, str) and license and license.lower() not in ('notspecified', 'cc-by-4.0-placeholder'):
        known = SPDX_LICENSES.get(license)
        if known:
            return {'url': known['url'], 'name': known['name']}
        if urlsplit(license).scheme:
            return {'url': license}
        return {'url': f'https://spdx.org/licenses/{quote(license)}.html', 'name': license}
    return None


def read_record(url, token=None, timeout=30):
    """The JSON:API 'data' of the SEEK record at *url*."""
    return seek_request(url, token=token, timeout=timeout)['data']


def seek_request(url, token=None, timeout=30, method=None, data=None):
    """The JSON:API document SEEK answers a request to *url* with: a GET, or with *data* (a JSON:API 'data') a
    *method* such as POST or PATCH, which needs a *token*."""
    headers = {'Accept': JSON_API}
    if token:
        headers['Authorization'] = f'Token {token}'
    body = None
    if data is not None:
        headers['Content-Type'] = JSON_API
        body = json.dumps({'data': data}).encode('utf-8')
    with urlopen(Request(url, data=body, headers=headers, method=method), timeout=timeout) as response:
        return json.load(response)


def related(record, relationship):
    """The references ({'id', 'type'}) of a record's relationship, e.g. an investigation's 'studies'."""
    data = ((record.get('relationships') or {}).get(relationship) or {}).get('data') or []
    return data if isinstance(data, list) else [data]


def record_url(base, reference):
    return f'{base}/{reference["type"]}/{reference["id"]}'


def record_mapping(base, record):
    """A record's identifier, url, name and description."""
    url = record_url(base, record)
    attributes = record.get('attributes') or {}
    mapping = {'identifier': url, 'url': url, 'name': attributes.get('title') or url}
    if attributes.get('description'):
        mapping['description'] = attributes['description']
    return mapping


def find_record_file(path, names=RECORD_FILE_NAMES):
    """The file next to the data at *path* that names the ISA record it belongs to (the first of *names* found), or
    None. It is looked for in the folder *path* is in and, when *path* is a folder, in *path* itself first."""
    path = os.fspath(path)
    folders = ([path] if os.path.isdir(path) else []) + [os.path.dirname(os.path.abspath(path))]
    for folder in folders:
        for name in names:
            file_path = os.path.join(folder, name)
            if os.path.isfile(file_path):
                return file_path
    return None


def record_from_folder(path, names=RECORD_FILE_NAMES):
    """The SEEK record (e.g. an assay) the data at *path* belongs to, as a mapping of its 'url' and 'name', read
    from the record file next to it (see :func:`find_record_file`); None if there is none.

    The file holds either the record as SEEK's JSON:API serves it, e.g.

        curl -H "Accept: application/vnd.api+json" https://seek.famenl.org/assays/46 > fame.json

    or a mapping of its 'url' and optionally 'name' and 'description', or only its URL as a JSON string; or a list of
    those, for data that belongs to several records (then a list is returned). A crate does not read it: it
    packages the file as it is.
    """
    file_path = find_record_file(path, names)
    if file_path is None:
        return None
    try:
        with open(file_path, encoding='utf-8') as file:
            return read_record_reference(json.load(file))
    except ValueError as error:
        raise ValueError(f'{file_path}: {error}') from None


def read_record_reference(content):
    """A record's 'url' and 'name' (and 'description', if given) from a SEEK JSON:API document, a mapping of its
    'url', or its URL; a list of those from a list."""
    if isinstance(content, list):
        return [read_record_reference(item) for item in content]
    if isinstance(content, str):
        return {'url': content}
    if isinstance(content, Mapping) and 'data' in content:
        data = content['data']
        if isinstance(data, list):
            return [read_record_reference({'data': item}) for item in data]
        # SEEK gives the record's own link as a path, and its server in the record's meta
        link = ((data.get('links') or {}).get('self')) or ''
        base = (data.get('meta') or {}).get('base_url') or (content.get('meta') or {}).get('base_url')
        if not urlsplit(link).scheme:
            if not (link and base):
                raise ValueError('a SEEK record without its own link and base_url')
            link = urljoin(base.rstrip('/') + '/', link.lstrip('/'))
        record = {'url': link}
        title = (data.get('attributes') or {}).get('title')
        if title:
            record['name'] = title
        return record
    if isinstance(content, Mapping) and content.get('url'):
        return {key: str(content[key]) for key in ('url', 'name', 'description') if content.get(key)}
    raise ValueError("no record: expected a SEEK JSON:API document, a mapping of its 'url', or its URL")


def write_record_file(url, folder, name=RECORD_FILE_NAMES[0], token=None, timeout=30):
    """Write the SEEK record at *url* (e.g. an assay), as SEEK's JSON:API serves it, to the record file *name* in
    *folder*, next to the source data; return its path. Reading it first checks the record is there."""
    record = seek_request(url, token=token, timeout=timeout)
    path = os.path.join(folder, name)
    os.makedirs(folder, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as file:
        json.dump(record, file, indent=2, ensure_ascii=False)
    return path


def suggest_records(base_url, query, types=('assays',), token=None, timeout=30):
    """Records in the SEEK at *base_url* that SEEK's search finds for *query* (e.g. a folder's or a sample's name),
    as mappings of their 'url', 'name' and 'type': suggestions, for a person to confirm. *types* limits them to
    those kinds (e.g. 'assays', 'studies', 'samples'); None or empty for all."""
    base_url = base_url.rstrip('/')
    found = []
    for kind in types or (None,):
        parameters = {'q': query, **({'search_type': kind} if kind else {})}
        for record in seek_request(f'{base_url}/search?{urlencode(parameters)}', token, timeout).get('data') or ():
            url = record_url(base_url, record)
            if all(url != known['url'] for known in found):
                found.append({'url': url, 'name': (record.get('attributes') or {}).get('title') or url,
                              'type': record['type']})
    return found


# Where the interim ingest puts what a store's crate says (see ingest_crate), in FAME's assay metadata
FAME_ASSAY_FIELDS = {
    'instrument': ('imaging', 'Imaging Instrument'),
    'pixels_x_y': ('number_of_pixels_x_y',),
    'z_stacks': ('number_of_z_stacks',),
    'channels': ('number_of_channels',),
    'timepoints': ('number_of_timepoints',),
}


def crate_acquisition(store):
    """What the crate of the OME-Zarr *store* says of its acquisition: the 'instrument' (its name) and, from the
    store's first image, its 'pixels_x_y' (e.g. '2048 x 2048'), 'z_stacks', 'channels' and 'timepoints' (those
    known); and the 'record' the store is part of, if it says: its isPartOf, else the record file packaged in it
    (see :func:`packaged_record`)."""
    from pathlib import Path

    from .preview import ome_zarr_details
    with open(os.path.join(store, 'ro-crate-metadata.json'), encoding='utf-8') as file:
        graph = {entity['@id']: entity for entity in json.load(file)['@graph']}
    values = {}
    root = graph.get('./') or {}
    part_of = [ref.get('@id') for ref in (root.get('isPartOf') if isinstance(root.get('isPartOf'), list)
                                          else [root.get('isPartOf')]) if isinstance(ref, Mapping)]
    if part_of:
        values['record'] = part_of[0]
    else:
        record = packaged_record(store, graph, root)
        if record:
            values['record'] = record
    instrument = ((graph.get('#acquisition') or {}).get('instrument') or {})
    instrument = graph.get(instrument.get('@id'), {}) if isinstance(instrument, Mapping) else {}
    if instrument.get('name'):
        values['instrument'] = instrument['name']
    image = ((ome_zarr_details(Path(store)) or {}).get('images') or [{}])[0]
    levels = image.get('levels') or [{}]
    shape = levels[0].get('shape')
    if shape:
        sizes = dict(zip((axis.split(' ')[0] for axis in image.get('axes') or ()), shape))
        if 'x' in sizes and 'y' in sizes:
            values['pixels_x_y'] = f'{sizes["x"]} x {sizes["y"]}'
        for axis, key in (('z', 'z_stacks'), ('c', 'channels'), ('t', 'timepoints')):
            if axis in sizes:
                values[key] = sizes[axis]
    return values


def packaged_record(crate_folder, graph, root):
    """The URL of the record named by the record file packaged in the crate in *crate_folder* (a fame.json or
    seek.json about its root, e.g. fame-2.json when there were several), from its *graph* (by id); None if there is
    none or it names none. With several records, the first."""
    names = '|'.join(re.escape(os.path.splitext(name)[0]) for name in RECORD_FILE_NAMES)
    pattern = re.compile(rf'({names})(-\d+)?\.json')
    root_id = root.get('@id')
    for identifier, entity in graph.items():
        about = entity.get('about')
        if not pattern.fullmatch(os.path.basename(identifier)) or not isinstance(about, Mapping) \
                or about.get('@id') != root_id:
            continue
        path = os.path.join(crate_folder, unquote(identifier))
        try:
            with open(path, encoding='utf-8') as file:
                records = read_record_reference(json.load(file))
        except (OSError, ValueError) as error:
            warnings.warn(f'{path}: {error}')
            continue
        records = records if isinstance(records, list) else [records]
        if records and records[0].get('url'):
            return records[0]['url']
    return None


def ingest_crate(store, token, record=None, fields=FAME_ASSAY_FIELDS, timeout=30, dry_run=False):
    """Fill in, in the SEEK assay *record* (by default the record the store's crate is part of, or else the one its
    packaged record file names), the acquisition metadata the crate of the OME-Zarr *store* holds (see
    :func:`crate_acquisition`); return what was filled in.

    An interim step, until SEEK reads ISA RO-Crates itself. It writes the assay's extended metadata, in the
    attributes *fields* names (by default FAME's assay metadata), and only those left empty: what was entered in
    SEEK is never overwritten. An assay without such extended metadata is left as it is. With *dry_run*, nothing is
    written.
    """
    values = crate_acquisition(store)
    record = record or values.get('record')
    if not record:
        raise ValueError(f'No SEEK record to fill in: {store} is not part of one, has no record file, '
                         'and none was given')
    assay = read_record(record, token, timeout)
    extended = (assay.get('attributes') or {}).get('extended_attributes') or {}
    attribute_map = json.loads(json.dumps(extended.get('attribute_map') or {}))
    if not attribute_map:
        warnings.warn(f'{record} has no extended metadata to fill in')
        return {}
    filled = {}
    for key, path in fields.items():
        if values.get(key) in (None, ''):
            continue
        target = attribute_map
        for part in path[:-1]:
            target = target.get(part) if isinstance(target.get(part), dict) else None
            if target is None:
                break
        if target is None or path[-1] not in target or target[path[-1]] not in (None, '', []):
            continue
        target[path[-1]] = values[key]
        filled['/'.join(path)] = values[key]
    if filled and not dry_run:
        seek_request(record, token, timeout, method='PATCH', data={
            'type': assay['type'], 'id': assay['id'], 'attributes': {'extended_attributes': {
                'extended_metadata_type_id': extended.get('extended_metadata_type_id'),
                'attribute_map': attribute_map}}})
    return filled


def link_submission(assays, accession, token, title=None, description=None, license=None, timeout=30):
    """Link the SEEK *assays* (their URLs) to the BioImage Archive study *accession* (e.g. S-BIAD217) holding their
    data: a SEEK data file whose content is the study's page, as FAME links published data. Return its URL.

    Run after the package crate is submitted and its accession assigned. Data submitted earlier keeps its own data
    file. Run again, it finds the data file it made and adds only the assays not yet linked to it.
    """
    if isinstance(assays, str):
        assays = [assays]
    if not assays:
        raise ValueError('No assays to link to the submission')
    study_url = BIA_STUDY_URL.format(accession=accession)
    parts = urlsplit(assays[0])
    base = f'{parts.scheme}://{parts.netloc}'
    records = [read_record(assay, token, timeout) for assay in assays]
    existing = None
    for record in records:
        for ref in related(record, 'data_files'):
            data_file = read_record(record_url(base, ref), token, timeout)
            blobs = (data_file.get('attributes') or {}).get('content_blobs') or ()
            if any(blob.get('url') == study_url for blob in blobs):
                existing = data_file
                break
        if existing is not None:
            break
    assay_refs = [{'id': record['id'], 'type': 'assays'} for record in records]
    if existing is not None:
        linked = {ref['id'] for ref in related(existing, 'assays')}
        if all(ref['id'] in linked for ref in assay_refs):
            return record_url(base, existing)
        seek_request(record_url(base, existing), token, timeout, method='PATCH', data={
            'type': 'data_files', 'id': existing['id'], 'relationships': {'assays': {
                'data': related(existing, 'assays') + [ref for ref in assay_refs if ref['id'] not in linked]}}})
        return record_url(base, existing)
    projects = []
    for record in records:
        projects += [ref for ref in related(record, 'projects') if ref not in projects]
    attributes = {'title': title or f'BioImage Archive {accession}',
                  'content_blobs': [{'url': study_url, 'original_filename': accession, 'content_type': 'text/html'}]}
    if description:
        attributes['description'] = description
    if license:
        attributes['license'] = license
    created = seek_request(f'{base}/data_files', token, timeout, method='POST', data={
        'type': 'data_files', 'attributes': attributes,
        'relationships': {'projects': {'data': projects}, 'assays': {'data': assay_refs}}})['data']
    return record_url(base, created)
