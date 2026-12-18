"""Tests for reading the crates this package writes, as tools that ingest their data read them."""
import json
import os
import socket
import urllib.request
import warnings
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from fair_metadata_integration import (CRATE_METADATA_NAME, artifact_stem, create_ro_crate, create_zarr_ro_crate,
                                       crate_metadata_path, input_file_name, local_path, read_crate,
                                       run_output_metadata, same_input_artifact, store_metadata)
from fair_metadata_integration import reading
from fair_metadata_integration.seek import packaged_record
from test_metadata_integration import make_bilayers_config, make_ome_zarr_v3, write_json

SEEK = 'https://seek.example.org'
SCHEMA = {'url': 'https://example.org/imaging-model.yaml', 'name': 'Imaging model', 'version': '2.0'}
CONVERTER = {'name': 'biomero-converter', 'url': 'https://github.com/NL-BioImaging/biomero-converter',
             'version': '0.10.2'}
CELLPOSE = {'name': 'cellpose', 'url': 'https://hub.docker.com/r/example/cellpose', 'version': '1.1.1'}
START, END = datetime(2026, 1, 2, 10, 0, tzinfo=timezone.utc), datetime(2026, 1, 2, 10, 5, tzinfo=timezone.utc)


def edit_graph(folder: Path, edit):
    """Apply *edit* to the crate graph in *folder*, given its entities by id and the graph."""
    path = folder / CRATE_METADATA_NAME
    metadata = json.loads(path.read_text(encoding='utf-8'))
    edit({entity['@id']: entity for entity in metadata['@graph']}, metadata['@graph'])
    path.write_text(json.dumps(metadata), encoding='utf-8')


def converted_store(tmp_path: Path, name='tile.ome.zarr', plate=False) -> Path:
    """An OME-Zarr store with its crate as biomero-converter writes it: from a source with a record file next to it,
    its acquisition metadata file, acquisition and conversion."""
    source = tmp_path / 'acquisition' / 'tile.lif'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b'LIF')
    (source.parent / 'fame.json').write_text(json.dumps({'url': f'{SEEK}/assays/46', 'name': 'EM tiles'}))
    store = tmp_path / name
    if plate:
        write_json(store / 'zarr.json', {'zarr_format': 3, 'node_type': 'group', 'attributes': {'ome': {
            'version': '0.5', 'plate': {'name': 'plate', 'rows': [{'name': 'A'}], 'columns': [{'name': '1'}],
                                        'wells': [{'path': 'A/1', 'rowIndex': 0, 'columnIndex': 0}]}}}})
    else:
        make_ome_zarr_v3(store)
    (store / 'acquisition-metadata.yaml').write_text('Instrument: {Manufacturer: Leica}\n')
    create_zarr_ro_crate(
        store, [store / 'acquisition-metadata.yaml'], metadata_conforms_to=SCHEMA, gen_preview=False,
        source_paths=[source],
        acquisition_metadata=[{'Instrument': {'Manufacturer': 'Leica Microsystems', 'Model': 'Stellaris 8',
                                              'SerialNumber': 8001}, 'AcquisitionDate': START},
                              {'AcquisitionDate': END}],
        derivation={'name': 'Conversion to OME-Zarr', 'end_time': END, 'software': CONVERTER})
    return store


def run_crate(tmp_path: Path, inputs=('tile.tif', 'tile10.tif'), parameters=True) -> Path:
    """A run's crate as bilayers-auto-container writes it: inputs outside it, the outputs copied into it."""
    source = tmp_path / 'inputs'
    source.mkdir(parents=True, exist_ok=True)
    input_paths = []
    for name in inputs:
        (source / name).write_bytes(b'II*\x00')
        input_paths.append(source / name)
    dest = tmp_path / 'run'
    dest.mkdir()
    outputs = []
    for name in inputs:
        output = dest / f'{artifact_stem(name)}_cp_masks.ome.tif'
        output.write_bytes(b'II*\x00')
        outputs.append(output)
    create_ro_crate(dest, make_bilayers_config(tmp_path), input_paths, outputs, gen_preview=False,
                    parameters={'model': 'MitoNet_v1'} if parameters else None, run_name='Cellpose run',
                    start_time=START, end_time=END, software=CELLPOSE)
    return dest


