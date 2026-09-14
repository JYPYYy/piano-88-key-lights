$ErrorActionPreference = 'Stop'
$base = Join-Path $env:LOCALAPPDATA 'PianoLights'
$directory = Join-Path $base 'credentials'
if (Test-Path $directory) { throw 'EXISTING_CREDENTIAL_DIRECTORY_STOP_NO_OVERWRITE' }
if (Test-Path $base) {
    if ((Get-Item $base).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'REPARSE_POINT_REJECTED' }
} else {
    [IO.Directory]::CreateDirectory($base) | Out-Null
}
[IO.Directory]::CreateDirectory($directory) | Out-Null
$user = [Security.Principal.WindowsIdentity]::GetCurrent().User
$system = [Security.Principal.SecurityIdentifier]::new('S-1-5-18')
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetOwner($user)
$acl.SetAccessRuleProtection($true, $false)
foreach ($identity in @($user, $system)) {
    $rule = [Security.AccessControl.FileSystemAccessRule]::new($identity, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
}
Set-Acl -LiteralPath $directory -AclObject $acl
function Assert-PrivateAcl($path, $requireProtected) {
    $actual = Get-Acl -LiteralPath $path
    if ($requireProtected -and -not $actual.AreAccessRulesProtected) { throw 'ACL_INHERITANCE_NOT_BLOCKED' }
    if ($actual.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $user.Value) { throw 'ACL_OWNER_MISMATCH' }
    $rules = @($actual.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
    if ($rules.Count -ne 2) { throw 'ACL_UNEXPECTED_RULE_COUNT' }
    foreach ($rule in $rules) {
        if ($rule.IdentityReference.Value -notin @($user.Value, 'S-1-5-18') -or $rule.AccessControlType -ne 'Allow' -or $rule.FileSystemRights -ne 'FullControl') { throw 'ACL_UNEXPECTED_ACCESS' }
    }
}
Assert-PrivateAcl $directory $true
Write-Output 'CREDENTIAL_DIRECTORY_ACL_VERIFIED_USER_AND_SYSTEM_ONLY'
& 'C:/Users/Benqi/AppData/Local/Programs/Python/Python313/python.exe' -B (Join-Path $PSScriptRoot 'provision_backend_local.py') $directory
$exitCode = $LASTEXITCODE
foreach ($file in Get-ChildItem -LiteralPath $directory -File) {
    Assert-PrivateAcl $file.FullName $false
    Write-Output ('CREDENTIAL_FILE_ACL_VERIFIED=' + $file.FullName)
}
exit $exitCode
