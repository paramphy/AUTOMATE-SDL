$ErrorActionPreference = 'Stop'
$BackendDir = $PSScriptRoot
$EnvironmentDir = Join-Path $BackendDir '.venv-active-learning'
$Python = Join-Path $EnvironmentDir 'Scripts\python.exe'

Write-Host 'Creating the isolated Ax / BoTorch environment (Python 3.12)...'
py -3.12 -m venv $EnvironmentDir
if (-not (Test-Path $Python)) {
    throw "Could not create the environment at $EnvironmentDir. Install Python 3.12 and the Python launcher first."
}

& $Python -m pip install --upgrade pip setuptools wheel
# Install CPU PyTorch explicitly; no CUDA/GPU is required for the first version.
& $Python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
& $Python -m pip install -r (Join-Path $BackendDir 'requirements-active-learning.txt')
& $Python -m pip check

Write-Host ''
Write-Host 'Active-learning environment is ready.'
Write-Host 'Configured interpreter: backend\.venv-active-learning\Scripts\python.exe'
Write-Host 'Copy your Sobol candidate CSV to backend\data\active_learning\candidate_pool.csv.'
