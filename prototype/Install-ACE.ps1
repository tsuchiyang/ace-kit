[CmdletBinding(DefaultParameterSetName = 'Project')]
param(
    [Parameter(Mandatory = $true, ParameterSetName = 'Project')]
    [ValidateNotNullOrEmpty()]
    [string] $Project,

    [Parameter(Mandatory = $true, ParameterSetName = 'User')]
    [switch] $User
)

$ErrorActionPreference = 'Stop'
$placement = if ($PSCmdlet.ParameterSetName -eq 'User') { $HOME } else { $Project }
$root = Get-Item -LiteralPath $placement -Force
if ($root -isnot [IO.DirectoryInfo]) {
    throw 'Select an existing directory on the filesystem.'
}

$source = Join-Path $PSScriptRoot 'plugins\ace-kit\skills'
$manifest = Join-Path $PSScriptRoot 'SKILL-SHA256.txt'
$entries = [Collections.Generic.List[string]]::new()
$names = [Collections.Generic.HashSet[string]]::new()
$hasher = [Security.Cryptography.SHA256]::Create()
try {
    foreach ($line in [IO.File]::ReadAllLines($manifest, [Text.Encoding]::ASCII)) {
        if ($line -notmatch '^(?<sha>[0-9a-f]{64})  (?<path>ace-[a-z-]+/(?:SKILL\.md|agents/openai\.yaml|scripts/select\.py|references/experience\.md))$') {
            throw 'The package inventory has an invalid entry.'
        }
        $relative = $Matches.path
        $expected = $Matches.sha
        if ($entries.Contains($relative)) {
            throw "Duplicate Skill file: $relative"
        }
        $stream = [IO.File]::OpenRead((Join-Path $source $relative))
        try {
            $actual = [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-', '')
        }
        finally {
            $stream.Dispose()
        }
        if ($actual -ne $expected) {
            throw "Checksum differs for $relative. Extract a fresh copy of the ZIP."
        }
        $entries.Add($relative)
        [void] $names.Add(($relative -split '/', 2)[0])
    }
}
finally {
    $hasher.Dispose()
}
if ($entries.Count -ne 14 -or $names.Count -ne 6) {
    throw 'The package inventory must contain 14 files across six Skills.'
}

$agents = Join-Path $root.FullName '.agents'
$skills = Join-Path $agents 'skills'
$target = Join-Path $skills 'ace-kit'
foreach ($directory in @($agents, $skills)) {
    $item = Get-Item -LiteralPath $directory -Force -ErrorAction SilentlyContinue
    if ($item -and ($item -isnot [IO.DirectoryInfo] -or
            ($item.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
        throw "Expected a regular directory: $directory"
    }
}
[IO.Directory]::CreateDirectory($skills) | Out-Null

$lock = Join-Path $agents '.ace-kit.lock'
$stage = Join-Path $agents ('.ace-kit-stage-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $lock -ErrorAction Stop | Out-Null
try {
    $conflicts = @($target)
    foreach ($name in $names) { $conflicts += Join-Path $skills $name }
    foreach ($conflict in $conflicts) {
        if (Get-Item -LiteralPath $conflict -Force -ErrorAction SilentlyContinue) {
            throw "An ACE directory already exists: $conflict"
        }
    }

    $directoryPrefix = (Get-Item -LiteralPath $agents -Force).FullName.TrimEnd('\') + '\'
    if (-not [IO.Path]::GetFullPath($target).StartsWith($directoryPrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'The installation destination escaped the selected scope.'
    }
    [IO.Directory]::CreateDirectory($stage) | Out-Null
    foreach ($relative in $entries) {
        $file = Join-Path $stage $relative
        [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($file)) | Out-Null
        [IO.File]::Copy((Join-Path $source $relative), $file)
    }
    $resolvedStage = (Resolve-Path -LiteralPath $stage).Path
    if ($resolvedStage -ne $stage -or -not $resolvedStage.StartsWith($directoryPrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'The staging directory escaped the selected scope.'
    }
    [IO.Directory]::Move($resolvedStage, $target)
    Write-Output "Installed ACE Kit 0.1.0-alpha.1 (Lite) to $target"
}
finally {
    $stagedItem = Get-Item -LiteralPath $stage -Force -ErrorAction SilentlyContinue
    if ($stagedItem -and $stagedItem.FullName -eq $stage -and
        -not ($stagedItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -and
        $stage.StartsWith(($agents.TrimEnd('\') + '\.ace-kit-stage-'), [StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
    [IO.Directory]::Delete($lock)
}
