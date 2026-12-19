import json
from urllib.parse import quote
import os
import re
from pathlib import Path
import pytest
from rocrate.rocrate import ROCrate
import yaml

from fair_metadata_integration import check_values, flat_values, nested_values, read_run_values
from fair_metadata_integration.metadata_integration import create_ro_crate, get_file_format
from fair_metadata_integration.preview import ome_zarr_details, table_details


BILAYERS_CONFIG = """\
citations:
  - name: "Empanada"
    doi: "10.1083/jcb.202208005"
    license: "Apache-2.0"
    description: "Panoptic segmentation of organelles in volume electron microscopy"

docker_image:
  org: "czii"
  name: "empanada-napari"
  tag: "latest"
  platform: "linux/amd64"

algorithm_folder_name: "empanada_inference"

exec_function:
  name: "generate_cli_command"
  cli_command: "python -m empanada.inference"
  hidden_args: []

inputs:
  - name: input_image
    type: image
    cli_tag: "--image"
    cli_order: 1

outputs:
  - name: segmentation
    type: image
    cli_tag: "--output"
    cli_order: 2

parameters:
  - name: model
    type: string
    cli_tag: "--model"
    default: "MitoNet_v1_mini"

display_only: []
"""


# Parameters in sections, with one name in two of them
SECTIONED_CONFIG = """\
docker_image: {org: example, name: register}
exec_function: {name: generate_cli_command, cli_command: register}
inputs:
  - {name: input_path, type: image, section_id: input_output}
parameters:
  - {name: normalisation, type: dropdown, default: percentile, section_id: pre_processing,
     options: [{label: None, value: none}, {label: Percentile, value: percentile}]}
  - {name: normalisation, type: checkbox, default: false, section_id: registration}
  - {name: method, type: textbox, default: orb, section_id: registration}
  - {name: token, type: secret, section_id: registration}
  - {name: iterations, type: integer, section_id: registration}
display_only:
  - {name: coordinate_system, type: dropdown, section_id: input_output}
"""


def make_bilayers_config(path: Path) -> Path:
    """Write a minimal bilayers config.yaml to *path* and return it."""
    config = path / "config.yaml"
    config.write_text(BILAYERS_CONFIG)
    return config


def make_ome_zarr_dirs(path: Path) -> tuple[Path, Path]:
    """Create an input ome-zarr directory under *path*, and an output one in the crate at *path*/crate.

    As a workflow does: it reads its input from wherever it is, and writes its output into the crate.
    """
    input_zarr = path / "input.ome.zarr"
    output_zarr = path / "crate" / "output.ome.zarr"
    # Nested content, so tests can check the tree is not copied into the crate.
    (input_zarr / "0").mkdir(parents=True)
    (input_zarr / ".zattrs").write_text('{"multiscales": []}')
    (input_zarr / "0" / "0.0.0").write_bytes(b"\x01\x02\x03")
    output_zarr.mkdir(parents=True)
    (output_zarr / ".zattrs").write_text('{"segmentation": true}')
    return input_zarr, output_zarr


def uri(path: Path) -> str:
    """The @id of data outside the crate, deliberately not in it: a local id, its name."""
    return "#" + quote(path.name)


def write_json(path: Path, content) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content))


MULTISCALES = {
    "name": "cells",
    "axes": [
        {"name": "c", "type": "channel"},
        {"name": "y", "type": "space", "unit": "micrometer"},
        {"name": "x", "type": "space", "unit": "micrometer"},
    ],
    "datasets": [
        {"path": "0", "coordinateTransformations": [{"type": "scale", "scale": [1.0, 0.5, 0.5]}]},
        {"path": "1", "coordinateTransformations": [{"type": "scale", "scale": [1.0, 1.0, 1.0]}]},
    ],
}
OMERO = {"channels": [{"label": "DAPI", "color": "0000FF"}, {"label": "GFP", "color": "00FF00"}]}


def make_ome_zarr_v2(path: Path) -> Path:
    """An OME-Zarr 0.4 (Zarr v2) image with two resolution levels, two channels and a label image."""
    write_json(path / ".zattrs", {"multiscales": [{"version": "0.4", **MULTISCALES}], "omero": OMERO})
    write_json(path / "0" / ".zarray", {"shape": [2, 512, 512], "chunks": [1, 256, 256], "dtype": "<u2"})
    write_json(path / "1" / ".zarray", {"shape": [2, 256, 256], "chunks": [1, 256, 256], "dtype": "<u2"})
    write_json(path / "labels" / ".zattrs", {"labels": ["nuclei"]})
    return path


def make_ome_zarr_v3(path: Path) -> Path:
    """An OME-Zarr 0.5 (Zarr v3) image."""
    write_json(path / "zarr.json", {"zarr_format": 3, "node_type": "group", "attributes": {
        "ome": {"version": "0.5", "multiscales": [MULTISCALES], "omero": OMERO}}})
    for level, size in (("0", 512), ("1", 256)):
        write_json(path / level / "zarr.json", {
            "zarr_format": 3, "node_type": "array", "shape": [2, size, size], "data_type": "uint16",
            "chunk_grid": {"name": "regular", "configuration": {"chunk_shape": [1, 256, 256]}}})
    return path


