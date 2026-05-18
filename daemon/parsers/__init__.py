"""Parser registry for testiculum output format.

Every parser implements :class:`OutputParser` (a typing.Protocol) and
produces an :class:`~output_schema.OutputSchema`.  The parser factory
(:func:`get_parser` and :class:`ParserFactory`) selects the right parser
for a detected language/framework pair.

To add a new framework parser:
1. Create a new module in ``parsers/``
2. Implement ``OutputParser``
3. Register it in :meth:`ParserFactory._build_index`
"""
