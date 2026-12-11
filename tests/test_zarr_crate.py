"""Tests for crates without a workflow, and for the crate in an OME-Zarr store."""
import json
from pathlib import Path

import pytest
from rocrate.rocrate import ROCrate

from fair_metadata_integration import create_ro_crate, create_zarr_ro_crate, get_ome_zarr_version
from fair_metadata_integration.provenance import find_metadata_value
from test_metadata_integration import make_bilayers_config, make_ome_zarr_v2, make_ome_zarr_v3, write_json

NGFF_05 = 'https://ngff.openmicroscopy.org/0.5/'
NGFF_04 = 'https://ngff.openmicroscopy.org/0.4/'
ZARR_FORMAT = {'@id': 'http://edamontology.org/format_3915'}
SCHEMA = {'url': 'https://example.org/imaging-model.yaml', 'name': 'Imaging model', 'version': '2.0'}


def read_entities(dest: Path) -> dict:
    metadata = json.loads((dest / 'ro-crate-metadata.json').read_text())
    return {entity['@id']: entity for entity in metadata['@graph']}


def as_list(value):
    return value if isinstance(value, list) else [value]


class TestOmeZarrVersion:
    def test_v3(self, tmp_path):
        assert get_ome_zarr_version(make_ome_zarr_v3(tmp_path / 'a.ome.zarr')) == '0.5'

    def test_v2_from_multiscales(self, tmp_path):
        assert get_ome_zarr_version(make_ome_zarr_v2(tmp_path / 'a.ome.zarr')) == '0.4'

    def test_bioformats2raw_from_series(self, tmp_path):
        store = tmp_path / 'a.ome.zarr'
        write_json(store / '.zattrs', {'bioformats2raw.layout': 3})
        write_json(store / '0' / '.zattrs', {'multiscales': [{'version': '0.4'}]})
        assert get_ome_zarr_version(store) == '0.4'

    def test_not_a_store(self, tmp_path):
        assert get_ome_zarr_version(tmp_path) is None


class TestCrateWithoutWorkflow:
    def test_data_only(self, tmp_path):
        data = tmp_path / 'crate' / 'table.csv'
        data.parent.mkdir()
        data.write_text('a,b\n1,2\n')

        create_ro_crate(tmp_path / 'crate', output_paths=[data], name='Tables', description='Some data')

        entities = read_entities(tmp_path / 'crate')
        root = entities['./']
        assert (root['name'], root['description']) == ('Tables', 'Some data')
        assert 'mainEntity' not in root
        assert '#run' not in entities
        assert {'@id': 'table.csv'} in as_list(root['hasPart'])

    def test_parameters_need_a_workflow(self, tmp_path):
        with pytest.raises(ValueError):
            create_ro_crate(tmp_path / 'crate', parameters={'a': 1})

    def test_ome_zarr_inputs_conform_to_their_version(self, tmp_path):
        store = make_ome_zarr_v3(tmp_path / 'input.ome.zarr')
        dest = tmp_path / 'crate'

        create_ro_crate(dest, make_bilayers_config(tmp_path), [store], gen_preview=False)

        entities = read_entities(dest)
        assert {'@id': NGFF_05} in as_list(entities['#input.ome.zarr']['conformsTo'])
        assert entities[NGFF_05]['version'] == '0.5'


