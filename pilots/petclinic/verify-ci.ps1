param([Parameter(Mandatory)][string]$Root)
$ErrorActionPreference = 'Stop'
$source = [IO.File]::ReadAllText("$PSScriptRoot/test_petclinic.py").Replace("`r`n","`n")
$expected = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($source)))
$rows = foreach ($dir in Get-ChildItem -LiteralPath $Root -Directory) {
    $v = Get-Content "$dir/version.txt"
    if ($v[0] -notmatch '^commit=([a-f0-9]{40}) fault=([01])$') { throw "Invalid version $dir" }
    if ($v[1] -ne "$expected  pilots/petclinic/test_petclinic.py") { throw "Test source mismatch $dir" }
    $commit=$Matches[1]
    $fault=[int]$Matches[2]
    $suite=([xml](Get-Content "$dir/junit.xml" -Raw)).testsuites.testsuite
    $cases=@($suite.testcase)
    $failed=@($cases | Where-Object failure)
    $names=@('test_find[W1-Coleman]','test_find[W2-NobodyPSeven]','test_owners[R1]','test_owners[R2]')
    if ($cases.Count -ne 4 -or (Compare-Object $names $cases.name) -or $suite.errors -ne '0' -or
        $suite.skipped -ne '0' -or $failed.Count -ne $fault -or [int]$suite.failures -ne $fault) {
        throw "Unexpected JUnit results $dir"
    }
    if ($fault -and ($failed[0].name -ne $names[0] -or
        (Get-Content "$dir/W1.error" -Raw) -notmatch 'wrong-visit' -or
        (Get-Content "$dir/W1.txt" -Raw) -notmatch 'spayed')) { throw "Unexpected failure $dir" }
    foreach ($f in 'W1.png','W1.zip','W2.png','W2.zip','pytest.log','R1.txt','R1-1.txt','R2-999999.txt') {
        if (!(Get-Item "$dir/$f").Length) { throw "Missing evidence $dir/$f" }
    }
    foreach ($case in 'W1','W2') {
        $trace=[IO.Compression.ZipFile]::OpenRead("$dir/$case.zip")
        try {
            if (!$trace.GetEntry("trace.trace")) { throw "Missing Playwright trace $dir/$case" }
        } finally { $trace.Dispose() }
    }
    [pscustomobject]@{Build=$dir.Name;Commit=$commit;Failed=$fault;Tests=$v[1];Seconds=$suite.time}
}
if ($rows.Count -ne 6 -or ($rows.Tests | Sort-Object -Unique).Count -ne 1) { throw 'Expected six runs of the same test script' }
$groups=@($rows | Group-Object Commit)
if ($groups.Count -ne 3 -or ($rows.Failed | Measure-Object -Sum).Sum -ne 2) { throw 'Missing stage' }
foreach ($group in $groups) {
    if ($group.Count -ne 2 -or @($group.Group | Where-Object Build -like 'jenkins-*').Count -ne 1 -or
        $group.Group[0].Failed -ne $group.Group[1].Failed) { throw "Unpaired commit $($group.Name)" }
}
$rows | Select-Object Build,Commit,Failed,Seconds