class TestStoreMetadata:
    def test_converted_image(self, tmp_path):
        store = converted_store(tmp_path)
        metadata = store_metadata(store)
        assert metadata['license'] == {'name': 'CC BY 4.0', 'url': 'https://creativecommons.org/licenses/by/4.0/'}
        assert metadata['record'] == {'url': f'{SEEK}/assays/46', 'source': 'record file'}
        assert metadata['acquisition'] == {
            'start_time': START.astimezone().isoformat(timespec='seconds'),
            'end_time': END.astimezone().isoformat(timespec='seconds'),
            'instrument': {'name': 'Stellaris 8', 'manufacturer': 'Leica Microsystems', 'model': 'Stellaris 8',
                           'serial_number': '8001'}}
        derivation = metadata['derivation']
        assert derivation['name'] == 'Conversion to OME-Zarr'
        assert derivation['end_time'] == END.astimezone().isoformat(timespec='seconds')
        assert derivation['software'] == CONVERTER
        assert derivation['sources'] == ['tile.lif']
        assert metadata['metadata_files'] == [{'path': 'acquisition-metadata.yaml', 'name': 'acquisition-metadata.yaml',
                                               'schema': SCHEMA}]

    def test_converted_plate_with_its_record_stated(self, tmp_path):
        store = converted_store(tmp_path, 'plate.ome.zarr', plate=True)
        edit_graph(store, lambda entities, graph: (
            entities['./'].update({'isPartOf': {'@id': f'{SEEK}/assays/47'}}),
            graph.append({'@id': f'{SEEK}/assays/47', '@type': 'CreativeWork', 'name': 'Plates'})))
        metadata = store_metadata(store)
        assert metadata['record'] == {'url': f'{SEEK}/assays/47', 'name': 'Plates', 'source': 'isPartOf'}
        assert metadata['acquisition']['instrument']['manufacturer'] == 'Leica Microsystems'

    def test_older_crate_and_no_crate(self, tmp_path):
        store = make_ome_zarr_v3(tmp_path / 'old.ome.zarr')
        create_zarr_ro_crate(store, gen_preview=False, find_record=False)
        assert set(store_metadata(store)) == {'license'}
        assert store_metadata(tmp_path) is None

    def test_record_file_outside_the_crate_is_not_read(self, tmp_path):
        store = converted_store(tmp_path)
        outside = tmp_path / 'fame.json'
        outside.write_text(json.dumps({'url': f'{SEEK}/assays/99'}))

        def point_outside(entities, graph):
            entities['fame.json']['@id'] = '../fame.json'
            entities['./']['hasPart'] = [part for part in entities['./']['hasPart'] if part['@id'] != 'fame.json'] \
                + [{'@id': '../fame.json'}]

        edit_graph(store, point_outside)
        with pytest.warns(UserWarning, match='not inside'):
            assert 'record' not in store_metadata(store)
        root = {'@id': './'}
        for identifier in ('../fame.json', str(outside), outside.as_uri()):
            with pytest.warns(UserWarning, match='not inside'):
                assert packaged_record(store, {identifier: {'about': root}}, root) is None
        assert packaged_record(store, {'fame.json': {'about': root}}, root) == f'{SEEK}/assays/46'

    def test_odd_ids_are_skipped(self, tmp_path):
        store = converted_store(tmp_path)
        # a null character cannot be in a path: an entity named so is not the record file, and is no reason to fail
        edit_graph(store, lambda entities, graph: (
            graph.append({'@id': 'a%00.tif', '@type': 'File', 'about': {'@id': './'}}),
            entities['./']['hasPart'].append({'@id': 'a%00.tif'})))
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            assert store_metadata(store)['record']['url'] == f'{SEEK}/assays/46'
        root = {'@id': './'}
        with pytest.warns(UserWarning, match='not inside'):
            assert packaged_record(store, {'a%00/fame.json': {'about': root}}, root) is None


