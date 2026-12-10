"""An ISA investigation from its records in FAIRDOM SEEK, read through SEEK's JSON:API."""
import json
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

JSON_API = 'application/vnd.api+json'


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
