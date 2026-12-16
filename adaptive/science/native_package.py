"""Validate and project the reviewed edition into bounded native text and facts."""
from __future__ import annotations
from hashlib import sha256
import json
from pathlib import Path
import re

from game_agents.npc_quest_generator import _native_widths
from science.barcode import verify_package

# An already saved edition can never silently acquire different case semantics.
# Add a new edition/migration deliberately instead of replacing this pin.
EDITION_1_PACKAGE_SHA256 = "99a9f833f889143d1a65ee15df21a6332294ee010b0e3b271197ad5041f3dbc2"


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def native_text(pages: list[str]) -> str:
    widths = _native_widths()
    encoded = []
    for page in pages:
        if not isinstance(page, str) or not page or len(page) > 500 or any(c in page for c in '$\\{}"'):
            raise ValueError("Unsupported native study text")
        lines = []
        for original in page.split("\n"):
            line = ""
            for word in original.split():
                if any(c not in widths for c in word) or sum(widths[c] for c in word) > 200:
                    raise ValueError("Unsupported glyph or unbreakable study label")
                candidate = (line + " " + word).strip()
                if sum(widths[c] for c in candidate) > 200:
                    lines.append(line)
                    line = word
                else:
                    line = candidate
            if line:
                lines.append(line)
        encoded.extend("\\n".join(lines[i:i + 2]) for i in range(0, len(lines), 2))
    result = "\\p".join(encoded) + "$"
    if len(result) > 900:
        raise ValueError("Study pages exceed native text buffer budget")
    return result


def generate_header(directory: Path, destination: Path) -> dict:
    if digest(directory / "package.json") != EDITION_1_PACKAGE_SHA256:
        raise ValueError("Immutable science edition 1 changed; use a new catalog edition")
    verify_package(directory)
    manifest = json.loads((directory / "manifest.json").read_bytes())
    package = json.loads((directory / "package.json").read_bytes())
    result = json.loads((directory / "result.json").read_bytes())
    if manifest["schema"] != "helix.study-manifest.v1" or package["schema"] != "helix.study-package.v1":
        raise ValueError("Unsupported science package schema")
    for name, expected in manifest["products"].items():
        if Path(name).name != name or digest(directory / name) != expected:
            raise ValueError(f"Scientific product changed: {name}")
    if (package["edition"] != 1 or manifest["edition"] != 1 or len(package["cases"]) != 1
            or package["study_id"] != manifest["study_id"] or result["study_id"] != package["study_id"]
            or package["result_sha256"] != digest(directory / "result.json")
            or result["claim_kind"] != "computed" or result["rule"]["species_calling"] != "disabled"):
        raise ValueError("Edition 1 requires one reviewed computed genus study")
    case = package["cases"][0]
    if (case["case_id"] != "barcode-01" or case["recommended_conclusion"] != "genus_only"
            or case["source_split"] != "test_unseen" or case["marker"] != "COI"
            or not case["review"]["species_absent_from_reference"]):
        raise ValueError("Unsupported native teaching case")
    queries = [q for q in result["queries"] if q["specimen_id"] == case["specimen_id"]]
    if len(queries) != 1:
        raise ValueError("Case has no unique scientific result")
    query = queries[0]
    hit = query["best_alignment"]
    for field in ("sequence_length", "identity_bp", "query_coverage_bp"):
        value = case[field]
        if type(value) is not int or not 1 <= value <= 65535:
            raise ValueError("Native numerical field outside u16")
    if (case["sequence_length"] != query["sequence_length"] or query["species_present_in_reference"]
            or case["identity_bp"] != hit["identity_bp"] or case["query_coverage_bp"] != hit["coverage_bp"]
            or case["top_reference_id"] != hit["reference_id"]):
        raise ValueError("Native case facts differ from the computed alignment")
    if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", case[field]) for field in ("specimen_id", "top_reference_id")):
        raise ValueError("Unsafe scientific identifier")
    for locale in ("en", "pt"):
        pages = case["pages"][locale]
        if case["specimen_id"] not in pages[0] or case["top_reference_id"] not in "\n".join(pages):
            raise ValueError("Native source identifiers missing")
        for field in ("identity_bp", "query_coverage_bp"):
            if f'{case[field] / 100:.2f}%' not in "\n".join(pages):
                raise ValueError("Native numeric text differs from result")
    header = ['#ifndef GUARD_HELIX_SCIENCE_CONTENT_H', '#define GUARD_HELIX_SCIENCE_CONTENT_H',
              '#define HELIX_SCIENCE_EDITION 1',
              '// Percentages are hundredths of a percent, never probabilities.',
              'const u16 gHelixScienceStudyDescriptor[8] = {1, 1, 1, %d, %d, %d, 2, 0};' % (
                  case["sequence_length"], case["identity_bp"], case["query_coverage_bp"])]
    package_hash = digest(directory / "package.json")
    header.append('const u8 gHelixSciencePackageHash[32] = {' + ','.join('0x' + package_hash[i:i+2] for i in range(0, 64, 2)) + '};')
    texts = {
        "Question": {locale: [package["question"][locale]] for locale in ("en", "pt")},
        "Evidence": case["pages"],
        "Explanation": {locale: case["pages"][locale][-2:] for locale in ("en", "pt")},
        "Origin": {
            "en": ["CanadianInvertebrates-ML\nPublic Canadian COI specimens.", "BarcodeBERT (2025)\nLicense: CC BY 3.0", "Archive study, edition 1.\nNot DNA from this fictional trail."],
            "pt": ["CanadianInvertebrates-ML\nDNA COI público do Canadá.", "BarcodeBERT (2025)\nLicença: CC BY 3.0", "Estudo do acervo, edição 1.\nNão é DNA desta trilha fictícia."],
        },
    }
    for name, locales in texts.items():
        header.append(f'static const u8 *const sScience{name}[2] = {{' + ', '.join(
            'COMPOUND_STRING("' + native_text(locales[locale]) + '")' for locale in ("en", "pt")) + '};')
    header.append('static const u8 *const sScienceFeedback[3][2] = {')
    for choice in ("species", "genus_only", "insufficient"):
        header.append('{' + ', '.join('COMPOUND_STRING("' + native_text([case["feedback"][locale][choice]]) + '")'
                                    for locale in ("en", "pt")) + '},')
    header.extend(['};', '#endif', ''])
    text = '\n'.join(header)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text)
    return {"edition": 1, "case_id": case["case_id"], "specimen_id": case["specimen_id"],
            "package_sha256": package_hash, "manifest_sha256": digest(directory / "manifest.json"),
            "result_sha256": digest(directory / "result.json"), "header_sha256": digest(destination),
            "sequence_length": case["sequence_length"], "identity_bp": case["identity_bp"],
            "query_coverage_bp": case["query_coverage_bp"], "recommended_conclusion": "genus_only"}


