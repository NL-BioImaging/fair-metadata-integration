"""Tests for a crate as an ISA investigation (a package of a study), its links, and its nested crates."""
import io
import json
import warnings
from pathlib import Path

import pytest

from fair_metadata_integration import ISA_PROFILE, create_ro_crate, create_zarr_ro_crate, investigation_from_seek
from test_metadata_integration import make_bilayers_config, make_ome_zarr_v3

SEEK = 'https://seek.example.org'
RO_CRATE = {'@id': 'https://w3id.org/ro/crate'}


def read_entities(dest: Path) -> dict:
    metadata = json.loads((dest / 'ro-crate-metadata.json').read_text(encoding='utf-8'))
    return {entity['@id']: entity for entity in metadata['@graph']}


def as_list(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def ids(value):
    return [ref['@id'] for ref in as_list(value)]


def investigation(*data, study_path=None):
    return {'identifier': 't1d-em', 'name': 'EM of pancreas', 'description': 'EM of human pancreas',
            'url': f'{SEEK}/investigations/22',
            'studies': [{'identifier': 'pancreas', 'name': 'Pancreas', 'url': f'{SEEK}/studies/20',
                         **({'path': study_path} if study_path else {}),
                         'assays': [{'identifier': 'em-tiles', 'name': 'EM tiles', 'url': f'{SEEK}/assays/46',
                                     'data': [str(item) for item in data]}]}]}


def store_with_crate(path: Path) -> Path:
    """An OME-Zarr store with its own crate, as the converter writes it."""
    make_ome_zarr_v3(path)
    create_zarr_ro_crate(path)
    return path


class TestInvestigation:
    def test_root_studies_and_assays(self, tmp_path):
        (tmp_path / 'table.csv').write_text('a\n1\n')
        create_ro_crate(tmp_path, investigation=investigation(tmp_path / 'table.csv'))

        entities = read_entities(tmp_path)
        root = entities['./']
        assert root['additionalType'] == 'Investigation'
        assert root['identifier'] == 't1d-em'
        assert root['name'] == 'EM of pancreas'
        assert root['description'] == 'EM of human pancreas'
        assert root['sameAs'] == {'@id': f'{SEEK}/investigations/22'}
        assert ISA_PROFILE in ids(root['conformsTo'])
        assert entities[ISA_PROFILE]['@type'] == ['CreativeWork', 'Profile']
        # a flat folder: studies and assays are Datasets with local ids
        assert '#study-pancreas' in ids(root['hasPart'])
        study, assay = entities['#study-pancreas'], entities['#assay-em-tiles']
        assert (study['@type'], study['additionalType'], study['identifier']) == ('Dataset', 'Study', 'pancreas')
        assert study['sameAs'] == {'@id': f'{SEEK}/studies/20'}
        assert ids(study['hasPart']) == ['#assay-em-tiles']
        assert (assay['additionalType'], assay['name']) == ('Assay', 'EM tiles')
        assert ids(assay['hasPart']) == ['table.csv']
        # the data stays a data entity: a part of the root too
        assert 'table.csv' in ids(root['hasPart'])
        assert not (tmp_path / 'studies').exists()

    def test_study_with_a_folder_has_it_as_id(self, tmp_path):
        (tmp_path / 'pancreas').mkdir()
        create_ro_crate(tmp_path, investigation=investigation(study_path='pancreas'))

        entities = read_entities(tmp_path)
        assert entities['pancreas/']['additionalType'] == 'Study'
        assert 'pancreas/' in ids(entities['./']['hasPart'])

    def test_study_folder_must_exist(self, tmp_path):
        with pytest.raises(ValueError, match='folder of study pancreas'):
            create_ro_crate(tmp_path, investigation=investigation(study_path='pancreas'))

    @pytest.mark.parametrize('broken', [{}, {'identifier': 'x', 'studies': [{'name': 'no id'}]},
                                        {'identifier': 'x', 'assays': [{'name': 'no id'}]}])
    def test_identifiers_are_required(self, tmp_path, broken):
        with pytest.raises(ValueError, match='identifier'):
            create_ro_crate(tmp_path, investigation=broken)

    def test_record_urls_as_identifiers_give_short_local_ids(self, tmp_path):
        create_ro_crate(tmp_path, investigation={'identifier': f'{SEEK}/investigations/22', 'studies': [
            {'identifier': f'{SEEK}/studies/20', 'assays': [{'identifier': f'{SEEK}/assays/46'}]}]})

        entities = read_entities(tmp_path)
        assert entities['#study-20']['identifier'] == f'{SEEK}/studies/20'
        assert '#assay-46' in entities

    def test_data_outside_the_package_is_referenced(self, tmp_path):
        outside = tmp_path / 'raw' / 'tile1.tif'
        outside.parent.mkdir()
        outside.write_bytes(b'tiff')
        package = tmp_path / 'package'
        package.mkdir()
        url = 'https://zenodo.org/records/1/files/tile2.tif'
        create_ro_crate(package, investigation=investigation(outside, url))

        entities = read_entities(package)
        assert ids(entities['#assay-em-tiles']['hasPart']) == ['#tile1.tif', url]
        assert entities['#tile1.tif']['localPath'] == '../raw/tile1.tif'


class TestSingleRun:
    def test_run_in_a_flat_package(self, tmp_path):
        raw = tmp_path / 'tile.tif'
        raw.write_bytes(b'tiff')
        package = tmp_path / 'package'
        store = store_with_crate(package / 'tile.ome.zarr')
        labels = store / 'labels' / 'mito'
        labels.mkdir(parents=True)
        (labels / 'zarr.json').write_text('{}')
        create_ro_crate(package, make_bilayers_config(tmp_path), [raw], [labels],
                        investigation=investigation(store))

        entities = read_entities(package)
        root = entities['./']
        assert root['additionalType'] == 'Investigation'
        assert {ISA_PROFILE, 'https://w3id.org/ro/wfrun/process/0.6'} <= set(ids(root['conformsTo']))
        assay = entities['#assay-em-tiles']
        assert ids(assay['hasPart']) == ['tile.ome.zarr/']
        assert ids(assay['mentions']) == ['#run']
        # the store is described as a whole, a nested crate holding the run's result
        nested = entities['tile.ome.zarr/']
        assert RO_CRATE in as_list(nested['conformsTo'])
        assert 'tile.ome.zarr/labels/mito/' in ids(nested['hasPart'])
        assert 'tile.ome.zarr/' in ids(root['hasPart'])
        assert entities['https://w3id.org/ro/crate']['@type'] == ['CreativeWork', 'Profile']

    def test_nested_crate_is_stamped_part_of_its_assay(self, tmp_path):
        store = store_with_crate(tmp_path / 'tile.ome.zarr')
        before = read_entities(store)
        create_ro_crate(tmp_path, investigation=investigation(store))

        after = read_entities(store)
        assert after['./']['isPartOf'] == {'@id': f'{SEEK}/assays/46'}
        assert after[f'{SEEK}/assays/46'] == {'@id': f'{SEEK}/assays/46', '@type': 'CreativeWork',
                                              'name': 'EM tiles'}
        # nothing else of it changes
        del after['./']['isPartOf'], after[f'{SEEK}/assays/46']
        assert after == before
        assert f'{SEEK}/assays/46' in (store / 'ro-crate-preview.html').read_text(encoding='utf-8')
        # stamping again adds nothing
        create_ro_crate(tmp_path, investigation=investigation(store))
        assert read_entities(store)['./']['isPartOf'] == {'@id': f'{SEEK}/assays/46'}


class TestSeveralRuns:
    def test_runs_and_a_store_as_nested_crates(self, tmp_path):
        package = tmp_path / 'package'
        runs = []
        for number in (1, 2):
            run = package / f'run-{number}'
            config = make_bilayers_config(tmp_path)
            output = run / 'result.csv'
            output.parent.mkdir(parents=True)
            output.write_text('a\n1\n')
            create_ro_crate(run, config, output_paths=[output])
            runs.append(run)
        store = store_with_crate(package / 'tile3.ome.zarr')
        create_ro_crate(package, investigation=investigation(*runs, store))

        entities = read_entities(package)
        assay = entities['#assay-em-tiles']
        assert ids(assay['hasPart']) == ['run-1/', 'run-2/', 'tile3.ome.zarr/']
        for part in ('run-1/', 'run-2/', 'tile3.ome.zarr/'):
            assert RO_CRATE in as_list(entities[part]['conformsTo'])
        assert 'mentions' not in assay
        for nested in (*runs, store):
            assert read_entities(nested)['./']['isPartOf'] == {'@id': f'{SEEK}/assays/46'}
        page = (package / 'ro-crate-preview.html').read_text(encoding='utf-8')
        assert '<h2>Studies and assays</h2>' in page
        assert page.count('its crate</a>') == 3
        assert 'href="run-1/ro-crate-preview.html"' in page


class TestConversionPackage:
    def test_store_is_the_package(self, tmp_path):
        store = make_ome_zarr_v3(tmp_path / 'tile.ome.zarr')
        (store / 'acquisition-metadata.yaml').write_text('instrument: EM\n')
        inv = investigation()
        del inv['studies'][0]['assays'][0]['data']
        create_zarr_ro_crate(store, metadata_paths=[store / 'acquisition-metadata.yaml'],
                             acquisition_metadata=[{'AcquisitionDate': '2026-01-01T10:00:00'}],
                             derivation={'name': 'Conversion to OME-Zarr'}, investigation=inv,
                             part_of=f'{SEEK}/assays/46')

        entities = read_entities(store)
        root = entities['./']
        assert root['additionalType'] == 'Investigation'
        assert root['name'] == 'EM of pancreas'
        assert root['isPartOf'] == {'@id': f'{SEEK}/assays/46'}
        assert {'https://ngff.openmicroscopy.org/0.5/', ISA_PROFILE} <= set(ids(root['conformsTo']))
        # the store is the root: its assay mentions how it was made
        assert ids(entities['#assay-em-tiles']['mentions']) == ['#acquisition', '#derivation']
        page = (store / 'ro-crate-preview.html').read_text(encoding='utf-8')
        assert '<h2>Studies and assays</h2>' in page


class TestPartOf:
    @pytest.mark.parametrize('part_of, expected', [
        (f'{SEEK}/assays/46', [f'{SEEK}/assays/46']),
        ({'url': f'{SEEK}/assays/46', 'name': 'EM tiles'}, [f'{SEEK}/assays/46']),
        ([f'{SEEK}/assays/46', f'{SEEK}/projects/11'], [f'{SEEK}/assays/46', f'{SEEK}/projects/11'])])
    def test_part_of(self, tmp_path, part_of, expected):
        create_ro_crate(tmp_path, part_of=part_of)

        entities = read_entities(tmp_path)
        assert ids(entities['./']['isPartOf']) == expected
        assert entities[expected[0]]['@type'] == 'CreativeWork'

    def test_zarr_crate_part_of(self, tmp_path):
        store = make_ome_zarr_v3(tmp_path / 'tile.ome.zarr')
        create_zarr_ro_crate(store, part_of={'url': f'{SEEK}/assays/46', 'name': 'EM tiles'})

        entities = read_entities(store)
        assert entities['./']['isPartOf'] == {'@id': f'{SEEK}/assays/46'}
        assert entities[f'{SEEK}/assays/46']['name'] == 'EM tiles'
        assert 'EM tiles' in (store / 'ro-crate-preview.html').read_text(encoding='utf-8')


class TestUndescribedFiles:
    def test_files_not_described_are_listed(self, tmp_path):
        (tmp_path / 'described.csv').write_text('a\n')
        (tmp_path / 'forgotten.png').write_bytes(b'png')
        store_with_crate(tmp_path / 'tile.ome.zarr')
        with pytest.warns(UserWarning, match='does not describe: forgotten.png$'):
            create_ro_crate(tmp_path, investigation=investigation(tmp_path / 'described.csv',
                                                                  tmp_path / 'tile.ome.zarr'))

    def test_no_warning_when_all_is_described(self, tmp_path):
        (tmp_path / 'described.csv').write_text('a\n')
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            create_ro_crate(tmp_path, investigation=investigation(tmp_path / 'described.csv'))


class TestSeek:
    RECORDS = {
        '/investigations/22': {'id': '22', 'type': 'investigations',
                               'attributes': {'title': 'T1D EM', 'description': 'EM of pancreas'},
                               'relationships': {'studies': {'data': [{'id': '20', 'type': 'studies'}]}}},
        '/studies/20': {'id': '20', 'type': 'studies', 'attributes': {'title': 'Pancreas', 'description': ''},
                        'relationships': {'assays': {'data': [{'id': '46', 'type': 'assays'}]}}},
        '/assays/46': {'id': '46', 'type': 'assays', 'attributes': {'title': 'EM tiles'}},
    }

    @pytest.fixture()
    def requests(self, monkeypatch):
        requests = []

        def urlopen(request, timeout=None):
            requests.append(request)
            path = request.full_url.removeprefix(SEEK)
            return io.BytesIO(json.dumps({'data': self.RECORDS[path]}).encode())
        monkeypatch.setattr('fair_metadata_integration.seek.urlopen', urlopen)
        return requests

    def test_investigation_with_its_studies_and_assays(self, requests):
        result = investigation_from_seek(f'{SEEK}/investigations/22')

        assert result == {
            'identifier': f'{SEEK}/investigations/22', 'url': f'{SEEK}/investigations/22', 'name': 'T1D EM',
            'description': 'EM of pancreas',
            'studies': [{'identifier': f'{SEEK}/studies/20', 'url': f'{SEEK}/studies/20', 'name': 'Pancreas',
                         'assays': [{'identifier': f'{SEEK}/assays/46', 'url': f'{SEEK}/assays/46',
                                     'name': 'EM tiles'}]}]}
        assert requests[0].get_header('Accept') == 'application/vnd.api+json'
        assert requests[0].get_header('Authorization') is None

    def test_token_is_sent(self, requests):
        investigation_from_seek(f'{SEEK}/investigations/22', token='secret')
        assert all(request.get_header('Authorization') == 'Token secret' for request in requests)

    def test_result_packages(self, requests, tmp_path):
        inv = investigation_from_seek(f'{SEEK}/investigations/22')
        (tmp_path / 'table.csv').write_text('a\n')
        inv['studies'][0]['assays'][0]['data'] = [str(tmp_path / 'table.csv')]
        create_ro_crate(tmp_path, investigation=inv)

        entities = read_entities(tmp_path)
        assert ids(entities['#assay-46']['hasPart']) == ['table.csv']
        assert entities['#assay-46']['sameAs'] == {'@id': f'{SEEK}/assays/46'}