class TestCreateRoCrate:
    @pytest.fixture()
    def bilayers_config(self, tmp_path: Path) -> Path:
        return make_bilayers_config(tmp_path)

    @pytest.fixture()
    def ome_zarr_dirs(self, tmp_path: Path) -> tuple[Path, Path]:
        return make_ome_zarr_dirs(tmp_path)
    
    def test_create_ro_crate(self, tmp_path, bilayers_config, ome_zarr_dirs):
        """create_ro_crate writes a valid RO-Crate with all expected entities."""
        input_zarr, output_zarr = ome_zarr_dirs
        dest = tmp_path / "crate"
        dest.mkdir(exist_ok=True)

        create_ro_crate(
            dest_path=str(dest),
            workflow_schema_filename=str(bilayers_config),
            input_paths=[str(input_zarr)],
            output_paths=[str(output_zarr)],
        )

        assert (dest / "ro-crate-metadata.json").exists()

        ids = self._read_ids(dest)
        # rocrate normalises paths to forward-slashes with a trailing '/'.
        assert any(eid == "output.ome.zarr/" for eid in ids), (
            f"Output zarr not found in crate entities: {ids}"
        )
        # Entities must live inside the crate root, never above it.
        assert not any(eid.startswith("../") for eid in ids), (
            f"Crate contains entities outside the crate root: {ids}"
        )
        assert any("config.yaml" in eid for eid in ids), (
            f"Bilayers config.yaml not found in crate entities: {ids}"
        )
        # The input, outside the crate, is referenced by its file URI.
        assert uri(input_zarr) in ids

    def test_workflow_ro_crate_profile(self, tmp_path, bilayers_config, ome_zarr_dirs):
        """The crate declares the Workflow RO-Crate profile correctly."""
        input_zarr, output_zarr = ome_zarr_dirs
        dest = tmp_path / "crate"
        dest.mkdir(exist_ok=True)

        create_ro_crate(
            dest_path=str(dest),
            workflow_schema_filename=str(bilayers_config),
            input_paths=[str(input_zarr)],
            output_paths=[str(output_zarr)],
        )

        entities = self._read_entities(dest)

        # The metadata descriptor declares the base spec; the root dataset
        # declares the Workflow RO-Crate profile, described by a Profile entity.
        assert entities["ro-crate-metadata.json"]["conformsTo"] == {
            "@id": "https://w3id.org/ro/crate/1.3"
        }
        profile_id = "https://w3id.org/workflowhub/workflow-ro-crate/1.1"
        assert {"@id": profile_id} in entities["./"]["conformsTo"]
        assert "Profile" in entities[profile_id]["@type"]

        # The root dataset must point at the workflow as its main entity.
        assert entities["./"]["mainEntity"] == {"@id": "config.yaml"}

        workflow = entities["config.yaml"]
        assert "ComputationalWorkflow" in workflow["@type"]

        # The workflow's parameters are described by config.yaml, not as entities of the crate.
        assert not any(entity["@type"] in ("FormalParameter", "PropertyValue") for entity in entities.values())

        # The language must describe bilayers, not CWL, and must be identified by
        # a resolvable persistent identifier rather than an invented one.
        lang = entities[workflow["programmingLanguage"]["@id"]]
        assert lang["@type"] == "ComputerLanguage"
        assert lang["name"] == "Bilayers"
        assert lang["@id"] == "https://doi.org/10.5281/zenodo.17652333"

    def test_data_outside_the_crate_is_referenced_not_copied(self, tmp_path, bilayers_config, ome_zarr_dirs):
        """Data inside the crate stays where it is; data outside it is referenced by its file URI."""
        input_zarr, output_zarr = ome_zarr_dirs
        dest = tmp_path / "crate"
        dest.mkdir(exist_ok=True)

        create_ro_crate(
            dest_path=str(dest),
            workflow_schema_filename=str(bilayers_config),
            input_paths=[str(input_zarr)],
            output_paths=[str(output_zarr)],
        )

        assert (dest / "config.yaml").read_text() == BILAYERS_CONFIG
        assert not (dest / "input.ome.zarr").exists()
        assert (dest / "output.ome.zarr" / ".zattrs").exists()
        ids = self._read_ids(dest)
        assert uri(input_zarr) in ids
        assert "output.ome.zarr/" in ids

        # Every entity with a relative @id is backed by a file that is actually in the crate.
        for eid in ids:
            if eid.startswith(("#", "http", "file:")) or eid == "./":
                continue
            assert (dest / eid).exists(), f"entity '{eid}' has no file in the crate"

    def test_data_outside_the_crate_copied_on_request(self, tmp_path, bilayers_config):
        """copy_inputs and copy_outputs copy data from outside the crate to its root."""
        input_zarr, _ = make_ome_zarr_dirs(tmp_path)
        staging = tmp_path / "staging"
        output_zarr = staging / "labels.ome.zarr"
        (output_zarr / "0").mkdir(parents=True)
        (output_zarr / "0" / "0.0.0").write_bytes(b"\x04")
        table = staging / "Nuclei.csv"
        table.write_text("ObjectNumber,Area\n1,42\n")
        dest = tmp_path / "crate"

        create_ro_crate(str(dest), str(bilayers_config), [str(input_zarr)], [str(output_zarr), str(table)],
                        copy_inputs=True, copy_outputs=True)

        assert (dest / "input.ome.zarr" / "0" / "0.0.0").read_bytes() == b"\x01\x02\x03"
        assert (dest / "labels.ome.zarr" / "0" / "0.0.0").read_bytes() == b"\x04"
        assert (dest / "Nuclei.csv").read_text() == "ObjectNumber,Area\n1,42\n"
        entities = self._read_entities(dest)
        assert entities["#run"]["object"] == {"@id": "input.ome.zarr/"}
        assert entities["labels.ome.zarr/"]["@type"] == "Dataset"
        assert entities["Nuclei.csv"]["@type"] == "File"
        assert not any(eid.startswith("file:") for eid in entities)

    def test_data_in_a_subfolder_of_the_crate_keeps_its_place(self, tmp_path, bilayers_config, ome_zarr_dirs):
        input_zarr, _ = ome_zarr_dirs
        dest = tmp_path / "crate"
        table = dest / "tables" / "Nuclei.csv"
        table.parent.mkdir(parents=True)
        table.write_text("ObjectNumber,Area\n1,42\n")

        create_ro_crate(str(dest), str(bilayers_config), [str(input_zarr)], [str(table)])

        assert "tables/Nuclei.csv" in self._read_ids(dest)
        assert not (dest / "Nuclei.csv").exists()

    def test_file_input_and_outputs_are_files(self, tmp_path, bilayers_config):
        """Files (TIFF, CSV) are File entities, not Dataset folders, inside the crate or referenced."""
        input_tiff = tmp_path / "input.tif"
        input_tiff.write_bytes(b"II*\x00input")
        dest = tmp_path / "crate"
        dest.mkdir(exist_ok=True)
        output_csv = dest / "Nuclei.csv"
        output_csv.write_text("ObjectNumber,Area\n1,42\n")
        output_tiff = dest / "labels.tiff"
        output_tiff.write_bytes(b"II*\x00labels")

        create_ro_crate(
            dest_path=str(dest),
            workflow_schema_filename=str(bilayers_config),
            input_paths=[str(input_tiff)],
            output_paths=[str(output_csv), str(output_tiff)],
        )

        assert not (dest / "input.tif").exists()
        assert (dest / "Nuclei.csv").read_text() == "ObjectNumber,Area\n1,42\n"
        assert (dest / "labels.tiff").read_bytes() == b"II*\x00labels"
        entities = self._read_entities(dest)
        for eid in (uri(input_tiff), "Nuclei.csv", "labels.tiff"):
            assert entities[eid]["@type"] == "File"
        assert entities["#run"]["result"] == [{"@id": "Nuclei.csv"}, {"@id": "labels.tiff"}]

    def test_encoding_format(self, tmp_path, bilayers_config, ome_zarr_dirs):
        """Files give their media type and EDAM format, folders their EDAM format; formats are WebPage entities."""
        input_zarr, _ = ome_zarr_dirs
        dest = tmp_path / "crate"
        output_csv = dest / "Nuclei.csv"
        output_csv.write_text("ObjectNumber,Area\n1,42\n")

        create_ro_crate(str(dest), str(bilayers_config), [str(input_zarr)], [str(output_csv)])

        entities = self._read_entities(dest)
        csv_format = "http://edamontology.org/format_3752"
        zarr_format = "http://edamontology.org/format_3915"
        assert entities["Nuclei.csv"]["encodingFormat"] == ["text/csv", {"@id": csv_format}]
        assert entities[uri(input_zarr)]["encodingFormat"] == {"@id": zarr_format}
        assert entities[csv_format] == {"@id": csv_format, "@type": "WebPage", "name": "CSV"}
        assert entities[zarr_format] == {"@id": zarr_format, "@type": "WebPage", "name": "Zarr"}
        # Formats are not given as additionalType, which only gives the data type of parameter values.
        assert not any("additionalType" in entity for entity in entities.values() if "encodingFormat" in entity)

    @pytest.mark.parametrize("name, edam", [
        ("image.ome.tiff", "format_3727"), ("image.OME.TIF", "format_3727"), ("image.tif", "format_3591"),
        ("image.ome.zarr", "format_3915"), ("image.ome.zarr/", "format_3915"), ("labels.png", "format_3603"),
        ("photo.jpeg", "format_3579"), ("data.h5", "format_3590"), ("Nuclei.csv", "format_3752"),
        ("table.tsv", "format_3475"), ("table.xlsx", "format_3620"), ("result.json", "format_3464"),
        ("config.yml", "format_3750"), ("meta.xml", "format_2332"), ("log.txt", "format_2330"),
    ])
    def test_edam_format_from_file_name(self, name, edam):
        assert get_file_format(name)[0] == f"http://edamontology.org/{edam}"

    def test_unknown_format_has_no_edam_type(self):
        assert get_file_format("weights.pt") is None

    def test_multiple_inputs_and_outputs_are_the_runs_object_and_result(self, tmp_path, bilayers_config):
        inputs = [tmp_path / "a.ome.zarr", tmp_path / "b.tif"]
        inputs[0].mkdir()
        inputs[1].write_bytes(b"II*\x00")
        dest = tmp_path / "crate"
        outputs = [dest / "c.ome.zarr", dest / "d.ome.zarr"]
        for output in outputs:
            output.mkdir(parents=True)

        create_ro_crate(str(dest), str(bilayers_config), [str(path) for path in inputs], [str(path) for path in outputs])

        entities = self._read_entities(dest)
        assert entities["#run"]["object"] == [{"@id": uri(inputs[0])}, {"@id": uri(inputs[1])}]
        assert entities["#run"]["result"] == [{"@id": "c.ome.zarr/"}, {"@id": "d.ome.zarr/"}]
        assert "input" not in entities["config.yaml"] and "output" not in entities["config.yaml"]

    @pytest.mark.parametrize("place", ["outside", "copied", "subfolder", "root"])
    def test_group_of_inputs_is_a_dataset(self, tmp_path, bilayers_config, place):
        """A group of files is one Dataset, the run's object, with the files' entities as its parts."""
        dest = tmp_path / "crate"
        folder = {"outside": tmp_path / "tiles", "copied": tmp_path / "tiles",
                  "subfolder": dest / "tiles", "root": dest}[place]
        folder.mkdir(parents=True)
        tiles = [folder / "tile1.tif", folder / "tile2.tif"]
        for tile in tiles:
            tile.write_bytes(b"II*\x00")
        group = {"name": "Source tiles", "description": "2 tiles", "paths": [str(tile) for tile in tiles]}

        create_ro_crate(str(dest), str(bilayers_config), group, copy_inputs=place == "copied", gen_preview=False)

        entities = self._read_entities(dest)
        group_id, tile_ids = {
            "outside": ("#dataset-Source%20tiles", [uri(tile) for tile in tiles]),
            "copied": ("#dataset-Source%20tiles", ["tile1.tif", "tile2.tif"]),
            "subfolder": ("tiles/", ["tiles/tile1.tif", "tiles/tile2.tif"]),
            "root": ("#dataset-Source%20tiles", ["tile1.tif", "tile2.tif"]),
        }[place]
        assert entities["#run"]["object"] == {"@id": group_id}
        # a folder outside the crate is where the group is
        location = {"localPath": "../tiles"} if place == "outside" else {}
        assert entities[group_id] == {"@id": group_id, "@type": "Dataset", "name": "Source tiles",
                                      "description": "2 tiles", **location,
                                      "hasPart": [{"@id": tile_id} for tile_id in tile_ids]}
        assert all(entities[tile_id]["@type"] == "File" for tile_id in tile_ids)
        if place == "outside":
            assert [entities[tile_id]["localPath"] for tile_id in tile_ids] == ["../tiles/tile1.tif", "../tiles/tile2.tif"]
        # the files are the root's parts through a group that is a folder, or of files not in the crate; else directly
        root_parts = entities["./"]["hasPart"]
        is_folder = place in ("outside", "subfolder")
        assert ({"@id": group_id} in root_parts) == is_folder
        assert all(({"@id": tile_id} in root_parts) != is_folder for tile_id in tile_ids)
        ROCrate(dest)

    def test_group_listed_in_a_file(self, tmp_path, bilayers_config):
        """With a list_file the files are not entities: their paths are in that CSV, about the group."""
        tiles = [tmp_path / "tiles" / "a" / "tile1.tif", tmp_path / "tiles" / "b" / "tile2.tif"]
        for tile in tiles:
            tile.parent.mkdir(parents=True)
            tile.write_bytes(b"II*\x00")
        dest = tmp_path / "crate"
        group = {"name": "Source tiles", "paths": [str(tile) for tile in tiles], "list_file": "tiles.csv"}

        create_ro_crate(str(dest), str(bilayers_config), group, gen_preview=False)

        entities = self._read_entities(dest)
        group_id = "#dataset-Source%20tiles"
        assert entities[group_id]["localPath"] == "../tiles"
        assert (dest / "tiles.csv").read_text().splitlines() == ["path", "a/tile1.tif", "b/tile2.tif"]
        assert entities["tiles.csv"]["about"] == {"@id": group_id}
        assert entities["tiles.csv"]["contentSize"] == str((dest / "tiles.csv").stat().st_size)
        assert "hasPart" not in entities[group_id]
        assert not any(entity_id.endswith(".tif") for entity_id in entities)
        assert entities["#run"]["object"] == {"@id": group_id}
        assert {"@id": group_id} in entities["./"]["hasPart"]
        ROCrate(dest)

        with pytest.raises(ValueError):
            create_ro_crate(str(dest), str(bilayers_config), group, copy_inputs=True)

    def test_group_needs_name_and_paths(self, tmp_path, bilayers_config):
        with pytest.raises(ValueError):
            create_ro_crate(str(tmp_path / "crate"), str(bilayers_config), [{"name": "Empty", "paths": []}])

    def test_single_input_path(self, tmp_path, bilayers_config, ome_zarr_dirs):
        """A single input can be given as just its path."""
        input_zarr, output_zarr = ome_zarr_dirs
        dest = tmp_path / "crate"

        create_ro_crate(str(dest), str(bilayers_config), input_zarr, [str(output_zarr)])

        assert self._read_entities(dest)["#run"]["object"] == {"@id": uri(input_zarr)}

    def test_no_inputs(self, tmp_path, bilayers_config):
        """A run without input data has no input parameter for data, and no object."""
        dest = tmp_path / "crate"

        create_ro_crate(str(dest), str(bilayers_config), [])

        entities = self._read_entities(dest)
        assert "#input" not in entities
        assert "object" not in entities["#run"]

    def test_metadata_files_are_in_the_crate(self, tmp_path, bilayers_config, ome_zarr_dirs):
        """Metadata files outside the crate are copied into it; those inside it stay where they are."""
        input_zarr, output_zarr = ome_zarr_dirs
        dest = tmp_path / "crate"
        acquisition = tmp_path / "acquisition.json"
        acquisition.write_text('{"microscope": "Helios"}')
        notes = dest / "docs" / "notes.txt"
        notes.parent.mkdir(parents=True)
        notes.write_text("Imaged at 20x")

        create_ro_crate(str(dest), str(bilayers_config), [str(input_zarr)], [str(output_zarr)],
                        [str(acquisition), str(notes)])

        assert (dest / "acquisition.json").read_text() == '{"microscope": "Helios"}'
        entities = self._read_entities(dest)
        assert entities["acquisition.json"]["@type"] == "File"
        assert entities["acquisition.json"]["encodingFormat"] == [
            "application/json", {"@id": "http://edamontology.org/format_3464"}]
        assert entities["docs/notes.txt"]["@type"] == "File"
        assert {"@id": "acquisition.json"} in entities["./"]["hasPart"]
        assert {"@id": "docs/notes.txt"} in entities["./"]["hasPart"]
        page = (dest / "ro-crate-preview.html").read_text(encoding="utf-8")
        assert '<a href="ro-crate-preview_files/acquisition.json.html">view</a>' in page

    def test_cli(self, tmp_path, bilayers_config, ome_zarr_dirs, capsys):
        """The command line writes the same crate as create_ro_crate."""
        from fair_metadata_integration.cli import main

        input_zarr, output_zarr = ome_zarr_dirs
        dest = tmp_path / "crate"
        metadata = tmp_path / "acquisition.yaml"
        metadata.write_text("microscope: Helios\n")
        values = tmp_path / "parameters.yaml"
        values.write_text("model: MitoNet_v1\n")

        main([str(dest), str(bilayers_config), "-i", str(input_zarr), "-o", str(output_zarr),
              "-m", str(metadata), "-p", str(values), "--copy-inputs", "--no-gen-preview",
              "--run-name", "Segmentation", "--end-time", "2026-11-05T16:00:00", "--software", "empanada"])

        assert str(dest) in capsys.readouterr().out
        entities = self._read_entities(dest)
        assert entities["#run"]["object"] == {"@id": "input.ome.zarr/"}
        assert entities["#run"]["result"] == {"@id": "output.ome.zarr/"}
        assert "acquisition.yaml" in entities
        assert entities["parameters.yaml"]["about"] == {"@id": "#run"}
        assert entities["#run"]["name"] == "Segmentation"
        assert entities["#run"]["endTime"] == "2026-11-05T16:00:00"
        assert entities["#software-empanada"]["name"] == "empanada"
        assert not (dest / "ro-crate-preview.html").exists()

    def test_run_details_and_software(self, tmp_path, bilayers_config, ome_zarr_dirs):
        from datetime import datetime

        input_zarr, output_zarr = ome_zarr_dirs
        dest = tmp_path / "crate"
        software = {"name": "muvis-align", "url": "https://github.com/ccp-volume-em/muvis-align", "version": "1.2"}

        create_ro_crate(str(dest), str(bilayers_config), [str(input_zarr)], [str(output_zarr)], gen_preview=False,
                        run_name="muvis-align run", start_time=datetime(2026, 11, 5, 15), end_time="2026-11-05T16:00:00",
                        software=software)

        entities = self._read_entities(dest)
        run = entities["#run"]
        # a datetime is local time, given with its UTC offset; text is kept as it is
        assert (run["name"], run["startTime"], run["endTime"]) == (
            "muvis-align run", datetime(2026, 11, 5, 15).astimezone().isoformat(timespec="seconds"),
            "2026-11-05T16:00:00")
        workflow = entities["config.yaml"]
        assert workflow["isPartOf"] == {"@id": software["url"]}
        assert (workflow["version"], workflow["url"]) == ("1.2", software["url"])
        assert workflow["conformsTo"] == {"@id": "https://bioschemas.org/profiles/ComputationalWorkflow/1.0-RELEASE"}
        assert entities[software["url"]] == {"@id": software["url"], "@type": "SoftwareApplication",
                                             "name": "muvis-align", "url": software["url"], "version": "1.2"}

    def test_recommended_descriptions_are_filled_in(self, tmp_path, bilayers_config, ome_zarr_dirs):
        """What RO-Crate recommends is filled in from what is known: names, sizes, descriptions, a README."""
        input_zarr, output_zarr = ome_zarr_dirs
        table = tmp_path / "crate" / "Nuclei.csv"
        table.parent.mkdir(exist_ok=True)
        table.write_text("ObjectNumber,Area\n1,42\n")
        dest = tmp_path / "crate"

        create_ro_crate(str(dest), str(bilayers_config), [str(input_zarr)], [str(output_zarr), str(table)],
                        gen_preview=False)

        entities = self._read_entities(dest)
        assert {key: entities["Nuclei.csv"][key] for key in ("name", "description", "contentSize")} == {
            "name": "Nuclei.csv", "description": "CSV file", "contentSize": str(table.stat().st_size)}
        assert entities[uri(input_zarr)]["description"] == "OME-Zarr image"
        assert entities["#run"]["description"] == "A run of the workflow config.yaml on 1 input(s), giving 2 result(s)"
        readme = entities["README.md"]
        assert (readme["about"], readme["encodingFormat"]) == ({"@id": "./"}, "text/markdown")
        assert (dest / "README.md").read_text(encoding="utf-8").startswith("<!-- written by")
        # a README of one's own is described, never overwritten
        (dest / "README.md").write_text("# Mine\n", encoding="utf-8")
        create_ro_crate(str(dest), str(bilayers_config), [str(input_zarr)], gen_preview=False)
        assert (dest / "README.md").read_text(encoding="utf-8") == "# Mine\n"
        assert "README.md" in self._read_entities(dest)

    def test_run_is_described(self, tmp_path, bilayers_config, ome_zarr_dirs):
        """The run is a CreateAction of the workflow, on the input data, with the output data as result."""
        input_zarr, output_zarr = ome_zarr_dirs
        dest = tmp_path / "crate"

        create_ro_crate(str(dest), str(bilayers_config), [str(input_zarr)], [str(output_zarr)])

        entities = self._read_entities(dest)
        run = entities["#run"]
        assert run["@type"] == "CreateAction"
        assert run["instrument"] == {"@id": "config.yaml"}
        assert run["object"] == {"@id": uri(input_zarr)}
        assert run["result"] == {"@id": "output.ome.zarr/"}
        assert entities["./"]["mentions"] == {"@id": "#run"}
        # the 0.6 profiles are the ones built on RO-Crate 1.3, which the crate declares
        for profile in ("https://w3id.org/ro/wfrun/process/0.6", "https://w3id.org/ro/wfrun/workflow/0.6"):
            assert {"@id": profile} in entities["./"]["conformsTo"]
            assert entities[profile]["@type"] == ["CreativeWork", "Profile"]
        # RO-Crate requires a description and a license on the root, defaulted when not given
        assert entities["./"]["description"] == "A run of the workflow config.yaml, with its data"
        assert entities["./"]["license"] == {"@id": "https://creativecommons.org/licenses/by/4.0/"}
        assert entities["https://creativecommons.org/licenses/by/4.0/"]["name"] == "CC BY 4.0"

    @pytest.mark.parametrize("license, name", [
        ("https://creativecommons.org/publicdomain/zero/1.0/", "CC0 1.0"),
        ("https://example.org/my-license", "https://example.org/my-license"),
        ({"url": "https://example.org/my-license", "name": "Mine"}, "Mine"),
    ])
    def test_license_can_be_given(self, tmp_path, bilayers_config, license, name):
        """A common license is named by its URL alone; another by its name, else its URL."""
        dest = tmp_path / "crate"
        create_ro_crate(str(dest), str(bilayers_config), license=license, gen_preview=False)
        entities = self._read_entities(dest)
        url = license["url"] if isinstance(license, dict) else license
        assert entities["./"]["license"] == {"@id": url}
        assert entities[url]["name"] == name

    def test_parameter_values_file_is_about_the_run(self, tmp_path, ome_zarr_dirs):
        """The values file is copied into the crate and is about the run; its values are no entities.

        Values are nested by section_id, so a name in two sections is two values; values the workflow
        does not have are kept, with one warning; a secret is left out of the copy. The values read back
        from the crate, with its config, are those of the run, to run it again."""
        config = tmp_path / "config.yaml"
        config.write_text(SECTIONED_CONFIG)
        input_zarr, output_zarr = ome_zarr_dirs
        dest = tmp_path / "crate"
        values = tmp_path / "parameters.yaml"
        values.write_text("input_output:\n  coordinate_system: source\npre_processing:\n  normalisation: none\nregistration:\n  normalisation: true\n"
                          "  method: sift\n  token: hunter2\n  iterations: 3\n  tiling:\n    tile_size: [512, 512]\n"
                          "general:\n  verbose: false\n")

        with pytest.warns(UserWarning) as warned:
            create_ro_crate(str(dest), str(config), [str(input_zarr)], [str(output_zarr)], parameters=str(values))

        assert [str(warning.message) for warning in warned][-1].endswith("registration.tiling, general")
        assert any("Secret values left out" in str(warning.message) for warning in warned)
        entities = self._read_entities(dest)
        assert "hunter2" not in (dest / "parameters.yaml").read_text()
        assert entities["parameters.yaml"]["about"] == {"@id": "#run"}
        assert entities["#run"]["object"] == {"@id": uri(input_zarr)}
        assert not any(entity["@type"] in ("FormalParameter", "PropertyValue") for entity in entities.values())

        run = read_run_values(dest)
        assert run == read_run_values(dest / "ro-crate-metadata.json")
        assert run["config"] == yaml.safe_load(SECTIONED_CONFIG)
        assert read_run_values(dest / "parameters.yaml") == {"values": run["values"]}
        assert run["values"]["registration"] == {"normalisation": True, "method": "sift", "iterations": 3,
                                                 "tiling": {"tile_size": [512, 512]}}
        assert check_values(run["config"], run["values"]) == ["registration.tiling: not in the workflow",
                                                              "general: not in the workflow"]
        with pytest.raises(ValueError, match="normalisation has values in two sections"):
            flat_values(run["config"], run["values"])
        del run["values"]["pre_processing"]
        flat = flat_values(run["config"], run["values"])
        assert flat == {"coordinate_system": "source", "normalisation": True, "method": "sift", "iterations": 3}
        with pytest.raises(ValueError, match="normalisation is in more than one section"):
            nested_values(run["config"], flat)
        flat.pop("normalisation")
        assert flat_values(run["config"], flat) == flat
        assert nested_values(run["config"], flat | {"extra": 1}) == {
            "input_output": {"coordinate_system": "source"}, "registration": {"method": "sift", "iterations": 3},
            "extra": 1}
        assert check_values(run["config"], {"token": "hunter2", "pre_processing": {"normalisation": "max"}}) == [
            "pre_processing.normalisation: 'max' not one of 'none', 'percentile'",
            "registration.token: a secret, which is given in the environment, not with the values",
            "registration.iterations: no value, and the workflow has no default"]
        assert check_values(run["config"], {"method": "sift"}, complete=False) == []
        multiselect = {"parameters": [{"name": "channels", "type": "dropdown", "multiselect": True,
                                       "options": [{"value": "red"}, {"value": "green"}]}]}
        assert check_values(multiselect, {"channels": "red, green"}) == []
        assert check_values(multiselect, {"channels": ["red", "blue"]}) == ["channels: 'blue' not one of 'red', 'green'"]
        assert check_values(run["config"], ["sift"]) == ["The values are not a mapping of names to values but list"]
        assert read_run_values(tmp_path / "input.ome.zarr") is None
        with pytest.raises(FileNotFoundError):
            read_run_values(tmp_path / "missing")
        (tmp_path / "list.yaml").write_text("- sift\n")
        with pytest.raises(ValueError, match="holds no mapping"):
            read_run_values(tmp_path / "list.yaml")

        create_ro_crate(str(dest), str(config), [str(input_zarr)], [str(output_zarr)],
                        parameters={"registration": {"method": "orb", "token": "hunter2", "iterations": 1}})
        assert read_run_values(dest)["values"] == {"registration": {"method": "orb", "iterations": 1}}

    def test_parameter_values_from_a_mapping_are_written_to_a_file(self, tmp_path, bilayers_config, ome_zarr_dirs):
        input_zarr, output_zarr = ome_zarr_dirs
        dest = tmp_path / "crate"

        create_ro_crate(str(dest), str(bilayers_config), [str(input_zarr)], [str(output_zarr)],
                        parameters={"model": "MitoNet_v1"})

        assert (dest / "parameters.yaml").read_text() == "model: MitoNet_v1\n"
        assert self._read_entities(dest)["parameters.yaml"]["about"] == {"@id": "#run"}

    @staticmethod
    def _read_entities(dest: Path) -> dict:
        metadata = json.loads((dest / "ro-crate-metadata.json").read_text())
        return {entity["@id"]: entity for entity in metadata["@graph"]}

    @staticmethod
    def _read_ids(dest: Path) -> set[str]:
        metadata = json.loads((dest / "ro-crate-metadata.json").read_text())
        return {entity["@id"] for entity in metadata["@graph"]}


