"""Build a Bilayers workflow specification (config.yaml) for a run.

Where no hand written config exists for a tool, one can be generated from the values a
run used: every value becomes a parameter whose default is that value, so the config
records how the output was produced as well as what can be set.

When biomero-schema is installed, a config is checked by converting it with its Bilayers
adapter before it is written.
"""
from collections.abc import Mapping
import logging
import os

from .files import plain_value, write_yaml
from .licenses import COMMON_LICENSES, DEFAULT_LICENSE

logger = logging.getLogger(__name__)

# Bilayers format names that differ from the file name extension
BILAYERS_FORMATS = {'tif': 'tiff', 'jpg': 'jpeg', 'zarr': 'omezarr'}


def bilayers_config(name, parameters, inputs=(), outputs=(), citations=(), docker_image=None,
                    cli_command='', choices=None, section=None, display_only=()):
    """Return the Bilayers config of the workflow *name*.

    *parameters* maps the workflow's parameter names to the values the run used; values
    that are None are left out. *choices* maps the names of the parameters that are
    drop-downs to the values they offer; *section* is the section_id of the parameters,
    under which a run's parameters file then holds their values. *inputs* and *outputs*
    are entries as :func:`image_entry` returns them, *display_only* entries as
    :func:`display_entry` returns them; *docker_image* is a mapping of org, name, tag and
    platform.
    """
    choices = choices or {}
    return {
        'citations': list(citations),
        'docker_image': dict(docker_image or {}),
        'algorithm_folder_name': str(name),
        'exec_function': {
            'name': 'generate_cli_command',
            'cli_command': cli_command,
            'hidden_args': [],
        },
        'inputs': list(inputs),
        'outputs': list(outputs),
        'parameters': [parameter_entry(key, value, choices.get(key), section)
                       for key, value in parameters.items() if value is not None],
        'display_only': list(display_only),
    }


def image_entry(name, label=None, description='', subtype=(), formats=(), unique_string=('*',),
                section='inputs', depth=False, pyramidal=False, optional=False, file_count='single',
                cli_order=0):
    """Return an input or output entry describing an image."""
    return {
        'name': name,
        'type': 'image',
        'label': label or name.replace('_', ' ').capitalize(),
        'description': description,
        'subtype': list(subtype),
        'format': list(formats),
        'cli_tag': f'--{name}',
        'cli_order': cli_order,
        'default': '',
        'optional': optional,
        'file_count': file_count,
        'unique_string': list(unique_string),
        'section_id': section,
        'mode': 'beginner',
        'depth': depth,
        'timepoints': False,
        'tiled': False,
        'pyramidal': pyramidal,
    }


def parameter_entry(name, value, choices=None, section=None):
    """Return the parameter entry for one value: its type follows from the value, or from *choices*.

    With a *section*, the entry has that section_id, and a run's value is under it.
    """
    value = plain_value(value)
    entry = {
        'name': name,
        'label': name.replace('_', ' ').capitalize(),
        'description': '',
    }
    if choices:
        entry['type'] = 'dropdown'
        entry['options'] = [{'label': str(choice), 'value': plain_value(choice)} for choice in choices]
        entry['multiselect'] = False
    elif isinstance(value, bool):
        entry['type'] = 'checkbox'
        entry['append_value'] = False
    elif isinstance(value, int):
        entry['type'] = 'integer'
    elif isinstance(value, float):
        entry['type'] = 'float'
    else:
        entry['type'] = 'textbox'
        value = str(value)
    entry.update({
        'default': value,
        'cli_tag': f'--{name}',
        'optional': False,
        'mode': 'beginner',
    })
    if section:
        entry['section_id'] = str(section)
    return entry


