# Chocolatey Install Script for Empirica
# Documentation: https://docs.chocolatey.org/en-us/create/create-packages

$ErrorActionPreference = 'Stop'

$packageName = 'empirica'
$packageVersion = '1.20.10'
$url = "https://files.pythonhosted.org/packages/source/e/empirica/empirica-$packageVersion.tar.gz"
$checksum = 'b96f3b14e4bc6445068bd7aaf24a5ee6594e16af99c4286a49017be3189b4926'  # TODO: Update sha256 after PyPI publish
$checksumType = 'sha256'

Write-Host "Installing Empirica $packageVersion..." -ForegroundColor Cyan

# Check if Python is installed
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Write-Error "Python is not installed or not in PATH. Please install Python 3.11+ first."
    throw "Python 3.11+ is required"
}

# Verify Python version
$pythonVersion = & python --version 2>&1
Write-Host "Found: $pythonVersion" -ForegroundColor Green

if ($pythonVersion -notmatch 'Python 3\.(1[1-9]|[2-9]\d)') {
    Write-Warning "Python 3.11+ is recommended. Found: $pythonVersion"
}

# Install via pip
Write-Host "Installing Empirica via pip..." -ForegroundColor Cyan
$pipArgs = @(
    '-m', 'pip',
    'install',
    '--upgrade',
    "empirica==$packageVersion"
)

$exitCode = Start-ChocolateyProcessAsAdmin `
    -Statements ($pipArgs -join ' ') `
    -ExeToRun 'python' `
    -ValidExitCodes @(0) `
    -WorkingDirectory $env:TEMP

if ($exitCode -eq 0) {
    Write-Host "Empirica installed successfully!" -ForegroundColor Green
    Write-Host ""
    Write-Host "Quick Start:" -ForegroundColor Cyan
    Write-Host "  empirica project-bootstrap --ai-id myagent --level extended"
    Write-Host "  empirica --help"
    Write-Host ""
    Write-Host "Documentation: https://github.com/nubaeon/empirica" -ForegroundColor Cyan
} else {
    throw "Installation failed with exit code: $exitCode"
}
