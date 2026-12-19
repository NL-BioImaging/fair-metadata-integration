"""Write the files a crate records: the run's parameter values, lists of paths, and YAML in general."""
from collections.abc import Mapping
import csv
import os
from pathlib import Path

import yaml

# The names the files a run's crate holds are given by default
WORKFLOW_CONFIG_NAME = 'config.yaml'
PARAMETERS_FILE_NAME = 'parameters.yaml'


def plain_value(value):
    """*value* as YAML can write it: scalars as they are, anything else (e.g. a Path) as text.

    Mappings, lists and tuples keep their structure, with their items made plain.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): plain_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain_value(item) for item in value]
    return str(value)


def write_yaml(path, data):
    """Write *data* to *path* as YAML, keeping the order it is given in; return *path*.

    The folder of *path* is created if it does not exist.
    """
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as file:
        yaml.safe_dump(data, file, sort_keys=False, allow_unicode=True)
    return path


def write_path_list(path, file_paths, folder=None):
    """Write *file_paths* to the CSV file *path*, a 'path' column, relative to *folder* when given; return *path*."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as file:
        writer = csv.writer(file)
        writer.writerow(['path'])
        for file_path in file_paths:
            if folder is None and '://' in str(file_path):     # a URL, as it is
                writer.writerow([str(file_path)])
                continue
            resolved = Path(file_path).resolve()
            writer.writerow([(resolved.relative_to(folder) if folder is not None else resolved).as_posix()])
    return path


def write_parameters(dest_path, values, file_name=PARAMETERS_FILE_NAME, config=None):
    """Write the parameter values of a run to *file_name* in the folder *dest_path*; return its path.

    *values* is a mapping of names to values, which can be grouped under keys of your own
    (e.g. by section); the path returned can be given to ``create_ro_crate(parameters=...)``.
    With the run's Bilayers *config* (a mapping), the values of its ``secret`` entries are left out.
    """
    if not isinstance(values, Mapping):
        raise ValueError(f'Parameter values must be a mapping of names to values, not {type(values).__name__}')
    if config is not None:
        from .bilayers import without_secrets
        values = without_secrets(config, values)
    return write_yaml(os.path.join(dest_path, file_name), plain_value(values))
