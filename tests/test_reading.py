"""Tests for reading the crates this package writes, as tools that ingest their data read them."""
import json
import os
import socket
import urllib.request
import warnings
from datetime import datetime, timezone
from pathlib import Path

import pytest
from rocrate.model.entity import Entity
from rocrate.rocrate import ROCrate

from fair_metadata_integration import (create_ro_crate, create_zarr_ro_crate, entity_path, read_crate,
                                       run_output_metadata, store_metadata)
from fair_metadata_integration import reading
from fair_metadata_integration.reading import CRATE_METADATA_NAME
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
        output = dest / f'{name.split(".", 1)[0]}_cp_masks.ome.tif'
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

    def test_correlation(self, tmp_path):
        # CLEM: an Airyscan image (moving) registered to the FIB-SEM store (fixed), a manual affine then a rigid fit
        store = make_ome_zarr_v3(tmp_path / 'fib-sem.ome.zarr')
        (store / 'affine.json').write_text('{}')
        moving, landmarks = tmp_path / 'lm' / 'airyscan.czi', tmp_path / 'landmarks.csv'
        moving.parent.mkdir()
        moving.write_bytes(b'CZI')
        landmarks.write_text('x,y,z\n')
        um = {'unit': 'µm', 'unit_code': 'http://purl.obolibrary.org/obo/UO_0000017'}
        images = {'fixed': store, 'moving': moving}
        create_zarr_ro_crate(store, gen_preview=False, find_record=False, correlation=[
            {'name': 'Manual affine', 'images': images, 'landmarks': landmarks, 'method': 'manual affine',
             'software': {'name': 'BigWarp'}, 'transform': store / 'affine.json', 'start_time': START},
            {'name': 'Rigid fit', 'images': images, 'landmarks': 'mitochondria as landmarks',
             'software': {'name': 'napari-clemreg', 'version': '0.2'}, 'method': 'automated rigid fit',
             'transform': 'zarr.json#/attributes/ome/coordinateTransformations/0',
             'error': {'value': 0.15, **um}, 'end_time': END}])

        entities = {entity.id: entity for entity in read_crate(store).get_entities()}
        assert entities['#correlation-1-fixed'].type == 'Role'
        assert entities['#correlation-1-fixed']['object'].id == './'
        assert entities['#landmarks.csv']['localPath'] == '../landmarks.csv'
        steps = store_metadata(store)['correlation']
        assert [step['name'] for step in steps] == ['Manual affine', 'Rigid fit']
        first, second = steps
        assert first['images'] == [{'role': 'fixed', 'name': 'fib-sem', 'path': '.'},
                                   {'role': 'moving', 'name': 'airyscan.czi', 'path': '../lm/airyscan.czi'}]
        assert first['landmarks'] == {'name': 'landmarks.csv', 'path': '../landmarks.csv'}
        assert first['transform'] == {'name': 'affine.json', 'path': 'affine.json'}
        assert (first['method'], first['software']) == ('manual affine', {'name': 'BigWarp'})
        assert first['start_time'] == START.astimezone().isoformat(timespec='seconds')
        assert second['landmarks'] == {'value': 'mitochondria as landmarks'}
        assert second['transform'] == {'value': 'zarr.json#/attributes/ome/coordinateTransformations/0'}
        assert second['software'] == {'name': 'napari-clemreg', 'version': '0.2'}
        assert second['error'] == {'name': 'registration error', 'value': 0.15, **um}
        assert 'correlation' not in store_metadata(converted_store(tmp_path))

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
        assert metadata['inputs'] == ['../inputs/tile.tif', '../inputs/tile10.tif']

    def test_unlisted_output(self, tmp_path):
        dest = run_crate(tmp_path, inputs=('a.tif', 'b.tif'), parameters=False)
        (dest / 'other.ome.tif').write_bytes(b'II*\x00')
        assert run_output_metadata(dest, 'other.ome.tif') is None
        assert run_output_metadata(dest, 'missing.tif') is None
        edit_graph(dest, lambda entities, graph: entities['#run'].update({'result': [{'@id': 'a_cp_masks.ome.tif'}]}))
        # listed by the root's hasPart only
        metadata = run_output_metadata(dest, 'b_cp_masks.ome.tif')
        assert metadata['output'] == 'b_cp_masks.ome.tif' and 'parameters' not in metadata
        assert run_output_metadata(tmp_path / 'inputs', 'a.tif') is None
        # the crate root is not an output, nor a file to read
        assert run_output_metadata(dest, '') is None and run_output_metadata(dest, './') is None
        with pytest.warns(UserWarning, match='not inside'):
            assert reading.crate_file(dest, './') is None

    def test_inputs_in_and_outside_the_crate(self, tmp_path):
        dest = run_crate(tmp_path, inputs=('a.tif',))
        (dest / 'in').mkdir()
        (dest / 'in' / 'b c.tif').write_bytes(b'II*\x00')

        def add_inputs(entities, graph):
            graph.append({'@id': 'in/b%20c.tif', '@type': 'File'})
            graph.append({'@id': 'https://example.org/d.tif', '@type': 'File'})
            graph.append({'@id': '#e.tif', '@type': 'File', 'name': 'e.tif'})
            entities['./']['hasPart'] += [{'@id': 'in/b%20c.tif'}, {'@id': 'https://example.org/d.tif'},
                                          {'@id': '#e.tif'}]
            entities['#run']['object'] = [{'@id': '#a.tif'}, {'@id': 'in/b%20c.tif'},
                                          {'@id': 'https://example.org/d.tif'}, {'@id': '#e.tif'}]

        edit_graph(dest, add_inputs)
        # a URL, or a file outside the crate without a localPath, has no path
        assert run_output_metadata(dest, 'a_cp_masks.ome.tif')['inputs'] == ['../inputs/a.tif', 'in/b c.tif']
        edit_graph(dest, lambda entities, graph: entities['#run'].update({'object': [{'@id': '#e.tif'}]}))
        assert 'inputs' not in run_output_metadata(dest, 'a_cp_masks.ome.tif')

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
        assert 'parameters' not in metadata and metadata['inputs']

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


