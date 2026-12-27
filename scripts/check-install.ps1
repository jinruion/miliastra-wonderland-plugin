# Windows PowerShell 5.1 reads BOM-less scripts using the system code page.
# Read the localized messages as UTF-8 data so this file also works on its own.
$messages = @{}
foreach ($line in [IO.File]::ReadLines($PSCommandPath, [Text.Encoding]::UTF8)) {
    if ($line -cmatch '^# zh[.]([A-Za-z]+) (.+)$') { $messages[$Matches[1]] = $Matches[2] }
}
# zh.missingLauncher [install.files] 插件缺少 MCP 启动脚本。
# zh.missingFile 缺少文件 {0}
# zh.reinstall 下一步 通过原安装入口重新安装插件，或完整解压原 ZIP 后再运行自检。
# zh.missingNode [runtime.node] 当前 PowerShell 的 PATH 找不到 Node.js。
# zh.installNode 下一步 安装 Windows x64 版 Node.js 22 或更高版本（DeepSeek Harness 需要 24.9+）。重新打开终端，确认 node --version 能运行，然后重试。

$consoleEncoding = [Console]::OutputEncoding
try {
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    $launcher = [IO.Path]::Combine($PSScriptRoot, 'mcp_launcher.cjs')
    if (![IO.File]::Exists($launcher)) {
        [Console]::WriteLine([string]$messages.missingLauncher)
        [Console]::WriteLine([string]($messages.missingFile -f $launcher))
        [Console]::WriteLine([string]$messages.reinstall)
        exit 2
    }

    # Enumerate applications directly so a missing Node does not trigger module autoload.
    $node = $null
    foreach ($application in $ExecutionContext.InvokeCommand.GetCommands(
        'node', [System.Management.Automation.CommandTypes]::Application, $false
    )) {
        $node = $application.Source
        break
    }
    if (!$node) {
        [Console]::WriteLine([string]$messages.missingNode)
        [Console]::WriteLine([string]$messages.installNode)
        exit 2
    }

    & $node $launcher --check
    exit $LASTEXITCODE
} finally {
    [Console]::OutputEncoding = $consoleEncoding
}
