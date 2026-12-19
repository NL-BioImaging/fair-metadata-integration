"""Read the crates this package writes, as tools that ingest their data do (e.g. BIOMERO's importer): what a store's
crate says of where it came from, what a run's crate says of one of its outputs, and the values of a run, to run it
again.

Crate content is untrusted input. A crate and the parameter values it holds are read only up to a size; the files it
names are opened only inside the crate's folder; an id that is a URL is never fetched; YAML is read safely.

The concept of reading crates this way (finding a store's crate, entity ids as confined crate-relative paths,
rejecting ambiguous ids) is credited to Torec Luik.
"""
from collections.abc import Mapping
import json
import warnings
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

import yaml
from rocrate.model.entity import Entity
from rocrate.rocrate import ROCrate
from rocrate.utils import as_list

CRATE_METADATA_NAME = 'ro-crate-metadata.json'
# Larger files are refused rather than parsed: a crate of a large plate lists its sources in a file of their own
MAX_CRATE_METADATA_SIZE = 16 * 1024 * 1024
MAX_PARAMETERS_SIZE = 1024 * 1024


def read_crate(location):
    """The RO-Crate describing *location*: its metadata file (ro-crate-metadata.json, or another .json file), or a
    store, file or folder, whose crate is the one in its parent folder, else the one inside it (a store's own crate);
    None if there is none. The metadata file is read up to MAX_CRATE_METADATA_SIZE. Raises ValueError if it is
    larger, not JSON, not an RO-Crate graph, or if two of its entities have ids that resolve to the same entity (the
    RO-Crate library would silently keep only one of them)."""
    path = _crate_metadata_path(location)
    if path is None:
        return None
    metadata = json.loads(read_limited(path, MAX_CRATE_METADATA_SIZE))
    try:
        graph = metadata['@graph']
        if not isinstance(graph, list) or not all(isinstance(entity, dict) for entity in graph):
            raise TypeError('@graph is not a list of entities')
        identifiers = [entity['@id'] for entity in graph]
        if not all(isinstance(identifier, str) for identifier in identifiers):
            raise TypeError('an @id is not a string')
        crate = ROCrate(metadata)
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(f'Not an RO-Crate: {path}: {error!r}') from error
    resolved = {}
    for identifier in identifiers:
        resolved.setdefault(crate.resolve_id(identifier), []).append(identifier)
    ambiguous = [ids for ids in resolved.values() if len(ids) > 1]
    if ambiguous:
        raise ValueError(f'Ambiguous ids in {path}: {ambiguous}')
    return crate


def _crate_metadata_path(location):
    """The metadata file of the crate describing *location* (see :func:`read_crate`), or None."""
    location = Path(location)
    if location.name == CRATE_METADATA_NAME or (location.suffix.lower() == '.json' and location.is_file()):
        return location if location.is_file() else None
    for path in (location.parent / CRATE_METADATA_NAME, location / CRATE_METADATA_NAME):
        if path.is_file():
            return path
    return None


def entity_path(value, name_only=False):
    """The crate-relative POSIX path an entity id *value* names (percent-decoded, normalised, without a trailing
    '/'; '.' for the crate root), or None if it is not a plain relative path inside the crate: a URL or any id with
    a scheme, host, query or fragment, an absolute path, a Windows path, or one with a '..' component (which could
    leave the crate).

    *value* may also be an entity: the path its id names, or, for a file described outside the crate (a '#' id),
    its localPath. With *name_only*, only the last component of the path (its file name); for a '#' id without a
    localPath, its name."""
    if isinstance(value, str):
        path = _relative_path(value)
    elif not value.id.startswith('#'):
        path = _relative_path(value.id)
    else:
        path = next((item for item in (value.get('localPath'), value.get('name') if name_only else None)
                     if isinstance(item, str) and item), None)
        path = path.replace('\\', '/') if path is not None else None
    if path is not None and name_only:
        return PurePosixPath(path).name
    return path


