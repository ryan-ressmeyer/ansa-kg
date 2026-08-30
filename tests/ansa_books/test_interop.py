from ansa_plugin_sdk.testing import make_client


def test_cites_accepts_books_and_papers_at_either_endpoint(graph_with_books):
    book = graph_with_books.add_node("book", {"title": "Book"})
    paper = graph_with_books.add_node("paper", {"title": "Paper"})

    first = graph_with_books.add_edge(book.id, paper.id, "cites")
    second = graph_with_books.add_edge(paper.id, book.id, "cites")
    third = graph_with_books.add_edge(book.id, book.id, "cites")

    assert {first.type, second.type, third.type} == {"cites"}


def test_attachment_can_target_a_book(graph_with_books):
    book = graph_with_books.add_node("book", {"title": "Book"})
    attachment = graph_with_books.add_node(
        "attachment", {"filename": "data.csv", "kind": "dataset"}
    )

    edge = graph_with_books.add_edge(attachment.id, book.id, "attached_to")

    assert edge.type == "attached_to"


def test_book_citation_can_be_created_manually(graph_with_books):
    client = make_client(graph_with_books)
    book = client.add_node(type="book", properties={"title": "Book"})
    paper = client.add_node(type="paper", properties={"title": "Paper"})

    edge = client.add_edge(
        source=book["id"],
        target=paper["id"],
        type="cites",
        properties={"context": "See chapter 4"},
    )

    assert edge["properties"]["context"] == "See chapter 4"
