$ErrorActionPreference = "Stop"
$root = (Resolve-Path -LiteralPath "$PSScriptRoot\..").Path
$bundle = Join-Path $root 'dist\CatalogueStudio'
$pending = Join-Path $root 'dist\CatalogueStudio.next'
if ((Test-Path -LiteralPath $pending) -and ((Get-Item -LiteralPath $pending).Attributes -band [IO.FileAttributes]'ReparsePoint,Directory')) {throw 'Invalid staged file'}
if (Get-ChildItem -LiteralPath $bundle -Force | Where-Object Name -notin 'CatalogueStudio.exe','_internal') {throw 'Unexpected files in bundle'}
if (Get-ChildItem -LiteralPath $bundle -Recurse -Force | Where-Object {($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $_.Name -in '.env','automation_data','output','channels.json'}) {throw 'Unsafe bundle'}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip=Join-Path $root ('dist\bundle-'+[guid]::NewGuid().ToString('N')+'.zip')
$out=Join-Path $root 'dist\CatalogueStudio-Setup-1.0.0-rc.3.exe'
try {
    [IO.Compression.ZipFile]::CreateFromDirectory($bundle,$zip,[IO.Compression.CompressionLevel]::Fastest,$false)
    if (Test-Path -LiteralPath $pending -PathType Leaf) {
        $archive = [IO.Compression.ZipFile]::Open($zip,[IO.Compression.ZipArchiveMode]::Update)
        try {
            $archive.GetEntry('CatalogueStudio.exe').Delete()
            [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,$pending,'CatalogueStudio.exe') | Out-Null
        } finally { $archive.Dispose() }
    }
    & "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe "/win32icon:$root\auto_upload\ui\assets\studio.ico" /platform:x64 /codepage:65001 /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll /reference:Microsoft.CSharp.dll "/resource:$zip,bundle.zip" "/out:$out" "$PSScriptRoot\Setup.cs"
    if ($LASTEXITCODE -ne 0) {throw 'Setup build failed'}
    $proc=Start-Process -FilePath $out -ArgumentList '--self-test' -WindowStyle Hidden -Wait -PassThru
    if ($proc.ExitCode -ne 0) {throw 'Installer smoke test failed'}
    Get-FileHash -LiteralPath $out -Algorithm SHA256
} finally {
    if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip }
}
