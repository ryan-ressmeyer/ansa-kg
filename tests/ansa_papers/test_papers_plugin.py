from textwrap import dedent

from ansa_papers.importers import import_bibtex
from ansa_plugin_sdk.testing import make_client


def test_schemas_registered(graph_with_papers):
    g = graph_with_papers
    assert g.types.get_node_type("paper") is not None
    assert g.types.get_node_type("author") is not None
    assert g.types.get_edge_type("cites") is not None
    assert g.types.get_edge_type("authored_by") is not None


def test_paper_validation_blocks_missing_title(graph_with_papers):
    g = graph_with_papers
    try:
        g.add_node("paper", {"year": 2020})
    except Exception as e:
        assert "title" in str(e)
    else:
        raise AssertionError("expected validation error")


def test_edge_endpoint_type_constraint(graph_with_papers):
    g = graph_with_papers
    p = g.add_node("paper", {"title": "P"})
    a = g.add_node("author", {"name": "Smith"})
    # cites requires both endpoints to be papers; (paper -> author) must fail
    try:
        g.add_edge(p.id, a.id, "cites")
    except Exception as e:
        assert "cites" in str(e)
    else:
        raise AssertionError("expected validation error")


def test_bibtex_import(graph_with_papers, tmp_path):
    bib = tmp_path / "refs.bib"
    bib.write_text(dedent("""
        @article{smith2020vision,
          title = {On Vision},
          author = {Smith, Jane and Doe, John},
          year = {2020},
          journal = {J. Neuro},
          doi = {10.1/abc}
        }
        @article{doe2021lgn,
          title = {LGN Models},
          author = {Doe, John},
          year = {2021},
          journal = {Neuron}
        }
    """).strip())

    client = make_client(graph_with_papers)
    summary = import_bibtex(client, bib)
    assert summary.papers_added == 2
    assert summary.authors_added == 2  # Smith, Doe (deduped)
    assert summary.edges_added == 3    # 2 + 1

    papers = graph_with_papers.list_nodes(type="paper")
    assert {p.properties["citekey"] for p in papers} == {"smith2020vision", "doe2021lgn"}

    # idempotent on re-import (skipped by citekey/doi)
    summary2 = import_bibtex(client, bib)
    assert summary2.papers_added == 0
    assert len(summary2.skipped) == 2
    client.close()
