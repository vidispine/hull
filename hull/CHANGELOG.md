# Changelog

## [1.37.3]

CHANGES:

- added the security policy [SECURITY.md](/SECURITY.md): please report security problems privately with GitHub's private vulnerability reporting instead of in public issues.

FIXES:

- fixed a security problem in the tools for AI agents in `hull/files/scripts`, reported in [#430](https://github.com/vidispine/hull/issues/430): the content of the project they work in, which can come from an untrusted repository, could make the MCP server `hull_mcp.py`, which the Claude Code plugin runs, as well as `hull_import.py` and `hull_validate.py` write files anywhere the user can write and read files from elsewhere on the machine. A packaged HULL chart is now only unpacked if it contains nothing but regular files and directories, links that lead out of the project or out of a HULL chart folder are refused, no file is written through a link, references in the values schema of a HULL chart are only followed within that schema, and a FIFO or device in place of a file no longer blocks the tools. The MCP server caches unpacked packages under new names and no longer uses what earlier versions unpacked. Update the Claude Code plugin as well.
