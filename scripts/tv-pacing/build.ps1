# Builds this Apollo tree on Windows with MSYS2 UCRT64. Result: <BuildDir>\sunshine.exe
# Required MSYS2 packages: see README.md next to this script.
param(
    [string]$Msys2 = 'C:\msys64',
    [string]$BuildDir = 'build',
    [string]$Target = 'all',
    [int]$Jobs = 8
)

$root = (Resolve-Path "$PSScriptRoot\..\..").Path -replace '\\', '/'
$scripts = $PSScriptRoot -replace '\\', '/'
if (-not (Test-Path "$Msys2\usr\bin\bash.exe")) { throw "MSYS2 not found in $Msys2" }
if ($root -match ' ') { throw "Clone the repository into a path without spaces: $root" }

# Keep a running stream smooth while compiling; child processes inherit the priority.
(Get-Process -Id $PID).PriorityClass = 'BelowNormal'

# MSYS2 now ships OpenSSL 4; Apollo 0.4.6 predates it and is built against OpenSSL 3.6.
$package = 'mingw-w64-ucrt-x86_64-openssl-3.6.2-2-any.pkg.tar.zst'
$sha256 = '4B919CC9ED46B55C465A39204BF5034F2D8BE931840C6A62AE71B1554BBEA9A5'
$opensslDir = "$root/$BuildDir/deps/openssl-3.6.2"
$ssl = "$opensslDir/ucrt64"
if (-not (Test-Path "$ssl/lib/libcrypto.a")) {
    New-Item -ItemType Directory -Force $opensslDir | Out-Null
    $file = "$Msys2\var\cache\pacman\pkg\$package"
    if (-not (Test-Path $file)) {
        $file = "$opensslDir/$package"
        curl.exe -fsSL -o $file "https://repo.msys2.org/mingw/ucrt64/$package"
        if ($LASTEXITCODE -ne 0) { throw "Could not download $package" }
    }
    if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $sha256) { throw "Unexpected SHA256 of $file" }
    & "$Msys2\usr\bin\bsdtar.exe" -xf $file -C $opensslDir ucrt64/include ucrt64/lib
    if ($LASTEXITCODE -ne 0) { throw "Could not unpack $package" }
}

$version = git -C $root describe --tags --match 'v*' --abbrev=0 2>$null
if (-not $version) { $version = 'v0.4.6' }
$commit = git -C $root rev-parse HEAD
git -C $root diff --quiet HEAD -- src
if ($LASTEXITCODE -ne 0) { $commit += '+dirty' }

$env:MSYSTEM = 'UCRT64'
$env:CHERE_INVOKING = '1'
$env:BRANCH = 'master'
$env:BUILD_VERSION = $version.TrimStart('v')
$env:COMMIT = $commit

$configure = "cmake -B $BuildDir -G Ninja -S . -DOPENSSL_ROOT_DIR=$ssl " +
    "'-DCMAKE_C_FLAGS=-isystem $ssl/include' '-DCMAKE_CXX_FLAGS=-isystem $ssl/include' " +
    "-DCMAKE_EXE_LINKER_FLAGS=-L$ssl/lib -DCMAKE_PROJECT_TOP_LEVEL_INCLUDES=$scripts/cmake-compat.cmake"

Push-Location $root
try {
    & "$Msys2\usr\bin\bash.exe" -lc "$configure && ninja -C $BuildDir -j $Jobs $Target"
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
