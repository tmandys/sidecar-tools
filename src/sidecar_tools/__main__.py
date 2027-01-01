"""Inspect metadata mappings and transfer explicit DOP/XMP sidecar files."""
import argparse
import json
from decimal import Decimal
from pathlib import Path
from glob import has_magic
from ._version import __version__
from .mappings import (MappingProfileError, compare_profiles, format_catalog, format_comparison,
                       format_table, get_catalog, get_profile, list_profiles, load_catalog,
                       load_iptc_reference, load_override, load_profile)
from .transfer import TransferError, transfer_files
from .transfer_batch import transfer_batch
from .properties import PropertyError, set_file, get_file
from .detection import resolve_profile
from .property_batch import properties_batch


def json_decimal(value):
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f'Cannot serialize {type(value).__name__}')


def get_table(data):
    width = max([len('Field ID')] + [len(row['field_id']) for row in data['fields']])
    lines = [f"Profile: {data['profile']} ({data['profile_selection']['method']})",
             f"{'Field ID':<{width}} | Status  | Value / Error"]
    for row in data['fields']:
        value = json.dumps(row.get('error', row.get('value')), ensure_ascii=False, default=json_decimal)
        lines.append(f"{row['field_id']:<{width}} | {row['status']:<7} | {value}")
    lines.extend('Warning: ' + warning for warning in data['warnings'])
    return '\n'.join(lines)


def get_inputs(inputs):
    """Keep the old `get PATH ID` spelling; multiple paths use --field."""
    paths = list(inputs)
    field_id = None
    if len(paths) == 2:
        last = paths[-1]
        if (not Path(last).exists() and not has_magic(last) and not any(c in last for c in '/\\:')
                and Path(last).suffix.lower() not in ('.dop', '.xmp')):
            field_id = paths.pop()
    return paths, field_id