def make_segmentation_crate(tmp_path: Path) -> Path:
    """A segmentation's crate, as fair-segmentation writes it: a TIFF input outside the crate, and as outputs the
    label image in an OME-Zarr store with its own crate, and a CSV of measurements."""
    from fair_metadata_integration import create_zarr_ro_crate
    tmp_path.mkdir(parents=True, exist_ok=True)
    raw = tmp_path / "tile.tif"
    raw.write_bytes(b"II*\x00tile")
    dest = tmp_path / "output"
    store = make_ome_zarr_v3(dest / "tile.ome.zarr")
    create_zarr_ro_crate(store)
    labels = store / "labels" / "mito"
    write_json(labels / "zarr.json", {"zarr_format": 3, "node_type": "group"})
    table = dest / "mito_measurements.csv"
    table.write_text("label,area\n1,42\n")
    create_ro_crate(dest, make_bilayers_config(tmp_path), [raw], [labels, table], parameters={"model": "MitoNet_v1"})
    return dest


class TestPreview:
    def test_preview_follows_the_run(self, tmp_path):
        """Files and folders in the order of the run: input, outputs (the store just before its label image), the
        workflow and its parameters, then the rest."""
        dest = make_segmentation_crate(tmp_path)
        page = (dest / "ro-crate-preview.html").read_text(encoding="utf-8")
        files = page.split("<h2>Files and folders</h2>")[1].split("<h2>")[0]

        sections = re.findall(r'<section class="entity" id="([^"]+)"', files)
        assert sections == ["tile.tif", "tile.ome.zarr", "tile.ome.zarr-labels-mito", "mito_measurements.csv",
                            "config.yaml", "parameters.yaml", "README.md"]
        # each says what it is to the run, from the run's object, result and instrument, linking to the run
        def meta(anchor):
            return re.search(rf'<section class="entity" id="{anchor}">.*?<p class="meta">(.*?)</p>', files,
                             flags=re.DOTALL).group(1)
        of_run = ' of <a href="#run">Run of config.yaml</a>'
        assert 'input (<a href="http://schema.org/object"' in meta("tile.tif") and of_run in meta("tile.tif")
        assert 'output (<a href="http://schema.org/result"' in meta("tile.ome.zarr-labels-mito")
        assert 'output (<a href="http://schema.org/result"' in meta("mito_measurements.csv")
        assert 'workflow (<a href="http://schema.org/instrument"' in meta("config.yaml")
        # the store only holds the output, and the parameters are about the run rather than in a role of it
        assert " of <a" not in meta("tile.ome.zarr") and " of <a" not in meta("parameters.yaml")
        # the root's hasPart in the order of the run too: the input before the outputs
        root_parts = [ref["@id"] for ref in TestCreateRoCrate._read_entities(dest)["./"]["hasPart"]]
        assert root_parts.index("#tile.tif") < root_parts.index("mito_measurements.csv")

    def test_preview_is_written_and_not_part_of_the_payload(self, tmp_path):
        dest = self._make_crate(tmp_path, make_ome_zarr_v2(tmp_path / "input.ome.zarr"))

        assert (dest / "ro-crate-preview.html").exists()
        entities = TestCreateRoCrate._read_entities(dest)
        assert entities["ro-crate-preview.html"]["about"] == {"@id": "./"}
        assert {"@id": "ro-crate-preview.html"} not in entities["./"]["hasPart"]

    def test_no_preview_when_disabled(self, tmp_path):
        input_zarr = make_ome_zarr_v2(tmp_path / "input.ome.zarr")
        dest = tmp_path / "crate"

        create_ro_crate(str(dest), str(make_bilayers_config(tmp_path)), [str(input_zarr)], gen_preview=False)

        assert not (dest / "ro-crate-preview.html").exists()
        assert "ro-crate-preview.html" not in TestCreateRoCrate._read_ids(dest)

    def test_preview_links_entities_and_terms(self, tmp_path):
        """Every entity has a section, references link to them, and terms link to their definition."""
        dest = self._make_crate(tmp_path, make_ome_zarr_v2(tmp_path / "input.ome.zarr"))
        page = (dest / "ro-crate-preview.html").read_text(encoding="utf-8")

        # The metadata and preview files themselves are linked, not described.
        assert '<a href="ro-crate-metadata.json">' in page
        # one click selects a URL; only data on the web gets a Copy URL button, and so the page a script
        assert '<code class="url">https://w3id.org/workflowhub/workflow-ro-crate/1.1</code>' in page
        assert 'class="copy"' not in page and "<script>" not in page
        for entity_id in TestCreateRoCrate._read_ids(dest) - {"ro-crate-metadata.json", "ro-crate-preview.html"}:
            assert re.search(rf'<code( class="url")?>{re.escape(entity_id)}</code>', page), \
                f"entity '{entity_id}' missing from the preview"
        # The root dataset's mention of the run links to the run's section.
        assert '<a href="#run">Run of config.yaml</a>' in page
        assert '<section class="entity" id="run">' in page
        assert '<a href="https://doi.org/10.5281/zenodo.17652333">' in page
        assert '<a href="http://schema.org/instrument" title="The object that helped the agent perform the action' in page
        assert '<a href="output.ome.zarr/">open</a>' in page

    def test_preview_shows_csv_and_ome_zarr_details(self, tmp_path):
        input_zarr = make_ome_zarr_v2(tmp_path / "input.ome.zarr")
        dest = tmp_path / "crate"
        dest.mkdir()
        table = dest / "Nuclei.csv"
        table.write_text("ImageNumber,ObjectNumber,AreaShape_Area\n1,1,42.5\n1,2,40.0\n")

        create_ro_crate(str(dest), str(make_bilayers_config(tmp_path)), [str(input_zarr)], [str(table)])
        page = (dest / "ro-crate-preview.html").read_text(encoding="utf-8")

        assert "2 rows &times; 3 columns" in page
        assert "<li>AreaShape_Area</li>" in page
        assert "OME-Zarr 0.4" in page
        assert "Axes: c, y (micrometer), x (micrometer)" in page
        assert ("<td>2 &times; 512 &times; 512</td><td>1 &times; 256 &times; 256</td>"
                "<td>&lt;u2</td><td>1 &times; 0.5 &times; 0.5</td>") in page
        assert '<span class="swatch" style="background:#0000FF"></span>DAPI' in page
        assert "Label images: nuclei" in page

    def test_text_files_get_a_browsable_view(self, tmp_path):
        """CSV and other text files link to an HTML view in ro-crate-preview_files/; binary files do not."""
        input_tiff = tmp_path / "input.tif"
        input_tiff.write_bytes(b"II*\x00\x00\x01binary")
        dest = tmp_path / "crate"
        dest.mkdir()
        table = dest / "Nuclei.csv"
        table.write_text("# header l,d\nObjectNumber,AreaShape_Area\n1,42.5\n2,<40>\n")

        create_ro_crate(str(dest), str(make_bilayers_config(tmp_path)), [str(input_tiff)], [str(table)])
        page = (dest / "ro-crate-preview.html").read_text(encoding="utf-8")

        assert '<a href="ro-crate-preview_files/Nuclei.csv.html">view</a>' in page
        assert '<a href="Nuclei.csv">raw file</a>' in page
        assert '<a href="ro-crate-preview_files/config.yaml.html">view</a>' in page
        # The referenced input links to where it is.
        assert '<a href="../input.tif">open</a>' in page
        assert not any("input.tif" in view.name for view in (dest / "ro-crate-preview_files").iterdir())

        table_view = (dest / "ro-crate-preview_files" / "Nuclei.csv.html").read_text(encoding="utf-8")
        assert '<a href="../ro-crate-preview.html#Nuclei.csv">' in table_view
        assert '<a href="../Nuclei.csv">raw file</a>' in table_view
        assert "<th>ObjectNumber</th><th>AreaShape_Area</th>" in table_view
        assert '<tr class="types"><th>integer</th><th>decimal</th></tr>' in table_view
        assert "<tr><td>2</td><td>&lt;40&gt;</td></tr>" in table_view

        config_view = (dest / "ro-crate-preview_files" / "config.yaml.html").read_text(encoding="utf-8")
        assert '<li><span class="key">algorithm_folder_name</span>: <span class="string">empanada_inference</span></li>' in config_view

        # The views are not payload: they are not described in the metadata.
        assert not any(eid.startswith("ro-crate-preview_files") for eid in TestCreateRoCrate._read_ids(dest))

    def test_preview_shows_bilayers_details(self, tmp_path):
        dest = self._make_crate(tmp_path, make_ome_zarr_v2(tmp_path / "input.ome.zarr"))
        page = (dest / "ro-crate-preview.html").read_text(encoding="utf-8")

        assert "<strong>Bilayers workflow</strong>" in page
        assert 'Empanada (<a href="https://doi.org/10.1083/jcb.202208005">doi:10.1083/jcb.202208005</a>)' in page
        assert "Docker image: <code>czii/empanada-napari:latest</code> (linux/amd64)" in page
        assert "Command: <code>python -m empanada.inference</code>" in page
        assert "<tr><td>input_image</td><td>image</td><td>--image</td><td></td></tr>" in page
        assert "<tr><td>model</td><td>string</td><td>--model</td><td>MitoNet_v1_mini</td><td></td></tr>" in page

    def test_preview_shows_parameter_values(self, tmp_path):
        input_zarr = make_ome_zarr_v2(tmp_path / "input.ome.zarr")
        dest = tmp_path / "crate"

        create_ro_crate(str(dest), str(make_bilayers_config(tmp_path)), [str(input_zarr)],
                        parameters={"model": "MitoNet_v1"})
        page = (dest / "ro-crate-preview.html").read_text(encoding="utf-8")

        assert "<th>Default</th><th>Value</th><th>Description</th>" in page
        assert "<tr><td>model</td><td>string</td><td>--model</td><td>MitoNet_v1_mini</td><td>MitoNet_v1</td><td></td></tr>" in page
        # The inputs and outputs tables have no values.
        assert "<tr><td>input_image</td><td>image</td><td>--image</td><td></td></tr>" in page

    def test_preview_shows_parameter_values_by_section(self, tmp_path):
        config = tmp_path / "config.yaml"
        config.write_text(SECTIONED_CONFIG)
        dest = tmp_path / "crate"

        create_ro_crate(str(dest), str(config), [str(make_ome_zarr_v2(tmp_path / "input.ome.zarr"))],
                        parameters={"pre_processing": {"normalisation": "none"},
                                    "registration": {"normalisation": True}})
        page = (dest / "ro-crate-preview.html").read_text(encoding="utf-8")

        assert "<tr><td>normalisation</td><td>dropdown</td><td></td><td>percentile</td><td>none</td><td></td></tr>" in page
        assert "<tr><td>normalisation</td><td>checkbox</td><td></td><td>False</td><td>True</td><td></td></tr>" in page
        assert ('<tr><td>method</td><td>textbox</td><td></td><td>orb</td><td class="type">default</td>'
                '<td></td></tr>') in page

    def test_json_and_yaml_views_are_trees(self, tmp_path):
        """JSON and YAML files are shown as a collapsible tree; files that do not parse as plain text."""
        dest = tmp_path / "crate"
        dest.mkdir()
        measurements = dest / "measurements.json"
        write_json(measurements, {"cells": [{"id": 1, "area": 42.5, "url": "https://example.org/<1>"}],
                                  "valid": True, "note": None, "empty": []})
        broken = dest / "broken.yaml"
        broken.write_text("key: [unclosed\n")

        create_ro_crate(str(dest), str(make_bilayers_config(tmp_path)), [str(make_ome_zarr_v2(tmp_path / "input.ome.zarr"))],
                        [str(measurements), str(broken)])
        page = (dest / "ro-crate-preview.html").read_text(encoding="utf-8")
        view = (dest / "ro-crate-preview_files" / "measurements.json.html").read_text(encoding="utf-8")

        assert '<a href="ro-crate-preview_files/measurements.json.html">view</a>' in page
        assert ('<details open><summary><span class="key">cells</span> <span class="type">1 item</span></summary>'
                '<ul><li><details open><summary><span class="index">0</span> <span class="type">3 items</span>') in view
        assert '<li><span class="key">area</span>: 42.5</li>' in view
        assert ('<li><span class="key">url</span>: <a href="https://example.org/&lt;1&gt;">'
                'https://example.org/&lt;1&gt;</a></li>') in view
        assert '<li><span class="key">valid</span>: <span class="type">true</span></li>' in view
        assert '<li><span class="key">note</span>: <span class="type">null</span></li>' in view
        assert '<li><span class="key">empty</span>: <span class="type">[]</span></li>' in view
        broken_view = (dest / "ro-crate-preview_files" / "broken.yaml.html").read_text(encoding="utf-8")
        assert "<pre>key: [unclosed\n</pre>" in broken_view

    def test_large_table_view_is_truncated(self, tmp_path, monkeypatch):
        monkeypatch.setattr("fair_metadata_integration.preview.MAX_VIEW_ROWS", 2)
        table = tmp_path / "crate" / "Image.csv"
        table.parent.mkdir()
        table.write_text("ImageNumber\n1\n2\n3\n")

        dest = self._make_crate(tmp_path, make_ome_zarr_v2(tmp_path / "input.ome.zarr"), [table])

        view = (dest / "ro-crate-preview_files" / "Image.csv.html").read_text(encoding="utf-8")
        assert "3 rows &times; 1 columns, showing the first 2" in view
        assert "<td>3</td>" not in view

    def test_unreadable_details_do_not_break_the_preview(self, tmp_path):
        broken = tmp_path / "broken.ome.zarr"
        broken.mkdir()
        (broken / ".zattrs").write_text("{not json")

        dest = self._make_crate(tmp_path, broken)

        assert "<strong>OME-Zarr" not in (dest / "ro-crate-preview.html").read_text(encoding="utf-8")

    def test_cellprofiler_csv_column_types(self, tmp_path):
        table = tmp_path / "Image.csv"
        table.write_text("# header l,d,s\nImageNumber,Count_Cells,FileName_DNA\n1,12.0,a.tif\n2,8.0,b.tif\n")

        assert table_details(table) == {
            "columns": ["ImageNumber", "Count_Cells", "FileName_DNA"],
            "types": ["integer", "decimal", "text"],
            "rows": 2,
        }

    def test_ome_zarr_v3_details(self, tmp_path):
        details = ome_zarr_details(make_ome_zarr_v3(tmp_path / "image.ome.zarr"))

        assert details["version"] == "0.5"
        image = details["images"][0]
        assert image["name"] == "cells"
        assert [level["shape"] for level in image["levels"]] == [[2, 512, 512], [2, 256, 256]]
        assert image["levels"][0]["chunks"] == [1, 256, 256]
        assert image["levels"][0]["dtype"] == "uint16"
        assert [channel["label"] for channel in image["channels"]] == ["DAPI", "GFP"]

    def test_ome_zarr_plate_and_bioformats2raw_details(self, tmp_path):
        plate = tmp_path / "plate.ome.zarr"
        write_json(plate / ".zattrs", {"plate": {
            "version": "0.4", "name": "screen", "rows": [{"name": "A"}, {"name": "B"}],
            "columns": [{"name": "1"}, {"name": "2"}, {"name": "3"}], "wells": [{"path": "A/1"}, {"path": "B/3"}]}})
        converted = tmp_path / "converted.ome.zarr"
        write_json(converted / ".zattrs", {"bioformats2raw.layout": 3})
        make_ome_zarr_v2(converted / "0")
        make_ome_zarr_v2(converted / "1")

        assert ome_zarr_details(plate)["plate"] == {"name": "screen", "rows": 2, "columns": 3, "wells": 2}
        series = ome_zarr_details(converted)["images"]
        assert [image["name"] for image in series] == ["Series 0", "Series 1"]
        assert series[1]["levels"][1]["shape"] == [2, 256, 256]

    def test_plain_folder_has_no_ome_zarr_details(self, tmp_path):
        (tmp_path / "images").mkdir()
        assert ome_zarr_details(tmp_path / "images") is None

    @staticmethod
    def _make_crate(tmp_path: Path, input_path: Path, output_paths: list[Path] | None = None) -> Path:
        dest = tmp_path / "crate"
        if output_paths is None:
            output = dest / "output.ome.zarr"
            output.mkdir(parents=True, exist_ok=True)
            output_paths = [output]
        create_ro_crate(str(dest), str(make_bilayers_config(tmp_path)), [str(input_path)], [str(p) for p in output_paths])
        return dest


