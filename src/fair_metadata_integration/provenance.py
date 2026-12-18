"""Where data came from: the software that made it, the acquisition of its sources, how images were correlated, and
values measured on it."""
from collections.abc import Mapping
from datetime import datetime
import os
import re
from urllib.parse import quote

from rocrate.model import ContextEntity

from .files import plain_value

# Sections of acquisition metadata naming the instrument, preferred in this order
INSTRUMENT_CONTEXTS = ['instrument', 'microscope', 'device', 'system', '']
DATETIME_LABELS = ['acquisitiondate', 'datetimeoriginal', 'datetime']


def add_software(crate, software):
    """The SoftwareApplication described by the mapping *software*: its 'name', and optionally 'url' and 'version'."""
    if not isinstance(software, Mapping) or not software.get('name'):
        raise ValueError("Software needs a 'name'")
    properties = {'@type': 'SoftwareApplication', 'name': str(software['name'])}
    if software.get('url'):
        properties['url'] = str(software['url'])
    if software.get('version'):
        # RO-Crate requires `version`, and Process Run Crate rules out also giving `softwareVersion`
        properties['version'] = str(software['version'])
    identifier = software.get('url') or f'#software-{quote(str(software["name"]))}'
    return crate.add(ContextEntity(crate, str(identifier), properties))


def add_action_times(action, start_time=None, end_time=None):
    """Give the *action* entity its start and end time, where known."""
    for key, value in (('startTime', start_time), ('endTime', end_time)):
        if value:
            action[key] = to_iso_datetime(value)


def add_derivation(crate, derivation, source_entities, result):
    """The CreateAction that made *result* from *source_entities*, described by the mapping *derivation*:
    its 'name', and optionally its 'software' (see add_software), 'start_time' and 'end_time'."""
    if not isinstance(derivation, Mapping) or not derivation.get('name'):
        raise ValueError("A derivation needs a 'name'")
    action = crate.add(ContextEntity(crate, '#derivation', {'@type': 'CreateAction', 'name': str(derivation['name'])}))
    if derivation.get('software'):
        action['instrument'] = add_software(crate, derivation['software'])
    if source_entities:
        action['object'] = source_entities
    action['result'] = result
    add_action_times(action, derivation.get('start_time'), derivation.get('end_time'))
    crate.root_dataset.append_to('mentions', action)
    return action


def add_correlation(crate, correlation, add_entity):
    """The CreateActions that correlated images (REMBI's image correlation), described by the mapping *correlation*,
    or a list of them for several steps, in order: ``#correlation``, or ``#correlation-1``, ``#correlation-2``...

    A step has a 'name', and optionally:

    - 'images': a mapping of each image's role (e.g. 'fixed', 'moving') to the image, a path or URL;
    - 'landmarks': the landmarks or fiducials used: a file (a path or URL), or a description;
    - 'software' (see :func:`add_software`) and 'method' (e.g. 'manual affine'): its instrument, the method a HowTo;
    - 'transform': the transform it found: a file (a path or URL), or text, e.g. where the OME-Zarr coordinate
      transformation is;
    - 'error': the registration error, a measurement as for :func:`add_measurements`, with optionally its 'name'
      (default 'registration error');
    - 'start_time' and 'end_time'.

    *add_entity(path)* adds an image or file and returns its entity. Its object is each image in a schema.org Role
    (its 'roleName' the role, its 'object' the image) and the landmarks; its result is the transform and the error.
    Text that is neither an existing path nor a URL is a PropertyValue (``<id>-landmarks``, ``<id>-transform``); the
    error is ``<id>-error``. Return the actions."""
    steps = [correlation] if isinstance(correlation, Mapping) else list(correlation)
    actions = []
    for number, step in enumerate(steps, 1):
        if not isinstance(step, Mapping) or not step.get('name'):
            raise ValueError("A correlation step needs a 'name'")
        identifier = '#correlation' if len(steps) == 1 else f'#correlation-{number}'
        action = crate.add(ContextEntity(crate, identifier, {'@type': 'CreateAction', 'name': str(step['name'])}))
        for role, image in (step.get('images') or {}).items():
            action.append_to('object', crate.add(ContextEntity(crate, f'{identifier}-{quote(str(role))}', {
                '@type': 'Role', 'roleName': str(role), 'object': add_entity(image)})))
        if step.get('landmarks'):
            action.append_to('object', add_file_or_text(crate, step['landmarks'], add_entity,
                                                        f'{identifier}-landmarks', 'landmarks'))
        if step.get('software'):
            action.append_to('instrument', add_software(crate, step['software']))
        if step.get('method'):
            action.append_to('instrument', crate.add(ContextEntity(crate, f'#method-{quote(str(step["method"]))}', {
                '@type': 'HowTo', 'name': str(step['method'])})))
        if step.get('transform'):
            action.append_to('result', add_file_or_text(crate, step['transform'], add_entity,
                                                        f'{identifier}-transform', 'transform'))
        error = step.get('error')
        if error is not None:
            name = (error.get('name') if isinstance(error, Mapping) else None) or 'registration error'
            action.append_to('result', crate.add(ContextEntity(crate, f'{identifier}-error',
                                                               measurement_properties(name, error))))
        add_action_times(action, step.get('start_time'), step.get('end_time'))
        crate.root_dataset.append_to('mentions', action)
        actions.append(action)
    return actions