class TestCreateZarrRoCrate:
    @pytest.fixture()
    def store(self, tmp_path):
        store = make_ome_zarr_v3(tmp_path / 'cells.ome.zarr')
        (store / 'acquisition-metadata.yaml').write_text('instrument: EM\n')
        return store

    def test_root_is_the_store(self, store):
        create_zarr_ro_crate(store)

        root = read_entities(store)['./']
        assert root['name'] == 'cells'
        assert root['description'] == 'OME-Zarr image'
        assert ZARR_FORMAT in as_list(root['encodingFormat'])
        assert {'@id': NGFF_05} in as_list(root['conformsTo'])
        assert (store / 'ro-crate-preview.html').exists()

    def test_preview_summarises_the_store(self, store):
        labels = store / 'labels'
        (labels / 'nuclei').mkdir(parents=True)
        (labels / 'zarr.json').write_text(json.dumps({'zarr_format': 3, 'node_type': 'group',
                                                      'attributes': {'ome': {'labels': ['nuclei']}}}))
        create_zarr_ro_crate(store)

        page = (store / 'ro-crate-preview.html').read_text(encoding='utf-8')
        root_section = page[page.index('<h2>Root dataset</h2>'):]
        root_section = root_section[:root_section.index('</section>')]
        assert '<strong>OME-Zarr 0.5</strong>' in root_section
        assert 'Axes: c, y (micrometer), x (micrometer)' in root_section
        assert 'Label images: nuclei' in root_section
        assert '>open</a>' not in root_section

    def test_preview_of_a_crate_that_is_no_store_has_no_summary(self, tmp_path):
        create_ro_crate(tmp_path)
        page = (tmp_path / 'ro-crate-preview.html').read_text(encoding='utf-8')
        assert 'class="details"' not in page

    def test_store_is_left_as_it_is(self, store):
        before = {p.relative_to(store): p.read_bytes() for p in store.rglob('*') if p.is_file()}
        create_zarr_ro_crate(store, gen_preview=False)
        after = {p.relative_to(store): p.read_bytes() for p in store.rglob('*') if p.is_file()}
        assert set(after) - set(before) == {Path('ro-crate-metadata.json')}
        assert all(after[path] == content for path, content in before.items())

    def test_metadata_files_are_about_the_store_and_conform_to_their_schema(self, store):
        create_zarr_ro_crate(store, [store / 'acquisition-metadata.yaml'], metadata_conforms_to=SCHEMA)

        entities = read_entities(store)
        metadata_file = entities['acquisition-metadata.yaml']
        assert metadata_file['about'] == {'@id': './'}
        assert metadata_file['conformsTo'] == {'@id': SCHEMA['url']}
        assert entities[SCHEMA['url']]['version'] == '2.0'
        assert {'@id': 'acquisition-metadata.yaml'} in as_list(entities['./']['hasPart'])

    def test_description_mentions_labels_and_can_be_given(self, store):
        (store / 'labels').mkdir()
        create_zarr_ro_crate(store, gen_preview=False)
        assert read_entities(store)['./']['description'] == 'OME-Zarr image with labels'

        create_zarr_ro_crate(store, description='Segmented cells', gen_preview=False)
        assert read_entities(store)['./']['description'] == 'Segmented cells'

    def test_given_version_is_used(self, tmp_path):
        store = tmp_path / 'plain.zarr'
        store.mkdir()
        create_zarr_ro_crate(store, ome_version='0.4', gen_preview=False)
        assert {'@id': NGFF_04} in as_list(read_entities(store)['./']['conformsTo'])

    def test_given_version_differing_from_the_store_warns(self, store):
        with pytest.warns(UserWarning, match='0.5'):
            create_zarr_ro_crate(store, ome_version='0.4', gen_preview=False)
        assert {'@id': NGFF_04} in as_list(read_entities(store)['./']['conformsTo'])

    def test_unknown_version_warns(self, tmp_path):
        store = tmp_path / 'plain.zarr'
        store.mkdir()
        with pytest.warns(UserWarning, match='unknown'):
            create_zarr_ro_crate(store, gen_preview=False)
        assert 'conformsTo' not in read_entities(store)['./']

    def test_store_must_exist(self, tmp_path):
        with pytest.raises(ValueError):
            create_zarr_ro_crate(tmp_path / 'missing.ome.zarr')

    def test_metadata_must_be_in_the_store(self, store, tmp_path):
        outside = tmp_path / 'metadata.yaml'
        outside.write_text('a: 1\n')
        with pytest.raises(ValueError):
            create_zarr_ro_crate(store, [outside])


OME_METADATA = {'Instrument': {'Microscope': {'Manufacturer': 'Zeiss', 'Model': 'Crossbeam', 'SerialNumber': 1234}},
                'Image': {'Name': 'tile', 'AcquisitionDate': '2026-01-02T03:04:05'}}
TIFF_METADATA = {'Make': 'FEI', 'Model': 'Helios', 'DateTime': '2026:01:02 04:00:00'}
SOFTWARE = {'name': 'muvis-align', 'url': 'https://github.com/ccp-volume-em/muvis-align', 'version': '1.2'}


