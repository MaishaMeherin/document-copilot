"""Convert the downloaded filings to Markdown, mirroring data/downloads/ in data/markdown/.

Docling is a dev dependency of the backend, so run this from the repo root with:
    uv run --project backend data/convert_to_markdown.py
"""

import json
import logging
from pathlib import Path

from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.document_converter import DocumentConverter
from docling_core.transforms.serializer.markdown import MarkdownDocSerializer, MarkdownParams
from docling_core.types.doc import DoclingDocument
from filing_tables import FilingTableSerializer, read_html

DATA_DIR = Path(__file__).resolve().parent
INPUT_DIR = DATA_DIR / "downloads"
OUTPUT_DIR = DATA_DIR / "markdown"


def to_markdown(document: DoclingDocument, source: Path) -> str:
    # The captions are the images' alt text, which in these filings is a file name or an ID.
    captions = [ref.resolve(document) for image in document.pictures for ref in image.captions]
    if captions:
        document.delete_items(node_items=captions)

    serializer = MarkdownDocSerializer(
        doc=document,
        table_serializer=FilingTableSerializer(read_html(source)),
        # Escaping is off so that text such as "S&P 500" stays searchable as written.
        params=MarkdownParams(compact_tables=True, escape_html=False, escape_underscores=False),
    )
    return serializer.serialize().text


def convert_filings() -> dict:
    manifest = json.loads((INPUT_DIR / "manifest.json").read_text(encoding="utf-8"))
    filings = manifest["filings"]
    sources = [INPUT_DIR / filing["local_path"] for filing in filings]

    # SEC filings are inline XBRL, which Docling treats as its own format, not as HTML.
    converter = DocumentConverter(allowed_formats=[InputFormat.HTML, InputFormat.XML_XBRL])

    for filing, result in zip(filings, converter.convert_all(sources), strict=True):
        if result.status != ConversionStatus.SUCCESS:
            raise RuntimeError(f"{filing['local_path']}: {result.status} {result.errors}")

        markdown = to_markdown(result.document, INPUT_DIR / filing["local_path"])
        filing["local_path"] = str(Path(filing["local_path"]).with_suffix(".md"))
        output_path = OUTPUT_DIR / filing["local_path"]
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(markdown, encoding="utf-8")
        print(f"Converted {filing['local_path']}")

    (OUTPUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


if __name__ == "__main__":
    # Docling warns on every filing that it skips the XBRL tags; we only want the text.
    logging.getLogger("docling.backend.xml.xbrl_backend").setLevel(logging.ERROR)
    result = convert_filings()
    print(f"Converted {len(result['filings'])} filing(s) to {OUTPUT_DIR}")