def make_example_crate(tmp_path: Path) -> Path:
    """Write an example crate to inspect under *tmp_path*, print where it is, and return its folder.

    OME-Zarr input with channels and a label image; OME-Zarr (Zarr v3) and CellProfiler CSV outputs.
    """
    sources = tmp_path / "sources"
    sources.mkdir(parents=True, exist_ok=True)

    dest = tmp_path / "output"
    dest.mkdir(parents=True, exist_ok=True)

    bilayers_config = make_bilayers_config(sources)
    input_zarr = make_ome_zarr_v2(sources / "cells.ome.zarr")
    output_labels = make_ome_zarr_v3(dest / "segmentation.ome.zarr")
    output_csv = dest / "Nuclei.csv"
    output_csv.write_text(
        "# header l,l,d,d,s\n"
        "ImageNumber,ObjectNumber,AreaShape_Area,Intensity_MeanIntensity_DAPI,FileName_DAPI\n"
        "1,1,412.0,0.21,cells.ome.zarr\n"
        "1,2,388.0,0.19,cells.ome.zarr\n"
        "1,3,455.0,0.24,cells.ome.zarr\n"
    )

    create_ro_crate(
        dest_path=str(dest),
        workflow_schema_filename=str(bilayers_config),
        input_paths=[str(input_zarr)],
        output_paths=[str(output_labels), str(output_csv)],
    )

    print(f"\nCrate:    {dest}")
    print(f"Metadata: {dest / 'ro-crate-metadata.json'}")
    print(f"Preview:  {dest / 'ro-crate-preview.html'}")
    return dest


