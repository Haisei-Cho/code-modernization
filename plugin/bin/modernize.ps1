# Launcher for the code-modernization runtime (Windows PowerShell 5.1 / PowerShell 7+).
# Finds a Python >= 3.14 (python, py -3, python3, in that order) and runs the runtime.
$entry = Join-Path $PSScriptRoot '..\runtime\run.py'
$candidates = @(@('python'), @('py', '-3'), @('python3'))
foreach ($c in $candidates) {
    $exe = $c[0]
    $pre = @($c | Select-Object -Skip 1)
    if (-not (Get-Command $exe -CommandType Application -ErrorAction SilentlyContinue)) { continue }
    try {
        & $exe @pre -c 'import sys; sys.exit(0 if sys.version_info >= (3, 14) else 1)' 2>$null | Out-Null
    } catch { continue }
    if ($LASTEXITCODE -eq 0) {
        [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
        & $exe @pre -I -X utf8 $entry @args
        exit $LASTEXITCODE
    }
}
[Console]::Error.WriteLine('code-modernization: Python 3.14 以上が見つかりません（python / py -3 / python3 を確認しました）。https://www.python.org/downloads/ からインストールし、PATH に追加してから再実行してください。')
exit 3