def generate_arc_header(directory: Path, destination: Path) -> dict:
    """Project immutable edition 2; edition 1's verifier and pin stay available."""
    from science.catalog_v2 import verify_package as verify_arc
    package = verify_arc(directory)
    cases = package['cases']
    package_hash = digest(directory / 'package.json')
    header = ['#ifndef GUARD_HELIX_SCIENCE_CONTENT_H', '#define GUARD_HELIX_SCIENCE_CONTENT_H',
              '#define HELIX_SCIENCE_EDITION 2',
              '// Fixed genus rule; percent identities are not probabilities.',
              'const u16 gHelixScienceStudyDescriptor[6][8] = {']
    for index, case in enumerate(cases):
        header.append('{1,2,%d,%d,%d,%d,%d,0},' % (index+1,case['sequence_length'],case['identity_bp'],case['query_coverage_bp'],2 if case['recommended_conclusion']=='genus_only' else 3))
    header.append('};')
    header.append('const u8 gHelixSciencePackageHash[32] = {' + ','.join('0x' + package_hash[i:i+2] for i in range(0,64,2)) + '};')
    def pair(pages):
        return '{' + ', '.join('COMPOUND_STRING("'+native_text(pages[loc])+'")' for loc in ('en','pt')) + '}'
    for name, selector in (
        ('Titles', lambda c: {loc:[c['title'][loc]] for loc in ('en','pt')}),
        ('Questions',lambda c:{loc:[c['title'][loc],package['question'][loc]] for loc in ('en','pt')}),
        ('EvidenceCases',lambda c:c['pages']),
        ('ExplanationCases',lambda c:{loc:c['pages'][loc][-2:] for loc in ('en','pt')}),
    ):
        header.append(f'static const u8 *const sScience{name}[6][2] = {{')
        header.extend(pair(selector(case))+',' for case in cases)
        header.append('};')
    header.append('static const u8 *const sScienceFeedbackCases[6][3][2] = {')
    for case in cases:
        header.append('{'+','.join(pair({loc:[case['feedback'][loc][choice]] for loc in ('en','pt')}) for choice in ('species','genus_only','insufficient'))+'},')
    header.append('};')
    header.append('static const u8 *const sScienceOrigin[2] = '+pair({
        'en':['CanadianInvertebrates-ML\nPublic Canadian COI specimens.','BarcodeBERT (2025)\nLicense: CC BY 3.0','Archive study, edition 2.\nNot DNA from this fictional trail.','Species calls are disabled.\nSix cases use unchanged source DNA.','Edition 1 notes keep their choices.\nThey update only when you confirm.'],
        'pt':['CanadianInvertebrates-ML\nDNA COI público do Canadá.','BarcodeBERT (2025)\nLicença: CC BY 3.0','Estudo do acervo, edição 2.\nNão é DNA desta trilha fictícia.','Não identificamos espécies.\nSeis casos usam o DNA da fonte.','Notas antigas mantêm suas escolhas.\nSó atualizam quando você confirma.'],
    })+';')
    header.extend(['#endif',''])
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text('\n'.join(header))
    return {'edition':2,'case_ids':[c['case_id'] for c in cases], 'package_sha256':package_hash,
            'manifest_sha256':digest(directory/'manifest.json'),'result_sha256':digest(directory/'result.json'),
            'header_sha256':digest(destination), 'cases':[{k:c[k] for k in ('case_id','specimen_id','sequence_length','identity_bp','query_coverage_bp','recommended_conclusion')} for c in cases],
            'migration':{'from_edition':1,'case_id':'barcode-01','case_index':0,'package_sha256':EDITION_1_PACKAGE_SHA256,'policy':'explicit-confirmation-only; strict reachable V20 shape; original choices/receipt preserved'}}