def _relative_path(value):
    """The crate-relative path the id *value* names, or None (see :func:`entity_path`)."""
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or parts.query or parts.fragment:
        return None
    path = unquote(parts.path)
    if path.startswith('/') or '\\' in path:
        return None
    names = [name for name in path.split('/') if name not in ('', '.')]
    if '..' in names:
        return None
    return '/'.join(names) or '.'


def read_limited(path, limit):
    """The text of the file *path*; raises ValueError if it is larger than *limit* bytes."""
    with open(path, 'rb') as file:
        content = file.read(limit + 1)
    if len(content) > limit:
        raise ValueError(f'{path} is larger than {limit} bytes')
    return content.decode('utf-8')


def crate_file(folder, identifier):
    """The file the id *identifier* names in the crate in *folder*, or None, with a warning, if it is not inside that
    folder (a URL, an absolute path, '..', or a link that resolves out of it) or cannot be a path there."""
    relative = entity_path(identifier) if isinstance(identifier, str) else None
    path = None
    if relative:
        try:
            folder = Path(folder).resolve()
            path = (folder / relative).resolve()
        except (OSError, ValueError):
            # e.g. an id with a null character
            path = None
    if path is None or path == folder or not path.is_relative_to(folder):
        warnings.warn(f'{identifier}: not inside {folder}, not read')
        return None
    return path


def store_metadata(folder):
    """What the crate in *folder* (e.g. an OME-Zarr store, as :func:`~fair_metadata_integration.create_zarr_ro_crate`
    writes it) says of its data; None if *folder* has no crate.

    A mapping of what the crate states, each key only when it does:

    - 'license': the license of its content, a mapping of its 'url' and 'name';
    - 'record': the ISA record it belongs to, a mapping of its 'url', 'name' and 'source': 'isPartOf' (stated by
      the root) or 'record file' (named in the fame.json or seek.json packaged in it);
    - 'acquisition': from its acquisition (``#acquisition``), the 'instrument' (a mapping of its 'name',
      'manufacturer', 'model' and 'serial_number'; the model is its name when not stated apart) and the
      'start_time' and 'end_time';
    - 'derivation': from how it was made (``#derivation``), its 'name', 'description', 'software' (a mapping of
      its 'name', 'version' and 'url'), 'start_time', 'end_time', and the names of the 'sources' it is based on;
    - 'correlation': how images were correlated (``#correlation``, or ``#correlation-1``, ``#correlation-2``...),
      a list of its steps in order, each a mapping of its 'name', 'images' (each a mapping of its 'role', 'name',
      and its 'path' (see :func:`entity_path`) or 'url'), 'landmarks' and 'transform' (a file as an image, or a
      mapping of its 'value'), 'software', 'method', 'error' (a mapping of its 'name', 'value', 'unit' and
      'unit_code'), 'start_time' and 'end_time';
    - 'metadata_files': the files about it that conform to a schema (e.g. acquisition-metadata.yaml), each a
      mapping of its 'path' in the crate, its 'name', and the 'schema' (a mapping of its 'url', 'name' and
      'version'). The files themselves are not read.

    Raises OSError or ValueError for a crate that cannot be read, is too large, is not an RO-Crate or is ambiguous
    (see :func:`read_crate`). A file it names outside *folder* is not read, with a warning.
    """
    crate = read_crate(Path(folder) / CRATE_METADATA_NAME)
    if crate is None:
        return None
    root = crate.root_dataset
    metadata = {}
    licence_ref = next(iter(as_list(root.get('license'))), None)
    if licence_ref is not None:
        metadata['license'] = (described(licence_ref, ('name',)) if isinstance(licence_ref, Entity)
                               else {'url': licence_ref})
    record = store_record(folder, crate)
    if record:
        metadata['record'] = record
    acquisition = crate.get('#acquisition')
    if acquisition is not None:
        metadata['acquisition'] = action_times(acquisition)
        instrument = first_entity(acquisition, 'instrument')
        if instrument is not None:
            details = described(instrument, ('name', 'manufacturer', 'model', 'serialNumber'))
            if 'serialNumber' in details:
                details['serial_number'] = details.pop('serialNumber')
            if 'model' not in details and 'name' in details:
                details['model'] = details['name']
            details.pop('url', None)
            metadata['acquisition']['instrument'] = details
    derivation = crate.get('#derivation')
    if derivation is not None:
        metadata['derivation'] = described(derivation, ('name', 'description')) | action_times(derivation)
        metadata['derivation'].pop('url', None)
        software = first_entity(derivation, 'instrument')
        if software is not None:
            metadata['derivation']['software'] = described(software, ('name', 'version'))
        sources = [entity_name(source) for source in as_list(root.get('isBasedOn')) if isinstance(source, Entity)]
        if any(sources):
            metadata['derivation']['sources'] = [name for name in sources if name]
    correlation = [correlation_step(action) for action in correlation_actions(crate)]
    if correlation:
        metadata['correlation'] = correlation
    metadata_files = [metadata_file(entity) for entity in crate.data_entities
                      if about(entity, root) and entity.get('conformsTo') and entity_path(entity.id)]
    if metadata_files:
        metadata['metadata_files'] = metadata_files
    return metadata


