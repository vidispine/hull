# Changelog

## [1.35.6]

Version 1.35.5 was not published, its changes listed in [HISTORY.md](/hull/HISTORY.md) are part of this release.

CHANGES:

- added `SOURCE_PATH` to the arguments a `_HT/` transformation passes to its `include`, next to `PARENT_CONTEXT`. It is the path of the transformed value as a list such as `Values`, `hull`, `objects`, `<type>`, `<instance>` and further keys, so an `include` can find out where it is called from, for example the container whose values it renders. A call that sets `SOURCE_PATH` itself keeps its value. See [passing arguments to the include call](/hull/files/doc/transformations.md#passing-arguments-to-the-include-call).
- the tests run against Helm 3.22.1, 4.3.1 and 4.3.2 as well. The pull request checks use the newest patch of each Helm minor, now 3.22.1 and 4.3.2.

FIXES:

- fixed several `_HT/` calls embedded on one line of a `_HT!` transformation being treated as one call from the first `_HT/` to the last `/TH_`, which failed rendering with an error about a missing template. Each call now ends at its own `/TH_`.
- fixed two examples in the [transformations documentation](/hull/files/doc/transformations.md) that failed when used as written: an embedded `_HT/` call with `/` instead of `:` before its arguments, and a call split over two lines.
- fixed a security problem in the tools for AI agents in `hull/files/scripts`, reported in [#430](https://github.com/vidispine/hull/issues/430): the content of the project they work in, which can come from an untrusted repository, could make the MCP server `hull_mcp.py`, which the Claude Code plugin runs, as well as `hull_import.py` and `hull_validate.py` write files anywhere the user can write and read files from elsewhere on the machine. A packaged HULL chart is now only unpacked if it contains nothing but regular files and directories, links that lead out of the project or out of a HULL chart folder are refused, no file is written through a link, references in the values schema of a HULL chart are only followed within that schema, and a FIFO or device in place of a file no longer blocks the tools. The MCP server caches unpacked packages under new names and no longer uses what earlier versions unpacked. Update the Claude Code plugin as well.