def license_entry(name='license', section=None):
    """Return the drop-down entry choosing the license of a run's output, which its crate records: the
    COMMON_LICENSES by URL, the default first."""
    entry = parameter_entry(name, DEFAULT_LICENSE['url'], [license['url'] for license in COMMON_LICENSES], section)
    entry['options'] = [{'label': license['name'], 'value': license['url']} for license in COMMON_LICENSES]
    entry['label'] = 'License'
    entry['description'] = 'License of the output, recorded in its RO-Crate metadata'
    return entry


def display_entry(name, value, section=None):
    """Return a display-only entry for one value: shown, but not passed to the command."""
    entry = parameter_entry(name, value, section=section)
    del entry['cli_tag']
    return entry


def template_entries(config):
    """The inputs, outputs, parameters and display-only entries of the Bilayers *config*, each with a name."""
    return [entry for key in ('inputs', 'outputs', 'parameters', 'display_only') for entry in (config or {}).get(key) or []
            if isinstance(entry, dict) and entry.get('name')]


def value_path(entry):
    """Where a run's value for the template *entry* is in its parameter values: under its section_id, if it has one."""
    return tuple(str(key) for key in (entry.get('section_id'), entry['name']) if key)


def find_value(values, path):
    """(True, the value at *path* in the nested *values*), or (False, None) if it is not there."""
    for key in path:
        if not isinstance(values, Mapping) or key not in values:
            return False, None
        values = values[key]
    return True, values


def unknown_value_names(config, values, prefix=(), flat=False):
    """The dotted names of the values in the nested *values* that are at no entry of the Bilayers *config*.

    With *flat*, a value under an entry's bare name at the top is at that entry too (see :func:`entry_value`)."""
    entries = template_entries(config)
    paths = {value_path(entry) for entry in entries}
    if flat:
        paths |= {(entry['name'],) for entry in entries if entry['name'] not in section_ids(config)}
    unknown = []
    for key, value in values.items():
        path = prefix + (str(key),)
        is_section = any(len(known) > len(path) and known[:len(path)] == path for known in paths)
        if path not in paths and is_section and isinstance(value, Mapping):
            unknown.extend(unknown_value_names(config, value, path, flat))
        elif path not in paths:
            unknown.append('.'.join(path))
    return unknown


def section_ids(config):
    """The section_ids of the entries of the Bilayers *config*."""
    return {str(entry['section_id']) for entry in template_entries(config) if entry.get('section_id')}


def entry_value(config, values, entry):
    """(True, the value of the *entry* of the Bilayers *config* in *values*), or (False, None) if it has none.

    The value is under the entry's section_id, as a run's parameters file holds it, or else, in values written by
    hand, under its bare name at the top (unless that name is also a section_id)."""
    found, value = find_value(values, value_path(entry))
    if not found and entry.get('section_id') and entry['name'] not in section_ids(config):
        found, value = find_value(values, (entry['name'],))
    return found, value


def flat_values(config, values):
    """The values of a run of the Bilayers *config* by entry name, from *values* nested by section_id (as a run's
    parameters file holds them, see :func:`read_run_values`) or already by name.

    Values at no entry of *config* are left out: :func:`check_values` lists them. Raises ValueError if a name has
    values in two sections, as names alone cannot tell them apart."""
    flat, paths = {}, {}
    for entry in template_entries(config):
        found, value = entry_value(config, values, entry)
        name = entry['name']
        if found and name in paths and paths[name] != value_path(entry):
            raise ValueError(f'{name} has values in two sections: {".".join(paths[name])} and '
                             f'{".".join(value_path(entry))}')
        if found:
            flat[name], paths[name] = value, value_path(entry)
    return flat


def nested_values(config, values):
    """The values *values*, by entry name, nested by the section_ids of the entries of the Bilayers *config*, as a
    run's parameters file holds them (see :func:`~fair_metadata_integration.write_parameters`).

    Names at no entry of *config* stay at the top. Raises ValueError for a name that *config* has in two sections."""
    paths = {}
    for entry in template_entries(config):
        paths.setdefault(entry['name'], set()).add(value_path(entry))
    nested = {}
    for name, value in values.items():
        known = paths.get(str(name), {(str(name),)})
        if len(known) > 1:
            raise ValueError(f'{name} is in more than one section of the workflow: '
                             f'{", ".join(sorted(".".join(path) for path in known))}')
        *sections, key = next(iter(known))
        target = nested
        for section in sections:
            target = target.setdefault(section, {})
        target[key] = value
    return nested