def correlation_actions(crate):
    """The correlation steps the crate holds, in order: ``#correlation``, else ``#correlation-1``, ``-2``..."""
    if crate.get('#correlation') is not None:
        return [crate.get('#correlation')]
    actions, number = [], 1
    while crate.get(f'#correlation-{number}') is not None:
        actions.append(crate.get(f'#correlation-{number}'))
        number += 1
    return actions


def correlation_step(action):
    """A correlation step as :func:`store_metadata` reads it, from its *action*."""
    step = described(action, ('name',)) | action_times(action)
    step.pop('url', None)
    images, landmarks = [], None
    for item in as_list(action.get('object')):
        if isinstance(item, Entity) and 'Role' in as_list(item.type):
            image = first_entity(item, 'object')
            images.append({'role': str(item.get('roleName', '')), **(data_details(image) if image else {})})
        elif isinstance(item, Entity):
            landmarks = data_details(item)
    if images:
        step['images'] = images
    if landmarks:
        step['landmarks'] = landmarks
    for item in as_list(action.get('instrument')):
        if isinstance(item, Entity) and 'HowTo' in as_list(item.type) and isinstance(item.get('name'), str):
            step['method'] = item['name']
        elif isinstance(item, Entity) and 'SoftwareApplication' in as_list(item.type):
            step['software'] = described(item, ('name', 'version'))
    for item in as_list(action.get('result')):
        if isinstance(item, Entity) and item.id == f'{action.id}-error':
            error = described(item, ('name', 'unitText', 'unitCode'))
            error.pop('url', None)
            step['error'] = {{'unitText': 'unit', 'unitCode': 'unit_code'}.get(key, key): value
                             for key, value in error.items()}
            if isinstance(item.get('value'), (str, int, float)) and not isinstance(item.get('value'), bool):
                step['error']['value'] = item['value']
        elif isinstance(item, Entity):
            step['transform'] = data_details(item)
    return step


def data_details(entity):
    """A file a correlation names: its 'name', and its 'path' (see :func:`entity_path`) or 'url'; text written as
    a PropertyValue is a mapping of its 'value'."""
    if 'PropertyValue' in as_list(entity.type):
        return {'value': str(entity.get('value', ''))}
    details = described(entity, ('name',))
    path = entity_path(entity)
    if path:
        details['path'] = path
    return details


def store_record(folder, crate):
    """The ISA record the crate in *folder* belongs to (see :func:`store_metadata`), or None."""
    from .seek import packaged_record
    part_of = next(iter(as_list(crate.root_dataset.get('isPartOf'))), None)
    if isinstance(part_of, Entity):
        return {**described(part_of, ('name',)), 'source': 'isPartOf'}
    if isinstance(part_of, str):
        return {'url': part_of, 'source': 'isPartOf'}
    graph = {entity.id: entity.properties() for entity in crate.get_entities()}
    url = packaged_record(folder, graph, crate.root_dataset.properties())
    return {'url': url, 'source': 'record file'} if url else None


