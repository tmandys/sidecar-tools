"""Conservative profile selection from sidecar content, with reported defaults."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from . import dop, xmp
from .mappings import MappingProfileError, get_catalog, get_profile, list_profiles, load_override


def resolve_profile(path, profile=None, *, catalog=None, allow_missing=False):
    """Return (profile, selection details); explicit profiles always take priority.

    DOP requires exact software/schema evidence. XMP without application evidence
    uses a format default only when exactly one general XMP profile exists.
    Lightcraft is a specialized profile selected by its private settings marker.
    This fallback is a mapping policy, not a claim about the producing software.
    """
    catalog = catalog or get_catalog()
    if profile is not None:
        selected = get_profile(profile, catalog=catalog) if isinstance(profile, str) else profile
        return selected, {'method': 'explicit', 'evidence': []}
    path = Path(path)
    profiles = [get_profile(name, catalog=catalog) for name in list_profiles()]

    def format_defaults(fmt):
        # A specialized application profile must not make generic/new XMP
        # ambiguous or become the fallback for unrelated packets.
        return [p for p in profiles if p.format == fmt and p.id != 'lightcraft-0.14']

    def unique(candidates, method, evidence):
        if len(candidates) != 1:
            raise MappingProfileError(f"Cannot uniquely select a profile for {path}; use --profile explicitly")
        return candidates[0], {'method': method, 'evidence': evidence}

    if not path.exists():
        if not allow_missing:
            raise FileNotFoundError(path)
        fmt = path.suffix.lower().lstrip('.')
        if fmt not in ('dop', 'xmp'):
            raise MappingProfileError("Cannot select a profile for a new file without .dop/.xmp; use --profile")
        return unique(format_defaults(fmt), 'new-file-format-default', [fmt])
    text = path.read_text(encoding='utf-8-sig')
    if not text.strip():
        raise MappingProfileError("An empty file is not a valid sidecar")
    if not text.lstrip().startswith('<'):
        try:
            sidecar = dop.loads(text)['Sidecar']
            software, version = sidecar['Software'], sidecar['Version']
            if not isinstance(software, str) or not isinstance(version, str):
                raise ValueError("Software and Version must be strings")
        except (ValueError, KeyError, TypeError) as exc:
            raise MappingProfileError(f"Cannot detect DOP profile: {exc}; use --profile only for a valid supported file") from exc
        candidates = [p for p in profiles if p.format == 'dop' and version in p.format_versions
                      and software in {p.application + ' ' + v for v in p.versions}]
        return unique(candidates, 'dop-software-version', [software, version])
    try:
        # Validate XMP structure and reject DTDs before inspecting XML evidence.
        packet = xmp.loads(text)
        root = ET.fromstring(text)
    except Exception as exc:
        raise MappingProfileError(f"Cannot detect XMP profile: {exc}") from exc
    rdf_tag = '{' + xmp.RDF + '}'
    rdf = root if root.tag == rdf_tag + 'RDF' else root.find(rdf_tag + 'RDF')
    if packet.does_property_exist(xmp.LIGHTCRAFT, 'settings'):
        # Lightcraft retains older Lightroom history. Namespace identity (not
        # prefix spelling or JSON process version) establishes this mapping.
        return unique([p for p in profiles if p.id == 'lightcraft-0.14'],
                      'xmp-lightcraft-settings', ['{' + xmp.LIGHTCRAFT + '}settings'])
    evidence = []

    def add_values(node, tag):
        if tag in node.attrib:
            evidence.append(node.attrib[tag])
        for child in node.findall(tag):
            if len(child):
                raise MappingProfileError("Ambiguous application metadata; use --profile")
            evidence.append(child.text or '')

    for description in rdf.findall(rdf_tag + 'Description'):
        add_values(description, '{' + xmp.XMP + '}CreatorTool')
        history_tag = '{' + xmp.XMP_MM + '}History'
        for history in description.findall(history_tag):
            # Use only the latest history event; older editors are not current evidence.
            sequence = history.find(rdf_tag + 'Seq')
            if sequence is not None and len(sequence):
                last = sequence[-1]
                add_values(last, '{' + xmp.RESOURCE_EVENT + '}softwareAgent')
                for nested in last.findall(rdf_tag + 'Description'):
                    add_values(nested, '{' + xmp.RESOURCE_EVENT + '}softwareAgent')
    evidence = list(dict.fromkeys(value.strip() for value in evidence if value.strip()))
    candidates = [p for p in profiles if p.format == 'xmp']
    if not evidence:
        return unique(format_defaults('xmp'), 'xmp-format-default', [])
    # Conflicting or unsupported explicit software markers must not fall through
    # to the format default, even when only one profile is installed.
    matches = []
    for marker in evidence:
        matches.append({p.id for p in candidates for version in p.versions
                        if re.fullmatch(re.escape(p.application + ' ' + version) + r'(?:\s+\([^)]*\))?', marker)})
    common = set.intersection(*matches)
    return unique([p for p in candidates if p.id in common], 'xmp-application-metadata', evidence)


def detect_profile(path, *, catalog=None):
    """Return the detected profile for an existing sidecar."""
    return resolve_profile(path, catalog=catalog)[0]


def resolve_transfer_profiles(source, target, source_profile=None, target_profile=None, *,
                              source_overrides=(), target_overrides=(), catalog=None,
                              create_missing=False, direction=None):
    """Select and override both profiles independently for one file pair."""
    catalog = catalog or get_catalog()
    selected_source, source_selection = resolve_profile(source, source_profile, catalog=catalog)
    selected_target, target_selection = resolve_profile(target, target_profile, catalog=catalog,
                                                        allow_missing=create_missing)
    if direction is not None:
        expected = tuple(direction.split('-to-'))
        if expected not in (('dop', 'xmp'), ('xmp', 'dop'), ('dop', 'dop'), ('xmp', 'xmp')):
            raise MappingProfileError('Unsupported transfer direction')
        if (selected_source.format, selected_target.format) != expected:
            raise MappingProfileError('Detected or explicit profile formats do not match the requested direction')
    for path in source_overrides:
        selected_source = load_override(selected_source, path, catalog=catalog)
    for path in target_overrides:
        selected_target = load_override(selected_target, path, catalog=catalog)
    details = {'source_profile': selected_source.id, 'target_profile': selected_target.id,
               'source_profile_selection': source_selection, 'target_profile_selection': target_selection,
               'source_overrides': list(selected_source.applied_overrides),
               'target_overrides': list(selected_target.applied_overrides)}
    return selected_source, selected_target, details