class TestStoreProvenance:
    def test_sources_acquisition_derivation_and_measurements(self, tmp_path):
        store = make_ome_zarr_v3(tmp_path / 'output' / 'fused.ome.zarr')
        source_paths = [tmp_path / 'tile1.tiff', tmp_path / 'tile2.tiff']
        for path in source_paths:
            path.write_bytes(b'II*\x00')

        create_zarr_ro_crate(store, source_paths=source_paths, acquisition_metadata=[OME_METADATA, TIFF_METADATA],
                             derivation={'name': 'Fusion to OME-Zarr', 'software': SOFTWARE,
                                         'end_time': '2026-11-05T16:00:00'},
                             measurements={'ncc': 0.75, 'nmi': {'value': 0.5, 'description': 'Registration nmi'}},
                             gen_preview=False)

        entities = read_entities(store)
        # deliberately not in the crate: a local id, and where it is relative to the store
        sources = [{'@id': '#tile1.tiff'}, {'@id': '#tile2.tiff'}]
        root = entities['./']
        assert root['isBasedOn'] == sources
        assert all(source in as_list(root['hasPart']) for source in sources)
        assert not (store / 'tile1.tiff').exists()
        assert entities['#tile1.tiff']['@type'] == 'File'
        assert entities['#tile1.tiff']['localPath'] == '../../tile1.tiff'
        ROCrate(store)
        assert root['mentions'] == [{'@id': '#acquisition'}, {'@id': '#derivation'}]
        assert root['datePublished'] == '2026-11-05T16:00:00'

        acquisition = entities['#acquisition']
        assert acquisition['instrument'] == {'@id': '#instrument-zeiss-crossbeam-1234'}
        assert acquisition['result'] == sources
        # the TIFF DateTime is read as such
        assert (acquisition['startTime'], acquisition['endTime']) == ('2026-01-02T03:04:05', '2026-01-02T04:00:00')
        assert entities['#instrument-zeiss-crossbeam-1234'] == {
            '@id': '#instrument-zeiss-crossbeam-1234', '@type': 'IndividualProduct',
            'manufacturer': 'Zeiss', 'name': 'Crossbeam', 'serialNumber': '1234'}

        derivation = entities['#derivation']
        assert derivation['name'] == 'Fusion to OME-Zarr'
        assert derivation['instrument'] == {'@id': SOFTWARE['url']}
        assert derivation['object'] == sources
        assert derivation['result'] == {'@id': './'}

        assert root['variableMeasured'] == [{'@id': '#measurement-ncc'}, {'@id': '#measurement-nmi'}]
        assert entities['#measurement-ncc'] == {'@id': '#measurement-ncc', '@type': 'PropertyValue',
                                                'name': 'ncc', 'value': 0.75}
        assert entities['#measurement-nmi']['description'] == 'Registration nmi'

    @pytest.mark.parametrize('list_file', [None, 'sources.csv'])
    def test_group_of_sources_is_a_dataset(self, tmp_path, list_file):
        store = make_ome_zarr_v3(tmp_path / 'output' / 'fused.ome.zarr')
        source_paths = [tmp_path / 'tiles' / 'tile1.tiff', tmp_path / 'tiles' / 'tile2.tiff']
        source_paths[0].parent.mkdir()
        for path in source_paths:
            path.write_bytes(b'II*\x00')

        create_zarr_ro_crate(store, source_paths=[{'name': 'Source tiles', 'paths': source_paths,
                                                   'list_file': list_file}],
                             derivation={'name': 'Fusion to OME-Zarr'}, gen_preview=False)

        entities = read_entities(store)
        group_id = '#dataset-Source%20tiles'
        assert entities[group_id]['localPath'] == '../../tiles'
        assert entities['./']['isBasedOn'] == {'@id': group_id}
        assert entities['#derivation']['object'] == {'@id': group_id}
        if list_file:
            assert (store / list_file).read_text().splitlines() == ['path', 'tile1.tiff', 'tile2.tiff']
            assert entities[list_file]['about'] == {'@id': group_id}
            assert 'hasPart' not in entities[group_id]
        else:
            assert entities[group_id]['hasPart'] == [{'@id': '#tile1.tiff'}, {'@id': '#tile2.tiff'}]
        assert entities[group_id]['@type'] == 'Dataset'
        assert {'@id': group_id} in as_list(entities['./']['hasPart'])
        ROCrate(store)

    def test_sources_of_the_same_name(self, tmp_path):
        # tile1.tiff in two folders: two entities, each where it is
        store = make_ome_zarr_v3(tmp_path / 'fused.ome.zarr')
        source_paths = [tmp_path / 'a' / 'tile1.tiff', tmp_path / 'b' / 'tile1.tiff']
        for path in source_paths:
            path.parent.mkdir()
            path.write_bytes(b'II*\x00')

        create_zarr_ro_crate(store, source_paths=source_paths + source_paths[:1], gen_preview=False)

        entities = read_entities(store)
        assert entities['./']['isBasedOn'] == [{'@id': '#tile1.tiff'}, {'@id': '#tile1.tiff-2'}, {'@id': '#tile1.tiff'}]
        assert entities['#tile1.tiff']['localPath'] == '../a/tile1.tiff'
        assert entities['#tile1.tiff-2']['localPath'] == '../b/tile1.tiff'
        assert entities['#tile1.tiff']['contentSize'] == '4'
        ROCrate(store)

    def test_preview_summarises_and_links_sources(self, tmp_path):
        # a source is not in the crate, but the preview still lists it with the files, linked where it is
        store = make_ome_zarr_v3(tmp_path / 'output' / 'fused.ome.zarr')
        source = make_ome_zarr_v3(tmp_path / 'raw scan.ome.zarr')

        create_zarr_ro_crate(store, source_paths=[source])

        page = (store / 'ro-crate-preview.html').read_text(encoding='utf-8')
        files = page[page.index('<h2>Files and folders</h2>'):page.index('<h2>Contextual entities</h2>')]
        assert '#raw%20scan.ome.zarr' in files
        assert '<a href="../../raw%20scan.ome.zarr">open</a>' in files

    def test_sources_on_the_web(self, tmp_path, monkeypatch):
        # a published source is given by its URL, its id: nothing is downloaded
        import urllib.request
        monkeypatch.setattr(urllib.request, 'urlopen', lambda *args, **kwargs: pytest.fail('downloaded'))
        store = make_ome_zarr_v3(tmp_path / 'fused.ome.zarr')
        local_copy = make_ome_zarr_v3(tmp_path / 'downloaded-here' / 'scan.ome.zarr')
        tiff_url = 'https://zenodo.org/records/123/files/tile%201.tif'
        zarr_url = 'https://example.org/data/scan.ome.zarr'

        create_zarr_ro_crate(store, source_paths=[tiff_url, {'url': zarr_url, 'path': local_copy}],
                             derivation={'name': 'Fusion to OME-Zarr'})

        entities = read_entities(store)
        assert entities['./']['isBasedOn'] == [{'@id': tiff_url}, {'@id': zarr_url}]
        assert {'@id': tiff_url} in as_list(entities['./']['hasPart'])
        tiff = entities[tiff_url]
        assert (tiff['@type'], tiff['name'], tiff['description']) == ('File', 'tile 1.tif', 'TIFF file')
        assert 'localPath' not in tiff and 'contentSize' not in tiff
        # described from its local copy, which is not referenced
        scan = entities[zarr_url]
        assert (scan['@type'], scan['description']) == ('Dataset', 'OME-Zarr image')
        assert {'@id': NGFF_05} in as_list(scan['conformsTo'])
        assert 'downloaded-here' not in json.dumps(entities)
        page = (store / 'ro-crate-preview.html').read_text(encoding='utf-8')
        files = page[page.index('<h2>Files and folders</h2>'):page.index('<h2>Contextual entities</h2>')]
        assert f'<a href="{zarr_url}">' in files and 'cells' in files      # linked, and summarised from the copy
        # a button copies its URL: shown by the page's one script, where the browser allows copying
        assert f'<button type="button" class="copy" data-copy="{zarr_url}" title="Copy URL" aria-label="Copy URL" hidden>' in files
        assert page.count('<script>') == 1 and 'navigator.clipboard' in page
        assert not any('<script>' in view.read_text(encoding='utf-8')
                       for view in (store / 'ro-crate-preview_files').glob('*.html'))
        ROCrate(store)

        with pytest.raises(ValueError):
            create_zarr_ro_crate(store, source_paths=[{'path': local_copy}])

    def test_group_of_sources_on_the_web_listed_in_a_file(self, tmp_path):
        store = make_ome_zarr_v3(tmp_path / 'fused.ome.zarr')
        urls = ['https://example.org/tiles/tile1.tif', 'https://example.org/tiles/tile2.tif']

        create_zarr_ro_crate(store, source_paths=[{'name': 'Tiles', 'paths': urls, 'list_file': 'tiles.csv'}],
                             gen_preview=False)

        assert (store / 'tiles.csv').read_text().splitlines() == ['path'] + urls
        assert read_entities(store)['./']['isBasedOn'] == {'@id': '#dataset-Tiles'}

    def test_acquisition_without_instrument_or_sources(self, tmp_path):
        store = make_ome_zarr_v3(tmp_path / 'fused.ome.zarr')

        create_zarr_ro_crate(store, acquisition_metadata=[{}], gen_preview=False)

        entities = read_entities(store)
        assert 'instrument' not in entities['#acquisition']
        assert entities['#acquisition']['result'] == {'@id': './'}
        assert not any(entity['@type'] == 'IndividualProduct' for entity in entities.values())
        assert 'isBasedOn' not in entities['./'] and 'variableMeasured' not in entities['./']

    def test_preview_shows_the_provenance(self, tmp_path):
        store = make_ome_zarr_v3(tmp_path / 'fused.ome.zarr')

        create_zarr_ro_crate(store, acquisition_metadata=[OME_METADATA],
                             derivation={'name': 'Fusion to OME-Zarr', 'software': SOFTWARE})

        page = (store / 'ro-crate-preview.html').read_text(encoding='utf-8')
        assert '<a href="#derivation">Fusion to OME-Zarr</a>' in page
        assert '<a href="#instrument-zeiss-crossbeam-1234">Crossbeam</a>' in page