def run_output_metadata(folder, relative_path):
    """What the run crate in *folder* (as :func:`~fair_metadata_integration.create_ro_crate` writes it for a run of
    a workflow) says of its output at *relative_path* (relative to *folder*, e.g. 'tile_cp_masks.ome.tif'); None if
    *folder* has no crate, it describes no run (``#run``), or it does not list that output as a result of the run
    or a part of the crate.

    A mapping of what the crate states, each key only when it does:

    - 'output': *relative_path*, normalised;
    - 'run': the run's 'name', 'start_time' and 'end_time';
    - 'workflow': the workflow (the crate's mainEntity), a mapping of its 'path' in the crate, 'name' and
      'description';
    - 'software': what implements the workflow, a mapping of its 'name', 'version' and 'url';
    - 'parameters': the run's parameter values, as the file about the run holds them (e.g. parameters.yaml);
    - 'inputs': the paths of the run's inputs (see :func:`entity_path`): in the crate, or, for an input outside it,
      its localPath.

    Raises OSError or ValueError for a crate that cannot be read, is too large, is not an RO-Crate or is ambiguous
    (see :func:`read_crate`), or for parameter values larger than ``MAX_PARAMETERS_SIZE``. Parameter values that
    are not valid YAML, or a file outside *folder*, are not read, with a warning (see :func:`run_parameters`).
    """
    output = entity_path(str(relative_path).replace('\\', '/'))
    crate = read_crate(Path(folder) / CRATE_METADATA_NAME) if output not in (None, '.') else None
    run = crate.get('#run') if crate is not None else None
    if run is None:
        return None
    listed = as_list(run.get('result')) + as_list(crate.root_dataset.get('hasPart'))
    if output not in {entity_path(entity.id) for entity in listed if isinstance(entity, Entity)}:
        return None
    metadata = {'output': output, 'run': described(run, ('name',)) | action_times(run)}
    metadata['run'].pop('url', None)
    workflow = crate.mainEntity if isinstance(crate.mainEntity, Entity) else None
    if workflow is not None:
        metadata['workflow'] = {key: value for key, value in (('path', entity_path(workflow.id)),
                                                              ('name', workflow.get('name')),
                                                              ('description', workflow.get('description')))
                                if isinstance(value, str) and value}
        software = first_entity(workflow, 'isPartOf')
        details = described(software, ('name', 'version')) if software is not None else {}
        for key in ('version', 'url'):
            if key not in details and isinstance(workflow.get(key), str):
                details[key] = workflow[key]
        if details.get('name'):
            metadata['software'] = details
    parameters = run_parameters(folder, crate, run)
    if parameters is not None:
        metadata['parameters'] = parameters
    inputs = [entity_path(entity) for entity in as_list(run.get('object')) if isinstance(entity, Entity)]
    if any(inputs):
        metadata['inputs'] = [path for path in inputs if path]
    return metadata


def run_parameters(folder, crate, run):
    """The parameter values of the *run*, from the file in the crate about it (see :func:`run_output_metadata`);
    None if there is none, it is outside the crate's folder, or it holds no mapping. A file that is not valid YAML,
    or uses tags or aliases (YAML's references, which can multiply its size), is warned about and not used: a
    caller ingesting data need not fail on it. The values are nested as the file nests them: a caller flattening
    them should still bound what it writes."""
    for entity in crate.data_entities:
        is_values_file = about(entity, run) and PurePosixPath(entity.id).suffix.lower() in ('.yaml', '.yml', '.json')
        path = crate_file(folder, entity.id) if is_values_file else None
        if path is not None and path.is_file():
            try:
                values = yaml.load(read_limited(path, MAX_PARAMETERS_SIZE), Loader=PlainLoader)
            except yaml.YAMLError as error:
                warnings.warn(f'{path}: not read: {error}')
                values = None
            if isinstance(values, Mapping):
                return values
    return None


