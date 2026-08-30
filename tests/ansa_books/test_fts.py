def test_book_metadata_and_contributors_are_indexed(graph_with_books):
    book = graph_with_books.add_node(
        "book",
        {
            "title": "Introduction to Fourier Optics",
            "description": "Diffraction and coherent imaging",
            "publisher": "McGraw-Hill",
            "subjects": ["Physical optics"],
        },
    )
    author = graph_with_books.add_node("author", {"name": "Joseph Goodman"})
    graph_with_books.add_edge(
        book.id, author.id, "contributed_by", {"position": 0, "role": "author"}
    )

    assert graph_with_books.search("diffraction", type="book")[0]["node_id"] == str(book.id)
    assert graph_with_books.search("goodman", type="book")[0]["node_id"] == str(book.id)
    assert graph_with_books.search("McGraw", type="book")[0]["node_id"] == str(book.id)


def test_author_rename_reindexes_books(graph_with_books):
    book = graph_with_books.add_node("book", {"title": "Color Science"})
    author = graph_with_books.add_node("author", {"name": "Wyszecki"})
    graph_with_books.add_edge(book.id, author.id, "contributed_by")
    assert graph_with_books.search("Wyszecki", type="book")

    author.properties = {"name": "Stiles"}
    graph_with_books.update_node(author)

    assert graph_with_books.search("Wyszecki", type="book") == []
    assert graph_with_books.search("Stiles", type="book")


def test_fts_status_and_rebuild_include_books(graph_with_books):
    graph_with_books.add_node("book", {"title": "Fourier Optics"})

    assert graph_with_books.fts_status()["indexable"] == 1
    graph_with_books.repo.fts_clear()
    assert graph_with_books.rebuild_fts() == 1
    assert graph_with_books.search("Fourier", type="book")
