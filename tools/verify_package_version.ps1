param(
    [Parameter(Mandatory = $true)][string]$Path,
    [Parameter(Mandatory = $true)][string]$Expected
)

$ErrorActionPreference = 'Stop'
$package = Get-Item -LiteralPath $Path
$actual = ([string]$package.VersionInfo.ProductVersion).Trim()
if ($actual -ne $Expected) {
    throw "Version mismatch in $($package.Name). Expected $Expected, found '$actual'."
}
Write-Output "Verified $($package.Name) $actual"