def test_example_crate(tmp_path):
    """Writes the example crate and prints its path; pytest keeps tmp_path of the last 3 runs (see with -s)."""
    dest = make_example_crate(tmp_path)

    assert (dest / "ro-crate-preview.html").exists()


if __name__ == "__main__":
    # Write the example crate to a folder that is kept: python tests/test_metadata_integration.py [folder]
    import sys
    import tempfile

    make_example_crate(Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="fair-metadata-crate-")))


ASSAY = 'https://seek.famenl.org/assays/46'


def crate_graph(crate_path):
    return {entity['@id']: entity for entity in
            json.loads((Path(crate_path) / 'ro-crate-metadata.json').read_text(encoding='utf-8'))['@graph']}


class TestRecordNextToInputs:
    """A run's crate, like a store's, packages the record files (fame.json or seek.json) next to its inputs."""

    def run(self, tmp_path, inputs=None, **kwargs):
        input_zarr, output_zarr = make_ome_zarr_dirs(tmp_path)
        dest = tmp_path / 'crate'
        create_ro_crate(str(dest), str(make_bilayers_config(tmp_path)), inputs or [str(input_zarr)],
                        [str(output_zarr)], **kwargs)
        return dest, crate_graph(dest)

    def test_record_files_of_inputs(self, tmp_path):
        # inputs in two folders, one given as a group of tiles: each folder's file, kept apart by name
        paths = []
        for folder in ('a', 'b'):
            (tmp_path / folder).mkdir()
            (tmp_path / folder / 'fame.json').write_text(json.dumps(folder))
            for index in range(2):
                paths.append(tmp_path / folder / f'tile{index}.tiff')
                paths[-1].write_bytes(b'II*\x00')
        dest, graph = self.run(tmp_path, inputs=[paths[0], {'name': 'Tiles', 'paths': paths[2:]}])
        assert json.loads((dest / 'fame.json').read_text()) == 'a'
        assert json.loads((dest / 'fame-2.json').read_text()) == 'b'
        assert graph['fame-2.json']['about'] == {'@id': './'} and 'isPartOf' not in graph['./']

    def test_switched_off_and_package(self, tmp_path):
        (tmp_path / 'fame.json').write_text(json.dumps({'url': ASSAY}))
        assert 'fame.json' not in self.run(tmp_path, find_record=False)[1]
        # a package's records are its investigation's
        table = tmp_path / 'table.csv'
        table.write_text('a\n1\n')
        create_ro_crate(str(tmp_path), input_paths=[str(table)], investigation={
            'identifier': 'study', 'name': 'Study', 'description': 'A study'})
        assert 'fame.json' not in crate_graph(tmp_path)
