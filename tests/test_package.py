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

    def test_data_in_a_nested_crate_stamps_that_crate(self, tmp_path):
        store = store_with_crate(tmp_path / 'tile.ome.zarr')
        labels = store / 'labels' / 'mito'
        labels.mkdir(parents=True)
        (labels / 'zarr.json').write_text('{}')
        create_ro_crate(tmp_path, investigation=investigation(labels))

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

    def test_a_store_in_a_run_is_stamped_too(self, tmp_path):
        # as fair-segmentation writes a run: its folder is its crate, with the store it wrote nested in it
        package = tmp_path / 'package'
        run = package / 'run-1'
        store = store_with_crate(run / 'tile.ome.zarr')
        labels = store / 'labels' / 'mito'
        labels.mkdir(parents=True)
        (labels / 'zarr.json').write_text('{}')
        create_ro_crate(run, make_bilayers_config(tmp_path), output_paths=[labels])
        create_ro_crate(package, investigation=investigation(run))

        # the package lists the run; the run lists the store
        assert ids(read_entities(package)['#assay-em-tiles']['hasPart']) == ['run-1/']
        assert 'tile.ome.zarr/' in ids(read_entities(run)['./']['hasPart'])
        # each is part of the assay's record itself, so the store still says so without the run
        for crate in (run, store):
            assert read_entities(crate)['./']['isPartOf'] == {'@id': f'{SEEK}/assays/46'}
        assert f'{SEEK}/assays/46' in (store / 'ro-crate-preview.html').read_text(encoding='utf-8')
        # packaging again adds nothing
        create_ro_crate(package, investigation=investigation(run))
        assert read_entities(store)['./']['isPartOf'] == {'@id': f'{SEEK}/assays/46'}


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


class FakeSeek:
    """A SEEK instance answering like FAME: records by path, search, and the requests written to it."""

    def __init__(self, records):
        self.records = records
        self.written = []

    def urlopen(self, request, timeout=None):
        path = request.full_url.removeprefix(SEEK)
        if request.data is not None:
            assert request.get_header('Authorization') == 'Token secret', 'a write without the token'
            body = json.loads(request.data)['data']
            self.written.append((request.get_method(), path, body))
            if request.get_method() == 'POST':
                body = {**body, 'id': '99'}
                self.records['/data_files/99'] = body
            else:
                self.records[path] = {**self.records[path], **{key: {**self.records[path].get(key, {}), **value}
                                                               for key, value in body.items() if key != 'id'
                                                               and isinstance(value, dict)}}
            return io.BytesIO(json.dumps({'data': self.records.get(path, body)}).encode())
        if path.startswith('/search?'):
            data = [{'id': '46', 'type': 'assays', 'attributes': {'title': 'EM tiles'}, 'links': {'self': '/assays/46'}}]
            return io.BytesIO(json.dumps({'data': data}).encode())
        return io.BytesIO(json.dumps({'data': self.records[path], 'meta': {'base_url': SEEK}}).encode())


def fame_records():
    """An investigation as FAME holds it, with its REMBI extended metadata."""
    return {
        '/investigations/22': {'id': '22', 'type': 'investigations', 'attributes': {'title': 'T1D EM'},
                               'relationships': {'studies': {'data': [{'id': '20', 'type': 'studies'}]},
                                                 'projects': {'data': [{'id': '11', 'type': 'projects'}]}}},
        '/projects/11': {'id': '11', 'type': 'projects', 'attributes': {'default_license': 'CC0-1.0'}},
        '/studies/20': {'id': '20', 'type': 'studies', 'attributes': {
            'title': 'Pancreas', 'creators': [{'given_name': 'Ben', 'family_name': 'Giepmans',
                                               'orcid': 'https://orcid.org/0000-0001-5105-5915'}],
            'extended_attributes': {'extended_metadata_type_id': '21', 'attribute_map': {
                'keywords': 'Type 1 diabetes; Pancreas',
                'data_license': {'License': 'CC BY 4.0', 'License URL': 'https://creativecommons.org/licenses/by/4.0/'},
                'authors': [{'Name': 'Ben', 'Surname': 'Giepmans', 'ORCID': 'https://orcid.org/0000-0001-5105-5915'},
                            {'Name': 'Pascal', 'Surname': 'de Boer', 'Affiliation': 'UMCG'}],
                'publications': [{'Title': 'Large-scale EM database', 'Authors': 'de Boer P et al.',
                                  'DOI': '10.1038/s41597-020-0461-x', 'Year': 2020}],
                'funding': [{'Agency': 'JDRF', 'Grant ID': '5-SRA-2018-557-Q-R'}]}}},
            'relationships': {'assays': {'data': [{'id': '46', 'type': 'assays'}]}}},
        '/assays/46': {'id': '46', 'type': 'assays', 'attributes': {
            'title': 'EM tiles',
            'extended_attributes': {'extended_metadata_type_id': '20', 'attribute_map': {
                'protocol': 'Fixed and embedded in Epon.',
                'imaging': {'Imaging Instrument': 'Zeiss Supra 55', 'Imaging method': 'STEM',
                            'Imaging method ID': 'FBbi_00000380', 'Image acquisition parameters': '28 kV'},
                'number_of_pixels_x_y': None, 'number_of_z_stacks': None, 'number_of_channels': 3,
                'number_of_timepoints': None}}},
            'relationships': {'organisms': {'data': [{'id': '1', 'type': 'organisms'}]},
                              'samples': {'data': [{'id': '56', 'type': 'samples'}]},
                              'projects': {'data': [{'id': '11', 'type': 'projects'}]}}},
        '/assays/47': {'id': '47', 'type': 'assays', 'attributes': {'title': 'More tiles'},
                       'relationships': {'projects': {'data': [{'id': '11', 'type': 'projects'}]}}},
        '/organisms/1': {'id': '1', 'type': 'organisms', 'attributes': {
            'title': 'Homo sapiens', 'concept_uri': 'http://purl.bioontology.org/ontology/NCBITAXON/9606'}},
        '/samples/56': {'id': '56', 'type': 'samples', 'attributes': {
            'title': 'Donor pancreas', 'attribute_map': {'Name': 'Donor pancreas', 'Condition': 'Type 1 diabetes',
                                                         'Preparation protocol': None}}},
    }


