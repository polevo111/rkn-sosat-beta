$ErrorActionPreference = 'Stop'
$exe = Join-Path $PSScriptRoot 'dist\RknSosat.exe'
if (!(Test-Path -LiteralPath $exe)) { throw 'Built executable was not found.' }
$newName = ([char]0x0420).ToString() + ([char]0x041A).ToString() + ([char]0x041D).ToString() + ' ' + ([char]0x0441).ToString() + ([char]0x043E).ToString() + ([char]0x0441).ToString() + ([char]0x0430).ToString() + ([char]0x0442).ToString() + ([char]0x044C).ToString() + '.exe'
Rename-Item -LiteralPath $exe -NewName $newName -Force
