import importlib


def test_remote_command_specs_cover_v1_surface():
    module = importlib.import_module("ansa_books.command_specs")

    specs = module.book_command_specs()
    commands = {(tuple(spec.group_path), spec.name) for spec in specs}

    assert (("book",), "import") in commands
    assert (("book",), "extract") in commands
    assert (("book",), "edit") in commands
    assert (("book",), "set-pdf") in commands
    assert (("book",), "set-cover") in commands
    assert (("book",), "similar") in commands
    assert (("book",), "enrich") in commands
    assert (("book",), "text") in commands
    assert (("book",), "search-text") in commands
    assert (("book",), "cite") in commands
    assert (("book", "attach"), "add") in commands
    assert (("book", "attach"), "ls") in commands
    assert (("book", "attach"), "show") in commands
    assert (("book", "attach"), "rm") in commands
    import_spec = next(spec for spec in specs if spec.group_path == ["book"] and spec.name == "import")
    assert {arg.name for arg in import_spec.args} >= {
        "isbn", "pdf_path", "bib_path", "fetch_cover"
    }
    enrich = next(spec for spec in specs if spec.group_path == ["book"] and spec.name == "enrich")
    assert {arg.name for arg in enrich.args} >= {"ocr", "embed", "model", "force"}


def test_static_book_cli_exposes_v1_commands():
    module = importlib.import_module("ansa_books.cli")

    names = set(module.book.commands)
    assert {
        "import", "extract", "edit", "set-pdf", "set-cover", "similar",
        "enrich", "text", "search-text", "cite", "attach",
    } <= names