class TestFame:
    @pytest.fixture()
    def seek(self, monkeypatch):
        seek = FakeSeek(fame_records())
        monkeypatch.setattr('fair_metadata_integration.seek.urlopen', seek.urlopen)
        return seek

    def test_metadata_entered_in_fame_is_packaged(self, seek, tmp_path):
        inv = investigation_from_seek(f'{SEEK}/investigations/22')
        study, assay = inv['studies'][0], inv['studies'][0]['assays'][0]
        assert [person['name'] for person in study['creators']] == ['Ben Giepmans', 'Pascal de Boer']
        assert inv['license']['url'] == 'https://creativecommons.org/publicdomain/zero/1.0/'
        (tmp_path / 'table.csv').write_text('a\n')
        assay['data'] = [str(tmp_path / 'table.csv')]
        create_ro_crate(tmp_path, investigation=inv)

        entities = read_entities(tmp_path)
        assert entities['./']['license'] == {'@id': 'https://creativecommons.org/publicdomain/zero/1.0/'}
        study_entity, assay_entity = entities['#study-20'], entities['#assay-46']
        orcid = 'https://orcid.org/0000-0001-5105-5915'
        assert ids(study_entity['creator']) == [orcid, '#person-Pascal%20de%20Boer']
        assert entities[orcid]['identifier'] == orcid
        assert ids(entities['./']['author']) == ids(study_entity['creator'])     # the investigation's, from its study
        assert entities['#person-Pascal%20de%20Boer']['affiliation'] == {'@id': '#organization-UMCG'}
        assert study_entity['license'] == {'@id': 'https://creativecommons.org/licenses/by/4.0/'}
        assert study_entity['keywords'] == 'Type 1 diabetes, Pancreas'
        assert entities['#grant-5-SRA-2018-557-Q-R']['funder'] == {'@id': '#organization-JDRF'}
        assert study_entity['citation'] == {'@id': 'https://doi.org/10.1038/s41597-020-0461-x'}
        assert entities['https://doi.org/10.1038/s41597-020-0461-x']['headline'] == 'Large-scale EM database'
        # the assay as the ISA RO-Crate profile has it: a process on the samples, executing the protocols
        assert entities['http://purl.obolibrary.org/obo/FBbi_00000380']['termCode'] == 'FBbi:00000380'
        assert assay_entity['measurementTechnique'] == {'@id': 'http://purl.obolibrary.org/obo/FBbi_00000380'}
        assert 'about' not in assay_entity
        process = entities[ids(assay_entity['mentions'])[0]]
        assert process['@type'] == 'LabProcess'
        assert ids(process['executesLabProtocol']) == ['#protocol-46', '#imaging-46']
        assert entities['#imaging-46']['labEquipment'] == 'Zeiss Supra 55'
        sample = entities[f'{SEEK}/samples/56']
        assert ids(process['object']) == [sample['@id']]
        values = {entities[ref]['name']: entities[ref] for ref in ids(sample['additionalProperty'])}
        assert values['Condition']['value'] == 'Type 1 diabetes'
        assert values['Organism']['valueReference'] == 'http://purl.bioontology.org/ontology/NCBITAXON/9606'
        context = json.loads((tmp_path / 'ro-crate-metadata.json').read_text(encoding='utf-8'))['@context']
        assert {'Sample', 'LabProcess', 'LabProtocol', 'executesLabProtocol'} <= set(context[1])

    def test_record_file_and_suggestions(self, seek, tmp_path, capsys):
        from fair_metadata_integration.cli import fmi_main
        fmi_main(['record', f'{SEEK}/assays/46', str(tmp_path)])
        record = json.loads((tmp_path / 'fame.json').read_text(encoding='utf-8'))
        assert record['data']['id'] == '46'
        fmi_main(['suggest', SEEK, 'pancreas'])
        assert f'{SEEK}/assays/46\tassays\tEM tiles' in capsys.readouterr().out

    def test_ingest_fills_in_only_empty_fields(self, seek, tmp_path):
        from fair_metadata_integration import crate_acquisition, ingest_crate
        store = make_ome_zarr_v3(tmp_path / 'tile.ome.zarr')
        create_zarr_ro_crate(store, part_of=f'{SEEK}/assays/46', gen_preview=False)
        values = crate_acquisition(store)
        assert values['record'] == f'{SEEK}/assays/46' and 'pixels_x_y' in values

        filled = ingest_crate(store, 'secret', dry_run=True)
        assert 'number_of_channels' not in filled and filled['number_of_pixels_x_y'] == values['pixels_x_y']
        assert seek.written == []
        ingest_crate(store, 'secret')
        method, path, body = seek.written[0]
        attribute_map = body['attributes']['extended_attributes']['attribute_map']
        assert (method, path) == ('PATCH', '/assays/46')
        # entered in FAME: kept
        assert attribute_map['number_of_channels'] == 3 and attribute_map['imaging']['Imaging Instrument'] == 'Zeiss Supra 55'
        assert attribute_map['number_of_pixels_x_y'] == values['pixels_x_y']
        assert body['attributes']['extended_attributes']['extended_metadata_type_id'] == '20'

    def test_ingest_takes_the_record_from_the_packaged_record_file(self, seek, tmp_path):
        from fair_metadata_integration import crate_acquisition, ingest_crate
        source = tmp_path / 'acquisition' / 'tile.tif'
        source.parent.mkdir()
        source.write_bytes(b'II*\x00')
        (source.parent / 'fame.json').write_text(json.dumps({'url': f'{SEEK}/assays/46'}))
        store = make_ome_zarr_v3(tmp_path / 'tile.ome.zarr')
        create_zarr_ro_crate(store, source_paths=[source], gen_preview=False)
        assert 'isPartOf' not in read_entities(store)['./']
        assert crate_acquisition(store)['record'] == f'{SEEK}/assays/46'
        assert ingest_crate(store, 'secret', dry_run=True)

        # without either, a record has to be given
        bare = make_ome_zarr_v3(tmp_path / 'bare.ome.zarr')
        create_zarr_ro_crate(bare, gen_preview=False)
        assert 'record' not in crate_acquisition(bare)
        with pytest.raises(ValueError, match='none was given'):
            ingest_crate(bare, 'secret')

    def test_link_submission(self, seek):
        from fair_metadata_integration import link_submission
        study_url = 'https://www.ebi.ac.uk/biostudies/BioImages/studies/S-BIAD217'
        assert link_submission(f'{SEEK}/assays/46', 'S-BIAD217', 'secret', license='CC-BY-4.0') == \
            f'{SEEK}/data_files/99'
        method, path, body = seek.written[0]
        assert (method, path) == ('POST', '/data_files')
        assert body['attributes']['content_blobs'][0]['url'] == study_url
        assert body['relationships'] == {'projects': {'data': [{'id': '11', 'type': 'projects'}]},
                                         'assays': {'data': [{'id': '46', 'type': 'assays'}]}}
        # run again, with one more assay: the same data file, linked to both
        seek.records['/assays/46']['relationships']['data_files'] = {'data': [{'id': '99', 'type': 'data_files'}]}
        link_submission([f'{SEEK}/assays/46', f'{SEEK}/assays/47'], 'S-BIAD217', 'secret')
        method, path, body = seek.written[1]
        assert (method, path) == ('PATCH', '/data_files/99')
        assert body['relationships']['assays']['data'] == [{'id': '46', 'type': 'assays'}, {'id': '47', 'type': 'assays'}]
        link_submission(f'{SEEK}/assays/46', 'S-BIAD217', 'secret')
        assert len(seek.written) == 2
