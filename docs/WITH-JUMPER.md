# Using fcp-mcp-server with Jumper

[Jumper](https://getjumper.io/ai-agents/final-cut-pro) is a separate commercial
product that searches your footage by what is shown, what is said and who
appears, and gives agents that search over MCP. Its page (checked 2026-12-03)
says an agent can use Jumper to find footage and export an FCPXML project, then
use another Final Cut MCP server to refine it.

**These two have not been tested together by this project.** This is the
workflow their documentation and ours describe:

1. In Jumper, analyze the footage and connect your agent (Settings, AI Agents).
2. Add fcp-mcp-server to the same agent ([Quick Start](../README.md#quick-start)).
3. Ask Jumper for the selects and an FCPXML export into a folder inside
   `FCP_PROJECTS_DIR`.
4. Ask fcp-mcp-server to check that file (gaps, flash frames, media clock), mark
   it or cut silences. It writes a new file.
5. Import the result with `File > Import > XML…`.

Neither one reads your open Final Cut timeline. Jumper's trial and price are on
its own site.

Tried it? [Open an issue](https://github.com/DareDev256/fcp-mcp-server/issues)
with what broke.
