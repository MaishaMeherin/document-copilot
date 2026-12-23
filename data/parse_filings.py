"""Parse the downloaded filings into Docling documents that keep their pages and sections.

Writes one JSON file per filing to data/parsed/, for the chunking step. Run from the repo root:
    uv run --project backend data/parse_filings.py
"""

import json
from concurrent.futures import ProcessPoolExecutor
from io import BytesIO
from pathlib import Path

from docling.datamodel.backend_options import HTMLBackendOptions
from docling.datamodel.base_models import ConversionStatus, DocumentStream, InputFormat
from docling.document_converter import DocumentConverter, HTMLFormatOption
from docling_core.types.doc import DoclingDocument
from filing_structure import apply_marks, mark_structure
from filing_tables import compact_tables, read_html
from lxml import html

DATA_DIR = Path(__file__).resolve().parent
INPUT_DIR = DATA_DIR / "downloads"
OUTPUT_DIR = DATA_DIR / "parsed"


def parse_filing(source: Path) -> DoclingDocument:
    tree = read_html(source)
    # Machine-readable tags that a browser never shows.
    for hidden in tree.xpath("//*[local-name() = 'ix:header' or name() = 'ix:header']"):
        hidden.drop_tree()
    page_numbers = mark_structure(tree)

    options = HTMLBackendOptions(infer_furniture=False, add_title=False)
    converter = DocumentConverter(
        allowed_formats=[InputFormat.HTML],
        format_options={InputFormat.HTML: HTMLFormatOption(backend_options=options)},
    )
    # Only the body: the <html> tag declares XBRL, which makes Docling treat it as another format.
    body = html.tostring(tree.find("body"), encoding="utf-8", doctype="<!DOCTYPE html>")
    result = converter.convert(DocumentStream(name=source.name, stream=BytesIO(body)))
    if result.status != ConversionStatus.SUCCESS:
        raise RuntimeError(f"{source.name}: {result.status} {result.errors}")

    document = result.document
    # The captions are the images' alt text, which in these filings is a file name or an ID.
    captions = [ref.resolve(document) for image in document.pictures for ref in image.captions]
    if captions:
        document.delete_items(node_items=captions)
    compact_tables(document, tree)
    apply_marks(document, page_numbers)
    return document


def parse_to_file(local_path: str) -> str:
    output_path = (OUTPUT_DIR / local_path).with_suffix(".json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    parse_filing(INPUT_DIR / local_path).save_as_json(output_path)
    return str(output_path.relative_to(OUTPUT_DIR))


def main() -> None:
    manifest = json.loads((INPUT_DIR / "manifest.json").read_text(encoding="utf-8"))
    filings = manifest["filings"]
    with ProcessPoolExecutor(max_workers=4) as pool:
        parsed_paths = pool.map(parse_to_file, [filing["local_path"] for filing in filings])
        for filing, parsed_path in zip(filings, parsed_paths, strict=True):
            filing["local_path"] = parsed_path
            print(f"Parsed {parsed_path}")

    (OUTPUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Parsed {len(filings)} filing(s) to {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