class TestRunOutputMetadata:
    def test_output_of_a_run(self, tmp_path):
        dest = run_crate(tmp_path)
        metadata = run_output_metadata(dest, 'tile10_cp_masks.ome.tif')
        assert metadata['output'] == 'tile10_cp_masks.ome.tif'
        assert metadata['run'] == {'name': 'Cellpose run',
                                   'start_time': START.astimezone().isoformat(timespec='seconds'),
                                   'end_time': END.astimezone().isoformat(timespec='seconds')}
        assert metadata['workflow']['path'] == 'config.yaml'
        assert metadata['software'] == CELLPOSE
        assert metadata['parameters'] == {'model': 'MitoNet_v1'}
        # the longest input name the output's starts with: tile10, not tile
        assert metadata['input'] == 'tile10.tif' and 'input_count' not in metadata
        assert run_output_metadata(dest, 'tile_cp_masks.ome.tif')['input'] == 'tile.tif'
        assert 'workflow_id' not in metadata

    def test_unmatched_input_workflow_id_and_unlisted_output(self, tmp_path):
        dest = run_crate(tmp_path, inputs=('a.tif', 'b.tif'), parameters=False)
        (dest / 'other.ome.tif').write_bytes(b'II*\x00')
        assert run_output_metadata(dest, 'other.ome.tif') is None
        assert run_output_metadata(dest, 'missing.tif') is None
        edit_graph(dest, lambda entities, graph: entities['#run'].update({'biomero:workflowId': 'wf-1',
                                                                          'result': [{'@id': 'a_cp_masks.ome.tif'}]}))
        # listed by the root's hasPart only, and its name matches no input
        metadata = run_output_metadata(dest, 'b_cp_masks.ome.tif')
        assert metadata['workflow_id'] == 'wf-1' and 'parameters' not in metadata
        assert metadata['input'] == 'b.tif'
        edit_graph(dest, lambda entities, graph: entities['#b.tif'].update({'localPath': '../inputs/a.tif',
                                                                            'name': 'a.tif'}))
        metadata = run_output_metadata(dest, 'b_cp_masks.ome.tif')
        assert 'input' not in metadata and metadata['input_count'] == 2
        assert run_output_metadata(tmp_path / 'inputs', 'a.tif') is None

    def test_no_run(self, tmp_path):
        store = converted_store(tmp_path)
        assert run_output_metadata(store, 'acquisition-metadata.yaml') is None

    def test_parameters_outside_the_crate_are_not_read(self, tmp_path):
        dest = run_crate(tmp_path)
        (tmp_path / 'parameters.yaml').write_text('secret: 1\n')

        def point_outside(entities, graph):
            entities['parameters.yaml']['@id'] = '../parameters.yaml'
            entities['./']['hasPart'] = [part for part in entities['./']['hasPart']
                                         if part['@id'] != 'parameters.yaml'] + [{'@id': '../parameters.yaml'}]

        edit_graph(dest, point_outside)
        with pytest.warns(UserWarning, match='not inside'):
            assert 'parameters' not in run_output_metadata(dest, 'tile_cp_masks.ome.tif')

    @pytest.mark.parametrize('content', ['a: [1, 2\n', '!!python/object/apply:os.system [echo]\n',
                                         'a: &x [1, 2]\nb: *x\n'])
    def test_unreadable_parameters_are_skipped_with_a_warning(self, tmp_path, content):
        dest = run_crate(tmp_path)
        (dest / 'parameters.yaml').write_text(content)
        with pytest.warns(UserWarning, match='parameters.yaml: not read'):
            metadata = run_output_metadata(dest, 'tile_cp_masks.ome.tif')
        assert 'parameters' not in metadata and metadata['input'] == 'tile.tif'

    def test_inputs_of_one_name_in_two_folders_are_ambiguous(self, tmp_path):
        dest = run_crate(tmp_path, inputs=('tile.tif',))
        edit_graph(dest, lambda entities, graph: (
            graph.append(dict(entities['#tile.tif'], **{'@id': '#tile.tif-2', 'localPath': '../other/tile.tif'})),
            entities['#run'].update({'object': [{'@id': '#tile.tif'}, {'@id': '#tile.tif-2'}]})))
        metadata = run_output_metadata(dest, 'tile_cp_masks.ome.tif')
        assert 'input' not in metadata and metadata['input_count'] == 2

    def test_parameters_through_a_link_out_of_the_crate_are_not_read(self, tmp_path):
        dest = run_crate(tmp_path)
        (tmp_path / 'secret.yaml').write_text('secret: 1\n')
        (dest / 'parameters.yaml').unlink()
        try:
            os.symlink(tmp_path / 'secret.yaml', dest / 'parameters.yaml')
        except (OSError, NotImplementedError):
            pytest.skip('symbolic links cannot be made here')
        with pytest.warns(UserWarning, match='not inside'):
            assert 'parameters' not in run_output_metadata(dest, 'tile_cp_masks.ome.tif')