def check_values(config, values, complete=True):
    """The problems of the values *values* for a run of the Bilayers *config*, as text; empty if there are none.

    *values* are nested by section_id or by name, as :func:`flat_values` takes them. The problems: a value at no
    entry of *config*, a parameter without a value or default that is not optional (unless *complete* is False,
    for values that others, e.g. command line arguments, complete), a value that is not one of its entry's options
    (a multiselect's as a list or comma-separated text), and a value of a ``secret`` entry (secrets are given in
    the environment, never in a file). Types are not checked: a tool converts values to its own types."""
    if not isinstance(values, Mapping):
        return [f'The values are not a mapping of names to values but {type(values).__name__}']
    problems = [f'{name}: not in the workflow' for name in unknown_value_names(config, values, flat=True)]
    parameters = [entry for entry in (config or {}).get('parameters') or [] if isinstance(entry, dict)]
    for entry in template_entries(config):
        found, value = entry_value(config, values, entry)
        name = '.'.join(value_path(entry))
        is_required = (complete and entry in parameters and not entry.get('optional')
                       and entry.get('default') is None)
        if not found and is_required and entry.get('type') != 'secret':
            problems.append(f'{name}: no value, and the workflow has no default')
        if found and entry.get('type') == 'secret':
            problems.append(f'{name}: a secret, which is given in the environment, not with the values')
        options = [option['value'] for option in entry.get('options') or [] if isinstance(option, dict)
                   and 'value' in option]
        chosen = value if isinstance(value, list) else [value]
        if entry.get('multiselect') and isinstance(value, str):
            chosen = [item.strip() for item in value.split(',')]
        invalid = [item for item in chosen if str(item) not in {str(option) for option in options}]
        if found and options and value is not None and invalid:
            problems.append(f'{name}: {", ".join(map(repr, invalid))} not one of '
                            f'{", ".join(map(repr, options))}')
    return problems


def without_secrets(config, values):
    """The nested *values* without the values of the ``secret`` entries of the Bilayers *config*."""
    secrets = {value_path(entry) for entry in template_entries(config) if entry.get('type') == 'secret'}
    secrets |= {(entry['name'],) for entry in template_entries(config)
                if entry.get('type') == 'secret' and entry['name'] not in section_ids(config)}
    return _without_paths(values, secrets)


def _without_paths(values, paths, prefix=()):
    """The nested *values* without those at *paths*."""
    kept = {}
    for key, value in values.items():
        path = prefix + (str(key),)
        if path not in paths:
            kept[key] = _without_paths(value, paths, path) if isinstance(value, Mapping) else value
    return kept


def bilayers_format(path):
    """Return the Bilayers format name of an image file or folder, e.g. 'tiff' or 'omezarr'."""
    ext = os.path.splitext(str(path).rstrip('\\/'))[1].lower().lstrip('.')
    return BILAYERS_FORMATS.get(ext, ext)


def write_bilayers_config(path, config):
    """Validate *config* where possible and write it to *path* as YAML; return *path*."""
    validate_bilayers_config(config)
    return write_yaml(path, config)


def validate_bilayers_config(config):
    """Convert *config* with biomero-schema's Bilayers adapter, if it is installed.

    The conversion validates the result as a BIOMERO workflow schema and raises if the
    config does not describe a valid workflow. Without biomero-schema, nothing is checked
    and None is returned.
    """
    try:
        from biomero_schema.adapters import parse_descriptor
    except ImportError:
        logger.info('biomero-schema is not installed; the workflow config is not validated')
        return None
    return parse_descriptor(config, name=config.get('algorithm_folder_name'))
