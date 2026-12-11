"""Records in FAIRDOM SEEK: an ISA investigation read through SEEK's JSON:API, and the record a source's data belongs
to, from a file next to the data."""
import json
import os
from collections.abc import Mapping
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

JSON_API = 'application/vnd.api+json'
# the file next to the source data that names the SEEK record the data belongs to, e.g. from the FAME instance
RECORD_FILE_NAMES = ('fame.json', 'seek.json')


def investigation_from_seek(url, token=None, timeout=30):
    """The investigation at *url* in SEEK (e.g. https://seek.example.org/investigations/22), with its studies and
    their assays, as the mapping :func:`~fair_metadata_integration.create_ro_crate` takes as its *investigation*.

    Each record's URL is its 'identifier' and 'url', its title its 'name', its description its 'description'.
    Only each assay's 'data' is left to add: which files and folders of the crate it holds. Public records need no
    *token*; with a SEEK API token, private records the token can read are read too.
    """
    parts = urlsplit(url)
    base = f'{parts.scheme}://{parts.netloc}'
    investigation = read_record(url, token, timeout)
    result = record_mapping(base, investigation)
    result['studies'] = []
    for study_ref in related(investigation, 'studies'):
        study = read_record(record_url(base, study_ref), token, timeout)
        study_mapping = record_mapping(base, study)
        study_mapping['assays'] = [record_mapping(base, read_record(record_url(base, assay_ref), token, timeout))
                                   for assay_ref in related(study, 'assays')]
        result['studies'].append(study_mapping)
    return result


def read_record(url, token=None, timeout=30):
    """The JSON:API 'data' of the SEEK record at *url*."""
    headers = {'Accept': JSON_API}
    if token:
        headers['Authorization'] = f'Token {token}'
    with urlopen(Request(url, headers=headers), timeout=timeout) as response:
        return json.load(response)['data']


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
