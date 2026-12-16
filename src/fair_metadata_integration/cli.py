"""Command line interfaces: create-ro-crate writes a Workflow Run Crate for a run of a bilayers workflow; fmi works
with the SEEK records data belongs to, and renders a crate's preview to images."""
import argparse

from .metadata_integration import create_ro_crate


def parse_args(args=None):
    parser = argparse.ArgumentParser(
        prog='create-ro-crate',
        description='Write a Workflow Run Crate describing a run of a Bilayers workflow.')
    parser.add_argument('dest_path', help='folder the crate is written to, created if it does not exist')
    parser.add_argument('workflow_schema', help='the Bilayers config.yaml describing the workflow')
    parser.add_argument('-i', '--input', dest='input_paths', nargs='+', default=[], metavar='PATH',
                        help='the data the run consumed (e.g. an OME-Zarr folder or a TIFF file)')
    parser.add_argument('-o', '--output', dest='output_paths', nargs='+', default=[], metavar='PATH',
                        help='the data the run produced')
    parser.add_argument('-m', '--metadata', dest='metadata_paths', nargs='+', default=[], metavar='PATH',
                        help='further files describing the data, copied into the crate')
    parser.add_argument('-p', '--parameters', metavar='PATH',
                        help="YAML or JSON file of the values the run gave the workflow's parameters")
    parser.add_argument('--copy-inputs', action='store_true',
                        help='copy inputs outside the crate into it, rather than referencing them')
    parser.add_argument('--copy-outputs', action='store_true',
                        help='copy outputs outside the crate into it, rather than referencing them')
    parser.add_argument('--run-name', help='name of the run')
    parser.add_argument('--start-time', help='when the run started, as ISO date and time')
    parser.add_argument('--end-time', help='when the run ended, as ISO date and time')
    parser.add_argument('--software', nargs='+', metavar=('NAME', 'URL VERSION'),
                        help='the software implementing the workflow: its name, and optionally its URL and version')
    parser.add_argument('--gen-preview', action=argparse.BooleanOptionalAction, default=True,
                        help='write ro-crate-preview.html (default: yes)')
    return parser.parse_args(args)


def main(args=None):
    args = parse_args(args)
    create_ro_crate(args.dest_path, args.workflow_schema, args.input_paths, args.output_paths, args.metadata_paths,
                    parameters=args.parameters, copy_inputs=args.copy_inputs, copy_outputs=args.copy_outputs,
                    gen_preview=args.gen_preview, run_name=args.run_name, start_time=args.start_time,
                    end_time=args.end_time,
                    software=dict(zip(('name', 'url', 'version'), args.software)) if args.software else None)
    print(f'RO-Crate written to {args.dest_path}')


if __name__ == '__main__':
    main()


def parse_fmi_args(args=None):
    """The arguments of the fmi command: working with the SEEK records (e.g. in FAME) data belongs to, and rendering a
    crate's preview to images."""
    import os
    token = dict(default=os.environ.get('SEEK_TOKEN'),
                 help='SEEK API token (default: the SEEK_TOKEN environment variable)')
    parser = argparse.ArgumentParser(prog='fmi', description='Work with the SEEK (e.g. FAME) records data belongs to, '
                                                             "and render a crate's preview to images.")
    commands = parser.add_subparsers(dest='command', required=True)
    record = commands.add_parser('record', help='write the record file (e.g. fame.json) next to the source data, '
                                                'for the crates to package')
    record.add_argument('url', help="the record's URL, e.g. https://seek.famenl.org/assays/46")
    record.add_argument('folder', help='the folder of the source data')
    record.add_argument('--name', default='fame.json', help='the file name (default: fame.json)')
    record.add_argument('--token', **token)
    suggest = commands.add_parser('suggest', help="records SEEK's search finds, e.g. for a folder's name, "
                                                  'to confirm by hand')
    suggest.add_argument('seek', help="the SEEK instance's URL, e.g. https://seek.famenl.org")
    suggest.add_argument('query', help='what to search for')
    suggest.add_argument('--type', dest='types', nargs='+', default=['assays'], metavar='TYPE',
                         help='kinds of record (default: assays), e.g. studies samples')
    suggest.add_argument('--token', **token)
    ingest = commands.add_parser('ingest', help="fill in a SEEK assay's empty acquisition fields from a store's "
                                                'crate (interim, until SEEK reads ISA RO-Crates)')
    ingest.add_argument('store', help='the OME-Zarr store, with its crate')
    ingest.add_argument('--record', help='the assay (default: the record the crate is part of, or the one its '
                                         'record file names)')
    ingest.add_argument('--dry-run', action='store_true', help='show what would be filled in, write nothing')
    ingest.add_argument('--token', **token)
    link = commands.add_parser('link-submission', help='link SEEK assays to the BioImage Archive study holding '
                                                       'their data')
    link.add_argument('accession', help='the BioImage Archive accession, e.g. S-BIAD217')
    link.add_argument('assays', nargs='+', metavar='ASSAY', help="the assays' URLs")
    link.add_argument('--title', help='title of the data file made in SEEK')
    link.add_argument('--description', help='its description')
    link.add_argument('--license', help='its license, as an SPDX id (e.g. CC-BY-4.0)')
    link.add_argument('--token', **token)
    render = commands.add_parser('render-preview', help="render a crate's ro-crate-preview.html to high-resolution "
                                                        'PNGs, e.g. for slides')
    render.add_argument('crate', help='the folder of the crate')
    render.add_argument('dest', help='the folder the PNGs are written to, best outside the crate')
    render.add_argument('--scale', type=float, default=3, help='pixels per CSS pixel (default: 3)')
    render.add_argument('--width', type=int, default=1000, help='width of the page in CSS pixels (default: 1000)')
    render.add_argument('--browser', help='path of Edge, Chrome or Chromium (default: the one found)')
    return parser.parse_args(args)


def fmi_main(args=None):
    from . import seek
    args = parse_fmi_args(args)
    if args.command == 'render-preview':
        from .preview_render import render_preview
        for path in render_preview(args.crate, args.dest, scale=args.scale, width=args.width, browser=args.browser):
            print(f'Written {path}')
    elif args.command == 'record':
        print(f'Written {seek.write_record_file(args.url, args.folder, args.name, args.token)}')
    elif args.command == 'suggest':
        found = seek.suggest_records(args.seek, args.query, args.types, args.token)
        for record in found:
            print(f'{record["url"]}\t{record["type"]}\t{record["name"]}')
        if not found:
            print('No records found')
    elif args.command == 'ingest':
        filled = seek.ingest_crate(args.store, args.token, args.record, dry_run=args.dry_run)
        for name, value in filled.items():
            print(f'{name}: {value}')
        if not filled:
            print('Nothing to fill in')
    else:
        print(seek.link_submission(args.assays, args.accession, args.token, args.title, args.description,
                                   args.license))