def property_values(arguments):
    result = {}
    for argument in arguments:
        field_id, separator, raw = argument.partition('=')
        if not separator or not field_id:
            raise PropertyError('Use --set ID=JSON, e.g. --set development.bw=true')
        if field_id in result:
            raise PropertyError(f'Duplicate --set value: {field_id}')
        try:
            result[field_id] = json.loads(raw, parse_float=Decimal)
        except ValueError as exc:
            raise PropertyError(f'{field_id}: expected a JSON value after =') from exc
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='sidecar-tools', description=f'sidecar-tools {__version__}')
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    parser.add_argument('--catalog', help='Use a complete custom canonical catalog JSON')
    parser.add_argument('--iptc-reference', help='Import a local official IPTC TechReference JSON at runtime')
    parser.add_argument('--iptc-version', default='2025.1', help='Version of the supplied IPTC reference (default: 2025.1)')
    commands = parser.add_subparsers(dest='command', required=True)
    fields = commands.add_parser('fields', help='List canonical metadata field definitions')
    fields.add_argument('--field', help='Show one stable field ID')
    fields.add_argument('--format', choices=('table','json'), default='table')
    transfer = commands.add_parser('transfer', help='Transfer one sidecar or globs in any DOP/XMP direction')
    transfer.add_argument('direction', choices=('dop-to-xmp', 'xmp-to-dop', 'dop-to-dop', 'xmp-to-xmp'))
    transfer.add_argument('sources', nargs='+', help='Source paths/globs; legacy transfer SOURCE TARGET is also accepted')
    transfer.add_argument('--target', help='Exact destination file for a single literal source')
    transfer.add_argument('--image-name', help='Explicit image filename for a new DOP; otherwise infer from filenames, XMP or adjacent image')
    transfer.add_argument('--target-dir', help='Output directory; required for same-format automatic pairing')
    transfer.add_argument('--source-root', help='Preserve source subdirectories relative to this root')
    transfer.add_argument('--image-extension', help='Image extension for XMP to DOP pairing, e.g. .CR2')
    transfer.add_argument('--continue-on-error', action='store_true', help='Process remaining files after a conversion error')
    for command in (transfer,):
        command.add_argument('--include', action='append', default=[], metavar='GLOB',
                             help='Transfer only matching canonical IDs; case-sensitive, repeatable (e.g. iptc.*)')
        command.add_argument('--exclude', action='append', default=[], metavar='GLOB',
                             help='Exclude matching canonical IDs; wins over include, repeatable')
        command.add_argument('--set', dest='property_values', action='append', default=[], metavar='ID=JSON',
                             help='Set a canonical destination property after conversion; repeatable')
        command.add_argument('--bw', action=argparse.BooleanOptionalAction, default=None,
                             help='Set destination saturation to -100 (--bw) or reset to 0 (--no-bw); DOP also resets master hue and enables HSL/colour grading')
        command.add_argument('--invert', action=argparse.BooleanOptionalAction, default=None,
                             help='Replace the destination master curve with linear negative (--invert) or positive (--no-invert)')
        command.add_argument('--source-profile', help='Explicit bundled profile ID')
        command.add_argument('--target-profile', help='Explicit bundled profile ID')
        command.add_argument('--source-override', action='append', default=[])
        command.add_argument('--target-override', action='append', default=[])
        command.add_argument('--delete-missing', action='store_true', help='Delete only shared mapped fields absent in the source')
        command.add_argument('--create-missing', action='store_true', help='Allow creation of the target; source must exist')
        command.add_argument('--dry-run', action='store_true', help='Validate and report changes without writing')
        command.add_argument('--item-index', type=int, default=0, help='DOP item/virtual-copy index (default: 0)')

        command.add_argument('--format', choices=('table', 'json'), default='table')
    setting = commands.add_parser('set', help='Set properties in sidecars selected by paths or quoted globs')
    setting.add_argument('paths', nargs='+', help='Sidecar paths or quoted glob patterns, including **')
    setting.add_argument('--continue-on-error', action='store_true')
    setting.add_argument('--profile', help='Explicit profile override; default: detect from file')
    setting.add_argument('--override', action='append', default=[])
    setting.add_argument('--set', dest='property_values', action='append', required=True, metavar='ID=JSON')
    setting.add_argument('--create-missing', action='store_true')
    setting.add_argument('--image-name')
    setting.add_argument('--dry-run', action='store_true')
    setting.add_argument('--item-index', type=int, default=0)

    setting.add_argument('--format', choices=('table', 'json'), default='table')
    getting = commands.add_parser('get', help='Read one canonical ID or all supported readable fields')
    getting.add_argument('paths', nargs='+', help='Paths or quoted globs; legacy PATH ID is also accepted')
    getting.add_argument('--field', help='Canonical field ID; omit to list all readable fields')
    getting.add_argument('--continue-on-error', action='store_true')
    getting.add_argument('--profile', help='Explicit profile override; default: detect from file')
    getting.add_argument('--override', action='append', default=[])
    getting.add_argument('--item-index', type=int, default=0)

    getting.add_argument('--format', choices=('table', 'json'), default='table')
    mappings = commands.add_parser('mappings', help='Inspect profiles; no image files are modified')
    operations = mappings.add_subparsers(dest='operation', required=True)
    listing = operations.add_parser('list', help='List bundled application/version profiles')
    listing.add_argument('--format', choices=('table','json'), default='table')
    show = operations.add_parser('show', help='Show an application profile after overrides')
    show.add_argument('profile', nargs='?', help='Bundled profile ID')
    show.add_argument('--file', help='Read a complete custom profile instead')
    show.add_argument('--override', action='append', default=[], help='Apply a JSON override; repeat in precedence order')
    show.add_argument('--field', help='Show one canonical field binding')
    show.add_argument('--format', choices=('table','json'), default='table')
    compare = operations.add_parser('compare', help='Join source and target profiles by canonical field ID')
    compare.add_argument('source')
    compare.add_argument('target')
    compare.add_argument('--source-override', action='append', default=[])
    compare.add_argument('--target-override', action='append', default=[])
    compare.add_argument('--format', choices=('table','json'), default='table')
    args, extra = parser.parse_known_args(argv)
    # argparse's nargs='+' leaves positional groups following options unparsed.
    # Accept source/path groups after options while rejecting unknown switches.
    if extra:
        if args.command in ('get', 'set') and not any(value.startswith('-') for value in extra):
            args.paths.extend(extra)
        elif args.command == 'transfer' and not any(value.startswith('-') for value in extra):
            args.sources.extend(extra)
        else:
            parser.error('unrecognized arguments: ' + ' '.join(extra))
    exit_code = 0
    if args.catalog and args.iptc_reference:
        parser.error('Choose --catalog or --iptc-reference, not both')
    try:
        catalog = (load_catalog(args.catalog) if args.catalog else
                   load_iptc_reference(args.iptc_reference, version=args.iptc_version)
                   if args.iptc_reference else get_catalog())
        multi_properties = False
        if args.command in ('get', 'set'):
            if args.command == 'get':
                args.paths, args.field_id = get_inputs(args.paths)
                if args.field_id is not None and args.field is not None:
                    parser.error('Use either a positional field ID or --field, not both')
            args.path = args.paths[0]
            multi_properties = len(args.paths) > 1 or any(has_magic(p) and not Path(p).is_file() for p in args.paths)
        if multi_properties:
            options = dict(operation=args.command, profile=args.profile, overrides=args.override,
                           item_index=args.item_index, catalog=catalog,
                           continue_on_error=args.continue_on_error)
            if args.command == 'get':
                options['field_id'] = args.field_id if args.field_id is not None else args.field
            else:
                options.update(values=property_values(args.property_values), create_missing=args.create_missing,
                               image_name=args.image_name, dry_run=args.dry_run)
            data = properties_batch(args.paths, **options)
            exit_code = 1 if data['failed'] else 0
            lines = [f"{data['planned']} files planned; {data['written']} written; {data['failed']} failed; {data['not_processed']} not processed"]
            for row in data['files']:
                lines.append(f"{row['status']}: {row['path']}")
                if 'error' in row:
                    lines.append('Error: ' + row['error'])
                elif args.command == 'get':
                    lines.append(get_table(row))
                else:
                    lines.append(f"Profile: {row['profile']} ({row['profile_selection']['method']}); {len(row['changes'])} changes; written={row['written']}")
            table = '\n'.join(lines)
        elif args.command == 'transfer':
            source_format, target_format = args.direction.split('-to-')
            # Retain the old exact-pair spelling without mistaking two cross-format
            # source paths for a source/target pair. --target-dir always selects pairing.
            if (args.command == 'transfer' and args.target is None and args.target_dir is None
                    and args.source_root is None and args.image_extension is None
                    and len(args.sources) == 2
                    and all(not has_magic(p) or Path(p).is_file() for p in args.sources)
                    and (source_format == target_format or Path(args.sources[1]).suffix.lower() != '.' + source_format)):
                args.target = args.sources.pop()
            if args.target is not None:
                if args.target_dir is not None or args.source_root is not None or args.image_extension is not None:
                    parser.error('--target cannot be combined with automatic pairing options')
                if len(args.sources) != 1 or (has_magic(args.sources[0]) and not Path(args.sources[0]).is_file()):
                    parser.error('--target requires one literal source; use --target-dir for globs or multiple sources')
            options = dict(
                delete_missing=args.delete_missing, create_missing=args.create_missing,
                dry_run=args.dry_run, item_index=args.item_index, catalog=catalog,
                invert=args.invert, bw=args.bw, properties=property_values(args.property_values),
                include=args.include, exclude=args.exclude,
                direction=args.direction, source_overrides=args.source_override, target_overrides=args.target_override)
            if args.target is None:
                data = transfer_batch(args.sources, args.source_profile, args.target_profile, target_dir=args.target_dir,
                    source_root=args.source_root, image_extension=args.image_extension,
                    continue_on_error=args.continue_on_error, image_name=args.image_name, **options)
                exit_code = 1 if data['failed'] else 0
                lines = [f"{data['planned']} files planned; {data['written']} written; {data['failed']} failed; {data['not_processed']} not processed"]
                for row in data['files']:
                    detail = row.get('error', str(len(row.get('changes', []))) + ' changes')
                    lines.append(f"{row['status']}: {row['source']} -> {row['target']}: {detail}")
                    if 'source_profile' in row:
                        lines.append(f"  Profiles: {row['source_profile']} ({row['source_profile_selection']['method']}) -> {row['target_profile']} ({row['target_profile_selection']['method']})")
                    lines.extend('Warning: ' + w for w in row.get('warnings', []))
            else:
                result = transfer_files(args.sources[0], args.target, args.source_profile, args.target_profile, image_name=args.image_name, **options)
                data = result.to_dict()
                lines = [f"Profiles: {data['source_profile']} ({data['source_profile_selection']['method']}) -> {data['target_profile']} ({data['target_profile_selection']['method']})"]
                lines += [f"{len(result.changes)} changes; created={result.created}; written={result.written}; dry_run={args.dry_run}"]
                lines.extend(f"{c['operation']}: {c['field_id']}" for c in result.changes)
                lines.extend('Warning: ' + warning for warning in result.warnings)
                lines.append(f'{len(result.skipped)} fields skipped (use --format json for reasons).')
            data.update({'dry_run': args.dry_run})
            table = '\n'.join(lines)
        elif args.command == 'get':
            if args.field_id is not None and args.field is not None:
                parser.error('Use either a positional field ID or --field, not both')
            profile, selection = resolve_profile(args.path, args.profile, catalog=catalog)
            for path in args.override:
                profile = load_override(profile, path, catalog=catalog)
            data = get_file(args.path, profile, args.field_id if args.field_id is not None else args.field,
                            item_index=args.item_index, catalog=catalog)
            data['profile_selection'] = selection
            exit_code = 1 if data['failed'] else 0
            table = get_table(data)
        elif args.command == 'set':
            profile, selection = resolve_profile(args.path, args.profile, catalog=catalog,
                                                  allow_missing=args.create_missing)
            for path in args.override:
                profile = load_override(profile, path, catalog=catalog)
            result = set_file(args.path, profile, property_values(args.property_values),
                              create_missing=args.create_missing, image_name=args.image_name,
                              dry_run=args.dry_run, item_index=args.item_index, catalog=catalog)
            data = result.to_dict()
            data.update(profile=profile.id, profile_selection=selection, dry_run=args.dry_run)
            table = (f"Profile: {profile.id} ({selection['method']})\n"
                     f'{len(result.changes)} changes; created={result.created}; written={result.written}; dry_run={args.dry_run}')
        elif args.command == 'fields':
            data = catalog.to_dict()
            if args.field:
                catalog.field(args.field)
                data['fields'] = [f for f in data['fields'] if f['id'] == args.field]
            table = format_catalog(catalog) if not args.field else json.dumps(data['fields'][0], ensure_ascii=False, indent=2)
        elif args.operation == 'list':
            data = list_profiles()
            table = '\n'.join(data)
        elif args.operation == 'show':
            if bool(args.profile) == bool(args.file):
                parser.error('Specify exactly one bundled profile ID or --file')
            profile = load_profile(args.file, catalog=catalog) if args.file else get_profile(args.profile, catalog=catalog)
            for path in args.override:
                profile = load_override(profile, path, catalog=catalog)
            data = profile.to_dict()
            if args.field:
                data['fields'] = [profile.field(args.field).to_dict()]
            table = format_table(profile) if not args.field else json.dumps(data['fields'][0], ensure_ascii=False, indent=2)
        else:
            source = get_profile(args.source, catalog=catalog)
            target = get_profile(args.target, catalog=catalog)
            for path in args.source_override:
                source = load_override(source, path, catalog=catalog)
            for path in args.target_override:
                target = load_override(target, path, catalog=catalog)
            data = compare_profiles(source, target, catalog=catalog)
            table = format_comparison(data)
    except (MappingProfileError, TransferError, PropertyError, OSError, UnicodeError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(data, ensure_ascii=False, indent=2, default=json_decimal) if args.format == 'json' else table)
    return exit_code


if __name__ == '__main__':
    raise SystemExit(main())