def test_find_metadata_value_prefers_context():
    metadata = {'Detector': {'Model': 'camera'}, 'Microscope': {'Model': 'scope'}}
    assert find_metadata_value(metadata, ['model'], ['microscope', '']) == 'scope'
    assert find_metadata_value(metadata, ['model'], ['instrument']) is None
    assert find_metadata_value(TIFF_METADATA, ['manufacturer', 'make'], ['microscope', '']) == 'FEI'
    # keys differing only in case, spaces or separators
    assert find_metadata_value({'Microscope Info': {'Serial_Number': 7}}, ['serialnumber'], ['microscope']) == 7


# a SEEK record as SEEK's JSON:API serves it (shortened from https://seek.famenl.org/assays/46)
SEEK_ASSAY = {'data': {'id': '46', 'type': 'assays',
                       'attributes': {'title': 'EM tiles', 'description': 'Tiles of a pancreas section'},
                       'links': {'self': '/assays/46'},
                       'meta': {'base_url': 'https://seek.famenl.org', 'api_version': '0.3'}},
              'jsonapi': {'version': '1.0'}}
ASSAY_URL = 'https://seek.famenl.org/assays/46'


class TestRecordNextToSources:
    def convert(self, tmp_path, record_file=None, content=None, source_is_folder=False, **kwargs):
        source = tmp_path / 'acquisition' / ('scan' if source_is_folder else 'scan.tiff')
        if source_is_folder:
            source.mkdir(parents=True)
            (source / 'tile.tiff').write_bytes(b'II*\x00')
        else:
            source.parent.mkdir()
            source.write_bytes(b'II*\x00')
        if record_file:
            folder = source if source_is_folder else source.parent
            (folder / record_file).write_text(json.dumps(content), encoding='utf-8')
        store = make_ome_zarr_v3(tmp_path / 'scan.ome.zarr')
        create_zarr_ro_crate(store, source_paths=[source], gen_preview=False, **kwargs)
        return read_entities(store)

    def test_seek_record_as_served(self, tmp_path):
        entities = self.convert(tmp_path, 'fame.json', SEEK_ASSAY)
        assert entities['./']['isPartOf'] == {'@id': ASSAY_URL}
        assert entities[ASSAY_URL]['name'] == 'EM tiles'

    def test_url_only(self, tmp_path):
        entities = self.convert(tmp_path, 'seek.json', {'url': ASSAY_URL})
        assert entities['./']['isPartOf'] == {'@id': ASSAY_URL}

    def test_in_a_source_folder(self, tmp_path):
        entities = self.convert(tmp_path, 'fame.json', ASSAY_URL, source_is_folder=True)
        assert entities['./']['isPartOf'] == {'@id': ASSAY_URL}

    def test_none(self, tmp_path):
        assert 'isPartOf' not in self.convert(tmp_path)['./']

    def test_given_record_wins(self, tmp_path):
        other = 'https://seek.famenl.org/assays/47'
        with pytest.warns(UserWarning, match='differs'):
            entities = self.convert(tmp_path, 'fame.json', SEEK_ASSAY, part_of=other)
        assert entities['./']['isPartOf'] == {'@id': other}

    def test_given_record_the_same_does_not_warn(self, tmp_path, recwarn):
        entities = self.convert(tmp_path, 'fame.json', SEEK_ASSAY, part_of=ASSAY_URL)
        assert entities['./']['isPartOf'] == {'@id': ASSAY_URL}
        assert not [warning for warning in recwarn if 'differs' in str(warning.message)]

    def test_broken_file_warns(self, tmp_path):
        with pytest.warns(UserWarning, match='could not be read'):
            entities = self.convert(tmp_path, 'fame.json', {'data': {'id': '46'}})
        assert 'isPartOf' not in entities['./']

    def test_lookup_can_be_switched_off(self, tmp_path):
        entities = self.convert(tmp_path, 'fame.json', SEEK_ASSAY, find_record=False)
        assert 'isPartOf' not in entities['./']
