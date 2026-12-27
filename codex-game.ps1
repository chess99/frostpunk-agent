# The overrides apply only to this invocation of Codex.
$ErrorActionPreference = "Stop"
$entry = (Join-Path $PSScriptRoot "fp.py").Replace("\","/")
$serverArgs = 'mcp_servers.frostpunk.args=["-X","utf8","' + $entry + '","mcp"]'
Push-Location -LiteralPath $PSScriptRoot
try {
    codex -c 'mcp_servers.frostpunk.command="python"' -c $serverArgs -c 'mcp_servers.frostpunk.tool_timeout_sec=1020' @args
} finally {
    Pop-Location
}
