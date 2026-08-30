from importlib.util import find_spec


def test_books_plugin_is_installable():
    assert find_spec("ansa_books") is not None


def test_books_plugin_module_exists():
    assert find_spec("ansa_books.plugin") is not None


def test_book_schemas_are_registered(graph_with_books):
    book = graph_with_books.types.get_node_type("book")
    contributed_by = graph_with_books.types.get_edge_type("contributed_by")

    assert book is not None
    assert book.fields["title"].required is True
    assert book.fields["isbn_10"].unique is True
    assert book.fields["pdf"].managed_by == "books"
    assert contributed_by is not None
    assert contributed_by.valid_source_types == ["book"]
    assert contributed_by.valid_target_types == ["author"]


def test_book_requires_a_title(graph_with_books):
    result = graph_with_books.types.validate_node(
        __import__("ansa_core").Node(type="book", properties={"year": 1996})
    )

    assert result.ok is False
    assert any("title" in error for error in result.errors)


def test_contributed_by_accepts_book_to_author(graph_with_books):
    book = graph_with_books.add_node("book", {"title": "Fourier Optics"})
    author = graph_with_books.add_node("author", {"name": "Joseph Goodman"})

    edge = graph_with_books.add_edge(
        book.id,
        author.id,
        "contributed_by",
        {"position": 0, "role": "author"},
    )

    assert edge.properties == {"position": 0, "role": "author"}