def add_file_or_text(crate, value, add_entity, identifier, name):
    """The entity *add_entity(value)* adds for a file (an existing path, or a URL); for text, a PropertyValue."""
    from .metadata_integration import is_web_url
    if isinstance(value, Mapping) or is_web_url(value) or os.path.exists(value):
        return add_entity(value)
    return crate.add(ContextEntity(crate, identifier, {'@type': 'PropertyValue', 'name': name, 'value': str(value)}))


def add_measurements(crate, measurements, entity):
    """PropertyValues of *entity*'s variableMeasured, from the mapping of names to a value, or to a mapping of
    its 'value' and optionally 'description', 'unit' (its unitText) and 'unit_code' (its unitCode, e.g. a UO IRI)."""
    for name, measurement in measurements.items():
        entity.append_to('variableMeasured', crate.add(ContextEntity(crate, f'#measurement-{quote(str(name))}',
                                                                     measurement_properties(name, measurement))))


def measurement_properties(name, measurement):
    """The properties of the PropertyValue *name* of a *measurement*, as :func:`add_measurements` describes."""
    if not isinstance(measurement, Mapping):
        measurement = {'value': measurement}
    properties = {'@type': 'PropertyValue', 'name': str(name), 'value': plain_value(measurement.get('value'))}
    for key, label in (('description', 'description'), ('unit', 'unitText'), ('unit_code', 'unitCode')):
        if measurement.get(key):
            properties[label] = str(measurement[key])
    return properties


def add_acquisition(crate, metadatas, result):
    """The CreateAction that acquired *result*, with the instrument and times found in the source *metadatas*."""
    action = crate.add(ContextEntity(crate, '#acquisition', {'@type': 'CreateAction', 'name': 'Image acquisition'}))
    instrument = next((found for found in map(find_instrument, metadatas) if found), None)
    if instrument:
        action['instrument'] = add_instrument(crate, instrument)
    action['result'] = result
    times = sorted(time for time in (to_iso_datetime(find_metadata_value(metadata, DATETIME_LABELS))
                                     for metadata in metadatas) if time)
    if times:
        add_action_times(action, times[0], times[-1])
    crate.root_dataset.append_to('mentions', action)
    return action


def find_instrument(metadata):
    """The instrument's properties named in the *metadata*, by what names it."""
    properties = {}
    for key, labels in (('manufacturer', ['manufacturer', 'make']), ('name', ['model']),
                        ('serialNumber', ['serialnumber', 'serial'])):
        value = find_metadata_value(metadata, labels, INSTRUMENT_CONTEXTS)
        if value:
            # schema.org serialNumber is text
            properties[key] = str(value)
    return properties


def add_instrument(crate, properties):
    # the same instrument gets the same id in every crate
    label = re.sub(r'[^a-z0-9]+', '-', ' '.join(properties.values()).lower()).strip('-')
    return crate.add(ContextEntity(crate, f'#instrument-{label}', {'@type': 'IndividualProduct', **properties}))


def to_iso_datetime(value):
    """*value* as ISO 8601 text; a datetime with its UTC offset, as Process Run Crate recommends (naive as local time).
    Text, e.g. an instrument's acquisition time, is kept as it is: its time zone is not known."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value.astimezone().isoformat(timespec='seconds')
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    text = str(value)
    try:
        # TIFF's DateTime tag
        return datetime.strptime(text, '%Y:%m:%d %H:%M:%S').isoformat()
    except ValueError:
        return text


def find_metadata_value(metadata, labels, contexts=('',)):
    """The first field named one of the labels, preferring each context in turn: a dict key on its path."""
    for context in contexts:
        for label in labels:
            value = find_field(metadata, label, context)
            if value is not None:
                return value
    return None


def find_field(metadata, label, context, path=''):
    if isinstance(metadata, list):
        for item in metadata:
            match = find_field(item, label, context, path)
            if match is not None:
                return match
    elif isinstance(metadata, Mapping):
        for key, value in metadata.items():
            if isinstance(value, (Mapping, list)):
                match = find_field(value, label, context, f'{path}/{normalise_key(key)}')
                if match is not None:
                    return match
            elif normalise_key(key) == label and context in path and value not in (None, ''):
                return value
    return None


def normalise_key(key):
    # Serial Number, serial_number and SerialNumber name the same field
    return re.sub(r'[^a-z0-9]', '', str(key).lower())
