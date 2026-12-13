# Launcher for the code-modernization runtime (Windows PowerShell 5.1 / PowerShell 7+).
# Finds a Python >= 3.14 and runs the runtime. Search order:
#   python, py -3, python3, python3.14 ... python3.20, then a uv-managed Python 3.14 ... 3.20
#   (`uv python find`, which only looks and never downloads; versions are passed without `>=`,
#   which a .cmd shim would read as a redirection).
#   The oldest matching version wins: it is the most stable one and the one the runtime is tested on.
$entry = Join-Path $PSScriptRoot '..\runtime\run.py'
$check = 'import sys; sys.exit(0 if sys.version_info >= (3, 14) else 1)'
$versions = @('3.14', '3.15', '3.16', '3.17', '3.18', '3.19', '3.20')

function Test-Python([string]$exe, [string[]]$pre) {
    if (-not (Get-Command $exe -CommandType Application -ErrorAction SilentlyContinue)) { return $false }
    try { & $exe @pre -c $check 2>$null | Out-Null } catch { return $false }
    return ($LASTEXITCODE -eq 0)
}

function Invoke-Runtime([string]$exe, [string[]]$pre, [object[]]$rest) {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    & $exe @pre -I -X utf8 $entry @rest
    exit $LASTEXITCODE
}

$candidates = @(@('python'), @('py', '-3'), @('python3')) + @($versions | ForEach-Object { , @("python$_") })
foreach ($c in $candidates) {
    $pre = @($c | Select-Object -Skip 1)
    if (Test-Python $c[0] $pre) { Invoke-Runtime $c[0] $pre $args }
}

if (Get-Command uv -CommandType Application -ErrorAction SilentlyContinue) {
    $env:UV_PYTHON_DOWNLOADS = 'never'
    foreach ($v in $versions) {
        $found = @(& uv python find --no-project $v 2>$null)
        if ($LASTEXITCODE -eq 0 -and $found.Count -gt 0) {
            $exe = "$($found[0])".Trim()
            if ($exe -and (Test-Python $exe @())) { Invoke-Runtime $exe @() $args }
        }
    }
}

[Console]::Error.WriteLine('code-modernization: Python 3.14 以上が見つかりません（python / py -3 / python3 / python3.1x / uv を確認しました）。https://www.python.org/downloads/ からインストールし、PATH に追加してから再実行してください。uv を使っている場合は `uv python install 3.14` でも使えるようになります。')
exit 3