def entity(identifier, **properties):
    """An entity of the id *identifier* with *properties*, in a crate of its own."""
    return Entity(ROCrate(), identifier, properties)


class TestHelpers:
    @pytest.mark.parametrize('value, expected', [
        ('tile.ome.tif', 'tile.ome.tif'), ('a/./b//c.tif', 'a/b/c.tif'), ('store.ome.zarr/', 'store.ome.zarr'),
        ('my%20tile.tif', 'my tile.tif'), ('a%2Fb.tif', 'a/b.tif'), ('./x.tif', 'x.tif'), ('a.tif#', 'a.tif'),
        ('a.tif?', 'a.tif'), ('', '.'), ('.', '.'), ('./', '.'), ('//', '.'), ('?', '.'), ('%2e', '.'),
        ('https://example.org/x.tif', None), ('file:///data/x.tif', None), ('s3:x.tif', None),
        ('//host/x.tif', None), ('x.tif?v=1', None), ('x.tif#part', None), ('#run', None), ('/data/x.tif', None),
        ('%2Fdata/x.tif', None), ('C:/data/x.tif', None), ('C:\\data\\x.tif', None), ('a\\b.tif', None),
        ('a%5Cb.tif', None), ('../x.tif', None), ('a/../../x.tif', None), ('a/../x.tif', None),
        ('%2e%2e/x.tif', None), ('a/%2E%2E', None), ('.../x.tif', '.../x.tif')])
    def test_entity_path_of_an_id(self, value, expected):
        assert entity_path(value) == expected

    def test_entity_path_of_an_entity(self):
        assert entity_path(entity('in/tile.tif')) == 'in/tile.tif'
        assert entity_path(entity('in/tile.tif'), name_only=True) == 'tile.tif'
        assert entity_path(entity('https://example.org/tile.tif'), name_only=True) is None
        outside = entity('#tile.tif', localPath='../inputs/tile.tif', name='other.tif')
        assert entity_path(outside) == '../inputs/tile.tif'
        assert entity_path(outside, name_only=True) == 'tile.tif'
        assert entity_path(entity('#t', localPath='C:\\inputs\\tile.tif'), name_only=True) == 'tile.tif'
        assert entity_path(entity('#t', localPath='inputs/store.ome.zarr/'), name_only=True) == 'store.ome.zarr'
        # without a localPath, a file outside the crate has only a name
        assert entity_path(entity('#t', name='tile.tif')) is None
        assert entity_path(entity('#t', name='tile.tif'), name_only=True) == 'tile.tif'
        assert entity_path(entity('#t', localPath=3)) is None
        assert entity_path(entity('#t', localPath=''), name_only=True) is None

    def test_read_crate_finds_the_crate_of_a_location(self, tmp_path):
        assert read_crate(tmp_path) is None
        assert read_crate(tmp_path / CRATE_METADATA_NAME) is None
        dest = run_crate(tmp_path)
        output = dest / 'tile_cp_masks.ome.tif'
        for location in (dest / CRATE_METADATA_NAME, dest, output, str(output)):
            assert read_crate(location).get('#run') is not None
        copy = tmp_path / 'copy.json'
        copy.write_text((dest / CRATE_METADATA_NAME).read_text(encoding='utf-8'), encoding='utf-8')
        assert read_crate(copy).get('#run') is not None
        # a store's own crate, when its parent folder has none
        store = converted_store(tmp_path / 'stores')
        assert read_crate(store).root_dataset.get('license') is not None

    @pytest.mark.parametrize('graph', [
        [{'@id': 'a.tif', '@type': 'File'}, {'@id': './a.tif', '@type': 'File'}],
        [{'@id': 'a/', '@type': 'Dataset'}, {'@id': 'a', '@type': 'Dataset'}],
        [{'@id': '#x', '@type': 'Thing'}, {'@id': '#x', '@type': 'Thing'}]])
    def test_read_crate_refuses_ids_of_one_entity(self, tmp_path, graph):
        path = tmp_path / CRATE_METADATA_NAME
        root = [{'@id': CRATE_METADATA_NAME, '@type': 'CreativeWork', 'about': {'@id': './'}},
                {'@id': './', '@type': 'Dataset', 'hasPart': [{'@id': entity['@id']} for entity in graph]}]
        path.write_text(json.dumps({'@context': 'https://w3id.org/ro/crate/1.1/context', '@graph': root + graph}),
                        encoding='utf-8')
        with pytest.raises(ValueError, match='Ambiguous'):
            read_crate(path)

    @pytest.mark.parametrize('content', ['{"@graph": [', '"text"', '{"@graph": [{"@id": 3}]}', '{"@graph": 1}'])
    def test_read_crate_refuses_what_is_not_a_crate(self, tmp_path, content):
        (tmp_path / CRATE_METADATA_NAME).write_text(content, encoding='utf-8')
        with pytest.raises(ValueError):
            read_crate(tmp_path)

    def test_read_crate_refuses_an_oversized_crate(self, tmp_path, monkeypatch):
        run_crate(tmp_path)
        monkeypatch.setattr(reading, 'MAX_CRATE_METADATA_SIZE', 10)
        with pytest.raises(ValueError, match='larger than 10 bytes'):
            read_crate(tmp_path / 'run')
