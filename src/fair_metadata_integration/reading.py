"""Read the crates this package writes, as tools that ingest their data do (e.g. BIOMERO's importer): what a store's
crate says of where it came from, and what a run's crate says of one of its outputs.

Crate content is untrusted input. A crate and the parameter values it holds are read only up to a size; the files it
names are opened only inside the crate's folder; an id that is a URL is never fetched; YAML is read safely.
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
# The suffixes conversion between formats changes, longest first
ARTIFACT_SUFFIXES = ('.ome.zarr', '.ome.tiff', '.ome.tif', '.zarr', '.tiff', '.tif')


# Moved from BIOMERO.shallower (biomero_shallower/output_declarations.py), so the tools that read these crates share
# one reader: crate_metadata_path, read_crate, local_path, artifact_stem, input_file_name and same_input_artifact.

def crate_metadata_path(root):
    """The crate describing the store *root*: the ro-crate-metadata.json next to it, else the one inside it; None if
    there is none."""
    root = Path(root)
    paths = (root.parent / CRATE_METADATA_NAME, root / CRATE_METADATA_NAME)
    return next((path for path in paths if path.is_file()), None)


def read_crate(path):
    """The RO-Crate whose ro-crate-metadata.json is *path*, read without fetching or opening anything it names.

    Raises OSError if it cannot be read, and ValueError if it is larger than ``MAX_CRATE_METADATA_SIZE``, is not an
    RO-Crate's metadata (e.g. not JSON, or without its '@graph' or an entity's '@id'), or if entity ids are
    duplicated or ambiguous.
    """
    metadata = json.loads(read_limited(path, MAX_CRATE_METADATA_SIZE))
    try:
        identifiers = [entry['@id'] for entry in metadata['@graph']]
        crate = ROCrate(metadata)
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(f'Not an RO-Crate: {path}: {error!r}') from None
    # ro-crate-py silently replaces a duplicate entity, also one whose id only normalises to the same: refuse it
    if len({crate.resolve_id(value) for value in identifiers}) != len(identifiers):
        raise ValueError('Ambiguous RO-Crate entity IDs')
    return crate


def local_path(value):
    """The id or URL *value* as a normalised path relative to the crate, with '/' as separator; None for a URL, an
    absolute path, a path out of the crate ('..'), or one with a query or fragment."""
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        return None
    path = PurePosixPath(unquote(parsed.path))
    if path.is_absolute() or '..' in path.parts or '\\' in str(path):
        return None
    return path.as_posix().rstrip('/')


def artifact_stem(value):
    """The file name of the path *value* without its Zarr or TIFF suffix (e.g. 'tile' for 'a/tile.ome.zarr')."""
    # conversion keeps the input's name while changing its format
    name = PurePosixPath(value).name
    suffix = next((suffix for suffix in ARTIFACT_SUFFIXES if name.lower().endswith(suffix)), None)
    return name[:-len(suffix)] if suffix else name


def input_file_name(entity):
    """The file name of a run's input *entity* (one of its 'object'): its path in the crate, or, for a file
    described outside the crate (a '#' id), the name of its localPath, else its name. None for a URL, or without a
    usable location."""
    if not entity.id.startswith('#'):
        return local_path(entity.id)
    # data deliberately left outside the crate has a local '#' id and its location as localPath (see
    # add_local_entity): only its name says which input it is
    location = entity.get('localPath') or entity.get('name')
    if not isinstance(location, str) or not location:
        return None
    return PurePosixPath(location.replace('\\', '/')).name


def same_input_artifact(left, right):
    """Whether the artifact names *left* and *right* are both given and are the same input in different formats."""
    return bool(left and right and artifact_stem(left) == artifact_stem(right))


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
    relative = local_path(identifier) if isinstance(identifier, str) else None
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
    - 'metadata_files': the files about it that conform to a schema (e.g. acquisition-metadata.yaml), each a
      mapping of its 'path' in the crate, its 'name', and the 'schema' (a mapping of its 'url', 'name' and
      'version'). The files themselves are not read.

    Raises OSError or ValueError for a crate that cannot be read, is too large, is not an RO-Crate or is ambiguous
    (see :func:`read_crate`). A file it names outside *folder* is not read, with a warning.
    """
    path = Path(folder) / CRATE_METADATA_NAME
    if not path.is_file():
        return None
    crate = read_crate(path)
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
    metadata_files = [metadata_file(entity) for entity in crate.data_entities
                      if about(entity, root) and entity.get('conformsTo') and local_path(entity.id)]
    if metadata_files:
        metadata['metadata_files'] = metadata_files
    return metadata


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
    - 'input': the run's input the output was made from: the input whose name (without a Zarr or TIFF suffix, see
      :func:`artifact_stem`) is the longest the output's name starts with, if exactly one input has it; else
      'input_count', the number of the run's inputs;
    - 'workflow_id': the BIOMERO workflow the run was, if the crate states it (``biomero:workflowId``).

    Raises OSError or ValueError for a crate that cannot be read, is too large, is not an RO-Crate or is ambiguous
    (see :func:`read_crate`), or for parameter values larger than ``MAX_PARAMETERS_SIZE``. Parameter values that
    are not valid YAML, or a file outside *folder*, are not read, with a warning (see :func:`run_parameters`).
    """
    output = local_path(str(relative_path).replace('\\', '/'))
    path = Path(folder) / CRATE_METADATA_NAME
    if not output or not path.is_file():
        return None
    crate = read_crate(path)
    run = crate.get('#run')
    if run is None:
        return None
    listed = as_list(run.get('result')) + as_list(crate.root_dataset.get('hasPart'))
    if output not in {local_path(entity.id) for entity in listed if isinstance(entity, Entity)}:
        return None
    metadata = {'output': output, 'run': described(run, ('name',)) | action_times(run)}
    metadata['run'].pop('url', None)
    workflow = crate.mainEntity if isinstance(crate.mainEntity, Entity) else None
    if workflow is not None:
        metadata['workflow'] = {key: value for key, value in (('path', local_path(workflow.id)),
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
    inputs = [input_file_name(entity) for entity in as_list(run.get('object')) if isinstance(entity, Entity)]
    matched = matched_input(output, inputs)
    if matched:
        metadata['input'] = matched
    elif inputs:
        metadata['input_count'] = len(inputs)
    workflow_id = run.get('biomero:workflowId')
    if workflow_id not in (None, ''):
        metadata['workflow_id'] = str(workflow_id)
    return metadata


def matched_input(output, inputs):
    """The one of the *inputs* (file names, one per input) whose stem is the longest the stem of *output* starts
    with; None if no stem matches or more than one input has it, also two inputs of the same name in different
    folders."""
    output_stem = artifact_stem(output)
    matches = [name for name in inputs if name and output_stem.startswith(artifact_stem(name))]
    longest = max((len(artifact_stem(name)) for name in matches), default=0)
    best = [name for name in matches if len(artifact_stem(name)) == longest]
    return best[0] if longest and len(best) == 1 else None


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
    return name if isinstance(name, str) and name else input_file_name(entity)


def metadata_file(entity):
    """A file describing the data: its 'path' in the crate, 'name', and the 'schema' it conforms to."""
    details = {'path': local_path(entity.id)}
    if isinstance(entity.get('name'), str):
        details['name'] = entity['name']
    schema = first_entity(entity, 'conformsTo')
    if schema is not None:
        details['schema'] = described(schema, ('name', 'version'))
    return details