def read_run_values(source):
    """The parameter values of a run, to run it again with them: from *source*, a values file (YAML or JSON, e.g. a
    run's parameters.yaml), or a run's crate: its folder (the run's output folder) or its metadata file.

    A mapping of 'values', nested as the file holds them (see :func:`~fair_metadata_integration.flat_values`), and,
    from a crate, 'config': the run's Bilayers config (the crate's mainEntity), where the crate holds one. None if
    the crate describes no run (``#run``) or no values file about it.

    The files are read as :func:`run_output_metadata` reads them, up to ``MAX_PARAMETERS_SIZE`` and without YAML's
    tags or aliases, but a values file asked for that cannot be read raises ValueError, as does a crate that cannot
    be (see :func:`read_crate`); FileNotFoundError if *source* does not exist."""
    source = Path(source)
    if not source.exists():
        raise FileNotFoundError(f'No run values at {source}')
    if source.is_file() and source.name != CRATE_METADATA_NAME:
        return {'values': read_values_file(source)}
    folder = source.parent if source.is_file() else source
    crate = read_crate(folder / CRATE_METADATA_NAME) if (folder / CRATE_METADATA_NAME).is_file() else None
    run = crate.get('#run') if crate is not None else None
    values = run_parameters(folder, crate, run) if run is not None else None
    if values is None:
        return None
    result = {'values': values}
    workflow = crate.mainEntity if isinstance(crate.mainEntity, Entity) else None
    config_path = crate_file(folder, workflow.id) if workflow is not None else None
    if config_path is not None and config_path.is_file():
        result['config'] = read_values_file(config_path)
    return result


def read_values_file(path):
    """The mapping in the YAML or JSON file *path*, read up to ``MAX_PARAMETERS_SIZE`` and without YAML's tags or
    aliases; raises ValueError if it is larger, not valid YAML or holds no mapping."""
    try:
        values = yaml.load(read_limited(path, MAX_PARAMETERS_SIZE), Loader=PlainLoader)
    except yaml.YAMLError as error:
        raise ValueError(f'{path}: not read: {error}') from error
    if not isinstance(values, Mapping):
        raise ValueError(f'{path} holds no mapping of names to values')
    return values


class PlainLoader(yaml.SafeLoader):
    """YAML's safe loader, refusing aliases (``*name``), so a small file cannot expand into a huge value."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()
            raise yaml.composer.ComposerError(None, None, 'aliases are not read', event.start_mark)
        return super().compose_node(parent, index)


def about(entity, subject):
    """Whether *entity* is about the entity *subject*."""
    return any(isinstance(item, Entity) and item.id == subject.id for item in as_list(entity.get('about')))


def first_entity(entity, key):
    """The first entity the property *key* of *entity* references, or None."""
    return next((item for item in as_list(entity.get(key)) if isinstance(item, Entity)), None)


def described(entity, keys):
    """The text properties *keys* of *entity*, and its 'url': its url property, else its id when that is a URL."""
    details = {key: entity[key] for key in keys if isinstance(entity.get(key), (str, int, float))
               and not isinstance(entity.get(key), bool) and str(entity[key])}
    details = {key: str(value) for key, value in details.items()}
    url = entity.get('url') if isinstance(entity.get('url'), str) else None
    if not url and urlsplit(entity.id).scheme in ('http', 'https'):
        url = entity.id
    if url:
        details['url'] = url
    return details


def action_times(action):
    """The 'start_time' and 'end_time' of the *action*, where stated."""
    return {key: str(action[name]) for key, name in (('start_time', 'startTime'), ('end_time', 'endTime'))
            if action.get(name)}


def entity_name(entity):
    """The name of a data *entity*: its name, else its file name in or outside the crate."""
    name = entity.get('name')
    return name if isinstance(name, str) and name else entity_path(entity, name_only=True)


def metadata_file(entity):
    """A file describing the data: its 'path' in the crate, 'name', and the 'schema' it conforms to."""
    details = {'path': entity_path(entity.id)}
    if isinstance(entity.get('name'), str):
        details['name'] = entity['name']
    schema = first_entity(entity, 'conformsTo')
    if schema is not None:
        details['schema'] = described(schema, ('name', 'version'))
    return details
