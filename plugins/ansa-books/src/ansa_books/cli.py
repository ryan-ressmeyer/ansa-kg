"""Compatibility export for the book Click group."""

from ansa_books.command_specs import book_command_specs
from ansa_cli.dynamic import build_group

book = build_group("book", book_command_specs())
