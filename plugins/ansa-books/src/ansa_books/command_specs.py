"""Dynamic remote CLI specifications for books."""

from ansa_plugin_sdk import Arg, ArgBind, CommandSpec, Route


def book_command_specs() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="import",
            group_path=["book"],
            help="Import one edition from an ISBN or PDF.",
            args=[
                Arg(name="isbn", cli_name="--isbn", bind=ArgBind(target="multipart_field", name="isbn")),
                Arg(name="bib_path", cli_name="--bib", type="path", bind=ArgBind(target="multipart_file_bytes", name="bib")),
                Arg(name="pdf_path", cli_name="--pdf", type="path", bind=ArgBind(target="multipart_file_bytes", name="pdf")),
                Arg(name="fetch_cover", cli_name="--fetch-cover", flag_pair=True, default=True, bind=ArgBind(target="multipart_field", name="fetch_cover")),
                Arg(name="provenance", bind=ArgBind(target="multipart_field", name="provenance")),
            ],
            route=Route(method="POST", path="/books/import", body_style="multipart"),
        ),
        CommandSpec(
            name="extract",
            group_path=["book"],
            help="Inspect bounded front-matter metadata without writing.",
            args=[
                Arg(name="pdf_path", is_argument=True, required=True, type="path", bind=ArgBind(target="multipart_file_bytes", name="pdf")),
            ],
            route=Route(method="POST", path="/books/extract", body_style="multipart"),
        ),
        CommandSpec(
            name="edit",
            group_path=["book"],
            help="Edit edition metadata and authors.",
            args=[
                Arg(name="book_id", is_argument=True, required=True, bind=ArgBind(target="path_param", name="book_id")),
                Arg(name="title", cli_name="--title", bind=ArgBind(target="body", name="title")),
                Arg(name="subtitle", cli_name="--subtitle", bind=ArgBind(target="body", name="subtitle")),
                Arg(name="year", cli_name="--year", type="int", bind=ArgBind(target="body", name="year")),
                Arg(name="edition", cli_name="--edition", bind=ArgBind(target="body", name="edition")),
                Arg(name="publisher", cli_name="--publisher", bind=ArgBind(target="body", name="publisher")),
                Arg(name="description", cli_name="--description", bind=ArgBind(target="body", name="description")),
                Arg(name="authors", cli_name="--author", multiple=True, bind=ArgBind(target="body", name="authors")),
                Arg(name="clear", cli_name="--clear", multiple=True, bind=ArgBind(target="body", name="clear")),
            ],
            route=Route(method="POST", path="/books/{book_id}/metadata", body_style="json"),
        ),
        CommandSpec(
            name="set-pdf",
            group_path=["book"],
            help="Upload or replace the original edition PDF.",
            args=[
                Arg(name="book_id", is_argument=True, required=True, bind=ArgBind(target="path_param", name="book_id")),
                Arg(name="pdf_path", is_argument=True, required=True, type="path", bind=ArgBind(target="multipart_file_bytes", name="file")),
            ],
            route=Route(method="POST", path="/books/{book_id}/pdf", body_style="multipart"),
        ),
        CommandSpec(
            name="set-cover",
            group_path=["book"],
            help="Upload or replace the edition cover.",
            args=[
                Arg(name="book_id", is_argument=True, required=True, bind=ArgBind(target="path_param", name="book_id")),
                Arg(name="image_path", is_argument=True, required=True, type="path", bind=ArgBind(target="multipart_file_bytes", name="file")),
            ],
            route=Route(method="POST", path="/books/{book_id}/cover", body_style="multipart"),
        ),
        CommandSpec(
            name="similar",
            group_path=["book"],
            help="Find books with similar bibliographic embeddings.",
            args=[
                Arg(name="book_id", is_argument=True, required=True, bind=ArgBind(target="body", name="node_id")),
                Arg(name="limit", cli_name="--limit", type="int", bind=ArgBind(target="body", name="limit")),
            ],
            route=Route(method="POST", path="/similar", body_style="json", body_defaults={"type": "book"}),
        ),
        CommandSpec(
            name="enrich",
            group_path=["book"],
            help="Run explicit OCR/text enrichment.",
            args=[
                Arg(name="book_id", is_argument=True, required=True, bind=ArgBind(target="path_param", name="book_id")),
                Arg(name="ocr", cli_name="--ocr", is_flag=True, bind=ArgBind(target="body", name="ocr")),
                Arg(name="embed", cli_name="--embed", is_flag=True, bind=ArgBind(target="body", name="embed")),
                Arg(name="model", cli_name="--model", bind=ArgBind(target="body", name="model")),
                Arg(name="force", is_flag=True, bind=ArgBind(target="body", name="force")),
            ],
            route=Route(method="POST", path="/books/{book_id}/enrich", body_style="json"),
        ),
        CommandSpec(
            name="text",
            group_path=["book"],
            help="Read extracted text, optionally by PDF page range.",
            args=[
                Arg(name="book_id", is_argument=True, required=True, bind=ArgBind(target="path_param", name="book_id")),
                Arg(name="pages", cli_name="--pages", bind=ArgBind(target="query", name="pages")),
            ],
            route=Route(method="GET", path="/books/{book_id}/text"),
        ),
        CommandSpec(
            name="search-text",
            group_path=["book"],
            help="Search page-preserving text within one book.",
            args=[
                Arg(name="book_id", is_argument=True, required=True, bind=ArgBind(target="path_param", name="book_id")),
                Arg(name="query", is_argument=True, required=True, bind=ArgBind(target="query", name="q")),
            ],
            route=Route(method="GET", path="/books/{book_id}/text/search"),
        ),
        CommandSpec(
            name="cite",
            group_path=["book"],
            help="Create a manual cites edge from a book.",
            args=[
                Arg(name="book_id", is_argument=True, required=True, bind=ArgBind(target="path_param", name="book_id")),
                Arg(name="target_id", is_argument=True, required=True, bind=ArgBind(target="body", name="target_id")),
                Arg(name="context", cli_name="--context", bind=ArgBind(target="body", name="context")),
            ],
            route=Route(method="POST", path="/books/{book_id}/citations", body_style="json"),
        ),
        CommandSpec(
            name="add",
            group_path=["book", "attach"],
            help="Upload a supplementary file.",
            args=[
                Arg(name="book_id", cli_name="--book", required=True, bind=ArgBind(target="path_param", name="book_id")),
                Arg(name="file_path", cli_name="--file", required=True, type="path", bind=ArgBind(target="multipart_file_bytes", name="file")),
                Arg(name="kind", required=True, cli_name="--kind", bind=ArgBind(target="multipart_field", name="kind")),
                Arg(name="title", cli_name="--title", bind=ArgBind(target="multipart_field", name="title")),
                Arg(name="description", cli_name="--description", bind=ArgBind(target="multipart_field", name="description")),
            ],
            route=Route(method="POST", path="/books/{book_id}/attachments", body_style="multipart"),
        ),
        CommandSpec(
            name="ls",
            group_path=["book", "attach"],
            help="List a book's supplementary files.",
            args=[
                Arg(name="book_id", cli_name="--book", required=True, bind=ArgBind(target="path_param", name="book_id")),
            ],
            route=Route(method="GET", path="/books/{book_id}/attachments"),
        ),
        CommandSpec(
            name="show",
            group_path=["book", "attach"],
            help="Show attachment metadata.",
            args=[
                Arg(name="attachment_id", is_argument=True, required=True, bind=ArgBind(target="path_param", name="attachment_id")),
            ],
            route=Route(method="GET", path="/attachments/{attachment_id}"),
        ),
        CommandSpec(
            name="rm",
            group_path=["book", "attach"],
            help="Delete an attachment and its file.",
            args=[
                Arg(name="attachment_id", is_argument=True, required=True, bind=ArgBind(target="path_param", name="attachment_id")),
            ],
            route=Route(method="DELETE", path="/attachments/{attachment_id}"),
        ),
    ]