class TestSafety:
    def test_oversized_files_are_refused(self, tmp_path, monkeypatch):
        dest = run_crate(tmp_path)
        monkeypatch.setattr(reading, 'MAX_PARAMETERS_SIZE', 8)
        with pytest.raises(ValueError, match='larger than 8 bytes'):
            run_output_metadata(dest, 'tile_cp_masks.ome.tif')
        monkeypatch.setattr(reading, 'MAX_CRATE_METADATA_SIZE', 100)
        with pytest.raises(ValueError, match='larger than 100 bytes'):
            store_metadata(dest)

    def test_ambiguous_ids_are_refused(self, tmp_path):
        dest = run_crate(tmp_path)
        edit_graph(dest, lambda entities, graph: graph.append(dict(entities['#run'])))
        with pytest.raises(ValueError, match='Ambiguous'):
            read_crate(dest / CRATE_METADATA_NAME)
        with pytest.raises(ValueError, match='Ambiguous'):
            run_output_metadata(dest, 'tile_cp_masks.ome.tif')

    @pytest.mark.parametrize('content', ['[]', '{}', '{"@graph": [{"@type": "File"}]}', '{"@graph": ["a"]}',
                                         '{"@graph": {"@id": "./"}}', 'not json'])
    def test_what_is_not_a_crate_is_refused(self, tmp_path, content):
        (tmp_path / CRATE_METADATA_NAME).write_text(content)
        with pytest.raises(ValueError):
            read_crate(tmp_path / CRATE_METADATA_NAME)
        with pytest.raises(ValueError):
            store_metadata(tmp_path)

    def test_urls_are_never_fetched(self, tmp_path, monkeypatch):
        def no_network(*args, **kwargs):
            raise AssertionError('a crate was read from the network')

        monkeypatch.setattr(urllib.request, 'urlopen', no_network)
        monkeypatch.setattr(socket, 'create_connection', no_network)
        monkeypatch.setattr(socket.socket, 'connect', no_network)
        store = converted_store(tmp_path)

        def web_parts(entities, graph):
            url = 'https://example.org/data/tile.ome.tif'
            graph.append({'@id': url, '@type': 'File', 'name': 'tile.ome.tif', 'about': {'@id': './'},
                          'conformsTo': {'@id': SCHEMA['url']}})
            entities['./']['hasPart'].append({'@id': url})
            graph.append({'@id': 'https://example.org/fame.json', '@type': 'File', 'about': {'@id': './'}})
            entities['./']['hasPart'].append({'@id': 'https://example.org/fame.json'})

        edit_graph(store, web_parts)
        metadata = store_metadata(store)
        assert [item['path'] for item in metadata['metadata_files']] == ['acquisition-metadata.yaml']


class TestMovedHelpers:
    """The helpers moved from BIOMERO.shallower behave as they did there."""

    def test_local_path(self):
        assert local_path('tile.ome.zarr/labels/cells/') == 'tile.ome.zarr/labels/cells'
        assert local_path('a%20b.tif') == 'a b.tif'
        for value in ('https://example.org/a.tif', 's3://bucket/a', '/abs/a.tif', '../a.tif', 'a/../../b',
                      'a.tif?x=1', '#run', 'a\\b.tif', '//host/a'):
            assert local_path(value) is None, value

    def test_artifact_stem_and_same_input(self):
        assert artifact_stem('a/tile.OME.ZARR') == 'tile'
        assert artifact_stem('tile.ome.tiff') == 'tile' and artifact_stem('tile.csv') == 'tile.csv'
        assert same_input_artifact('tile.tif', 'run/tile.ome.zarr')
        assert not same_input_artifact('tile.tif', 'tile2.tif')
        assert not same_input_artifact(None, 'tile.tif') and not same_input_artifact('', '')

    def test_input_file_name(self):
        def entity(identifier, **properties):
            return SimpleNamespace(id=identifier, get=properties.get)

        assert input_file_name(entity('inputs/tile.tif')) == 'inputs/tile.tif'
        assert input_file_name(entity('https://example.org/tile.tif')) is None
        # an input outside the crate: by the name of its localPath, else its name, never its id
        assert input_file_name(entity('#tile.tif-2', localPath='..\\inputs\\tile.tif')) == 'tile.tif'
        assert input_file_name(entity('#tile.tif-2', name='tile.tif')) == 'tile.tif'
        assert input_file_name(entity('#x')) is None

    def test_crate_metadata_path(self, tmp_path):
        store = tmp_path / 'run' / 'tile.ome.zarr'
        store.mkdir(parents=True)
        assert crate_metadata_path(store) is None
        (store / CRATE_METADATA_NAME).write_text('{}')
        assert crate_metadata_path(store) == store / CRATE_METADATA_NAME
        (store.parent / CRATE_METADATA_NAME).write_text('{}')
        assert crate_metadata_path(store) == store.parent / CRATE_METADATA_NAME
